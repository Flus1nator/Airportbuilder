"""Kleine Geometrie-Helfer für Lon/Lat-Ringe (lokale Projektion, Fläche, Orientierung)."""

from __future__ import annotations

import math
from typing import Iterable, Sequence

EARTH_RADIUS_M = 6_371_008.8

LonLat = tuple[float, float]


def meters_per_degree(lat: float) -> tuple[float, float]:
    """Meter pro Grad (Länge, Breite) an der gegebenen Breite."""
    m_lat = math.pi * EARTH_RADIUS_M / 180.0
    m_lon = m_lat * math.cos(math.radians(lat))
    return m_lon, m_lat


def to_local(ring: Sequence[LonLat], origin: LonLat) -> list[tuple[float, float]]:
    mx, my = meters_per_degree(origin[1])
    return [((lon - origin[0]) * mx, (lat - origin[1]) * my) for lon, lat in ring]


def signed_area_m2(ring: Sequence[LonLat]) -> float:
    """Vorzeichenbehaftete Fläche; > 0 heißt gegen den Uhrzeigersinn (CCW)."""
    if len(ring) < 3:
        return 0.0
    pts = to_local(ring, ring[0])
    area = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        area += x1 * y2 - x2 * y1
    return area / 2.0


def centroid(ring: Sequence[LonLat]) -> LonLat:
    n = len(ring)
    return (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)


def distance_m(a: LonLat, b: LonLat) -> float:
    mx, my = meters_per_degree((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * mx, (a[1] - b[1]) * my)


def clean_ring(ring: Iterable[LonLat], min_seg_m: float = 0.5, collinear_tol_m: float = 0.15) -> list[LonLat]:
    """Entfernt Schlusspunkt, Fast-Duplikate und kollineare Punkte; liefert CCW-Ring."""
    pts = [tuple(p) for p in ring]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    out: list[LonLat] = []
    for p in pts:
        if not out or distance_m(out[-1], p) >= min_seg_m:
            out.append(p)
    if len(out) > 2 and distance_m(out[0], out[-1]) < min_seg_m:
        out.pop()

    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            (ax, ay), (bx, by), (cx, cy) = to_local([a, b, c], b)
            base = math.hypot(cx - ax, cy - ay)
            if base == 0:
                dist = math.hypot(bx - ax, by - ay)
            else:
                dist = abs((cx - ax) * (ay - by) - (ax - bx) * (cy - ay)) / base
            if dist < collinear_tol_m:
                del out[i]
                changed = True
                break

    if signed_area_m2(out) < 0:
        out.reverse()
    return out


def point_in_ring(pt: LonLat, ring: Sequence[LonLat]) -> bool:
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xin:
                inside = not inside
    return inside


def expand_bbox(lats: Iterable[float], lons: Iterable[float], margin_m: float) -> tuple[float, float, float, float]:
    """Liefert (süd, west, nord, ost) mit Rand in Metern."""
    lats, lons = list(lats), list(lons)
    s, n, w, e = min(lats), max(lats), min(lons), max(lons)
    mx, my = meters_per_degree((s + n) / 2)
    return (s - margin_m / my, w - margin_m / mx, n + margin_m / my, e + margin_m / mx)


def oriented_dims(ring: Sequence[LonLat]) -> tuple[float, float, float]:
    """Kleinstes umschließendes Rechteck: (Länge m, Breite m, Kurs der Längsachse in Grad, 0 = Nord)."""
    if len(ring) < 3:
        return 0.0, 0.0, 0.0
    pts = to_local(ring, ring[0])
    best: tuple[float, float, float, float] | None = None
    for i in range(len(pts)):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % len(pts)]
        if (ax, ay) == (bx, by):
            continue
        ang = math.atan2(by - ay, bx - ax)
        c, s = math.cos(ang), math.sin(ang)
        xs = [x * c + y * s for x, y in pts]
        ys = [-x * s + y * c for x, y in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if best is None or w * h < best[0]:
            axis = ang if w >= h else ang + math.pi / 2
            best = (w * h, max(w, h), min(w, h), axis)
    if best is None:                    # alle Punkte gleich
        return 0.0, 0.0, 0.0
    _, length, width, axis = best
    heading = (90.0 - math.degrees(axis)) % 180.0  # mathematischer Winkel -> Kurs, Achse ist ungerichtet
    return length, width, heading


def oriented_box(ring: Sequence[LonLat]) -> tuple[LonLat, float, float, float]:
    """Kleinstes umschließendes Rechteck: (Mittelpunkt, Länge m, Breite m, Kurs der Längsachse, 0 = Nord)."""
    if len(ring) < 3:
        c = centroid(ring) if ring else (0.0, 0.0)
        return c, 0.0, 0.0, 0.0
    origin = ring[0]
    pts = to_local(ring, origin)
    best = None
    for i in range(len(pts)):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % len(pts)]
        if (ax, ay) == (bx, by):
            continue
        ang = math.atan2(by - ay, bx - ax)
        c, s = math.cos(ang), math.sin(ang)
        us = [x * c + y * s for x, y in pts]
        vs = [-x * s + y * c for x, y in pts]
        w, h = max(us) - min(us), max(vs) - min(vs)
        if best is None or w * h < best[0]:
            mu, mv = (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2
            cx, cy = mu * c - mv * s, mu * s + mv * c
            axis = ang if w >= h else ang + math.pi / 2
            best = (w * h, max(w, h), min(w, h), axis, cx, cy)
    if best is None:                    # alle Punkte gleich
        return origin, 0.0, 0.0, 0.0
    _, length, width, axis, cx, cy = best
    mx, my = meters_per_degree(origin[1])
    center = (origin[0] + cx / mx, origin[1] + cy / my)
    heading = (90.0 - math.degrees(axis)) % 180.0
    return center, length, width, heading


def offset_point(origin: LonLat, east_m: float, north_m: float) -> LonLat:
    mx, my = meters_per_degree(origin[1])
    return origin[0] + east_m / mx, origin[1] + north_m / my
