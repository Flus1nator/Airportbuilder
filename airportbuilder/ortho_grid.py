"""Rechnen mit Web-Mercator-Kacheln. Eine Ortho-Textur deckt wie bei Ortho4XP 16 x 16 Kacheln ab (4096 Pixel)."""

from __future__ import annotations

import math
from typing import NamedTuple

TILES = 16                      # Kacheln je Textur und Richtung
TILE_BYTES = 12_500             # eine Bildkachel im Mittel, gemessen an PNOA
MIN_ZL, MAX_ZL = 14, 19         # 19: rund 20 cm je Bildpunkt, so fein sind die amtlichen Luftbilder
HIGH_ZL = 18                    # Voreinstellung an Flughäfen und für „Hoch“


class Cell(NamedTuple):
    """Eine Textur: Detailstufe und linke obere Kachel (wie im Dateinamen von Ortho4XP)."""
    zl: int
    x: int
    y: int

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(süd, west, nord, ost)"""
        return tile_lat(self.y + TILES, self.zl), tile_lon(self.x, self.zl), tile_lat(self.y, self.zl), \
            tile_lon(self.x + TILES, self.zl)

    @property
    def children(self) -> list["Cell"]:
        x, y = self.x * 2, self.y * 2
        return [Cell(self.zl + 1, x + dx, y + dy) for dy in (0, TILES) for dx in (0, TILES)]


def tile_lon(x: float, z: int) -> float:
    return x / 2 ** z * 360 - 180


def tile_lat(y: float, z: int) -> float:
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / 2 ** z))))


def tile_xy(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def cell_at(lat: float, lon: float, zl: int) -> Cell:
    x, y = tile_xy(lat, lon, zl)
    return Cell(zl, int(x) // TILES * TILES, int(y) // TILES * TILES)


def cells_in(bounds: tuple[float, float, float, float], zl: int) -> list[Cell]:
    s, w, n, e = bounds
    x0, y0 = tile_xy(n, w, zl)
    x1, y1 = tile_xy(s, e, zl)
    eps = 1e-9 * 2 ** zl
    xs = range(int((x0 + eps) // TILES), int((x1 - eps) // TILES) + 1)
    ys = range(int((y0 + eps) // TILES), int((y1 - eps) // TILES) + 1)
    return [Cell(zl, x * TILES, y * TILES) for y in ys for x in xs]


def pixel_size_m(lat: float, zl: int) -> float:
    return 2 * math.pi * 6378137 / 256 / 2 ** zl * math.cos(math.radians(lat))
