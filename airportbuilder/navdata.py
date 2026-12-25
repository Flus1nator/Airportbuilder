"""Navigationsdaten der X-Plane-Installation (Wegpunkte, Funkfeuer, Luftstraßen) und Routensuche.

Gelesen werden earth_fix.dat, earth_nav.dat und earth_awy.dat. Dateien in „Custom Data“ (z. B. von Navigraph) gehen
wie in X-Plane vor denen in „Resources/default data“."""

from __future__ import annotations

import heapq
import math
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .geo import distance_m
from .route import Route, Waypoint

NM = 1852.0
Key = tuple[str, str, int]                      # Kennung, Region, Art (11 Wegpunkt, 2 NDB, 3 VOR)
KIND = {11: "fix", 2: "ndb", 3: "vor"}


@dataclass
class NavData:
    pos: dict[Key, tuple[float, float]] = field(default_factory=dict)
    edges: dict[Key, list[tuple[Key, int, int, str]]] = field(default_factory=lambda: defaultdict(list))   # Ziel, FL von, FL bis, Name
    cells: dict[tuple[int, int], list[Key]] = field(default_factory=lambda: defaultdict(list))             # Punkte an Luftstraßen je 1°
    cycle: str = ""

    def near(self, lat: float, lon: float, radius_nm: float) -> list[tuple[float, Key]]:
        dlat = radius_nm / 60
        dlon = dlat / max(0.15, math.cos(math.radians(lat)))
        out = []
        for a in range(math.floor(lat - dlat), math.floor(lat + dlat) + 1):
            for b in range(math.floor(lon - dlon), math.floor(lon + dlon) + 1):
                for k in self.cells.get((a, b), ()):
                    d = _nm(self.pos[k], (lat, lon))
                    if d <= radius_nm:
                        out.append((d, k))
        return sorted(out)


def _nm(a: tuple[float, float], b: tuple[float, float]) -> float:
    return distance_m((a[1], a[0]), (b[1], b[0])) / NM


def data_file(root: Path, name: str) -> Path:
    for d in ("Custom Data", "Resources/default data"):
        if (p := Path(root) / d / name).is_file():
            return p
    raise ValueError(f"In der X-Plane-Installation fehlt „{name}“. Ohne sie lassen sich keine Luftstraßen planen.")


_mem: dict[tuple, NavData] = {}
_lock = threading.Lock()


def load(root: Path) -> NavData:
    files = [data_file(root, f"earth_{n}.dat") for n in ("fix", "nav", "awy")]
    stamp = tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    with _lock:
        if stamp not in _mem:
            _mem.clear()
            _mem[stamp] = _read(*files)
        return _mem[stamp]


def _read(fix: Path, nav: Path, awy: Path) -> NavData:
    d = NavData()
    with open(fix, encoding="utf-8", errors="replace") as f:
        for line in f:
            t = line.split()
            if "data cycle" in line:
                d.cycle = line.split("data cycle", 1)[1].split(",")[0].strip()
            if len(t) >= 5 and t[3] == "ENRT":
                try:
                    d.pos[(t[2], t[4], 11)] = float(t[0]), float(t[1])
                except ValueError:
                    continue
    with open(nav, encoding="utf-8", errors="replace") as f:
        for line in f:
            t = line.split()
            if len(t) >= 10 and t[0] in ("2", "3", "13") and t[8] == "ENRT":
                try:
                    d.pos.setdefault((t[7], t[9], 2 if t[0] == "2" else 3), (float(t[1]), float(t[2])))
                except ValueError:
                    continue
    with open(awy, encoding="utf-8", errors="replace") as f:
        for line in f:
            t = line.split()
            if len(t) != 11:
                continue
            try:
                a, b = (t[0], t[1], int(t[2])), (t[3], t[4], int(t[5]))
                lo, hi = int(t[8]), int(t[9])
            except ValueError:
                continue
            if a not in d.pos or b not in d.pos:
                continue
            name = t[10].split("-")[0]
            if t[6] in ("N", "F"):
                d.edges[a].append((b, lo, hi, name))
            if t[6] in ("N", "B"):
                d.edges[b].append((a, lo, hi, name))
            d.edges.setdefault(a, [])
            d.edges.setdefault(b, [])
    for k in d.edges:
        la, lo = d.pos[k]
        d.cells[(math.floor(la), math.floor(lo))].append(k)
    return d


