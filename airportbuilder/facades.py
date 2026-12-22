"""Liest die Geometrie von X-Plane-Facades (.fac) und legt Gebäude passend dazu an.

X-Plane kennt zwei Arten:
* RING 1 (geschlossen): Wände laufen den Grundriss entlang, Höhe über FLOOR/ROOF_HEIGHT.
* RING 0 (offen, z. B. Satteldach-Hallen und Garagen): Die Facade wird entlang einer
  Linie aus zwei Punkten gebaut. Die Linie ist die Längsachse (vorne nach hinten), die Breite
  ist durch das Modell fest vorgegeben, ebenso die Höhe. Das Modell liegt entweder mittig auf
  der Linie (Hallen) oder rechts davon in Fahrtrichtung (Garagen).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .geo import LonLat, offset_point, oriented_box

if TYPE_CHECKING:
    from .buildings import Building
    from .library import FacadeLibrary


@dataclass
class FacadeInfo:
    ring: bool = True                 # True: geschlossener Grundriss, False: Linie mit 2 Punkten
    x_min: float = 0.0                # Ausdehnung quer zur Linie (nur RING 0 relevant)
    x_max: float = 0.0
    height: float = 0.0               # höchster Punkt der Wandmodelle
    floor_heights: list[float] = field(default_factory=list)  # ROOF_HEIGHT je FLOOR (RING 1)
    min_length: float = 0.0           # kürzeste sinnvolle Länge (RING 0)

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def centred(self) -> bool:
        return abs(self.x_min + self.x_max) < 0.25 * max(self.width, 0.01)

    def to_dict(self) -> dict:
        return {"ring": self.ring, "width_m": round(self.width, 1), "height_m": round(self.height, 1),
                "centred": self.centred, "floor_heights": [round(h, 1) for h in self.floor_heights]}


def parse_fac(text: str) -> FacadeInfo:
    info = FacadeInfo()
    xs: list[float] = []
    ys: list[float] = []
    seg_len: dict[int, float] = {}
    first_floor_done = False
    in_segment = False
    cur_seg = -1
    zmin = zmax = 0.0
    spelling_min: float | None = None
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        k = t[0]
        if k == "RING" and len(t) > 1:
            info.ring = t[1] != "0"
        elif k == "FLOOR":
            if in_segment or seg_len:
                first_floor_done = True
            in_segment = False
        elif k == "ROOF_HEIGHT" and len(t) > 1:
            try:
                info.floor_heights.append(float(t[1]))
            except ValueError:
                pass
        elif k == "SEGMENT" and len(t) > 1 and not first_floor_done:
            if cur_seg >= 0:
                seg_len[cur_seg] = zmax - zmin
            in_segment, cur_seg, zmin, zmax = True, int(t[1]), 0.0, 0.0
        elif k == "SEGMENT_CURVED":
            if cur_seg >= 0 and in_segment:
                seg_len[cur_seg] = zmax - zmin
            in_segment, cur_seg = False, -1
        elif k == "VERTEX" and in_segment and len(t) >= 4:
            try:
                x, y, z = float(t[1]), float(t[2]), float(t[3])
            except ValueError:
                continue
            xs.append(x)
            ys.append(y)
            zmin, zmax = min(zmin, z), max(zmax, z)
        elif k == "SPELLING" and not first_floor_done and len(t) > 1:
            if in_segment and cur_seg >= 0:
                seg_len[cur_seg] = zmax - zmin
                in_segment, cur_seg = False, -1
            try:
                total = sum(seg_len.get(int(i), 0.0) for i in t[1:])
            except ValueError:
                continue
            spelling_min = total if spelling_min is None else min(spelling_min, total)
    if xs:
        info.x_min, info.x_max = min(xs), max(xs)
        info.height = max(ys)
    if spelling_min:
        info.min_length = spelling_min
    return info


_SIZED_GUESS = [
    (re.compile(r"hangars/gabled/uni_(\d+)m/", re.I), lambda n: FacadeInfo(False, -n / 2 - 0.3, n / 2 + 0.3, n * 0.4)),
    (re.compile(r"utility/garage/(\d+)m/", re.I), lambda n: FacadeInfo(False, 0.0, n + 0.3, 4.5)),
]

_cache: dict[str, FacadeInfo | None] = {}


def facade_info(lib: "FacadeLibrary | None", virt: str) -> FacadeInfo | None:
    """Geometrie einer Library-Facade; ohne lesbare Datei eine Schätzung aus dem Pfad."""
    paths = (lib.real_paths.get(virt) if lib else None) or []
    for p in paths:
        key = str(p)
        if key not in _cache:
            try:
                _cache[key] = parse_fac(Path(p).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                _cache[key] = None
        if _cache[key] is not None:
            return _cache[key]
    for rx, make in _SIZED_GUESS:
        m = rx.search(virt)
        if m:
            return make(int(m.group(1)))
    return None


def chain_geometry(b: "Building", info: FacadeInfo | None) -> list[list[LonLat]]:
    """Punktlisten, die in die DSF geschrieben werden (je Eintrag ein Polygon bzw. eine Linie)."""
    if info is None or info.ring:
        return [list(b.ring)]
    center, length, width, heading = oriented_box(b.ring)
    w = max(info.width, 0.5)
    length = max(length, info.min_length, 2.0)
    rows = max(1, round(width / w)) if width > 1.5 * w else 1
    if b.direction is not None and math.cos(math.radians(b.direction - heading)) < 0:
        heading += 180                         # Vorderseite zeigt auf Wunsch zur anderen Seite
    h = math.radians(heading)
    ux, uy = math.sin(h), math.cos(h)          # entlang der Längsachse
    rx, ry = math.cos(h), -math.sin(h)         # rechts davon
    lines = []
    for k in range(rows):
        if info.centred:
            off = (k - (rows - 1) / 2) * w - (info.x_min + info.x_max) / 2
        else:
            off = -rows * w / 2 + k * w - info.x_min
        a = offset_point(center, -ux * length / 2 + rx * off, -uy * length / 2 + ry * off)
        e = offset_point(center, ux * length / 2 + rx * off, uy * length / 2 + ry * off)
        lines.append([a, e])
    return lines


def _seed_pick(items: list[str], seed: str | int) -> str:
    import zlib
    return items[zlib.crc32(str(seed).encode()) % len(items)]


def shown_height(info: FacadeInfo | None, target: float) -> float | None:
    """Höhe, die X-Plane zeigt: bei RING 1 das Stockwerk nächst der Wunschhöhe, bei RING 0 fest."""
    if info is None:
        return None
    if info.ring and info.floor_heights:
        return min(info.floor_heights, key=lambda h: abs(h - target))
    return info.height or None


def fits_line_facade(b: "Building", info: FacadeInfo) -> bool:
    """Passt der Grundriss zu einer Linien-Facade (Rechteck, Breite ähnlich der Modellbreite)?"""
    _, length, width, _ = oriented_box(b.ring)
    if length <= 0 or width <= 0:
        return False
    rect = b.area_m2 / (length * width)
    w = max(info.width, 0.5)
    max_w = w * 1.3 if info.centred else w * 3.3
    return rect >= 0.75 and 0.6 * w <= width <= max_w


def choose_facade(b: "Building", lib: "FacadeLibrary") -> str | None:
    """Facade so wählen, dass Größe und Höhe in X-Plane möglichst zum Grundriss passen."""
    sized = lib.choose_sized(b.category, b.osm_id, b.width_m)
    if sized:
        info = facade_info(lib, sized)
        if info is None or info.ring or fits_line_facade(b, info):
            return sized
    def is_closed(c: str) -> bool:
        info = facade_info(lib, c)
        return info is None or info.ring

    cands = [c for c in lib.candidates(b.category) if is_closed(c)]
    if not cands:
        return lib.choose(b.category, b.osm_id)
    scored = []
    for c in cands:
        h = shown_height(facade_info(lib, c), b.height_m)
        scored.append((abs(h - b.height_m) if h else 0.0, c))
    best = min(s for s, _ in scored)
    good = sorted(c for s, c in scored if s <= best + max(1.5, 0.15 * b.height_m))
    return _seed_pick(good, b.osm_id)


def place(b: "Building", lib: "FacadeLibrary | None") -> None:
    """Geometrie und tatsächliche Höhe für das gewählte Modell setzen."""
    if b.obj and lib is not None:
        from .models import model_info, place_ring
        m = model_info(lib, b.obj)
        if m is not None:
            b.agl = m.agl_for(b.height_m)
            b.model_height_m = round(m.shown(b.agl), 1)
            if b.direction is None and m.x1 - m.x0 > m.y1 - m.y0:
                b.heading_deg = round((b.heading_deg + 90) % 360, 1)       # lange Seite des Modells entlang der Längsachse
            b.direction = b.heading_deg
            if b.pos is None:                                              # Modellmitte auf die Mitte des Grundrisses
                cx, cy = (m.x0 + m.x1) / 2, (m.y0 + m.y1) / 2
                if math.hypot(cx, cy) > 0.05:
                    b.pos = place_ring([(-cx, -cy)], b.center, b.heading_deg)[0]
    if b.obj or not b.facade:
        return
    info = facade_info(lib, b.facade)
    b.polys = chain_geometry(b, info)
    b.placement = "linie" if info is not None and not info.ring else "grundriss"
    b.model_height_m = shown_height(info, b.height_m)
    # X-Plane zeigt Facades nicht zuverlässig, wenn die gewünschte Höhe unter der Modellhöhe
    # liegt. Deshalb wird die Höhe in der DSF an die Facade angeglichen (aufgerundet).
    b.dsf_height = max(1, math.ceil(b.model_height_m - 0.05)) if b.model_height_m else None


def outlines(b: "Building", info: FacadeInfo | None) -> list[list[LonLat]]:
    """Grundflächen, die X-Plane tatsächlich bebaut (für die Vorschau im Builder)."""
    if info is None or info.ring:
        return [list(b.ring)]
    out = []
    for a, e in (b.polys or chain_geometry(b, info)):
        from .geo import to_local
        (ax, ay), (ex, ey) = to_local([a, e], a)
        length = math.hypot(ex - ax, ey - ay) or 1.0
        ux, uy = (ex - ax) / length, (ey - ay) / length
        rx, ry = uy, -ux
        o0, o1 = info.x_min, info.x_max
        corners = [(ax + rx * o0, ay + ry * o0), (ex + rx * o0, ey + ry * o0),
                   (ex + rx * o1, ey + ry * o1), (ax + rx * o1, ay + ry * o1)]
        out.append([offset_point(a, x, y) for x, y in corners])
    return out


def describe(b: "Building", info: FacadeInfo | None) -> str:
    if info is None:
        return "Facade-Datei nicht gefunden, Form wird geschätzt."
    h = shown_height(info, b.height_m)
    hs = f"{h:.1f} m".replace(".", ",") if h else "?"
    if not info.ring:
        rows = len(b.polys) if b.polys else 1
        w = f"{info.width:.1f}".replace(".", ",")
        kind = "Halle mit Satteldach" if info.centred else "Garagen/Schuppen-Zeile"
        extra = f", {rows} Reihen nebeneinander" if rows > 1 else ""
        return f"In X-Plane: {kind}, feste Breite {w} m{extra}, Länge nach Grundriss, Höhe {hs} (fest im Modell)."
    if len(info.floor_heights) > 1:
        return f"In X-Plane: Grundriss wird exakt übernommen, Höhe {hs} (nächste verfügbare Stufe)."
    return f"In X-Plane: Grundriss wird exakt übernommen, Höhe {hs} (fest im Modell)."


def object_outline(b: "Building", lib: "FacadeLibrary") -> list[list[LonLat]]:
    from .models import model_info, place_ring
    m = model_info(lib, b.obj)
    return [place_ring(m.corners(), b.pos or b.center, b.heading_deg)] if m else []


def object_note(b: "Building", lib: "FacadeLibrary") -> str:
    from .models import model_info
    m = model_info(lib, b.obj)
    if m is None:
        return f"In X-Plane: Modell {b.obj.rsplit('/', 1)[-1]} (Datei nicht gefunden)."
    text = f"In X-Plane: fertiges Modell, {m.size[0]:.0f} × {m.size[1]:.0f} m, {m.shown(b.agl):.0f} m hoch"
    if m.lift:
        return text + f" (Höhe einstellbar von {m.height:.0f} bis {m.height + m.lift[1] - m.lift[0]:.0f} m)."
    return text + " (feste Größe)."


def placement_preview(buildings: "list[Building]", lib: "FacadeLibrary") -> dict[str, dict]:
    res = {}
    for b in buildings:
        info = facade_info(lib, b.facade) if b.facade else None
        res[b.osm_id] = {
            "facade": b.facade, "object": b.obj, "placement": b.placement,
            "shown_height_m": b.model_height_m,
            "outlines": object_outline(b, lib) if b.obj else outlines(b, info),
            "heading": b.heading_deg, "note": object_note(b, lib) if b.obj else describe(b, info),
        }
    return res
