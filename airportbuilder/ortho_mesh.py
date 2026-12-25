"""Geländenetz der X-Plane-Standardszenerie lesen, an den Texturgrenzen teilen und neu belegen.

Anders als Ortho4XP wird kein eigenes Netz berechnet: Höhen, Küstenlinien, Wassertiefen und die ebenen Flughäfen
bleiben genau so, wie X-Plane sie kennt. Nachbarkacheln der Standardszenerie schließen deshalb ohne Kante an.
Gelesen und geschrieben wird über Laminars DSFTool (Textform)."""

from __future__ import annotations

import hashlib
import math
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from .dsf import Tile, compile_dsf, decompile_dsf, tile_relpath
from .ortho_grid import TILES, tile_lat, tile_lon, tile_xy

Log = Callable[[str], None]
WATER = "terrain_Water"
RASTER_ELEVATION = -32768.0                 # X-Plane nimmt die Höhe aus dem Höhenraster
CACHE_VERSION = 2


def global_dsf(root: Path, tile: Tile) -> Path | None:
    for base in ("X-Plane 12 Global Scenery", "X-Plane 12 Demo Areas"):
        p = Path(root) / "Global Scenery" / base / tile_relpath(tile)
        if p.is_file():
            return p
    return None


@dataclass
class Mesh:
    """Dreiecke einer 1°-Kachel, nach Wasser und Land getrennt."""
    tile: Tile
    land: np.ndarray                        # (n, 3, 5): Länge, Breite, Höhe, Normale x, y
    water: np.ndarray                       # (n, 3, 7): dazu die beiden Wasser-Kennwerte
    elevation: np.ndarray                   # Höhenraster in m, Zeile 0 = Süden
    folder: Path                            # Ordner mit Text- und Rasterdateien
    rasters: list[str] = field(default_factory=list)        # RASTER_-Zeilen, Dateinamen relativ zu folder

    def ground_ft(self, lat: float, lon: float) -> float:
        h, w = self.elevation.shape
        i = min(h - 1, max(0, round((lat - self.tile[0]) * (h - 1))))
        j = min(w - 1, max(0, round((lon - self.tile[1]) * (w - 1))))
        return max(0.0, float(self.elevation[i, j])) / 0.3048


def _triangles(kind: int, v: np.ndarray) -> np.ndarray:
    n = len(v)
    if kind == 0:
        idx = np.arange(n - n % 3).reshape(-1, 3)
    elif n < 3:
        return v[:0].reshape(0, 3, v.shape[1])
    elif kind == 1:                         # Streifen: jedes zweite Dreieck läuft andersherum
        i = np.arange(n - 2)
        odd = i % 2
        idx = np.stack([i, i + 1 + odd, i + 2 - odd], 1)
    else:
        i = np.arange(1, n - 1)
        idx = np.stack([np.zeros_like(i), i, i + 1], 1)
    return v[idx]


