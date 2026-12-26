"""Eine Ortho-Textur zusammensetzen: Farben an die Nachbarn angleichen, Küste ausblenden, als DDS speichern."""

from __future__ import annotations

import io
import math
import os
import struct
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .dsf import Tile
from .imagery import ORTHO_NAME, OrthoTexture
from .geo import meters_per_degree
from .ortho_grid import TILES, Cell
from .ortho_plan import SHORE_M, Existing, existing_ortho
from .ortho_sources import Source, TileStore

SIZE = 4096
MASK = 1024
BLEND_DEG = 0.15                # auf dieser Strecke läuft die Farbanpassung an Nachbar-Orthos aus


# ------------------------------------------------------------------ Küste

def _uv(cell: Cell, tri: np.ndarray) -> np.ndarray:
    """Texturkoordinaten ohne Begrenzung auf 0..1"""
    s, w, n, e = cell.bounds
    m = lambda v: np.arcsinh(np.tan(np.radians(v)))         # noqa: E731
    return np.stack([(tri[..., 0] - w) / (e - w), (m(n) - m(tri[..., 1])) / (m(n) - m(s))], -1)


def _near(tri: np.ndarray, b: tuple[float, float, float, float], margin: float = 0.0) -> np.ndarray:
    s, w, n, e = b
    lo, hi = tri[:, :, :2].min(1), tri[:, :, :2].max(1)
    return tri[(lo[:, 0] < e + margin) & (hi[:, 0] > w - margin) & (lo[:, 1] < n + margin) & (hi[:, 1] > s - margin)]


def near_land(cell: Cell, lands: list[np.ndarray]) -> np.ndarray:
    """Die Landdreiecke, die für shore_alpha zählen. Das ganze Gelände wäre für einen Rechenprozess viel zu groß."""
    s, w, n, e = cell.bounds
    mx = meters_per_degree((s + n) / 2)[0]
    found = [_near(land, cell.bounds, SHORE_M * 1.5 / mx)[..., :2] for land in lands]
    return np.concatenate(found) if found else np.zeros((0, 3, 2))


def shore_alpha(cell: Cell, lands: list[np.ndarray], size: int = MASK) -> np.ndarray | None:
    """Deckkraft: Land voll, ins Meer auf SHORE_M auslaufend. None, wenn die Textur ganz auf Land liegt."""
    import cv2
    s, w, n, e = cell.bounds
    mx, my = meters_per_degree((s + n) / 2)
    px = (e - w) * mx / size                                # Meter je Bildpunkt
    pad = math.ceil(SHORE_M / px) + 2
    im = Image.new("L", (size + 2 * pad, size + 2 * pad))
    d = ImageDraw.Draw(im)
    for land in lands:
        t = _near(land, cell.bounds, SHORE_M * 1.5 / mx)
        for p in (_uv(cell, t) * size + pad).reshape(-1, 6).tolist():
            d.polygon(p, fill=255)
    a = np.asarray(im)
    inner = a[pad:-pad, pad:-pad]
    if inner.min() == 255:
        return None
    dist = np.minimum(cv2.distanceTransform((a == 0).astype(np.uint8), cv2.DIST_L2, 5)[pad:-pad, pad:-pad], 1e6) * px
    return (255 * np.clip(1 - dist / SHORE_M, 0, 1) ** 1.2).astype(np.uint8)


# ------------------------------------------------------------------ Farben

@dataclass
class Tone:
    """Umrechnung unserer Farben auf die eines Nachbar-Orthos: je Kanal Faktor und Versatz."""
    side: str                               # n, s, w, o: Kante der Kachel, an der der Nachbar liegt
    gain: tuple[float, float, float]
    offset: tuple[float, float, float]

    def lut(self) -> list[int]:
        return [min(255, max(0, round(v * g + o))) for g, o in zip(self.gain, self.offset) for v in range(256)]


def fit_tone(side: str, ours: np.ndarray, theirs: np.ndarray) -> Tone | None:
    """Beide Bilder zeigen dieselbe Fläche. Mittel und Streuung angleichen, aber nur in Grenzen."""
    ok = (ours.max(1) > 12) & (theirs.max(1) > 12) & (ours.min(1) < 245) & (theirs.min(1) < 245)
    if ok.sum() < 200:
        return None
    a, b = ours[ok].astype(float), theirs[ok].astype(float)
    g = np.clip(b.std(0) / np.maximum(a.std(0), 1), 0.7, 1.4)
    o = np.clip(b.mean(0) - a.mean(0) * g, -80, 80)
    return Tone(side, tuple(float(x) for x in g), tuple(float(x) for x in o))


