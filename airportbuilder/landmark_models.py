"""Vorlagen für Landmarken: jede Funktion baut aus Maßen und Standpunkten ein Netz.

x = Osten, z = Süden, in Metern ab dem Einsetzpunkt der Landmarke. Bauteile reichen ein Stück unter den Boden,
weil X-Plane den Untergrund für Objekte nicht einebnet (viele Landmarken stehen auf Halden)."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

from .landmesh import Mesh, Pt, color, outline

BELOW = 4.0                             # so tief reichen Fundamente unter den Einsetzpunkt


def _mid(points: Sequence[Pt]) -> Pt:
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def _circle(c: Pt, r: float, n: int = 24) -> list[Pt]:
    return [(c[0] + r * math.cos(2 * math.pi * i / n), c[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _rail(m: Mesh, ring: Sequence[Pt], y: float, mat: tuple, posts: float = 3.0) -> None:
    for a, b in zip(ring, [*ring[1:], ring[0]]):
        m.tube((a[0], y + 1.1, a[1]), (b[0], y + 1.1, b[1]), 0.05, mat, 4)
        n = max(1, round(math.dist(a, b) / posts))
        for i in range(n):
            x, z = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
            m.tube((x, y, z), (x, y + 1.1, z), 0.04, mat, 3)


# ------------------------------------------------------------------ OSM-3D-Teile

def osm_parts(m: Mesh, parts: list[dict]) -> None:
    """Gebäudeteile aus OpenStreetMap (siehe landmarks.parts_from_osm)."""
    for p in parts:
        r = outline(p["ring"])
        if len(r) < 3:
            continue
        y0, y1, rh = p.get("min", 0.0), p["h"], p.get("roof_h", 0.0)
        kind = p.get("kind", "plain")
        mat, roof = (kind, color(p.get("color"))), (p.get("roof_kind", "plain"), color(p.get("roof_color")))
        shape = p.get("roof", "flat")
        round_ = len(r) > 12
        base, floor = (-BELOW if y0 <= 0 else y0), y0 > 0.5
        rh = min(rh, y1 - max(y0, 0))
        c = _mid(r)
        if rh > 0.1 and shape in ("dome", "pyramidal", "cone", "onion"):
            m.prism(r, base, y1 - rh, mat, roof, smooth=round_, floor=floor)
            steps = 7 if shape in ("dome", "onion") else 1
            for k in range(steps):
                f = [(math.cos(t), math.sin(t)) if steps > 1 else (1 - t / (math.pi / 2), t / (math.pi / 2))
                     for t in (k / steps * math.pi / 2, (k + 1) / steps * math.pi / 2)]
                for a, b in zip(r, [*r[1:], r[0]]):
                    q = [(c[0] + (s[0] - c[0]) * w, y1 - rh + rh * h, c[1] + (s[1] - c[1]) * w)
                         for s, (w, h) in ((a, f[0]), (b, f[0]), (b, f[1]), (a, f[1]))]
                    m.quad(roof, *q, uv=[(s[0], 0) for s in q], out=((a[0] + b[0]) / 2 - c[0], rh, (a[1] + b[1]) / 2 - c[1]))
        elif rh > 0.1 and shape == "skillion":
            t = math.radians(p.get("roof_dir", 0.0))        # Richtung, in die das Dach abfällt
            along = [q[0] * math.sin(t) - q[1] * math.cos(t) for q in r]
            lo, hi = min(along), max(along)
            tops = [y1 - rh * (v - lo) / max(0.01, hi - lo) for v in along]
            m.prism(r, base, y1 - rh, mat, roof, tops=tops, floor=floor)
        elif rh > 0.1 and shape == "gabled" and len(r) == 4:
            if math.dist(r[0], r[1]) > math.dist(r[1], r[2]):
                r = r[1:] + r[:1]                           # Giebel an den kurzen Seiten 0-1 und 2-3
            eave = y1 - rh
            m.prism(r, base, eave, mat, roof, floor=floor)
            g0, g1 = _mid(r[:2]), _mid(r[2:])
            top0, top1 = (g0[0], y1, g0[1]), (g1[0], y1, g1[1])
            e = [(q[0], eave, q[1]) for q in r]
            m.tri(mat, (e[0], e[1], top0), out=(g0[0] - c[0], 0, g0[1] - c[1]))
            m.tri(mat, (e[2], e[3], top1), out=(g1[0] - c[0], 0, g1[1] - c[1]))
            m.quad(roof, e[1], e[2], top1, top0, uv=[(0, 0)] * 4, out=(0, 1, 0))
            m.quad(roof, e[3], e[0], top0, top1, uv=[(0, 0)] * 4, out=(0, 1, 0))
        else:
            m.prism(r, base, y1, mat, roof, smooth=round_, floor=floor)


# ------------------------------------------------------------------ Fördergerüste

def _sheave(m: Mesh, c: tuple, axis: Pt, r: float, mat: tuple) -> None:
    """Seilscheibe: Kranz und Speichen, axis = Laufrichtung des Seils."""
    def at(t: float, q: float) -> tuple:
        return c[0] + axis[0] * q * math.cos(t), c[1] + q * math.sin(t), c[2] + axis[1] * q * math.cos(t)
    n = 20
    for i in range(n):
        m.tube(at(2 * math.pi * i / n, r), at(2 * math.pi * (i + 1) / n, r), 0.2, mat, 4)
    for i in range(0, n, 2):
        m.tube(at(0, 0), at(2 * math.pi * i / n, r), 0.07, mat, 3)
    m.tube((c[0] - axis[1] * 0.9, c[1], c[2] + axis[0] * 0.9), (c[0] + axis[1] * 0.9, c[1], c[2] - axis[0] * 0.9),
           0.35, mat, 8, caps=True)


def headframe(m: Mesh, h: float, shaft: Pt, feet: list[Pt], steel: str, box: bool = False, tower: Pt = (5.0, 6.0),
              sheave: float = 3.0, decks: int = 1, head: float = 0.0, taper: float = 1.0) -> None:
    """Strebengerüst: senkrechtes Führungsgerüst über dem Schacht und zwei oder vier Streben.

    feet: Fußpunkte der Streben (erst das Paar einer Seite, dann das der anderen), tower: Breite des
    Führungsgerüsts längs und quer, head: Länge der Seilscheibenbühne, taper: Kopfbreite der Streben (Anteil)."""
    st, dark = ("metal", steel), ("metal", "#4d5355")
    pairs = [feet[i:i + 2] for i in range(0, len(feet), 2)]
    f = _mid(pairs[0])
    a = (f[0] - shaft[0], f[1] - shaft[1])
    k = math.hypot(*a)
    a = (a[0] / k, a[1] / k)
    b = (-a[1], a[0])

    def at(u: float, v: float, y: float) -> tuple:
        return shaft[0] + a[0] * u + b[0] * v, y, shaft[1] + a[1] * u + b[1] * v

    rad = sheave
    top = h - 2 * rad - 1.2                 # Oberkante der obersten Bühne
    w, d = tower[0] / 2, tower[1] / 2
    head = head or tower[0] + 2 * rad
    legs = [(-w, -d), (w, -d), (w, d), (-w, d)]
    thick = 0.42 if box else 0.24
    for u, v in legs:
        m.tube(at(u, v, -BELOW), at(u, v, top), thick, st, 4)
    n = max(3, round(top / (6.5 if box else 5.0)))
    for i in range(n):
        y0, y1 = top * i / n, top * (i + 1) / n
        for q in range(4):
            p, r = legs[q], legs[(q + 1) % 4]
            m.tube(at(*p, y1), at(*r, y1), thick * 0.6, st, 4)
            m.tube(at(*p, y0), at(*r, y1), thick * 0.4, st, 4)
            if not box:
                m.tube(at(*r, y0), at(*p, y1), thick * 0.4, st, 4)
    for g, pair in enumerate(pairs):
        side = 1 if g == 0 else -1
        near = sorted(pair, key=lambda p: p[0] * b[0] + p[1] * b[1])
        ends = []
        for foot, v in zip(near, (-d * taper, d * taper)):
            lo = (foot[0], 0.0, foot[1])
            hi = at(side * w, v, top - 0.4)
            ends.append((np.array(lo), np.array(hi)))
            m.prism([(foot[0] + x, foot[1] + z) for x, z in ((-1.6, -1.6), (1.6, -1.6), (1.6, 1.6), (-1.6, 1.6))],
                    -BELOW, 0.9, ("concrete", "#9c9a92"))
            if box:
                m.tube(lo, hi, h * 0.021, st, 4, r2=h * 0.015)
            else:
                m.lattice(lo, hi, h * 0.036, st, chord=0.13, end=0.8)
        (l0, h0), (l1, h1) = ends               # Querverbände zwischen den beiden Streben
        cuts = (0.16, 0.36, 0.55, 0.72, 0.87) if not box else (0.3, 0.52, 0.72, 0.88)
        prev = None
        for t in cuts:
            p, q = l0 + (h0 - l0) * t, l1 + (h1 - l1) * t
            m.tube(p, q, 0.3 if box else 0.2, st, 4)
            if prev is not None and not box:
                m.tube(prev[0], q, 0.11, st, 4)
                m.tube(prev[1], p, 0.11, st, 4)
            prev = (p, q)
    for deck in range(decks):                   # Seilscheibenbühnen
        y = top - deck * (2 * rad + 2.4)
        half, v = head / 2, d + 1.4
        if len(pairs) == 1:                     # Scheiben sitzen zur Fördermaschine hin
            u0, u1 = -w - 1.2, max(w + 1.2, head - w)
        else:
            u0, u1 = -half, half
        ring = [at(u, s, 0) for u, s in ((u0, -v), (u1, -v), (u1, v), (u0, v))]
        ring = [(p[0], p[2]) for p in ring]
        m.prism(ring, y - 0.5, y, st, dark, floor=True)
        _rail(m, ring, y, st, 2.5)
        centre = (u0 + u1) / 2
        spots = [(centre, -d * 0.45), (centre, d * 0.45)] if len(pairs) == 1 else \
            [(-half * 0.45, -d * 0.4), (half * 0.45, d * 0.4)]
        for u, s in spots:
            _sheave(m, at(u, s, y + rad + 0.5), a, rad, dark)
            for e in (-0.8, 0.8):
                m.tube(at(u - rad * 0.7, s + e, y), at(u, s + e, y + rad + 0.5), 0.14, st, 4)
                m.tube(at(u + rad * 0.7, s + e, y), at(u, s + e, y + rad + 0.5), 0.14, st, 4)
        if deck == 0:                           # Montagebock über den Scheiben
            for s in (-d, d):
                for u in (u0 + 0.8, u1 - 0.8):
                    m.tube(at(u, s, y), at(u, s, h - 0.3), 0.16, st, 4)
                m.tube(at(u0 + 0.8, s, h - 0.3), at(u1 - 0.8, s, h - 0.3), 0.22, st, 4)
            for u in (u0 + 0.8, centre, u1 - 0.8):
                m.tube(at(u, -d, h - 0.3), at(u, d, h - 0.3), 0.18, st, 4)


def headframes(m: Mesh, h: float, frames: list[dict]) -> None:
    """Mehrere Gerüste einer Zeche; rel = Höhe im Verhältnis zum höchsten."""
    for f in frames:
        f = dict(f)
        headframe(m, h * f.pop("rel", 1.0), **f)


# ------------------------------------------------------------------ Türme und Behälter

def tetrahedron(m: Mesh, base: list[Pt], edge: float = 60.0, pier: float = 9.0) -> None:
    """Tetraeder Bottrop: dreifach geteiltes Raumfachwerk mit abgehängten Plattformen und Treppen."""
    st, dark, conc = ("metal", "#c9ced2"), ("metal", "#7e868c"), ("concrete", "#b9b6ad")
    c = _mid(base)
    a0 = math.atan2(base[0][1] - c[1], base[0][0] - c[0])
    r, high = edge / math.sqrt(3), edge * math.sqrt(2 / 3)
    feet = [np.array((c[0] + r * math.cos(a0 + 2 * math.pi * k / 3), pier, c[1] + r * math.sin(a0 + 2 * math.pi * k / 3)))
            for k in range(3)]
    done, knots = set(), set()

    def rec(p: list[np.ndarray], depth: int) -> None:
        if depth:
            for q in p:
                rec([(q + o) / 2 for o in p], depth - 1)
            return
        for i in range(4):
            knots.add(tuple(np.round(p[i], 2)))
            for j in range(i):
                key = tuple(sorted((tuple(np.round(p[i], 2)), tuple(np.round(p[j], 2)))))
                if key not in done:
                    done.add(key)
                    m.tube(p[i], p[j], 0.32, st, 8)

    rec([*feet, np.array((c[0], pier + high, c[1]))], 2)
    for k in knots:
        m.ellipsoid(k, (0.55, 0.55, 0.55), st, 8, 4)
    for f in feet:
        m.tube((f[0], -BELOW, f[2]), (f[0], pier, f[2]), 1.1, conc, 16, caps=True)

    def disc(y: float, rad: float, hole: float = 0.0, tilt: float = 0.0) -> None:
        n = 32
        def at(t: float, q: float, up: float = 0.0) -> tuple:
            return c[0] + q * math.cos(t), y + up + math.tan(tilt) * q * math.cos(t), c[1] + q * math.sin(t)
        for i in range(n):
            t, u = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
            m.quad(dark, at(t, hole), at(t, rad), at(u, rad), at(u, hole), out=(0, 1, 0))
            m.quad(dark, at(t, hole, -0.3), at(t, rad, -0.3), at(u, rad, -0.3), at(u, hole, -0.3), out=(0, -1, 0))
            m.quad(dark, at(t, rad, -0.3), at(u, rad, -0.3), at(u, rad), at(t, rad), out=(math.cos(t), 0, math.sin(t)))
            m.tube(at(t, rad), at(t, rad, 1.1), 0.05, st, 3)
            m.tube(at(t, rad, 1.1), at(u, rad, 1.1), 0.06, st, 4)

    disc(18, 5)
    disc(32, 4)
    disc(38, 4, 2.6, math.radians(8))
    for y, rad in ((18, 4.6), (32, 3.7), (38, 3.9)):        # Abhängung
        for k in range(3):
            t = a0 + 2 * math.pi * k / 3
            m.tube((c[0] + rad * math.cos(t), y, c[1] + rad * math.sin(t)), (c[0], pier + high - 1, c[1]), 0.05, st, 3)

    def stair(p: tuple, q: tuple, half: float = 0.7) -> None:
        n = int(math.dist(p, q) / 0.7)
        for i in range(n):
            x, y, z = (p[k] + (q[k] - p[k]) * i / n for k in range(3))
            m.tube((x - half, y, z), (x + half, y, z), 0.12, dark, 3)
        for s in (-half, half):
            m.tube((p[0] + s, p[1], p[2]), (q[0] + s, q[1], q[2]), 0.12, st, 4)
            m.tube((p[0] + s, p[1] + 1, p[2]), (q[0] + s, q[1] + 1, q[2]), 0.05, st, 4)

    stair((c[0], 0, c[1] + 26), (c[0], 18, c[1] + 5))
    stair((c[0], 18, c[1] - 4), (c[0], 32, c[1] + 3))
    for i in range(48):
        t = i / 12 * math.pi
        m.tube((c[0], 32 + i / 8, c[1]), (c[0] + 1.6 * math.cos(t), 32 + i / 8, c[1] + 1.6 * math.sin(t)), 0.1, dark, 3)


def gas_holder(m: Mesh, h: float, center: Pt, r: float, steel: str, roof: str, sides: int = 24, dome: float = 5.0) -> None:
    """Scheibengasbehälter: Blechmantel mit Stützen, Umgängen, Kuppeldach und Laterne."""
    shell, col, top = ("plates", steel), ("metal", steel), ("metal", roof)
    eave = h - dome - 3.0
    ring = _circle(center, r, sides)
    m.prism(ring, -BELOW, eave, shell, top)
    for p in ring:
        q = (center[0] + (p[0] - center[0]) * 1.008, center[1] + (p[1] - center[1]) * 1.008)
        m.tube((q[0], -BELOW, q[1]), (q[0], eave + 0.6, q[1]), 0.28, col, 4)
    for k in (0.25, 0.5, 0.75, 1.0):
        outer = _circle(center, r + 1.2, sides)
        y = eave * k
        for i in range(sides):
            j = (i + 1) % sides
            a, b, c, d = ring[i], ring[j], outer[j], outer[i]
            m.quad(top, *((p[0], y, p[1]) for p in (a, b, c, d)), out=(0, 1, 0))
            m.quad(top, *((p[0], y - 0.15, p[1]) for p in (a, b, c, d)), out=(0, -1, 0))
        _rail(m, outer, y, col, 5.0)
    m.lathe(center, [(r * math.cos(t), eave + dome * math.sin(t) / math.sin(0.5 * math.pi))
                     for t in np.linspace(0, math.pi / 2 - 0.12, 6)], top, sides)
    m.lathe(center, [(3.2, h - 4), (3.2, h - 1.2), (3.6, h - 1.2), (0.0, h)], top, 16)


def tower(m: Mesh, h: float, center: Pt, profile: list, sides: int = 24, mast: list | None = None) -> None:
    """Turm als Drehkörper. profile: [Radius, Höhe, Art, Farbe] je Stützpunkt; mast: [von, bis, Radius, Farbe]."""
    k = h / max(p[1] for p in [*profile, *([[0, mast[-1][1]]] if mast else [])])
    profile = [[p[0], p[1] * k, *p[2:]] for p in profile]
    for p, q in zip(profile, profile[1:]):
        m.lathe(center, [(p[0], p[1] if p[1] else -BELOW), (q[0], q[1])], (q[2], q[3]), sides)
    for y0, y1, r, c in mast or []:
        m.tube((center[0], y0 * k, center[1]), (center[0], y1 * k, center[1]), r, ("metal", c), 10, caps=True)


def miners_lamp(m: Mesh, h: float) -> None:
    """Das Geleucht (Moers): Grubenlampe als begehbarer Turm."""
    red, glow, glass, dark = ("metal", "#c3201d"), ("lamp", "#d92a22"), ("glass", "#8c3430"), ("metal", "#8d1713")
    s = h / 28.0
    m.lathe((0, 0), [(4.4, -BELOW), (4.4, 1.2 * s), (4.1, 1.6 * s), (4.1, 8.4 * s), (4.6, 8.9 * s), (4.6, 9.4 * s), (0, 9.4 * s)],
            red, 28)
    _rail(m, _circle((0, 0), 4.5, 28), 9.4 * s, red, 1.0)
    m.lathe((0, 0), [(2.3, 9.4 * s), (2.3, 17.4 * s)], glass, 24)
    for p in _circle((0, 0), 3.0, 8):
        m.tube((p[0], 9.4 * s, p[1]), (p[0], 17.6 * s, p[1]), 0.12, red, 6)
    m.lathe((0, 0), [(0, 17.4 * s), (3.3, 17.4 * s), (3.3, 18.2 * s), (2.7, 18.4 * s)], red, 24)
    m.lathe((0, 0), [(2.7, 18.4 * s), (2.7, 23.0 * s)], glow, 24)
    for y in (19.3, 20.4, 21.5):
        m.lathe((0, 0), [(2.7, y * s), (2.9, (y + 0.15) * s), (2.7, (y + 0.3) * s)], dark, 24)
    m.lathe((0, 0), [(3.0, 23.0 * s), (3.0, 23.5 * s), (2.5, 24.5 * s), (1.4, 25.3 * s), (0.4, 25.6 * s), (0.4, 26.0 * s), (0, 26.0 * s)],
            red, 24)
    hook = [(0.9 * math.sin(t), (27.0 - 0.95 * math.cos(t)) * s, 0.0) for t in np.linspace(0, 2 * math.pi, 15)]
    m.path(hook, 0.13, red, 6)


def water_tower_egg(m: Mesh, h: float, center: Pt, r: float, steel: str) -> None:
    """Lanstroper Ei: Barkhausen-Behälter auf einem Stahlfachwerk."""
    st, tank, roof = ("metal", "#6f6a62"), ("rust", steel), ("rust", "#6d5548")
    foot = h * 0.62
    n = 8
    low, high = _circle(center, r * 1.02, n), _circle(center, r * 0.93, n)
    levels = [0, 0.27, 0.52, 0.76, 1.0]
    at = lambda i, t: tuple(np.array((low[i % n][0], 0, low[i % n][1])) * (1 - t)  # noqa: E731
                            + np.array((high[i % n][0], foot, high[i % n][1])) * t)
    for i in range(n):
        m.lattice((low[i][0], -1.0, low[i][1]), at(i, 1), 0.75, st, 0.09, panel=2.0)
        m.prism([(low[i][0] + x, low[i][1] + z) for x, z in ((-0.9, -0.9), (0.9, -0.9), (0.9, 0.9), (-0.9, 0.9))],
                -BELOW, 0.5, ("concrete", "#99958b"))
        for t0, t1 in zip(levels, levels[1:]):
            m.tube(at(i, t1), at(i + 1, t1), 0.13, st, 4)
            m.tube(at(i, t0), at(i + 1, t1), 0.07, st, 3)
            m.tube(at(i + 1, t0), at(i, t1), 0.07, st, 3)
    m.tube((center[0], -1, center[1]), (center[0], foot - 5, center[1]), 0.9, st, 10)     # Steigrohr mit Wendeltreppe
    for i in range(110):
        t, y = i * 0.32, foot * 0.86 * i / 110
        m.tube((center[0], y, center[1]), (center[0] + 1.9 * math.cos(t), y, center[1] + 1.9 * math.sin(t)), 0.06, st, 3)
    # Boden als halbes Ellipsoid, kurzer Zylinder, Kugelhaube
    bottom = [(r * math.sin(t), foot + 1.0 - 6.5 * math.cos(t)) for t in np.linspace(0, math.pi / 2, 8)]
    dome0 = h - 1.8 - r * 0.93
    top = [(r * math.cos(t), dome0 + r * 0.93 * math.sin(t)) for t in np.linspace(0, math.pi / 2, 9)]
    m.lathe(center, bottom + [(r, dome0)], tank, 28)
    m.lathe(center, top, roof, 28)
    for y in (foot + 1.0, dome0):                                       # Umgänge
        m.lathe(center, [(r, y - 0.1), (r + 0.9, y - 0.1), (r + 0.9, y), (r, y)], st, 28)
        _rail(m, _circle(center, r + 0.85, 28), y, st, 1.6)
    m.lathe(center, [(1.0, h - 2.2), (1.0, h - 0.7), (1.3, h - 0.7), (0, h)], roof, 12)


def nordstern(m: Mesh, h: float, ring: list[Pt], terrace: float, frame: dict) -> None:
    """Nordsternturm: Backsteinturm, vier gläserne Etagen, Herkules-Skulptur, Strebengerüst von Schacht 1."""
    r = outline(ring)
    c = _mid(r)
    brick, glass, grey = ("brickwindows", "#7d4234"), ("glass", "#5c7280"), ("metal", "#80868a")
    old = terrace - 17.0
    m.prism(r, -BELOW, old, brick, grey)
    inner = [(c[0] + (p[0] - c[0]) * 0.985, c[1] + (p[1] - c[1]) * 0.985) for p in r]
    m.prism(inner, old, terrace, glass, ("concrete", "#a5a49e"))
    m.prism(r, old - 0.4, old + 0.4, grey, floor=True)
    _rail(m, inner, terrace, grey, 2.0)
    corner = max(r, key=lambda p: p[0] * 0.6 - p[1])                    # Erschließungsturm in der Nordecke
    p0 = (corner[0] + (c[0] - corner[0]) * 0.36, corner[1] + (c[1] - corner[1]) * 0.36)
    base = h - 18.0
    m.prism([(p0[0] + x, p0[1] + z) for x, z in ((-2.6, -2.6), (2.6, -2.6), (2.6, 2.6), (-2.6, 2.6))], terrace, base,
            ("concrete", "#b5b3ab"))
    skin, blue = ("plain", "#e4e0d6"), ("plain", "#3558a0")             # Herkules: weißer Körper, blauer Bart
    x, z = p0
    m.tube((x - 1.1, base, z), (x - 0.7, base + 7.0, z), 0.95, skin, 10, r2=1.15)
    m.tube((x + 1.1, base, z), (x + 0.7, base + 7.0, z), 0.95, skin, 10, r2=1.15)
    m.ellipsoid((x, base + 7.4, z), (2.0, 1.6, 1.6), skin)
    m.ellipsoid((x, base + 10.6, z), (2.4, 3.4, 1.7), skin)
    m.ellipsoid((x + 2.4, base + 12.2, z), (0.9, 1.0, 0.9), skin)
    m.tube((x - 2.3, base + 12.4, z), (x - 3.0, base + 7.6, z + 0.5), 0.75, skin, 8, r2=0.55, caps=True)
    m.ellipsoid((x, base + 15.4, z), (1.35, 1.9, 1.4), skin)
    m.ellipsoid((x, base + 14.3, z + 0.7), (1.1, 1.1, 0.9), blue)
    m.ellipsoid((x, base + 16.8, z), (1.3, 1.2, 1.35), blue)
    headframe(m, **frame)


# ------------------------------------------------------------------ Skulpturen und Zeichen

def logo_cross(m: Mesh, h: float, center: Pt, heading: float, d: float, top: float, mast_gap: float) -> None:
    """Bayer-Kreuz: Leuchtring mit gekreuztem Schriftzug, aufgehängt zwischen zwei Masten."""
    steel, lamp = ("metal", "#b7bcc0"), ("lamp", "#fff3d2")
    t = math.radians(heading)
    e = (math.sin(t), -math.cos(t))                         # Richtung von Mast zu Mast
    n = (-e[1], e[0])
    mid = top - d / 2

    def at(u: float, y: float, off: float = 0.0) -> tuple:
        return center[0] + e[0] * u + n[0] * off, y, center[1] + e[1] * u + n[1] * off

    for s in (-1, 1):
        m.lattice(at(s * mast_gap / 2, -BELOW), at(s * mast_gap / 2, h), 2.0, steel, 0.12, panel=1.3)
        for off in (-28, 28):
            m.tube(at(s * mast_gap / 2, h - 3), at(s * (mast_gap / 2 + 10), 0, off), 0.06, steel, 3)
    for y in (top + 3, mid, top - d - 2):                   # Tragseile
        m.tube(at(-mast_gap / 2, y), at(mast_gap / 2, y), 0.08, steel, 4)
    r, k = d / 2, 72
    for rad in (r - 0.4, r - 1.6):
        m.path([at(rad * math.cos(2 * math.pi * i / k), mid + rad * math.sin(2 * math.pi * i / k)) for i in range(k + 1)],
               0.12, steel, 4)
    for i in range(k * 2):
        a = math.pi * i / k
        m.ellipsoid(at((r - 1.0) * math.cos(a), mid + (r - 1.0) * math.sin(a)), (0.42, 0.42, 0.42), lamp, 6, 4)
    strokes = {                                             # Buchstaben als Striche im Raster 0..1 x 0..1
        "B": [((0, 0), (0, 1)), ((0, 1), (.7, 1)), ((.7, 1), (.7, .55)), ((0, .52), (.8, .52)), ((.8, .52), (.8, 0)), ((.8, 0), (0, 0))],
        "A": [((0, 0), (.45, 1)), ((.45, 1), (.9, 0)), ((.18, .36), (.72, .36))],
        "Y": [((0, 1), (.45, .5)), ((.9, 1), (.45, .5)), ((.45, .5), (.45, 0))],
        "E": [((0, 0), (0, 1)), ((0, 1), (.8, 1)), ((0, .52), (.65, .52)), ((0, 0), (.8, 0))],
        "R": [((0, 0), (0, 1)), ((0, 1), (.8, 1)), ((.8, 1), (.8, .52)), ((.8, .52), (0, .52)), ((.35, .52), (.85, 0))]}
    size, step = d * 0.115, d * 0.155
    for i, letter in enumerate("BAYER"):
        for down in (False, True):
            if down and i == 2:
                continue                                    # das Y teilen sich beide Wörter
            u0, y0 = ((i - 2) * step - size * 0.45, mid - size / 2) if not down else (-size * 0.45, mid - (i - 2) * step - size / 2)
            for (ax, ay), (bx, by) in strokes[letter]:
                p, q = at(u0 + ax * size, y0 + ay * size), at(u0 + bx * size, y0 + by * size)
                m.tube(p, q, 0.14, steel, 4)
                num = max(2, round(math.dist(p, q) / 1.05))
                for j in range(num + 1):
                    m.ellipsoid([p[w] + (q[w] - p[w]) * j / num for w in range(3)], (0.36, 0.36, 0.36), lamp, 6, 4)


def sky_arches(m: Mesh, r: float, tilt: float, plaza: float) -> None:
    """Horizontobservatorium: Meridian- und Äquatorbogen als Doppelrohre auf der runden Fläche."""
    st, edge = ("metal", "#aeb4b8"), ("concrete", "#a9a69c")
    n = 40
    for i in range(n):
        for k in (0, 1):
            t0, t1 = math.pi * i / n, math.pi * (i + 1) / n
            for off in (-0.55, 0.55):
                if k == 0:                      # Nord-Süd über den Zenit
                    p, q = ((off, r * math.sin(t), -r * math.cos(t)) for t in (t0, t1))
                else:                           # Ost-West, nach Süden geneigt (90° minus geografische Breite)
                    p, q = ((r * math.cos(t), r * math.sin(t) * math.sin(tilt) + off, r * math.sin(t) * math.cos(tilt))
                            for t in (t0, t1))
                m.tube(p, q, 0.42, st, 8)
            if i % 2 == 0:
                if k == 0:
                    m.tube((-0.55, r * math.sin(t0), -r * math.cos(t0)), (0.55, r * math.sin(t0), -r * math.cos(t0)), 0.15, st, 4)
                else:
                    c = (r * math.cos(t0), r * math.sin(t0) * math.sin(tilt), r * math.sin(t0) * math.cos(tilt))
                    m.tube((c[0], c[1] - 0.55, c[2]), (c[0], c[1] + 0.55, c[2]), 0.15, st, 4)
    for x, z in ((0, -r), (0, r), (r, 0), (-r, 0)):
        m.prism([(x + a, z + b) for a, b in ((-2, -2), (2, -2), (2, 2), (-2, 2))], -BELOW, 1.0, edge)
    ring_out, ring_in = _circle((0, 0), plaza / 2, 64), _circle((0, 0), plaza / 2 - 0.5, 64)
    for i in range(64):                         # niedrige Einfassung statt Platte: folgt keinem Gefälle, stört aber nicht
        j = (i + 1) % 64
        m.wall(edge, ring_out[j], ring_out[i], -1.5, 0.25)
        m.quad(edge, *((p[0], 0.25, p[1]) for p in (ring_in[i], ring_in[j], ring_out[j], ring_out[i])), out=(0, 1, 0))
    m.tube((0, 0, 0), (0, 3.0, 0), 0.15, st, 6, r2=0.05)


def walk_coaster(m: Mesh, h: float, path: list, loop: list[int]) -> None:
    """Tiger & Turtle: begehbare Achterbahn. path: [x, z, Höhe] als geschlossene Linie; loop: Punkte im Looping."""
    tube, step, rail = ("metal", "#aab0b4"), ("metal", "#868c90"), ("metal", "#c6cacc")
    pts = np.array(path, float)[:, [0, 2, 1]]
    n, fine, is_loop = len(pts), [], []
    for i in range(n):                          # Catmull-Rom glättet die Linie
        p0, p1, p2, p3 = (pts[(i + k) % n] for k in (-1, 0, 1, 2))
        k = 5
        for j in range(k):
            t = j / k
            fine.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                               + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
            is_loop.append(loop[0] <= i < loop[1])
    fine = np.array(fine)
    fine[:, 1] = np.clip(fine[:, 1] * h / fine[:, 1].max(), 0.6, None)
    n = len(fine)
    up = np.array((0.0, 1.0, 0.0))
    centre = fine[is_loop].mean(axis=0)
    left, right = [], []
    for i in range(n):
        d = _norm(fine[(i + 1) % n] - fine[i - 1])
        inward = _norm(centre - fine[i]) if is_loop[i] else up
        side = _norm(np.cross(d, inward))
        nrm = np.cross(side, d)
        left.append((fine[i] - side * 0.75, fine[i] - side * 0.75 + nrm * 1.1))
        right.append((fine[i] + side * 0.75, fine[i] + side * 0.75 + nrm * 1.1))
    for i in range(n):
        j = (i + 1) % n
        m.tube(fine[i] - up * 0.35, fine[j] - up * 0.35, 0.17, tube, 6)
        m.quad(step, left[i][0], right[i][0], right[j][0], left[j][0], out=(0, 1, 0))
        m.quad(step, left[i][0], right[i][0], right[j][0], left[j][0], out=(0, -1, 0))
        for s in (left, right):
            m.tube(s[i][1], s[j][1], 0.05, rail, 4)
            m.tube((s[i][0] + s[i][1]) / 2, (s[j][0] + s[j][1]) / 2, 0.03, rail, 3)
            m.tube(s[i][0], s[i][1], 0.035, rail, 3)
    every = max(1, n // 17)
    for i in range(0, n, every):                # 17 Stützen
        if not is_loop[i]:
            p = fine[i]
            m.tube((p[0], -BELOW, p[2]), (p[0], p[1] - 0.35, p[2]), 0.16, tube, 6)


def _norm(v: np.ndarray) -> np.ndarray:
    k = float(np.linalg.norm(v))
    return v / k if k > 1e-9 else np.array((0.0, 1.0, 0.0))


def slab(m: Mesh, h: float, width: float, thick: float, heading: float, lean: float, tint: str) -> None:
    """Stehende Stahltafel (Bramme), leicht geneigt."""
    t = math.radians(heading)
    e, n = np.array((math.sin(t), 0, -math.cos(t))), np.array((math.cos(t), 0, math.sin(t)))
    mat = ("rust", tint)
    off = n * math.tan(math.radians(lean)) * h
    lo = [e * s * width / 2 + n * k * thick / 2 - np.array((0, 2, 0)) for s, k in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    hi = [p + off + np.array((0, h + 2, 0)) for p in lo]
    for i in range(4):
        j = (i + 1) % 4
        w = float(np.linalg.norm(lo[j] - lo[i]))
        m.quad(mat, lo[i], lo[j], hi[j], hi[i], uv=((0, 0), (w, 0), (w, 0), (0, 0)), out=(lo[i] + lo[j]) / 2 * (1, 0, 1))
    m.quad(mat, *hi, out=(0, 1, 0))


def block_stairs(m: Mesh, h: float, tint: str) -> None:
    """Himmelstreppe: aufgeschichtete Betonblöcke, nach oben schmaler, Aufgang von Süden."""
    mat, rng = ("concrete", tint), np.random.default_rng(7)
    rows = 9
    for k in range(rows):
        size = 11.5 * (1 - k / rows) + 2.4
        y0, y1 = h * k / rows, h * (k + 1) / rows
        turn, s = rng.normal(0, 0.05), size / 2
        ring = [(x * math.cos(turn) - z * math.sin(turn), x * math.sin(turn) + z * math.cos(turn) - k * 0.25)
                for x, z in ((-s, -s), (s, -s), (s, s), (-s, s))]
        m.prism(ring, y0 if k else -BELOW, y1, mat)
        for _ in range(3 if k < rows - 1 else 0):           # einzelne vorstehende Blöcke
            a, q = rng.integers(4), rng.uniform(-0.35, 0.35) * size
            cx, cz = ((q, -s), (s, q), (q, s), (-s, q))[a]
            m.prism([(cx + x, cz + z - k * 0.25) for x, z in ((-1, -0.8), (1, -0.8), (1, 0.8), (-1, 0.8))], y0, y0 + (y1 - y0) * 0.8, mat)
    for i in range(16):                                     # Treppe
        y = h * (i + 1) / 17
        z = 13.0 - 11.0 * i / 16
        m.prism([(x, z + w) for x, w in ((-1.6, 0), (1.6, 0), (1.6, 0.9), (-1.6, 0.9))], -1.0, y, mat)


def lighthouse(m: Mesh, h: float, tint: str = "#efece4", pattern: str = "", house: int = 0) -> None:
    """Leuchtturm mit Galerie und Laterne. pattern: "" | "ringe" | "spirale", house: Geschosse des Wärterhauses."""
    stone = tint != "#efece4"
    body, black = ("concrete" if stone else "plain", tint), ("plain", "#26282a")
    metal, lamp, glass = ("metal", "#8f9698"), ("lamp", "#ffedb8"), ("glass", "#7f97a3")
    top = h - max(3.2, h * 0.17)                # Höhe der Galerie
    r0, r1 = max(1.6, h * 0.105), max(1.3, h * 0.08)
    sides, rows = 24, {"ringe": 24, "spirale": 48}.get(pattern, 1)
    twist = 1 if pattern == "spirale" else 0    # Spalten je Reihe: die Kanten der Spirale laufen schräg mit

    def at(i: float, k: float) -> tuple:
        t, r = 2 * math.pi * (i + k * twist) / sides, r0 + (r1 - r0) * k / rows
        return r * math.cos(t), top * k / rows, r * math.sin(t)

    for k in range(rows):
        for i in range(sides):
            dark = (pattern == "ringe" and k // 4 % 2 == 1) or (pattern == "spirale" and i // 6 % 2 == 1)
            nrm = [(math.cos(2 * math.pi * j / sides), 0, math.sin(2 * math.pi * j / sides))
                   for j in (i + k * twist, i + 1 + k * twist, i + 1 + (k + 1) * twist, i + (k + 1) * twist)]
            m.quad(black if dark else body, at(i, k), at(i + 1, k), at(i + 1, k + 1), at(i, k + 1),
                   nrm, ((i, 0), (i + 1, 0), (i + 1, 6), (i, 6)))
    m.lathe((0, 0), [(r0 + 0.3, -BELOW), (r0 + 0.3, 0.6), (r0, 0.8)], body, sides)
    m.lathe((0, 0), [(r1, top - 0.5), (r1 + 0.9, top), (r1 + 0.9, top + 0.2), (0, top + 0.2)], body, sides)
    _rail(m, _circle((0, 0), r1 + 0.8, 16), top + 0.2, metal, 1.0)
    lens, cap = r1 * 0.72, h - (h - top) * 0.34
    m.lathe((0, 0), [(lens, top + 0.2), (lens, top + 0.9)], body, 16)
    m.lathe((0, 0), [(lens, top + 0.9), (lens, cap)], glass, 16)
    m.lathe((0, 0), [(lens * 1.04, cap - (cap - top) * 0.45), (lens * 1.04, cap - (cap - top) * 0.25)], lamp, 16)
    m.lathe((0, 0), [(lens + 0.25, cap - 0.1), (lens + 0.25, cap), (lens * 0.55, h - (h - cap) * 0.45), (0.12, h - (h - cap) * 0.3),
                     (0.12, h)], metal, 16)
    if house:                                   # Wärterhaus hinter dem Turm
        wall, roof = ("windows", "#ece6d8"), ("rust", "#a5674a")
        eave, w, d = 3.6 * house, 8.0, 5.0
        ring = [(-w, r0 * 0.6), (w, r0 * 0.6), (w, r0 * 0.6 + 2 * d), (-w, r0 * 0.6 + 2 * d)]
        m.prism(ring, -BELOW, 0, body)
        m.prism(ring, 0, eave, wall, roof)
        zc, e = r0 * 0.6 + d, 0.4
        z0, z1 = zc - d - e, zc + d + e
        ridge = [(-w + 3, eave + 1.9, zc), (w - 3, eave + 1.9, zc)]
        c = [(-w - e, eave, z0), (w + e, eave, z0), (w + e, eave, z1), (-w - e, eave, z1)]
        m.quad(roof, c[0], c[1], ridge[1], ridge[0], uv=[(p[0], 0) for p in (c[0], c[1], ridge[1], ridge[0])], out=(0, 1, -0.5))
        m.quad(roof, c[2], c[3], ridge[0], ridge[1], uv=[(p[0], 0) for p in (c[2], c[3], ridge[0], ridge[1])], out=(0, 1, 0.5))
        m.tri(roof, (c[1], c[2], ridge[1]), out=(1, 1, 0))
        m.tri(roof, (c[3], c[0], ridge[0]), out=(-1, 1, 0))


def watch_tower(m: Mesh, h: float, tint: str = "#b8a686") -> None:
    """Runder Küstenwachturm aus Naturstein mit Brüstung."""
    stone, r = ("brick", tint), h * 0.3
    m.lathe((0, 0), [(r * 1.12, -BELOW), (r, h * 0.8), (r * 1.08, h * 0.84), (r * 1.08, h), (r * 0.92, h), (r * 0.92, h - 1.0), (0, h - 1.0)],
            stone, 24)
    m.prism([(-0.5, -r * 1.12), (0.5, -r * 1.12), (0.5, -r * 0.9), (-0.5, -r * 0.9)], h * 0.45, h * 0.45 + 1.9, ("plain", "#2b2622"))


def windmill(m: Mesh, h: float, tint: str = "#e6dfd0", heading: float = 30) -> None:
    """Turmwindmühle mit Kegeldach und vier Gitterflügeln. h: Höhe bis zur Dachspitze."""
    wall, wood = ("concrete", tint), ("plain", "#4d3f33")
    r0, r1, top = max(2.6, h * 0.26), max(2.1, h * 0.2), h * 0.74
    m.lathe((0, 0), [(r0, -BELOW), (r0, 0), (r1, top)], wall, 24)
    m.lathe((0, 0), [(r1 + 0.35, top), (r1 + 0.35, top + 0.25), (0.05, h)], ("rust", "#7b5a44"), 24)
    t = math.radians(heading)
    fx, fz, sx, sz = math.sin(t), -math.cos(t), math.cos(t), math.sin(t)       # nach vorn, zur Seite
    hub, out, span = top + 0.35, r1 + 1.1, min(top + 0.1, h * 0.62)
    c = (fx * out, hub, fz * out)
    m.tube((0, hub, 0), (fx * (out + 0.4), hub, fz * (out + 0.4)), 0.22, wood, 8, caps=True)
    for i in range(4):
        a = math.radians(20 + 90 * i)
        u = (sx * math.cos(a), math.sin(a), sz * math.cos(a))                   # entlang des Flügels
        v = (-sx * math.sin(a), math.cos(a), -sz * math.sin(a))                 # quer dazu

        def at(d: float, q: float) -> tuple:
            return tuple(c[k] + u[k] * d + v[k] * q for k in range(3))

        m.tube(c, at(span, 0), 0.12, wood, 6)
        for d in (span * 0.2, span):
            m.tube(at(d, 0), at(d, span * 0.2), 0.05, wood, 4)
        m.tube(at(span * 0.2, span * 0.2), at(span, span * 0.2), 0.05, wood, 4)
        n = max(3, int(span * 0.8 / 0.7))
        for j in range(1, n):
            d = span * (0.2 + 0.8 * j / n)
            m.tube(at(d, 0), at(d, span * 0.2), 0.035, wood, 4)


def lattice_mast(m: Mesh, h: float, base: float = 0, platform: float = 0, tint: str = "#a5abae") -> None:
    """Gittermast oder Aussichtsturm aus Stahl. base: Seitenlänge am Boden, platform: Höhenanteil der Plattform."""
    steel = ("metal", tint)
    base = base or max(1.6, h * 0.11)
    body = h * platform + 0.2 if platform else h * 0.86
    m.prism([(-base * .6, -base * .6), (base * .6, -base * .6), (base * .6, base * .6), (-base * .6, base * .6)], -BELOW, 0.4,
            ("concrete", "#b4b0a8"))
    m.lattice((0, 0.3, 0), (0, body, 0), base, steel, max(0.07, base * 0.035), max(0.7, base * (0.6 if platform else 0.22)))
    if platform:
        p, y = max(2.2, base * 0.55), h * platform
        ring = [(-p, -p), (p, -p), (p, p), (-p, p)]
        m.prism(ring, y, y + 0.25, steel, floor=True)
        _rail(m, ring, y + 0.25, steel, 1.2)
        for x, z in ring:
            m.tube((x * .95, y + 0.25, z * .95), (x * .95, h - 0.9, z * .95), 0.07, steel, 4)
        m.prism([(q[0] * 1.08, q[1] * 1.08) for q in ring], h - 0.9, h, ("metal", "#6f787c"), floor=True)
    else:
        m.tube((0, body - 0.5, 0), (0, h, 0), max(0.08, base * 0.02), ("metal", "#c9482f"), 6, caps=True)


MODELS: dict[str, Any] = {
    "windmill": windmill, "lattice_mast": lattice_mast,
    "osm_parts": osm_parts, "headframes": headframes, "tetrahedron": tetrahedron, "gas_holder": gas_holder,
    "tower": tower, "miners_lamp": miners_lamp, "water_tower_egg": water_tower_egg, "nordstern": nordstern,
    "logo_cross": logo_cross, "sky_arches": sky_arches, "walk_coaster": walk_coaster, "slab": slab,
    "block_stairs": block_stairs, "lighthouse": lighthouse, "watch_tower": watch_tower,
}