def parse_mesh(text_path: Path, tile: Tile) -> Mesh:
    """Geländenetz aus dem DSF-Text. Überblendungen der Standardtexturen (Overlay-Patches) entfallen."""
    defs: list[str] = []
    rasters: list[str] = []
    land: list[np.ndarray] = []
    water: list[np.ndarray] = []
    rows: list[str] = []
    physical, is_water, planes, kind = False, False, 5, 0
    elev = None
    folder = text_path.parent
    with open(text_path, encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            if line.startswith("PATCH_VERTEX"):
                if physical:
                    rows.append(line[13:])
            elif line.startswith("BEGIN_PRIMITIVE"):
                kind, rows = int(line.split()[1]), []
            elif line.startswith("END_PRIMITIVE"):
                if physical and rows:
                    v = np.array(" ".join(rows).split(), dtype=np.float64).reshape(-1, planes)
                    want = 7 if is_water else 5
                    if v.shape[1] < want:                   # Wasser ohne Kennwerte: tiefes, offenes Wasser
                        v = np.hstack([v, np.ones((len(v), want - v.shape[1]))])
                    (water if is_water else land).append(_triangles(kind, v[:, :want]))
                rows = []
            elif line.startswith("BEGIN_PATCH"):
                t = line.split()                            # Terrain, LOD nah, LOD fern, Kennung, Ebenen
                physical = bool(int(t[4]) & 1)
                is_water = defs[int(t[1])] == WATER
                planes = int(t[5])
            elif line.startswith("TERRAIN_DEF"):
                defs.append(line.split(None, 1)[1].strip())
            elif line.startswith("RASTER_"):
                line = _raster_name(line.strip())
                rasters.append(line)
                if line.startswith("RASTER_DATA") and line.endswith(".elevation.raw"):
                    elev = _raster(line, folder)
    empty = lambda n: np.zeros((0, 3, n))                   # noqa: E731
    return Mesh(tile, np.concatenate(land) if land else empty(5), np.concatenate(water) if water else empty(7),
                elev if elev is not None else np.zeros((2, 2), np.float32), folder, rasters)


def _raster_name(line: str) -> str:
    """DSFTool nennt die Rasterdatei mit vollem Pfad (auch mit Leerzeichen). Gebraucht wird nur ihr Name."""
    m = re.match(r"(RASTER_DATA\s+(?:\w+=\S+\s+)+)(.+)$", line)
    return m[1] + re.split(r"[\\/]", m[2])[-1] if m else line


def _raster(line: str, folder: Path) -> np.ndarray:
    kv = dict(re.findall(r"(\w+)=(\S+)", line))
    w, h, bpp, flags = int(kv["width"]), int(kv["height"]), int(kv["bpp"]), int(kv["flags"])
    form = flags & 3                                        # 0 Gleitkomma, 1 mit Vorzeichen, 2 ohne
    dt = {(4, 0): "<f4", (2, 1): "<i2", (2, 2): "<u2", (1, 1): "i1", (1, 2): "u1", (4, 1): "<i4"}[bpp, form]
    data = np.fromfile(folder / line.split()[-1], dtype=dt, count=w * h).reshape(h, w)
    return data.astype(np.float32) * float(kv["scale"]) + float(kv["offset"])


def dsf_text_folder(tool: Path, dsf: Path, cache: Path) -> Path:
    """DSF in Textform samt Rasterdateien, einmal entpackt und dann wiederverwendet."""
    st = dsf.stat()
    key = hashlib.sha1(f"{CACHE_VERSION}|{dsf}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    out = cache / "dsf" / f"{dsf.stem}_{key}"
    text = out / f"{dsf.stem}.txt"
    if (out / "fertig").is_file():
        return text
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    _run_decompile(tool, dsf, text)
    (out / "fertig").touch()
    return text


def _run_decompile(tool: Path, dsf: Path, text: Path) -> None:
    decompile_dsf(tool, dsf, text)


def load_mesh(tool: Path, root: Path, tile: Tile, cache: Path) -> Mesh | None:
    dsf = global_dsf(root, tile)
    if dsf is None:
        return None
    text = dsf_text_folder(tool, dsf, cache)
    npz = text.parent / "netz.npz"
    try:
        with np.load(npz) as d:
            return Mesh(tile, d["land"], d["water"], d["elevation"], text.parent, [str(x) for x in d["rasters"]])
    except (OSError, ValueError, KeyError):
        pass
    m = parse_mesh(text, tile)
    np.savez(npz, land=m.land, water=m.water, elevation=m.elevation, rasters=np.array(m.rasters, dtype=str))
    return m


# ------------------------------------------------------------------ Teilen an den Texturgrenzen

def grid_lines(tile: Tile, zl: int) -> tuple[np.ndarray, np.ndarray]:
    """Längen- und Breitengrade der Texturgrenzen dieser Detailstufe innerhalb der Kachel."""
    lat, lon = tile
    x0, y0 = tile_xy(lat + 1, lon, zl)
    x1, y1 = tile_xy(lat, lon + 1, zl)
    xs = [tile_lon(i * TILES, zl) for i in range(math.ceil(x0 / TILES), math.floor(x1 / TILES) + 1)]
    ys = [tile_lat(i * TILES, zl) for i in range(math.ceil(y0 / TILES), math.floor(y1 / TILES) + 1)]
    return np.array(sorted(xs)), np.array(sorted(ys))


def _cut(a: tuple, b: tuple, axis: int, at: float) -> tuple:
    """Schnittpunkt einer Kante. Die Reihenfolge der Endpunkte ist fest, damit Nachbardreiecke denselben erhalten."""
    if b < a:
        a, b = b, a
    f = (at - a[axis]) / (b[axis] - a[axis])
    p = [u + (v - u) * f for u, v in zip(a, b)]
    p[axis] = at
    za, zb = a[2], b[2]
    if za == RASTER_ELEVATION and zb == RASTER_ELEVATION:
        p[2] = RASTER_ELEVATION
    elif RASTER_ELEVATION in (za, zb):      # eine Seite fest, eine aus dem Raster: X-Plane soll dort nachsehen
        p[2] = RASTER_ELEVATION
    return tuple(p)


def _split(poly: list[tuple], axis: int, lines: Iterable[float]) -> list[list[tuple]]:
    out = []
    rest = poly
    for at in lines:
        low, high = [], []
        for i, a in enumerate(rest):
            b = rest[(i + 1) % len(rest)]
            if a[axis] <= at:
                low.append(a)
            if a[axis] >= at:
                high.append(a)
            if (a[axis] < at < b[axis]) or (b[axis] < at < a[axis]):
                p = _cut(a, b, axis, at)
                low.append(p)
                high.append(p)
        if len(low) >= 3:
            out.append(low)
        rest = high
        if len(rest) < 3:
            return out
    out.append(rest)
    return out


def split_triangles(tri: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Dreiecke an allen Linien teilen. Ohne Lücken: gemeinsame Kanten bekommen dieselben neuen Punkte."""
    if not len(tri):
        return tri
    lo, hi = tri[:, :, :2].min(1), tri[:, :, :2].max(1)
    x0, x1 = np.searchsorted(xs, lo[:, 0], "right"), np.searchsorted(xs, hi[:, 0], "left")
    y0, y1 = np.searchsorted(ys, lo[:, 1], "right"), np.searchsorted(ys, hi[:, 1], "left")
    hit = (x1 > x0) | (y1 > y0)
    parts = []
    for k in np.nonzero(hit)[0]:
        for col in _split([tuple(p) for p in tri[k].tolist()], 0, xs[x0[k]:x1[k]].tolist()):
            for poly in _split(col, 1, ys[y0[k]:y1[k]].tolist()):
                for i in range(1, len(poly) - 1):
                    a, b, c = poly[0], poly[i], poly[i + 1]
                    if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) > 1e-14:
                        parts.append((a, b, c))
    keep = tri[~hit]
    return np.concatenate([keep, np.array(parts)]) if parts else keep


# ------------------------------------------------------------------ Schreiben

def _vertex_lines(v: np.ndarray) -> list[str]:
    fmt = "PATCH_VERTEX %.9f %.9f %.4f" + " %.9f" * (v.shape[1] - 3)
    return [fmt % tuple(r) for r in v.tolist()]


def patch_lines(index: int, tri: np.ndarray, physical: bool, far: float = -1.0) -> list[str]:
    out = [f"BEGIN_PATCH {index} 0.000000 {far:.6f} {1 if physical else 2} {tri.shape[2]}"]
    lines = _vertex_lines(tri.reshape(-1, tri.shape[2]))
    for i in range(0, len(lines), 255):                     # höchstens 255 Punkte je Grundelement
        out += ["BEGIN_PRIMITIVE 0", *lines[i:i + 255], "END_PRIMITIVE"]
    out.append("END_PATCH")
    return out


def with_uv(tri: np.ndarray, bounds: tuple[float, float, float, float]) -> np.ndarray:
    """Texturkoordinaten anhängen; in Nord-Süd-Richtung nach Mercator."""
    s, w, n, e = bounds
    merc = lambda lat: np.arcsinh(np.tan(np.radians(lat)))  # noqa: E731
    u = (tri[..., 0] - w) / (e - w)
    v = (merc(tri[..., 1]) - merc(s)) / (merc(n) - merc(s))
    return np.concatenate([tri[..., :5], np.clip(u, 0, 1)[..., None], np.clip(v, 0, 1)[..., None]], axis=2)


def write_dsf(tool: Path, mesh: Mesh, terrains: list[str], patches: list[tuple[int, np.ndarray, bool]],
              out: Path) -> str:
    """patches: (Index in terrains, Dreiecke, begehbar?)"""
    lat, lon = mesh.tile
    head = ["I", "800 written by Airportbuilder", "DSF2TEXT", "", "DIVISIONS 32", "HEIGHTS 1.0 -32768.0",
            f"PROPERTY sim/west {lon}", f"PROPERTY sim/east {lon + 1}", f"PROPERTY sim/north {lat + 1}",
            f"PROPERTY sim/south {lat}", "PROPERTY sim/planet earth", "PROPERTY sim/creation_agent Airportbuilder"]
    head += [f"TERRAIN_DEF {t}" for t in terrains]
    head += mesh.rasters                                    # Höhen, Wassertiefe, Jahreszeiten, Geräusche
    tmp = Path(tempfile.mkdtemp(prefix="ortho_", dir=mesh.folder))
    try:
        for line in mesh.rasters:                           # DSFTool sucht die Raster im Arbeitsordner
            if line.startswith("RASTER_DATA"):
                shutil.copy2(mesh.folder / line.split()[-1], tmp / line.split()[-1])
        txt = tmp / "netz.txt"
        with open(txt, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(head) + "\n")
            for index, tri, physical in patches:
                f.write("\n".join(patch_lines(index, tri, physical, -1.0 if physical else 40000.0)) + "\n")
        part = tmp / "neu.dsf"
        log = compile_dsf(tool, txt, part, tmp)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(part, out)
        return log
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ Overlays

def overlay_text(src: Path, dst: Path) -> dict[str, int]:
    """Straßen, Wälder und Autogen der Standardkachel als eigene Overlay-Szenerie (wie yOrtho4XP_Overlays).

    Die Strandlinien entfallen wie bei Ortho4XP: sie lägen sonst über dem Strand des Luftbilds."""
    counts = {"polygone": 0, "strassen": 0, "objekte": 0}
    skip_until = ""
    beaches: set[int] = set()
    polys = 0
    with open(src, encoding="utf-8", errors="surrogateescape") as fi, \
            open(dst, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as fo:
        for line in fi:
            if skip_until:
                if line.startswith(skip_until):
                    skip_until = ""
                # DSFTool schreibt das Straßennetz mitten in den letzten, noch offenen Geländeabschnitt
                if not line.startswith(("BEGIN_SEGMENT", "SHAPE_POINT", "END_SEGMENT")):
                    continue
            word = line.split(None, 1)[0] if line.strip() else ""
            if word == "BEGIN_PATCH":
                skip_until = "END_PATCH"
                continue
            if word.startswith("RASTER_") or word in ("TERRAIN_DEF", "#", "HEIGHTS", "DIVISIONS"):
                continue
            if word == "PROPERTY" and ("sim/overlay" in line or "laminar/" in line):
                continue
            if word == "POLYGON_DEF":
                if ".bch" in line:
                    beaches.add(polys)
                polys += 1
            elif word == "BEGIN_POLYGON":
                if int(line.split()[1]) in beaches:
                    skip_until = "END_POLYGON"
                    continue
                counts["polygone"] += 1
            elif word == "BEGIN_SEGMENT":
                counts["strassen"] += 1
            elif word.startswith("OBJECT") and word != "OBJECT_DEF":
                counts["objekte"] += 1
            fo.write(line)
            if word == "PROPERTY" and "sim/planet" in line:
                fo.write("PROPERTY sim/overlay 1\n")
    return counts