def airway_route(d: NavData, start: Waypoint, end: Waypoint, cruise_ft: float) -> list[Waypoint] | None:
    """Kürzester Weg über Luftstraßen, die in der Reisehöhe benutzbar sind. An- und Abflug direkt."""
    a, b, fl = (start.lat, start.lon), (end.lat, end.lon), cruise_ft / 100
    total = _nm(a, b)
    if total < 30:
        return None
    reach = min(160.0, max(25.0, total * 0.3))
    leave = {k: x for x, k in d.near(*b, reach)}
    enter = d.near(*a, reach)
    if not enter or not leave:
        return None
    off = 1.15                                  # Direktstücke zählen etwas mehr, damit Luftstraßen bevorzugt werden
    best: dict[Key, float] = {}
    prev: dict[Key, tuple[Key | None, str]] = {}
    heap = []
    for x, k in enter:
        best[k], prev[k] = x * off, (None, "DCT")
        heapq.heappush(heap, (x * off + _nm(d.pos[k], b), k))
    goal, last = total * 1.6, None
    done: set[Key] = set()
    while heap:
        f, k = heapq.heappop(heap)
        if f >= goal:
            break
        if k in done:
            continue
        done.add(k)
        g = best[k]
        if k in leave and g + leave[k] * off < goal:
            goal, last = g + leave[k] * off, k
        for to, lo, hi, name in d.edges.get(k, ()):
            if not lo <= fl <= hi or to in done:
                continue
            n = g + _nm(d.pos[k], d.pos[to])
            if n < best.get(to, 1e9):
                best[to], prev[to] = n, (k, name)
                heapq.heappush(heap, (n + _nm(d.pos[to], b), to))
    if last is None:
        return None
    chain, k = [], last
    while k is not None:
        p, via = prev[k]
        chain.append(Waypoint(*d.pos[k], k[0], None, False, KIND[k[2]], via))
        k = p
    return chain[::-1]


def direct_route(d: NavData, start: Waypoint, end: Waypoint, every_nm: float = 80) -> list[Waypoint]:
    """Direktstrecke über benannte Punkte nahe der Linie, für Gebiete ohne Luftstraßen (Free Route)."""
    n = int(_nm((start.lat, start.lon), (end.lat, end.lon)) // every_nm)
    out: list[Waypoint] = []
    for i in range(1, n + 1):
        k = i / (n + 1)
        near = d.near(start.lat + (end.lat - start.lat) * k, start.lon + (end.lon - start.lon) * k, 15)
        if near and (not out or out[-1].name != near[0][1][0]):
            key = near[0][1]
            out.append(Waypoint(*d.pos[key], key[0], None, False, KIND[key[2]], "DCT"))
    return out


def find(root: Path, start: Waypoint, end: Waypoint, cruise_ft: float, vfr: bool) -> Route:
    """Route zwischen zwei Flugplätzen: VFR direkt, IFR über Luftstraßen."""
    r = Route([start, end], cruise_ft=cruise_ft, vfr=vfr)
    if vfr:
        r.notes.append("Direkte Strecke. Zwischenpunkte lassen sich auf der Karte einfügen.")
        return r
    d = load(root)
    mid = airway_route(d, start, end, cruise_ft)
    straight = r.length_m()
    if mid is not None and Route([start, *mid, end]).length_m() <= straight * 1.35:
        r.points = [start, *mid, end]
        r.notes.append(f"Über Luftstraßen in FL{cruise_ft / 100:03.0f}")
    else:
        r.points = [start, *direct_route(d, start, end), end]
        r.notes.append("Keine passende Luftstraße in dieser Höhe gefunden, deshalb direkt über benannte Punkte")
    r.notes[-1] += f" (Navigationsdaten Zyklus {d.cycle})." if d.cycle else "."
    return r


def shorten(points: list[Waypoint]) -> list[Waypoint]:
    """Zwischenpunkte so ordnen, dass der Weg am kürzesten wird. Start und Ziel bleiben."""
    if len(points) < 4:
        return points
    dist = lambda a, b: distance_m((a.lon, a.lat), (b.lon, b.lat))  # noqa: E731
    length = lambda p: sum(dist(a, b) for a, b in zip(p, p[1:]))  # noqa: E731

    def improve(p: list[Waypoint]) -> list[Waypoint]:
        for _ in range(60):
            changed = False
            for i in range(1, len(p) - 2):
                for j in range(i + 1, len(p) - 1):      # Teilstück umdrehen
                    if dist(p[i - 1], p[j]) + dist(p[i], p[j + 1]) + 1 < dist(p[i - 1], p[i]) + dist(p[j], p[j + 1]):
                        p = p[:i] + p[i:j + 1][::-1] + p[j + 1:]
                        changed = True
            for i in range(1, len(p) - 1):              # einzelnen Punkt an eine bessere Stelle setzen
                rest = p[:i] + p[i + 1:]
                k = min(range(1, len(rest)), key=lambda n: dist(rest[n - 1], p[i]) + dist(p[i], rest[n]) - dist(rest[n - 1], rest[n]))
                new = rest[:k] + [p[i]] + rest[k:]
                if length(new) + 1 < length(p):
                    p, changed = new, True
            if not changed:
                break
        return p

    left, near = points[1:-1], [points[0]]
    while left:
        n = min(left, key=lambda q: dist(near[-1], q))
        left.remove(n)
        near.append(n)
    return min((points, improve(points), improve([*near, points[-1]])), key=length)
