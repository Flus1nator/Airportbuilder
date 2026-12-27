"""Welche Orthos braucht eine Route? Detailstufe nach Flughöhe, vorhandene Orthos, Texturliste und Umfang."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .dsf import Tile, tile_name, tile_of, tile_relpath
from .dsfread import DsfError, MAGIC, MAGIC_7Z, _atoms, _strings, dsf_bytes
from .geo import distance_m, meters_per_degree
from .imagery import ORTHO_NAME
from .ortho_grid import HIGH_ZL, MAX_ZL, MIN_ZL, TILE_BYTES, TILES, Cell, cells_in
from .ortho_mesh import Mesh
from .route import Route

# Bis zu dieser Höhe über Grund (Fuß) gilt die Detailstufe; ab FL100 bleibt es bei 14
ZL_BY_HEIGHT = ((3000, 18), (5000, 17), (7500, 16), (9500, 15))
STEP_M = 500.0
SHORE_M = 250.0                 # so weit reicht das Luftbild ins Wasser und läuft dabei aus
DESCENT_FT_PER_M = math.tan(math.radians(3)) / 0.3048       # üblicher 3°-Pfad
PACK_PREFIX = "zOrtho4XP_"                  # Ordner heißen wie bei Ortho4XP: zOrtho4XP_+53+007
OVERLAY_PACK = "yAirportbuilder_Overlays"


@dataclass
class Options:
    vfr: bool = False                       # ganze Route in höchster Stufe, sonst sinkt sie mit der Flughöhe
    cruise_ft: float = 5000.0
    corridor_m: float = 3000.0              # beiderseits der Route in voller Stufe
    airport_m: float = 5000.0               # um Start und Ziel in höchster Stufe
    max_zl: int = HIGH_ZL

    @classmethod
    def from_json(cls, d: dict) -> "Options":
        o = cls(bool(d.get("vfr")), float(d.get("cruise_ft") or 5000), float(d.get("corridor_m") or 3000),
                float(d.get("airport_m") or 5000), int(d.get("max_zl") or HIGH_ZL))
        o.cruise_ft = min(60000.0, max(0.0, o.cruise_ft))
        o.corridor_m = min(15000.0, max(500.0, o.corridor_m))
        o.airport_m = min(20000.0, max(1000.0, o.airport_m))
        o.max_zl = min(MAX_ZL, max(MIN_ZL, o.max_zl))
        return o


def zl_for_height(height_ft: float) -> int:
    return next((zl for limit, zl in ZL_BY_HEIGHT if height_ft < limit), MIN_ZL)


@dataclass
class Samples:
    """Dicht gesetzte Punkte entlang der Route mit Höhe und gewünschter Detailstufe."""
    lat: np.ndarray
    lon: np.ndarray
    alt_ft: np.ndarray
    zl: np.ndarray
    radius_m: np.ndarray

    def capped(self, zl: int) -> "Samples":
        """Dieselbe Strecke, aber höchstens mit Detailstufe zl."""
        return replace(self, zl=np.minimum(self.zl, zl))


def sample_route(route: Route, opt: Options, ground=lambda lat, lon: 0.0) -> Samples:
    lat, lon, dist, planned = [], [], [], []
    done = 0.0
    pts = route.points
    if len(pts) == 1:                       # nur ein Flughafen: Orthos im Umkreis
        p = pts[0]
        return Samples(np.array([p.lat]), np.array([p.lon]), np.array([0.0]), np.array([opt.max_zl]),
                       np.array([opt.airport_m]))
    # Bei Flugplätzen steht die Platzhöhe, nicht die Flughöhe. Start und Ziel begrenzt der Steig- und Sinkflug
    high = [opt.cruise_ft if p.airport or i in (0, len(pts) - 1) else p.alt_ft or opt.cruise_ft for i, p in enumerate(pts)]
    for a, b, h0, h1 in zip(pts, pts[1:], high, high[1:]):
        d = distance_m((a.lon, a.lat), (b.lon, b.lat))
        n = max(1, math.ceil(d / STEP_M))
        for i in range(n):
            f = i / n
            lat.append(a.lat + (b.lat - a.lat) * f)
            lon.append(a.lon + (b.lon - a.lon) * f)
            dist.append(done + d * f)
            planned.append(h0 + (h1 - h0) * f)
        done += d
    lat.append(pts[-1].lat)
    lon.append(pts[-1].lon)
    dist.append(done)
    planned.append(opt.cruise_ft)
    la, lo, s = np.array(lat), np.array(lon), np.array(dist)
    floor = np.array([ground(x, y) for x, y in zip(lat, lon)])
    # Steig- und Sinkflug: in Platznähe ist das Flugzeug tiefer als die Reiseflughöhe
    alt = np.minimum(np.array(planned), np.minimum(floor[0] + s * DESCENT_FT_PER_M,
                                                   floor[-1] + (done - s) * DESCENT_FT_PER_M))
    alt = np.maximum(alt, floor)
    zl = np.array([opt.max_zl if opt.vfr else min(opt.max_zl, zl_for_height(h)) for h in alt - floor])
    radius = np.full(len(s), opt.corridor_m)
    near = np.zeros(len(s), bool)
    for i in (0, -1):                       # Start und Ziel (auch wenn die Route dort später vorbeiführt)
        near |= np.array([distance_m((lo[i], la[i]), (x, y)) for x, y in zip(lon, lat)]) <= opt.airport_m
    zl[near] = opt.max_zl
    radius[[0, -1]] = np.maximum(opt.airport_m, opt.corridor_m)
    return Samples(la, lo, alt, zl, radius)


def needed_zl(cell_bounds: tuple[float, float, float, float], s: Samples) -> int:
    """Höchste gewünschte Stufe in dieser Fläche. Mit jeder Verdopplung des Abstands reicht eine Stufe weniger."""
    so, we, no, ea = cell_bounds
    mx, my = meters_per_degree((so + no) / 2)
    dx = np.maximum(np.maximum(we - s.lon, s.lon - ea), 0) * mx
    dy = np.maximum(np.maximum(so - s.lat, s.lat - no), 0) * my
    q = np.hypot(dx, dy) / s.radius_m
    drop = np.where(q <= 1, 0, np.ceil(np.log2(np.maximum(q, 1))))
    return int(max(MIN_ZL, (s.zl - drop).max()))


def tiles_of_route(s: Samples, margin_m: float = 0.0) -> list[Tile]:
    out: dict[Tile, None] = {}
    for la, lo in zip(s.lat, s.lon):
        mx, my = meters_per_degree(la)
        for dy in (-margin_m, 0, margin_m):
            for dx in (-margin_m, 0, margin_m):
                out[tile_of(lo + dx / mx, la + dy / my)] = None
    return sorted(out)


# ------------------------------------------------------------------ Land und Küste

class LandMask:
    """Land einer 1°-Kachel als Raster, um reine Meeresflächen auszulassen."""

    def __init__(self, mesh: Mesh, size: int = 2048) -> None:
        self.tile, self.size = mesh.tile, size
        im = Image.new("L", (size, size))
        d = ImageDraw.Draw(im)
        lat, lon = mesh.tile
        xy = np.stack([(mesh.land[..., 0] - lon) * size, (lat + 1 - mesh.land[..., 1]) * size], -1)
        for t in xy.reshape(-1, 6).tolist():
            d.polygon(t, fill=255)
        self.land = np.asarray(im) > 0
        import cv2
        mx, my = meters_per_degree(lat + 0.5)
        rx, ry = math.ceil(SHORE_M / mx * size), math.ceil(SHORE_M / my * size)
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * rx + 1, 2 * ry + 1))
        self.near = cv2.dilate(self.land.astype(np.uint8), k) > 0

    def inland(self, bounds: tuple[float, float, float, float]) -> bool:
        """Kein Bildpunkt Meer: Die Textur kommt ohne Alphakanal aus."""
        return bool(self._cut(self.land, bounds).all())

    def touches(self, bounds: tuple[float, float, float, float]) -> bool:
        return bool(self._cut(self.near, bounds).any())

    def _cut(self, raster: np.ndarray, bounds: tuple[float, float, float, float]) -> np.ndarray:
        """Ausschnitt des Rasters; leer, wenn die Fläche neben der Kachel liegt."""
        s, w, n, e = bounds
        lat, lon = self.tile
        z = self.size
        x0, x1 = max(0, math.floor((w - lon) * z)), min(z, math.ceil((e - lon) * z))
        y0, y1 = max(0, math.floor((lat + 1 - n) * z)), min(z, math.ceil((lat + 1 - s) * z))
        return raster[y0:max(y0, y1), x0:max(x0, x1)]


def plan_cells(tile: Tile, s: Samples, mask: LandMask, max_zl: int = MAX_ZL) -> list[Cell]:
    """Texturen der ganzen Kachel: an der Route fein, sonst grob, über offenem Meer keine."""
    lat, lon = tile
    out: list[Cell] = []
    todo = cells_in((lat, lon, lat + 1, lon + 1), MIN_ZL)
    while todo:
        c = todo.pop()
        if not mask.touches(c.bounds):
            continue
        if c.zl < max_zl and needed_zl(c.bounds, s) > c.zl:
            todo += c.children
        else:
            out.append(c)
    return sorted(out)


# ------------------------------------------------------------------ Vorhandene Orthos

def dsf_properties(path: Path) -> dict[str, str]:
    """Nur die Eigenschaften einer DSF lesen (bei unkomprimierten Dateien ohne den Rest zu laden)."""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:6] == MAGIC_7Z:
            data = dsf_bytes(path)
        elif head[:8] == MAGIC:
            top = f.read(8)
            size = struct.unpack("<I", top[4:])[0]
            data = head + top + f.read(min(size, 4_000_000))
        else:
            raise DsfError(f"{path.name} ist keine DSF-Datei")
    try:
        for name, a, e in _atoms(data, 12, len(data)):
            if name == "HEAD":
                for sub, sa, se in _atoms(data, a, e):
                    if sub == "PROP":
                        t = _strings(data[sa:se])
                        return dict(zip(t[::2], t[1::2]))
                break
    except (DsfError, struct.error):        # abgeschnittenes Ende hinter HEAD
        pass
    return {}


def scenery_packs(root: Path) -> list[Path]:
    """Aktive Pakete in der Reihenfolge der scenery_packs.ini; noch nicht eingetragene stehen wie in X-Plane vorn."""
    cs = Path(root) / "Custom Scenery"
    listed, off = [], set()
    try:
        lines = (cs / "scenery_packs.ini").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        word, _, rest = line.strip().partition(" ")
        if not rest or rest.startswith("*") or word not in ("SCENERY_PACK", "SCENERY_PACK_DISABLED"):
            continue
        p = Path(rest.strip().replace("\\", "/").rstrip("/") if "\\" not in rest else rest.strip().rstrip("/\\"))
        p = p if p.is_absolute() or ":" in rest[:3] else Path(root) / p
        if word == "SCENERY_PACK":
            listed.append(p)
        else:
            off.add(p)
    try:
        new = sorted(d for d in cs.iterdir() if d.is_dir() and d not in listed and d not in off)
    except OSError:
        new = []
    return new + listed


def own_pack(pack: Path) -> bool:
    """Vom Airportbuilder erzeugt? Der Name verrät es nicht, er ist derselbe wie bei Ortho4XP."""
    return (pack / "airportbuilder_ortho.json").is_file() or pack.name.startswith("zAirportbuilder_Ortho_")


@dataclass
class Existing:
    pack: Path
    zls: dict[int, int] = field(default_factory=dict)       # Detailstufe -> Anzahl Texturen

    @property
    def own(self) -> bool:
        return own_pack(self.pack)


def existing_ortho(packs: list[Path], tile: Tile) -> Existing | None:
    """Das Paket, dessen Gelände X-Plane auf dieser Kachel zeigt (das erste gewinnt)."""
    for p in packs:
        dsf = p / tile_relpath(tile)
        try:
            if not dsf.is_file() or dsf_properties(dsf).get("sim/overlay", "").strip() == "1":
                continue
        except (OSError, DsfError):
            continue
        zls: dict[int, int] = {}
        tex = p / "textures"
        if tex.is_dir():
            for f in tex.iterdir():
                m = ORTHO_NAME.match(f.name)
                if m:
                    zls[int(m[4])] = zls.get(int(m[4]), 0) + 1
        return Existing(p, zls)
    return None


def existing_overlay(packs: list[Path], tile: Tile) -> Path | None:
    """Aktives Overlay-Paket (eigenes oder z. B. yOrtho4XP_Overlays), das diese Kachel schon abdeckt."""
    for p in packs:
        if "overlay" in p.name.lower() and (p / tile_relpath(tile)).is_file():
            return p
    return None


# ------------------------------------------------------------------ Umfang

DDS_OPAQUE = 128 + 11184824                 # 4096 x 4096, BC1 mit allen Verkleinerungen
DDS_ALPHA = 128 + 22369648                  # BC3


def summary(cells: list[Cell], coast: set[Cell] = frozenset(), tile_bytes: int = TILE_BYTES) -> dict:
    """Umfang dieser Texturen. coast: die mit Alphakanal, sie brauchen doppelt so viel Platz."""
    zl: dict[int, int] = {}
    for c in cells:
        zl[c.zl] = zl.get(c.zl, 0) + 1
    clear = sum(c in coast for c in cells)
    return {"textures": len(cells), "zl": zl, "disk_mb": round(((len(cells) - clear) * DDS_OPAQUE + clear * DDS_ALPHA) / 1e6),
            "download_mb": round(len(cells) * TILES * TILES * tile_bytes / 1e6)}


def tile_label(tile: Tile) -> str:
    return tile_name(tile)
