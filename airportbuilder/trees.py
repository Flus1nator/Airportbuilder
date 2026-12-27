"""Bäume um den Flughafen: Umkreis, Anflugflächen, eigene Baumflächen. Vorschau und Bau verwenden denselben Plan."""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import forests, scenery_ini
from .aptdat import Airport
from .dsf import tile_relpath
from .dsfread import DsfError, DsfItem
from .forests import BUSH, KINDS, LEAF, NEEDLE, Box, ForestLibrary, Wood, box_ring, meet
from .geo import expand_bbox, meters_per_degree, signed_area_m2

Ring = list[tuple[float, float]]
SHOWN = 40_000                       # so viele Bäume zeigt die Vorschau höchstens, in den Anflugflächen immer alle
CELL = 100.0                         # Kantenlänge der Felder, in denen Bäume gekürzt werden (m)
LOWEST = 1.5                         # darunter bleibt eine gekürzte Stelle frei (m)
RADII = (1, 2, 3, 5, 8)

# Anflugfläche nach ICAO Annex 14 (Sichtanflug, je Bahnlänge): halbe Breite innen, Steigung, Länge
_CODES = ((800, 30.0, .05, 1600.0), (1200, 40.0, .04, 2500.0), (1800, 75.0, .0333, 3000.0), (math.inf, 75.0, .025, 3000.0))
_START, _SPREAD = 60.0, .10


def settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Angaben aus dem Projekt, mit gültigen Werten."""
    raw = raw or {}
    areas = []
    for i, a in enumerate(raw.get("areas") or []):
        ring = [(float(x), float(y)) for x, y in a.get("ring") or []]
        if len(ring) >= 3:
            areas.append({"id": str(a.get("id") or i), "name": str(a.get("name") or f"Fläche {i + 1}"), "ring": ring,
                          "kind": a.get("kind") if a.get("kind") in (*KINDS, "none", "library") else "leaf",
                          "library": str(a.get("library") or ""), "density": min(100, max(1, int(a.get("density") or 60))),
                          "max_h": min(60.0, max(1.0, float(a.get("max_h") or 15)))})
    radius = float(raw.get("radius_km") or 3)
    return {"radius_km": min(10.0, max(.5, radius)), "trim": bool(raw.get("trim")), "areas": areas}


def wanted(raw: dict[str, Any] | None) -> bool:
    """Ändert das Projekt etwas an den Bäumen?"""
    cfg = settings(raw)
    return bool(cfg["areas"]) or cfg["trim"]


# ------------------------------------------------------------------ Anflugflächen

@dataclass
class Approach:
    """Anflugfläche vor einem Runwayende. Meter ab dem Bezugspunkt, x Osten, y Norden."""
    name: str
    x: float
    y: float
    ux: float                                        # Richtung von der Schwelle weg
    uy: float
    half: float
    slope: float
    length: float

    def limit(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Höchste erlaubte Höhe über der Schwelle, unendlich außerhalb der Fläche."""
        dx, dy = x - self.x, y - self.y
        along = dx * self.ux + dy * self.uy - _START
        side = np.abs(dx * self.uy - dy * self.ux)
        inside = (along >= 0) & (along <= self.length) & (side <= self.half + along * _SPREAD)
        return np.where(inside, along * self.slope, np.inf)

    def corners(self) -> list[tuple[float, float, float]]:
        out = []
        for d, s in ((0, -1), (0, 1), (self.length, 1), (self.length, -1)):
            w = s * (self.half + d * _SPREAD)
            out.append((self.x + self.ux * (d + _START) + self.uy * w, self.y + self.uy * (d + _START) - self.ux * w, d * self.slope))
        return out


class Plane:
    """Grad und Meter um den Bezugspunkt."""

    def __init__(self, lon: float, lat: float) -> None:
        self.lon, self.lat = lon, lat
        self.mx, self.my = meters_per_degree(lat)

    def m(self, ring) -> np.ndarray:
        a = np.asarray(ring, float).reshape(-1, 2)
        return np.stack([(a[:, 0] - self.lon) * self.mx, (a[:, 1] - self.lat) * self.my], axis=1)

    def deg(self, x: float, y: float) -> tuple[float, float]:
        return self.lon + x / self.mx, self.lat + y / self.my