def neighbour_tones(packs: list[Path], tile: Tile, src: Source, store: TileStore) -> list[Tone]:
    """Farbunterschied zu vorhandenen Orthos fremder Quellen auf den vier Nachbarkacheln messen."""
    lat, lon = tile
    out = []
    for side, other in (("n", (lat + 1, lon)), ("s", (lat - 1, lon)), ("w", (lat, lon - 1)), ("o", (lat, lon + 1))):
        ex = existing_ortho(packs, other)
        if ex is None or ex.own or not ex.zls:
            continue
        ours, theirs = [], []
        for t in _border_textures(ex, tile, side):
            zoom = max(14, t.zoom - 2)
            k = 2 ** (t.zoom - zoom)
            if t.zoom < 14:
                continue
            try:
                a = store.mosaic(src, zoom, t.x // k, t.y // k, TILES // k).resize((64, 64), Image.BOX)
                with Image.open(t.path) as im:
                    b = im.convert("RGB").resize((64, 64), Image.BOX)
            except (OSError, RuntimeError, ValueError):
                continue
            ours.append(np.asarray(a).reshape(-1, 3))
            theirs.append(np.asarray(b).reshape(-1, 3))
        if ours and (tone := fit_tone(side, np.concatenate(ours), np.concatenate(theirs))):
            out.append(tone)
    return out


def _border_textures(ex: Existing, tile: Tile, side: str, count: int = 5) -> list[OrthoTexture]:
    lat, lon = tile
    found = []
    for f in (ex.pack / "textures").iterdir():
        m = ORTHO_NAME.match(f.name)
        if not m:
            continue
        t = OrthoTexture(f, int(m[1]), int(m[2]), m[3], int(m[4]))
        s, w, n, e = t.bounds
        gap = {"n": s - (lat + 1), "s": lat - n, "w": lon - e, "o": w - (lon + 1)}[side]
        if abs(gap) < 0.04:
            found.append(((w if side in "ns" else s), t))
    found.sort(key=lambda p: p[0])
    step = max(1, len(found) // count)
    return [t for _, t in found[::step]][:count]


def apply_tones(im: Image.Image, bounds: tuple[float, float, float, float], tile: Tile, tones: list[Tone]) -> Image.Image:
    lat, lon = tile
    s, w, n, e = bounds
    for t in tones:
        gy, gx = np.mgrid[0:64, 0:64] / 63
        la, lo = n + (s - n) * gy, w + (e - w) * gx
        d = {"n": lat + 1 - la, "s": la - lat, "w": lo - lon, "o": lon + 1 - lo}[t.side]
        k = np.clip(1 - np.maximum(d, 0) / BLEND_DEG, 0, 1)
        if k.max() <= 0:
            continue
        mask = Image.fromarray((k * 255).astype(np.uint8)).resize(im.size, Image.BILINEAR)
        im = Image.composite(im.point(t.lut()), im, mask)
    return im


# ------------------------------------------------------------------ Bild einer Textur

def level(cell: Cell, size: int = SIZE) -> tuple[int, int, int, int]:
    """(Detailstufe, x, y, Kacheln je Richtung) für ein Bild dieser Größe: kleine Bilder kommen aus gröberen Kacheln."""
    z, n = cell.zl, TILES
    while n * 256 > size and z > 14:
        z, n = z - 1, n // 2
    k = TILES // n
    return z, cell.x // k, cell.y // k, n


def cell_image(store: TileStore, src: Source, cell: Cell, tile: Tile, tones: list[Tone], size: int = SIZE,
               stop: threading.Event | None = None, lost: list[str] | None = None) -> Image.Image:
    """Farbbild der Textur; für Vorschauen aus gröberen Kacheln."""
    im = store.mosaic(src, *level(cell, size), stop, lost)
    if im.width != size:
        im = im.resize((size, size), Image.LANCZOS)
    return apply_tones(im, cell.bounds, tile, tones)


def hide_missing(im: Image.Image, alpha: np.ndarray) -> np.ndarray:
    """Wo der Dienst über dem Meer kein Bild hat (schwarz oder weiß), bleibt X-Planes Wasser sichtbar."""
    small = np.asarray(im.resize(alpha.shape[::-1], Image.BOX))
    gone = ((small.max(2) < 6) | (small.min(2) > 252)) & (alpha < 255)
    if not gone.any():
        return alpha
    m = Image.fromarray((gone * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(4))
    land = alpha == 255
    out = np.minimum(alpha, 255 - np.asarray(m))
    out[land] = 255
    return out


def missing_share(im: Image.Image, alpha: np.ndarray | None) -> float:
    """Anteil der Landfläche ohne Bild"""
    a = np.asarray(im.resize((256, 256), Image.NEAREST))
    land = np.ones((256, 256), bool) if alpha is None else np.asarray(Image.fromarray(alpha).resize((256, 256))) == 255
    return float((a.max(2)[land] < 3).mean()) if land.any() else 0.0


# ------------------------------------------------------------------ DDS

def dds_bytes(im: Image.Image, alpha: np.ndarray | None = None) -> bytes:
    """BC1 (ohne) oder BC3 (mit Alphakanal) samt aller Verkleinerungsstufen."""
    fmt, block = ("DXT1", 8) if alpha is None else ("DXT5", 16)
    if alpha is not None:
        im = im.convert("RGBA")
        im.putalpha(Image.fromarray(alpha).resize(im.size, Image.BILINEAR))
    w, h = im.size
    levels = int(math.log2(max(w, h))) + 1
    body = io.BytesIO()
    cur = im
    for i in range(levels):
        if i:
            cur = cur.resize((max(1, w >> i), max(1, h >> i)), Image.BOX)
        lvl = cur if min(cur.size) >= 4 else cur.resize((max(4, cur.width), max(4, cur.height)), Image.NEAREST)
        buf = io.BytesIO()
        lvl.save(buf, "DDS", pixel_format=fmt)
        size = max(1, (lvl.width + 3) // 4) * max(1, (lvl.height + 3) // 4) * block
        body.write(buf.getvalue()[-size:])
    head = struct.pack("<4s7I44x", b"DDS ", 124, 0x000A1007, h, w, max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block, 0, levels)
    head += struct.pack("<2I4s5I", 32, 4, fmt.encode(), 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0)
    return head + body.getvalue()


def write_dds(path: Path, im: Image.Image, alpha: np.ndarray | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(dds_bytes(im, alpha))
    os.replace(tmp, path)