def approaches(airport: Airport, plane: Plane) -> list[Approach]:
    out = []
    for line in airport.lines:
        tok = line.split()
        if tok[:1] != ["100"] or len(tok) < 26:
            continue
        (a, b) = plane.m([(float(tok[o + 2]), float(tok[o + 1])) for o in (8, 17)])
        length = float(np.hypot(*(b - a)))
        if not length:
            continue
        _, half, slope, reach = next(c for c in _CODES if length < c[0])
        u = (b - a) / length
        for end, (ux, uy), o in ((a, -u, 8), (b, u, 17)):
            shift = float(tok[o + 3])                # versetzte Schwelle
            out.append(Approach(tok[o], float(end[0] - ux * shift), float(end[1] - uy * shift), float(ux), float(uy), half, slope, reach))
    return out


def limits(surfaces: list[Approach], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    out = np.full(np.shape(x), np.inf)
    for s in surfaces:
        out = np.minimum(out, s.limit(x, y))
    return out


def area_limit(ring: Ring, surfaces: list[Approach], plane: Plane) -> float | None:
    """So hoch dürfen Bäume auf der ganzen Fläche höchstens sein, None ohne Einschränkung."""
    pts = plane.m(ring)
    (x0, y0), (x1, y1) = pts.min(axis=0), pts.max(axis=0)
    gx, gy = np.meshgrid(np.linspace(x0, x1, 60), np.linspace(y0, y1, 60))
    gx, gy = gx.ravel(), gy.ravel()
    keep = inside([pts], gx, gy)
    x, y = np.concatenate([gx[keep], pts[:, 0]]), np.concatenate([gy[keep], pts[:, 1]])
    low = float(limits(surfaces, x, y).min())
    return None if math.isinf(low) else round(low, 1)


# ------------------------------------------------------------------ Geometrie

def inside(rings: list[np.ndarray], x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Punkte im Vieleck; Löcher zählen durch die ungerade Anzahl der Kreuzungen von selbst."""
    hit = np.zeros(len(x), bool)
    for r in rings:
        for (ax, ay), (bx, by) in zip(r, np.roll(r, -1, axis=0)):
            if ay != by:
                cross = (ay > y) != (by > y)
                hit ^= cross & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
    return hit


def clip(ring: Ring, box: Box) -> Ring:
    """Vieleck auf ein Rechteck beschneiden."""
    s, w, n, e = box
    for axis, value, sign in ((0, w, 1), (0, e, -1), (1, s, 1), (1, n, -1)):
        out: Ring = []
        for a, b in zip(ring, ring[1:] + ring[:1]):
            da, db = (a[axis] - value) * sign, (b[axis] - value) * sign
            if da >= 0:
                out.append(a)
            if (da > 0 > db) or (da < 0 < db):
                t = da / (da - db)
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        ring = out
        if len(ring) < 3:
            return []
    return ring


def clip_wood(wood: Wood, box: Box) -> Wood | None:
    outer = clip(wood.windings[0], box)
    if len(outer) < 3 or abs(signed_area_m2(outer)) < 4:
        return None
    holes = [h for w in wood.windings[1:] if len(h := clip(w, box)) >= 3]
    return replace(wood, windings=[outer, *holes])


def subtract(wood: Wood, boxes: list[Box]) -> list[Wood]:
    """Wald ohne die Rechtecke, in Streifen zerlegt."""
    area = wood.box
    boxes = [b for b in boxes if meet(b, area)]
    if not boxes:
        return [wood]
    s, w, n, e = area
    ys = sorted({s, n, *(min(n, max(s, v)) for b in boxes for v in (b[0], b[2]))})
    out = []
    for lo, hi in zip(ys, ys[1:]):
        x = w
        for b in sorted((b for b in boxes if b[0] < hi and b[2] > lo), key=lambda b: b[1]):
            if b[1] > x and (part := clip_wood(wood, (lo, x, hi, min(b[1], e)))):
                out.append(part)
            x = max(x, b[3])
        if x < e and (part := clip_wood(wood, (lo, x, hi, e))):
            out.append(part)
    return out


def cover(ring: Ring, plane: Plane) -> list[Box]:
    """Fläche aus Rechtecken nachbilden: X-Plane nimmt Wälder nur rechteckig aus."""
    pts = plane.m(ring)
    y0, y1 = pts[:, 1].min(), pts[:, 1].max()
    rows = int(min(60, max(1, (y1 - y0) // 8)))
    out: list[Box] = []
    for i in range(rows):
        lo, hi = y0 + (y1 - y0) * i / rows, y0 + (y1 - y0) * (i + 1) / rows
        mid = (lo + hi) / 2
        xs = sorted((bx - ax) * (mid - ay) / (by - ay) + ax
                    for (ax, ay), (bx, by) in zip(pts, np.roll(pts, -1, axis=0)) if (ay > mid) != (by > mid))
        for a, b in zip(xs[::2], xs[1::2]):
            (w, s), (e, n) = plane.deg(a, lo), plane.deg(b, hi)
            out.append((s, w, n, e))
    return out


# ------------------------------------------------------------------ Was X-Plane selbst setzt

def _packs(root: Path) -> list[Path]:
    """Aktive Pakete in der Reihenfolge, in der X-Plane sie übereinanderlegt, danach die Globale Szenerie."""
    root = Path(root)
    glob = root / "Global Scenery"
    out: list[Path] = []
    for line in scenery_ini.read(root):
        m = scenery_ini._WORD.match(line.strip())
        if m and m.group(1) == "SCENERY_PACK":
            out.append(glob / "Global Airports" if m.group(2).startswith("*") else scenery_ini._folder(root, m.group(2)))
    cs = root / "Custom Scenery"
    if not out and cs.is_dir():                      # noch keine Liste: X-Plane nimmt den Ordner nach Namen
        out = sorted((d for d in cs.iterdir() if d.is_dir()), key=lambda d: d.name.lower())
    if glob / "Global Airports" not in out:
        out.append(glob / "Global Airports")
    if glob.is_dir():
        out += sorted(d for d in glob.iterdir() if d.is_dir() and d not in out)
    return out


def existing(root: Path, icao: str, area: Box, own: Path | None, base: Path | None,
             log: Callable[[str], None] = lambda m: None) -> list[Wood]:
    """Wälder, die X-Plane im Bereich zeigt. own: das eigene Paket, es zählt gar nicht. base: die Ausgangsszenerie,
    von ihr zählen hier nur die Ausschlussbereiche."""
    out: list[Wood] = []
    s, w, n, e = area
    packs = [p for p in _packs(root) if own is None or p.name != own.name]
    for lat in range(math.floor(s), math.floor(n) + 1):
        for lon in range(math.floor(w), math.floor(e) + 1):
            part = (max(s, lat), max(w, lon), min(n, lat + 1), min(e, lon + 1))
            gaps: list[Ring] = []
            for pack in packs:
                path = pack / tile_relpath((lat, lon))
                if not path.is_file():
                    continue
                try:
                    found = forests.read_woods(path, part)
                except (OSError, DsfError, ValueError) as ex:
                    log(f"Bäume aus {pack.name} nicht lesbar: {ex}")
                    continue
                if base is None or pack.name != base.name:
                    out += [replace(x, folder=pack, gaps=list(gaps)) for x in found.items if x.airport != icao.upper()]
                gaps += found.excludes
                if not found.overlay:
                    break                            # Geländenetz: alles darunter ist verdeckt
    return out


# ------------------------------------------------------------------ Plan

@dataclass
class Plan:
    """Ergebnis für Vorschau und Bau."""
    plane: Plane
    surfaces: list[Approach]
    untouched: list[Wood] = field(default_factory=list)       # zeigt X-Plane weiterhin selbst
    own: list[Wood] = field(default_factory=list)             # kommt in das eigene Paket
    boxes: list[Box] = field(default_factory=list)            # hier setzt X-Plane keine Wälder mehr
    replaced: set[str] = field(default_factory=set)           # Elemente der Ausgangsszenerie, die own ersetzt
    warnings: list[str] = field(default_factory=list)
    lib: ForestLibrary | None = None


def reach(airport: Airport, plane: Plane, surfaces: list[Approach], cfg: dict) -> Box:
    """Bereich, in dem Bäume gelesen werden: Umkreis und alle Anflugflächen."""
    r = cfg["radius_km"] * 1000
    pts = [(-r, -r), (r, r)] + [(x, y) for s in surfaces for x, y, _ in s.corners()]
    deg = [plane.deg(x, y) for x, y in pts] + [p for a in cfg["areas"] for p in a["ring"]]
    return expand_bbox([p[1] for p in deg], [p[0] for p in deg], 50)


def base_woods(items) -> list[Wood]:
    """Wälder der Ausgangsszenerie (BaseItem), die der Airportbuilder selbst schreibt oder stehen lässt."""
    return [Wood(b.item.path, [[(p[0], p[1]) for p in w] for w in b.item.windings], b.item.param, own=False, key=b.key)
            for b in items if b.item.kind == "poly" and b.item.path.lower().endswith(".for") and b.item.windings
            and len(b.item.windings[0]) >= 3 and b.item.param < 256]


def make_plan(root: Path, airport: Airport, raw: dict[str, Any] | None, lib: ForestLibrary, base: list[Wood], base_folder: Path | None,
              own: Path | None, cleared: list[Box] = (), log: Callable[[str], None] = lambda m: None) -> Plan:
    """cleared: Bereiche, in denen das eigene Paket ohnehin alles ausnimmt (rund um die Gebäude)."""
    cfg = settings(raw)
    lat, lon = airport.reference_point()
    plane = Plane(lon, lat)
    surfaces = approaches(airport, plane)
    plan = Plan(plane, surfaces, lib=lib)
    woods = existing(root, airport.icao, reach(airport, plane, surfaces, cfg), own, base_folder, log)
    for x in woods:
        x.gaps += [box_ring(b) for b in cleared if meet(b, x.box)]
    mine = [replace(x, folder=base_folder) for x in base]

    filled = [x for x in [*woods, *mine] if x.param < 256]          # Reihen und Einzelbäume lassen sich nicht zerschneiden
    planted: list[Wood] = []
    holes: list[Box] = []
    near = sorted({x.path for x in woods}, key=lambda v: -sum(x.path == v for x in woods[:2000]))
    for a in cfg["areas"]:
        holes += cover(a["ring"], plane)
        if a["kind"] == "none":
            continue
        path = a["library"] if a["kind"] == "library" else lib.choose(a["kind"], near)
        if not path or lib.resolve(path) is None:
            plan.warnings.append(f"{a['name']}: Für diesen Bewuchs hat X-Plane keine Waldart. Die Fläche bleibt frei.")
            continue
        planted.append(Wood(path, [a["ring"]], max(1, round(a["density"] * 2.55)), max_h=a["max_h"], own=True))

    if cfg["trim"] and surfaces:
        cells = _cells(plane, surfaces)
        # erst die Flächen, dann die übrigen Wälder: In einer Fläche gilt ihr eigener Bewuchs
        planted = [p for x in planted for p in _shorten(x, cells, lib)[0]]
        used: set[int] = set()
        short: list[Wood] = []
        for x in [p for w in filled for p in subtract(w, holes)]:
            _, cut, hit = _shorten(x, cells, lib)
            used |= hit
            short += cut
        # Was in einem ausgenommenen Feld steht und niedrig genug ist, muss ebenfalls neu gesetzt werden
        for i in used:
            box = cells[i][0]
            for x in [p for w in filled if meet(w.box, box) for p in subtract(w, holes)]:
                if lib.info(x.path, x.folder).top <= cells[i][1] and (part := clip_wood(x, box)):
                    short.append(replace(part, own=True, gaps=x.gaps))
        planted += [p for x in short for p in _outside_gaps(x)]
        holes += [cells[i][0] for i in sorted(used)]

    plan.own, plan.boxes = planted, holes
    for x in mine:
        if any(meet(b, x.box) for b in holes):
            plan.replaced.add(x.key)
            plan.own += [replace(p, own=True) for p in subtract(x, holes)]
        else:
            plan.untouched.append(x)
    for x in woods:
        x.gaps += [box_ring(b) for b in holes if meet(b, x.box)]
    plan.untouched += woods
    return plan


def _outside_gaps(wood: Wood) -> list[Wood]:
    """Ein neu gesetztes Stück darf nicht dort stehen, wo ein anderes Paket Wälder schon ausnimmt."""
    boxes = [(min(p[1] for p in g), min(p[0] for p in g), max(p[1] for p in g), max(p[0] for p in g)) for g in wood.gaps]
    return [replace(p, gaps=[]) for p in subtract(wood, boxes)]


def _cells(plane: Plane, surfaces: list[Approach]) -> list[tuple[Box, float]]:
    """Felder der Anflugflächen mit der Höhe, die dort höchstens erlaubt ist."""
    pts = [c for s in surfaces for c in s.corners()]
    x0, y0 = (math.floor(min(p[i] for p in pts) / CELL) for i in (0, 1))
    x1, y1 = (math.ceil(max(p[i] for p in pts) / CELL) for i in (0, 1))
    n = 5                                            # Prüfpunkte je Kante
    gx = (np.arange(x0, x1)[:, None] + np.linspace(0, 1, n)[None]) * CELL
    gy = (np.arange(y0, y1)[:, None] + np.linspace(0, 1, n)[None]) * CELL
    x = np.broadcast_to(gx[:, None, :, None], (x1 - x0, y1 - y0, n, n))
    y = np.broadcast_to(gy[None, :, None, :], (x1 - x0, y1 - y0, n, n))
    low = limits(surfaces, x, y).min(axis=(2, 3))
    out = []
    for i, j in zip(*np.nonzero(low < 60)):
        (w, s), (e, nn) = plane.deg((x0 + i) * CELL, (y0 + j) * CELL), plane.deg((x0 + i + 1) * CELL, (y0 + j + 1) * CELL)
        h = float(low[i, j])
        step = 1 if h < 12 else 2 if h < 24 else 4     # in Stufen, damit nicht für jedes Feld eine eigene Waldart entsteht
        out.append(((s, w, nn, e), math.floor(h / step) * step))
    return out


def _shorten(wood: Wood, cells: list[tuple[Box, float]], lib: ForestLibrary) -> tuple[list[Wood], list[Wood], set[int]]:
    """(der ganze Wald mit gekürzten Stücken, nur die gekürzten Stücke, betroffene Felder)."""
    top = min(wood.max_h or math.inf, lib.info(wood.path, wood.folder).top)
    hit = {i for i, (box, h) in enumerate(cells) if h < top and meet(box, wood.box) and clip_wood(wood, box)}
    if not hit:
        return [wood], [], set()
    cut = [replace(p, max_h=float(cells[i][1]), own=True) for i in sorted(hit)
           if cells[i][1] >= LOWEST and (p := clip_wood(wood, cells[i][0]))]
    return subtract(wood, [cells[i][0] for i in hit]) + cut, cut, hit


# ------------------------------------------------------------------ Vorschau

def _grow(wood: Wood, plan: Plan, thin: float, only: Box | None = None) -> tuple[np.ndarray, ...]:
    """Bäume eines Waldes setzen: x, y, Höhe, Art. Gleiche Angaben ergeben immer dieselben Bäume."""
    info = plan.lib.info(wood.path, wood.folder)
    rings = [plan.plane.m(w) for w in wood.windings]
    rng = np.random.default_rng(zlib.crc32(repr((wood.path, wood.windings[0][:4], round(thin, 3), bool(only))).encode()))
    dens = (wood.param & 255) / 255 * thin
    mode = wood.param >> 8
    if mode & 2:
        x, y = np.concatenate(rings).T
    elif mode & 1:                                   # Baumreihe entlang der Linie
        parts = []
        for r in rings:
            for a, b in zip(r, r[1:]):
                k = max(1, int(np.hypot(*(b - a)) / info.spacing[0]))
                parts.append(a + (b - a) * np.linspace(0, 1, k, endpoint=False)[:, None])
        if not parts:
            return (np.zeros(0),) * 4
        x, y = np.concatenate(parts).T
    else:
        (x0, y0), (x1, y1) = rings[0].min(axis=0), rings[0].max(axis=0)
        if only:
            x0, y0, x1, y1 = max(x0, only[1]), max(y0, only[0]), min(x1, only[3]), min(y1, only[2])
        if x0 >= x1 or y0 >= y1 or dens <= 0:
            return (np.zeros(0),) * 4
        count = rng.poisson((x1 - x0) * (y1 - y0) / (info.spacing[0] * info.spacing[1]) * dens)
        x, y = rng.uniform(x0, x1, count), rng.uniform(y0, y1, count)
        keep = inside(rings, x, y)
        x, y = x[keep], y[keep]
    for g in wood.gaps:
        r = plan.plane.m(g)
        keep = ~inside([r], x, y)
        x, y = x[keep], y[keep]
    share = np.array([max(0.0, t[0]) for t in info.trees])
    pick = rng.choice(len(info.trees), len(x), p=share / share.sum() if share.sum() else None)
    low, high = np.array([t[1] for t in info.trees])[pick], np.array([t[2] for t in info.trees])[pick]
    h = low + (high - low) * rng.random(len(x))
    if wood.max_h:
        h = h * min(1.0, wood.max_h / info.top)
    kind = {"leaf": LEAF, "needle": NEEDLE, "bush": BUSH}.get(info.look, LEAF)
    look = np.where(rng.random(len(x)) < .4, NEEDLE, LEAF) if info.look == "mixed" else np.full(len(x), kind)
    return x, y, h, look


def _expected(wood: Wood, plan: Plan) -> float:
    info = plan.lib.info(wood.path, wood.folder)
    s, w, n, e = wood.box
    r = 12_000 / plan.plane.my                       # riesige Polygone zählen nur mit dem Teil in der Nähe
    clipped = clip(wood.windings[0], (max(s, plan.plane.lat - r), max(w, plan.plane.lon - 2 * r),
                                      min(n, plan.plane.lat + r), min(e, plan.plane.lon + 2 * r)))
    return abs(signed_area_m2(clipped)) / (info.spacing[0] * info.spacing[1]) * (wood.param & 255) / 255 if clipped else 0.0


def preview(plan: Plan, raw: dict[str, Any] | None) -> dict[str, Any]:
    """Bäume, Anflugflächen und eigene Flächen für die 3D-Vorschau. x Osten, z Süden, in Metern."""
    cfg = settings(raw)
    r = cfg["radius_km"] * 1000
    near = (-r, -r, r, r)
    corners = [s.corners() for s in plan.surfaces]
    bounds = [(min(c[1] for c in q), min(c[0] for c in q), max(c[1] for c in q), max(c[0] for c in q)) for q in corners]
    woods = [*plan.untouched, *plan.own]
    total = sum(_expected(w, plan) for w in woods)
    thin = min(1.0, SHOWN / total) if total else 1.0
    parts = []
    for w in woods:
        x, y, h, k = _grow(w, plan, thin, near)
        lim = limits(plan.surfaces, x, y)
        keep = (np.hypot(x, y) <= r) & (np.isinf(lim) | (thin >= 1))
        parts.append((x[keep], y[keep], h[keep], k[keep], lim[keep], w.own))
        b = plan.plane.m([(w.box[1], w.box[0]), (w.box[3], w.box[2])])
        box = (b[0][1], b[0][0], b[1][1], b[1][0])
        for i, s in enumerate(plan.surfaces):        # Anflugflächen: alle Bäume, auch außerhalb des Umkreises
            if not meet(box, bounds[i]):
                continue
            x, y, h, k = _grow(w, plan, 1.0, bounds[i]) if w.param < 256 else _grow(w, plan, 1.0)
            keep = ~np.isinf(s.limit(x, y))
            for other in plan.surfaces[:i]:
                keep &= np.isinf(other.limit(x, y))
            if thin >= 1:
                keep &= np.hypot(x, y) > r
            x, y, h, k = x[keep], y[keep], h[keep], k[keep]
            parts.append((x, y, h, k, limits(plan.surfaces, x, y), w.own))
    trees, over = [], 0
    for x, y, h, k, lim, own in parts:
        high = h > lim
        over += int(high.sum())
        flag = k + 4 * high + 8 * bool(own)
        trees.append(np.stack([np.round(x, 1), np.round(-y, 1), np.round(h, 1), flag], axis=1))
    flat = np.concatenate(trees) if trees else np.zeros((0, 4))
    return {"trees": flat.ravel().tolist(), "count": len(flat), "over": over, "thinned": bool(thin < 1),
            "surfaces": [{"name": s.name, "p": [[round(x, 1), round(h, 1), round(-y, 1)] for x, y, h in s.corners()]} for s in plan.surfaces],
            "areas": [{"id": a["id"], "name": a["name"], "kind": a["kind"], "p": [[round(x, 1), round(-y, 1)] for x, y in plan.plane.m(a["ring"]).tolist()]}
                      for a in cfg["areas"]],
            "warnings": plan.warnings}


def overview(airport: Airport, raw: dict[str, Any] | None) -> dict[str, Any]:
    """Für die Karte: Anflugflächen als Vielecke, je eigener Fläche ihre Größe und erlaubte Höhe."""
    lat, lon = airport.reference_point()
    plane = Plane(lon, lat)
    surfaces = approaches(airport, plane)
    return {"approaches": [{"name": s.name, "ring": [list(plane.deg(x, y)) for x, y, _ in s.corners()]} for s in surfaces],
            "areas": {a["id"]: {"ha": round(abs(signed_area_m2(a["ring"])) / 10_000, 1), "limit": area_limit(a["ring"], surfaces, plane)}
                      for a in settings(raw)["areas"]}}


# ------------------------------------------------------------------ Bau

def build_items(plan: Plan, out: Path) -> dict[tuple[int, int], list[DsfItem]]:
    """Eigene Wälder je Kachel, gekürzte Waldarten liegen danach im Paket out."""
    tiles: dict[tuple[int, int], list[DsfItem]] = {}
    names: dict[tuple[str, float | None], str] = {}
    for w in plan.own:
        src = plan.lib.resolve(w.path, w.folder)
        path = w.path
        top = plan.lib.info(w.path, w.folder).top
        foreign = not w.key and plan.lib.resolve(w.path) is None              # Datei eines anderen Pakets: ohne Kopie nicht zu finden
        if src and (foreign or (w.max_h and top > w.max_h)):
            key = (str(src), w.max_h)
            if key not in names:
                names[key] = forests.write_shorter(src, out, min(top, w.max_h or top))
            path = names[key]
        s, west, n, e = w.box
        for lat in range(math.floor(s), math.floor(n) + 1):
            for lon in range(math.floor(west), math.floor(e) + 1):
                part = clip_wood(w, (lat, lon, lat + 1, lon + 1))
                if part:
                    ring = part.windings
                    # außen gegen den Uhrzeigersinn, Löcher andersherum
                    ring = [r if (signed_area_m2(r) > 0) == (i == 0) else r[::-1] for i, r in enumerate(ring)]
                    tiles.setdefault((lat, lon), []).append(DsfItem("poly", path, *ring[0][0], param=w.param, windings=[[tuple(p) for p in r] for r in ring]))
    return tiles


def tiles_of(boxes: list[Box]) -> set[tuple[int, int]]:
    return {(lat, lon) for s, w, n, e in boxes for lat in range(math.floor(s), math.floor(n) + 1)
            for lon in range(math.floor(w), math.floor(e) + 1)}


def add_to_text(text: str, items: list[DsfItem], boxes: list[Box]) -> str:
    """Wälder und Ausschlussbereiche in einen vorhandenen DSFTool-Text einsetzen."""
    from .dsf import exclusion_lines, item_lines
    lines = text.splitlines()
    south = next(int(float(t.split()[2])) for t in lines if t.startswith("PROPERTY sim/south"))
    west = next(int(float(t.split()[2])) for t in lines if t.startswith("PROPERTY sim/west"))
    defs = [t.split(None, 1)[1].strip() for t in lines if t.startswith("POLYGON_DEF")]
    new = exclusion_lines(boxes, (south, west), ("for",))
    for it in items:
        if it.path not in defs:
            defs.append(it.path)
            new.append(f"POLYGON_DEF {it.path}")
    last = max((i for i, t in enumerate(lines) if t.startswith(("PROPERTY", "OBJECT_DEF", "POLYGON_DEF"))), default=0) + 1
    lines[last:last] = new
    if items and any(t.startswith("FILTER") for t in lines):
        lines.append("FILTER -1")
    for it in items:
        lines += item_lines(it, defs.index(it.path))
    return "\n".join(lines) + "\n"
