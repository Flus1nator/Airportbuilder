"""Anlagen als Landmarken: Schleusen, Stadien, Industrie, Häfen, Kirchen, Heliports und Sehenswürdigkeiten als bearbeitbare Vorlage.

Grundlage sind die Umrisse aus OpenStreetMap. Was dort fehlt (etwa die Höhe der Tortürme), ist geschätzt und steht in
den Hinweisen. Das Ergebnis ist dieselbe Vorlage wie bei „Gebäude aus Fotos“ (photomodel.py) und lässt sich damit im
Baukasten, mit Fotos und mit Claude weiterbearbeiten. Auch fertige Landmarken lassen sich in so eine Vorlage umwandeln."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps

from . import geo, landmarks, photomodel
from .geo import distance_m, oriented_dims, point_in_ring, to_local
from .osm import join_rings

Pt = tuple[float, float]
RADIUS = {"lock": 300.0, "stadium": 230.0, "industry": 600.0, "power": 600.0, "harbour": 600.0, "church": 150.0, "heliport": 80.0,
          "attraction": 300.0}
MAX_PARTS = 44                          # so viele Bauten einer Anlage höchstens, die auffälligsten zuerst
GROUND = 2.5                            # so tief reichen lange Bauten in den Boden, damit sie am Hang nicht schweben
CONCRETE, STEEL, WATER = "#b4b0a6", "#6f8794", "#34525c"


def centroid(pts: list[Pt]) -> Pt:
    """Mitte eines Punkts, einer Linie oder eines Umrisses. Der doppelte Schlusspunkt eines Rings zählt nicht mit."""
    pts = pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts
    return geo.centroid(pts)


class Frame:
    """Koordinatensystem einer Vorlage: x nach rechts, y nach hinten, gedreht um den Kurs."""

    def __init__(self, lon: float, lat: float, heading: float = 0.0):
        self.lon, self.lat, self.heading = lon, lat, heading % 360
        a = math.radians(heading)
        self.c, self.s = math.cos(a), math.sin(a)

    def ring(self, pts: Iterable[Pt]) -> list[Pt]:
        return [(e * self.c - n * self.s, e * self.s + n * self.c) for e, n in to_local(list(pts), (self.lon, self.lat))]

    def site(self) -> dict:
        return {"icao": "", "lon": self.lon, "lat": self.lat, "heading": round(self.heading, 2)}


class Kit:
    """Sammelt Baukörper mit fortlaufenden Kennungen."""

    def __init__(self) -> None:
        self.bodies: list[dict] = []

    def add(self, name: str, shape: dict, h: float, z: float = 0.0, wall: tuple[str, str] = ("beton", CONCRETE),
            roof: tuple[str, str] | None = None, kind: str = "flat", rise: float = 1.5, items: list | None = None, **more) -> dict:
        b = {"id": f"k{len(self.bodies) + 1}", "name": name[:60], "rot": 0, "x": 0, "y": 0, "z": round(z, 2), "h": round(max(.05, h), 2),
             "roof": {"type": kind, "h": round(rise, 2), "dir": 0 if shape.get("l", 1) >= shape.get("w", 0) else 90, "over": 0, "thick": 0.05},
             "faces": {}, **shape, **more}
        paint(b, wall, roof or ("pappe", "#77787a"), items)
        self.bodies.append(b)
        return b

    def ring(self, name: str, pts: list[Pt], h: float, **kw) -> dict | None:
        """Freier Grundriss; rechtwinklige werden zu Quadern, damit sie sich leicht ändern lassen."""
        shape = shape_of(pts)
        return self.add(name, shape, h, **kw) if shape else None


def shape_of(pts: list[Pt]) -> dict | None:
    pts = pts[:-1] if len(pts) > 1 and math.dist(pts[0], pts[-1]) < .05 else list(pts)
    pts = _simple(pts)
    if len(pts) < 3 or abs(photomodel._area(pts)) < .2:
        return None
    if len(pts) == 4:
        d = [math.dist(pts[i], pts[(i + 1) % 4]) for i in range(4)]
        if abs(d[0] - d[2]) < .06 * d[0] + .2 and abs(d[1] - d[3]) < .06 * d[1] + .2 and abs(math.dist(pts[0], pts[2]) - math.dist(pts[1], pts[3])) < .05 * d[0] + .3:
            i = 0 if d[0] >= d[1] else 1
            a, b = pts[i], pts[i + 1]
            turn = -math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            turn = (turn + 90) % 180 - 90
            return {"shape": "box", "l": round((d[i] + d[i + 2]) / 2, 2), "w": round((d[1 - i] + d[3 - i]) / 2, 2), "rot": round(turn, 1) or 0,
                    "x": round(sum(p[0] for p in pts) / 4, 2), "y": round(sum(p[1] for p in pts) / 4, 2)}
    x, y = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
    r = [math.dist(p, (x, y)) for p in pts]
    if len(pts) >= 9 and max(r) - min(r) < .08 * max(r) + .1:
        return {"shape": "ngon", "n": min(32, max(12, len(pts))), "d": round(sum(r) / len(r) * 2, 2), "x": round(x, 2), "y": round(y, 2)}
    return {"shape": "poly", "pts": [[round(p[0] - x, 2), round(p[1] - y, 2)] for p in pts], "x": round(x, 2), "y": round(y, 2)}


def _simple(pts: list[Pt], tol: float = .12) -> list[Pt]:
    """Punkte weglassen, die fast auf der Geraden ihrer Nachbarn liegen."""
    out = [p for i, p in enumerate(pts) if math.dist(p, pts[i - 1]) > .15]
    i = 0
    while len(out) > 3 and i < len(out):
        a, p, b = out[i - 1], out[i], out[(i + 1) % len(out)]
        ln = math.dist(a, b)
        if ln and abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / ln < tol:
            out.pop(i)
        else:
            i += 1
    return out[:photomodel.MAX_POINTS]


def paint(b: dict, wall: tuple[str, str], roof: tuple[str, str], items: list | None = None) -> dict:
    """Alle Wände und das Dach eines Baukörpers mit Material und Farbe versehen."""
    for f in photomodel.body_faces(b):
        part = f.key.split("/")[1]
        if f.kind == "wall":
            b["faces"][part] = {"mat": wall[0], "color": wall[1], **({"items": items(f) if callable(items) else items} if items else {})}
        elif f.kind == "roof":
            b["faces"][part] = {"mat": roof[0], "color": roof[1]}
    return b


def window_rows(level: float = 3.4):
    """Fensterreihen passend zur Größe der Wand."""
    def make(f: photomodel.Face) -> list[dict]:
        rows, cols = int((f.h - .6) // level), int((f.w - 1) // 2.6)
        if rows < 1 or cols < 1:
            return []
        rows, cols, x0 = min(rows, 30), min(cols, 60), (f.w - (min(cols, 60) * 2.6 - 1.1)) / 2
        return [{"type": "window", "rect": [round(x0, 2), round(1 + r * level, 2), 1.5, 1.4], "n": cols, "step": 2.6, "cols": 1, "rows": 1,
                 "color": "#e2e2de", "color2": "#33424c", "frame": .06} for r in range(min(rows, 12))]
    return make


# ------------------------------------------------------------------ OpenStreetMap

def shapes(data: dict) -> list[dict]:
    """Wege und Flächen eines Kartenausschnitts: {osm, tags, pts, closed, inner}."""
    el = data.get("elements", [])
    nodes = {x["id"]: (x["lon"], x["lat"]) for x in el if x["type"] == "node"}
    ways = {x["id"]: [nodes[n] for n in x.get("nodes", []) if n in nodes] for x in el if x["type"] == "way"}
    out = []
    for x in el:
        t = x.get("tags") or {}
        if not t:
            continue
        if x["type"] == "node":
            out.append({"osm": f"node/{x['id']}", "tags": t, "pts": [nodes[x["id"]]], "closed": False, "inner": []})
        elif x["type"] == "way" and len(ways[x["id"]]) > 1:
            p = ways[x["id"]]
            out.append({"osm": f"way/{x['id']}", "tags": t, "pts": p, "closed": len(p) > 3 and p[0] == p[-1], "inner": []})
        elif x["type"] == "relation" and t.get("type") in ("multipolygon", "building"):
            part = {r: [ways[m["ref"]] for m in x.get("members", []) if m["type"] == "way" and m["ref"] in ways and (m.get("role") or "outer") == r]
                    for r in ("outer", "inner", "outline")}
            outer = join_rings(part["outer"] or part["outline"])
            if outer:
                big = max(outer, key=lambda r: abs(photomodel._area(to_local(r, r[0]))))
                out.append({"osm": f"relation/{x['id']}", "tags": t, "pts": big, "closed": True, "inner": join_rings(part["inner"])})
    return out


def _area(ring: list[Pt]) -> float:
    return abs(photomodel._area(to_local(ring, ring[0])))


def _height(t: dict, default: float) -> tuple[float, bool]:
    h, n = landmarks._metres(t.get("height")), landmarks._metres(t.get("building:levels"))
    if h and h > 1:
        return min(h, 400.0), True
    return (n * 3.4 + 1, True) if n else (default, False)


def _near(e: dict, cache: Path, radius: float) -> list[dict]:
    return shapes(landmarks.fetch_osm(e["lat"], e["lon"], radius, cache))


# ------------------------------------------------------------------ Schleusen

def _ring_axis(s: dict) -> dict:
    """Als geschlossener Umriss gezeichnete Kammer: längste Achse als Mittellinie, Ausdehnung quer dazu als Breite."""
    o = s["pts"][0]
    length, width, heading = oriented_dims(s["pts"][:-1])
    pts = to_local(s["pts"], o)
    ux, uy = math.sin(math.radians(heading)), math.cos(math.radians(heading))
    along, across = [x * ux + y * uy for x, y in pts], [y * ux - x * uy for x, y in pts]
    a, c = (min(along) + max(along)) / 2, (min(across) + max(across)) / 2
    mx, my = (d / 1000 for d in to_local([(o[0] + 1000, o[1] + 1000)], o)[0])      # Meter je Grad
    line = [(o[0] + (t * ux - c * uy) / mx, o[1] + (t * uy + c * ux) / my) for t in (a - length / 2, a + length / 2)]
    return {**s, "pts": line, "closed": False, "width": width}


def lock(e: dict, near: list[dict]) -> tuple[dict, list[str]]:
    chambers = [s for s in near if s["tags"].get("lock") in ("yes", "lock") and "waterway" in s["tags"] and len(s["pts"]) > 1]
    basins = [s for s in near if s["closed"] and s["tags"].get("water") == "lock"]
    lines = [s for s in chambers if not s["closed"]]
    # Ein Ring, in dem schon eine Mittellinie liegt, ist dieselbe Kammer
    chambers = lines + [_ring_axis(s) for s in chambers if s["closed"]
                        and not any(point_in_ring(centroid([c["pts"][0], c["pts"][-1]]), s["pts"]) for c in lines)]
    if not chambers and not basins:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keine Schleusenkammer.")
    gates = [s for s in near if s["tags"].get("waterway") == "lock_gate"]
    base = max(chambers, key=lambda s: distance_m(s["pts"][0], s["pts"][-1])) if chambers else None
    line = [base["pts"][0], base["pts"][-1]] if base else max(
        ([a, b] for a, b in zip(basins[0]["pts"], basins[0]["pts"][1:])), key=lambda p: distance_m(*p))
    dx, dy = to_local([line[1]], line[0])[0]
    head = (math.degrees(math.atan2(dx, dy)) - 90) % 360
    if 90 < head <= 270:
        head = (head + 180) % 360
    fr, kit, notes = Frame(e["lon"], e["lat"], head), Kit(), []
    houses = [(fr.ring(s["pts"]), s["tags"]) for s in near if s["closed"] and s["tags"].get("building", "no") not in ("no", "roof", "garage", "shed")]
    found = []
    for s in chambers:
        a, b = fr.ring([s["pts"][0], s["pts"][-1]])
        if a[0] > b[0]:
            a, b = b, a
        ln, wd = landmarks._metres(s["tags"].get("maxlength")), landmarks._metres(s["tags"].get("maxwidth")) or landmarks._metres(s["tags"].get("width")) or s.get("width")
        real = math.dist(a, b)
        doors = sorted(p[0] for g in gates for p in [fr.ring([centroid(g["pts"])])[0]]
                       if a[0] - 15 <= p[0] <= b[0] + 15 and abs(p[1] - (a[1] + b[1]) / 2) < 14)
        x0, x1 = (doors[0], doors[-1]) if len(doors) > 1 and doors[-1] - doors[0] > 20 else (a[0], b[0])
        if x1 - x0 < 15 and ln:
            m = (a[0] + b[0]) / 2
            x0, x1 = m - ln / 2, m + ln / 2
        k = (b[1] - a[1]) / real if real else 0
        found.append((x0, x1, a[1] + k * (x0 - a[0]), a[1] + k * (x1 - a[0]), max(4.0, (wd or 10) + .4), s["tags"]))
    if not found:
        for s in basins:
            r = fr.ring(s["pts"])
            xs, ys = [p[0] for p in r], [p[1] for p in r]
            found.append((min(xs), max(xs), (min(ys) + max(ys)) / 2, (min(ys) + max(ys)) / 2, max(4.0, min(30.0, max(ys) - min(ys))), s["tags"]))
    guessed = False
    for i, (x0, x1, y0, y1, w, t) in enumerate(sorted(found, key=lambda f: -(f[1] - f[0]))):
        ln, x, y = x1 - x0, (x0 + x1) / 2, (y0 + y1) / 2
        rot = -math.degrees(math.atan2(y1 - y0, ln))
        big = ln > 60 and w > 8
        tag = (" große Kammer" if i == 0 else " kleine Kammer") if len(found) == 2 else f" Kammer {i + 1}" if len(found) > 2 else " Kammer"
        thick, curb = (3.0, 1.2) if big else (1.2, .7)
        across = lambda d, along=0.0: {"x": round(x + along + d * math.sin(math.radians(rot)), 2), "y": round(y + d * math.cos(math.radians(rot)), 2), "rot": round(rot, 2)}
        kit.add("Wasser" + tag, {"shape": "box", "l": round(ln, 1), "w": round(w, 1), **across(0)}, .12, wall=("farbe", WATER), roof=("glas", WATER))
        for side, label in ((-1, "vorn"), (1, "hinten")):
            kit.add(f"Kammerwand {label}{tag}", {"shape": "box", "l": round(ln + 10, 1), "w": thick, **across(side * (w + thick) / 2)}, GROUND + curb, -GROUND,
                    roof=("beton", "#c3bfb4"), rail={"h": 1.1, "out": -.25} if big else None)
        # Köpfe: Tore an beiden Enden; große Kammern haben an einem Haupt ein Hubtor mit zwei Türmen
        ends = {}
        for end, ex in ((-1, x0), (1, x1)):
            ends[end] = sum(1 for r, ht in houses if _area_l(r) < 260 and min(math.dist(p, (ex, y)) for p in r) < 24)
        lift = max(ends, key=lambda k: (ends[k], k)) if big else 0
        for end in (-1, 1):
            along = end * ln / 2
            kit.add("Tor" + tag, {"shape": "box", "l": .9, "w": round(w, 1), **across(0, along)}, GROUND + curb + .6, -GROUND, wall=("farbe", STEEL), roof=("farbe", "#8d9a9f"))
            if end != lift:
                continue
            guessed = True
            top = 15.0 if ln > 150 else 11.0
            for side in (-1, 1):
                kit.add("Torturm" + tag, {"shape": "box", "l": 5.0, "w": 4.0, **across(side * (w / 2 + thick / 2 + .6), along)}, top, wall=("beton", "#c9c4b6"),
                        roof=("pappe", "#77787a"), items=lambda f: [{"type": "window", "rect": [round(f.w / 2 - .5, 2), 3 + 3.5 * r, 1, 1.4], "cols": 1, "rows": 1,
                                                                    "color": "#e2e2de", "color2": "#33424c", "frame": .06} for r in range(int((f.h - 4) // 3.5))])
            kit.add("Torbrücke" + tag, {"shape": "box", "l": 5.6, "w": round(w + thick + 5.6, 1), **across(0, along)}, 3.0, top, wall=("trapez", "#8c4a3c"),
                    roof=("pappe", "#6d6e70"), items=window_band)
    if guessed:
        notes.append("Die Höhe der Tortürme ist geschätzt")
    spans = [(x0, x1, y0, y1, w) for x0, x1, y0, y1, w, _ in found]
    close = [(r, t) for r, t in houses if any(x0 - 45 < p[0] < x1 + 45 and abs(p[1] - (y0 + y1) / 2) < w / 2 + 45 for p in r for x0, x1, y0, y1, w in spans)
             and not any(x0 < centroid(r)[0] < x1 and abs(centroid(r)[1] - (y0 + y1) / 2) < w / 2 + 3.5 for x0, x1, y0, y1, w in spans)]
    for r, t in sorted(close, key=lambda c: -_area_l(c[0]))[:14]:
        h, known = _height(t, 4.0 if _area_l(r) < 120 else 6.5)
        guessed |= not known
        kit.ring(t.get("name") or "Betriebsgebäude", r, h, wall=("ziegel", "#9a6a55") if _area_l(r) > 90 else ("putz", "#d5cfc0"),
                 items=window_rows(3.2))
    if guessed and not notes:
        notes.append("Höhen teils geschätzt")
    return _recipe(e, fr, kit, "industrial"), [f"{len(found)} {'Kammer' if len(found) == 1 else 'Kammern'} und {len(close[:14])} Betriebsgebäude nach OpenStreetMap", *notes]


def window_band(f: photomodel.Face) -> list[dict]:
    if f.w < 3 or f.h < 1.8:
        return []
    return [{"type": "window", "rect": [.5, round(f.h * .4, 2), round(f.w - 1, 2), round(f.h * .4, 2)], "cols": max(2, int(f.w // 1.5)), "rows": 1,
             "color": "#d9d6cd", "color2": "#33424c", "frame": .06}]


def _area_l(r: list[Pt]) -> float:
    return abs(photomodel._area(r[:-1] if r[0] == r[-1] else r))


# ------------------------------------------------------------------ Stadien

def stadium(e: dict, near: list[dict]) -> tuple[dict, list[str]]:
    fr, kit, notes = Frame(e["lon"], e["lat"]), Kit(), []
    here = (e["lon"], e["lat"])
    built = [s for s in near if s["closed"] and (s["tags"].get("building") in ("stadium", "grandstand", "stands", "sports_centre", "sports_hall")
                                                  or s["tags"].get("building") and s["tags"].get("leisure") == "stadium" or "grandstand" in s["tags"].values())]
    pitch = min((s for s in near if s["closed"] and s["tags"].get("leisure") in ("pitch", "track") and _area(s["pts"]) > 2500),
                key=lambda s: distance_m(centroid(s["pts"]), here), default=None)
    done, guess, field = 0, False, None
    for s in sorted(built, key=lambda s: -_area(s["pts"])):
        h, known = _height(s["tags"], 28.0 if _area(s["pts"]) > 12000 else 12.0)
        guess |= not known
        outer = fr.ring(s["pts"])
        hole = fr.ring(max(s["inner"], key=_area)) if s["inner"] else None
        if hole is None and pitch and point_in_ring(centroid(pitch["pts"]), s["pts"]):
            hole = photomodel._outset(_ccw(_simple(fr.ring(pitch["pts"])[:-1])), 9)
        if hole is None and _area(s["pts"]) > 12000:        # Spielfeld nicht eingezeichnet: übliche Größe entlang der Längsachse
            ln, wd, turn = oriented_dims(s["pts"])
            a, b, c = min(122, ln * .62) / 2, min(84, wd * .6) / 2, math.radians(90 - turn)
            mx, my = fr.ring([centroid(s["pts"])])[0]
            hole = [(mx + x * math.cos(c) - y * math.sin(c), my + x * math.sin(c) + y * math.cos(c)) for x, y in ((-a, -b), (a, -b), (a, b), (-a, b))]
            field = photomodel._outset(hole, -8)
        if hole:
            steps = 20
            c = (sum(p[0] for p in hole) / len(hole), sum(p[1] for p in hole) / len(hole))
            o = [_ray(outer, c, 2 * math.pi * i / steps) for i in range(steps)]
            n = [_ray(hole, c, 2 * math.pi * i / steps) for i in range(steps)]
            for i in range(steps):
                j = (i + 1) % steps
                if None in (o[i], o[j], n[i], n[j]) or math.dist(o[i], n[i]) < 2:
                    continue
                mid = lambda k, share: (n[k][0] + (o[k][0] - n[k][0]) * share, n[k][1] + (o[k][1] - n[k][1]) * share)
                kit.ring("Unterrang", [n[i], mid(i, .5), mid(j, .5), n[j]], h * .35, wall=("beton", CONCRETE), roof=("beton", "#7f8fa0"))
                kit.ring("Oberrang mit Dach", [mid(i, .5), o[i], o[j], mid(j, .5)], h, wall=("trapez", "#c4c8cb"), roof=("trapez", "#dfe2e3"))
        else:
            kit.ring(s["tags"].get("name") or "Tribüne", outer, h, wall=("beton", CONCRETE), roof=("trapez", "#cfd3d5"))
        done += 1
        if len(kit.bodies) > MAX_PARTS:
            break
    if not done:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keine Tribünen.")
    if pitch:
        field = fr.ring(pitch["pts"])
    if done < len(built):
        notes.append(f"{len(built) - done} weitere Bauteile fehlen, mehr als {MAX_PARTS} Baukörper werden nicht übernommen")
    if field:
        kit.ring("Spielfeld", field, .1, wall=("farbe", "#4f7f45"), roof=("farbe", "#4f7f45"))
    for s in near:
        if len(kit.bodies) < photomodel.MAX_BODIES and s["tags"].get("man_made") == "mast" and s["tags"].get("tower:type") == "lighting" and distance_m(s["pts"][0], here) < 200:
            x, y = fr.ring(s["pts"][:1])[0]
            kit.add("Flutlichtmast", {"shape": "ngon", "n": 8, "d": 1, "x": round(x, 2), "y": round(y, 2)}, _height(s["tags"], 35)[0], wall=("farbe", "#b8bdc0"), top=.5)
    if guess:
        notes.append("Höhen teils geschätzt")
    return _recipe(e, fr, kit, "generic"), [f"{done} Bauteil{'e' if done != 1 else ''} nach OpenStreetMap", *notes]


def _ccw(p: list[Pt]) -> list[Pt]:
    return p if photomodel._area(p) > 0 else p[::-1]


def _ray(ring: list[Pt], c: Pt, a: float) -> Pt | None:
    """Äußerster Schnitt eines Strahls ab c mit dem Ring."""
    dx, dy, best = math.cos(a), math.sin(a), None
    for p, q in zip(ring, ring[1:] + ring[:1]):
        ex, ey = q[0] - p[0], q[1] - p[1]
        det = ex * dy - ey * dx
        if abs(det) < 1e-9:
            continue
        t = ((c[0] - p[0]) * dy - (c[1] - p[1]) * dx) / det
        d = ((p[0] + t * ex - c[0]) * dx + (p[1] + t * ey - c[1]) * dy)
        if 0 <= t <= 1 and d > 0 and (best is None or d > best):
            best = d
    return (c[0] + dx * best, c[1] + dy * best) if best else None


# ------------------------------------------------------------------ Industrie, Kraftwerke, Häfen

ROUND = {"storage_tank": (12.0, "Tank", "#d7d9d6"), "silo": (18.0, "Silo", "#cfccc3"), "gasometer": (60.0, "Gasometer", "#8f979a"),
         "cooling_tower": (90.0, "Kühlturm", "#cbc7bd"), "chimney": (60.0, "Schornstein", "#bdb8ad"),
         "water_tower": (35.0, "Wasserturm", "#cbc7bd"), "communications_tower": (60.0, "Sendeturm", "#cbc7bd")}


def works(e: dict, near: list[dict], harbour: bool = False) -> tuple[dict, list[str]]:
    """Die auffälligsten Bauten einer Anlage: hohe Gebäude, Tanks, Silos, Schornsteine und Krane."""
    fr, kit = Frame(e["lon"], e["lat"]), Kit()
    area = next((s["pts"] for s in near if s["osm"] == e.get("osm") and s["closed"]), None)
    inside = lambda s: area is None or point_in_ring(centroid(s["pts"]), area)
    todo, guess = [], 0
    held = set(e.get("holds") or ())            # eigene Funde, die in der Anlage aufgegangen sind: immer bauen
    for s in near:
        t, mm = s["tags"], s["tags"].get("man_made", "")
        if t.get("tower:type") == "cooling":
            mm = "cooling_tower"
        elif mm == "tower" and "communication" in t.get("tower:type", ""):
            mm = "communications_tower"
        if "disused" in t or "demolished" in t or t.get("location") == "underground":
            continue
        if mm in ROUND:
            h, known = _height(t, ROUND[mm][0])
            dia = landmarks._metres(t.get("diameter")) or (2 * math.sqrt(_area(s["pts"]) / math.pi) if s["closed"] else 5.0)
            todo.append((h * 3 + dia, mm, s, h, known, dia))
        elif mm == "crane":
            todo.append((150 if harbour else 60, mm, s, *_height(t, 32.0), 0))
        elif s["closed"] and t.get("building", "no") != "no":
            size = _area(s["pts"])
            h, known = _height(t, 14.0 if size > 1500 else 9.0)
            if known and h >= 15 or harbour and size > 900 or size > 4000 or s["osm"] in held:
                todo.append((h * 2 + size ** .5 / 2, "building", s, h, known, 0))
    todo = sorted((x for x in todo if inside(x[2]) or (harbour and x[1] == "crane")), key=lambda x: -x[0])
    total = len(todo)
    todo = todo[:MAX_PARTS if not harbour else 24]
    if not todo:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keine auffälligen Bauten mit Umriss.")
    count: Counter[str] = Counter()
    for _, kind, s, h, known, dia in todo:
        if len(kit.bodies) > photomodel.MAX_BODIES - 7:
            break
        guess += not known
        c = centroid(s["pts"])
        x, y = fr.ring([c])[0]
        if kind == "crane":
            _crane(kit, x, y, h, s, fr)
            count["Krane"] += 1
        elif kind == "building":
            pts = _ccw(_simple(fr.ring(s["pts"])[:-1]))
            tall = h >= 15
            kit.ring(s["tags"].get("name") or "Gebäude", photomodel._outset(pts, .25), h + .2,      # etwas größer als dieselbe Halle aus anderen Paketen
                     wall=("beton", "#b9b5aa") if tall else ("trapez", "#aab0b3"), items=window_rows() if tall and h < 60 else None)
            count["Gebäude"] += 1
        else:
            shape = {"shape": "ngon", "n": 24, "d": round(dia, 1), "x": round(x, 2), "y": round(y, 2)}
            _, name, col = ROUND[kind]
            if kind == "cooling_tower":
                for z0, z1, r0, r1 in ((0, .45, 1, .72), (.45, .78, .72, .62), (.78, 1, .62, .66)):
                    kit.add(name, {**shape, "d": round(dia * r0, 1)}, h * (z1 - z0), h * z0, wall=("beton", col), top=round(r1 / r0, 3))
            else:
                kit.add(name, shape, h, wall=("beton" if kind != "storage_tank" else "farbe", col), roof=("farbe", col), **({"top": .7} if kind == "chimney" else {}))
            count[{"storage_tank": "Tanks", "silo": "Silos", "gasometer": "Gasometer", "cooling_tower": "Kühltürme", "chimney": "Schornsteine",
                   "water_tower": "Wassertürme", "communications_tower": "Sendetürme"}[kind]] += 1
    text = ", ".join(f"{n} {k}" for k, n in count.most_common())
    dropped = total - sum(count.values())
    return _recipe(e, fr, kit, "industrial"), [f"Nur auffällige Bauten: {text}", *([f"{guess} Höhen geschätzt"] if guess else []),
                                               *([f"{dropped} weitere Bauten fehlen, die auffälligsten haben Vorrang"] if dropped else [])]


def _crane(kit: Kit, x: float, y: float, h: float, s: dict, fr: Frame) -> None:
    """Hafenkran: Portal, Turm und Ausleger. Die Richtung kommt aus dem Umriss, sonst quer zur Karte."""
    rot = 0.0
    if len(s["pts"]) > 1:
        r = fr.ring(s["pts"])
        a, b = max(zip(r, r[1:]), key=lambda p: math.dist(*p))
        rot = -math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    ra, blue = math.radians(rot), ("farbe", "#3d6f9c")
    at = lambda u, v: {"x": round(x + u * math.cos(ra) + v * math.sin(ra), 2), "y": round(y - u * math.sin(ra) + v * math.cos(ra), 2), "rot": round(rot, 1)}
    for v in (-4.5, 4.5):
        kit.add("Kranportal", {"shape": "box", "l": 9, "w": .9, **at(0, v)}, h * .3, wall=blue, roof=blue)
    kit.add("Kranplattform", {"shape": "box", "l": 9.5, "w": 10, **at(0, 0)}, 1.2, h * .3, wall=blue, roof=blue)
    kit.add("Kranturm", {"shape": "box", "l": 3.2, "w": 3.2, **at(0, 0)}, h * .5, h * .3 + 1.2, wall=blue, roof=blue)
    kit.add("Kranausleger", {"shape": "box", "l": round(h * 1.1, 1), "w": 1.4, **at(h * .3, 0)}, 1.6, h * .8 + 1.2, wall=("farbe", "#d9a62e"), roof=("farbe", "#d9a62e"))


# ------------------------------------------------------------------ Kirchen, Heliports, Sehenswürdigkeiten

NAVES = ("church", "cathedral", "chapel")


def _closest(e: dict, found: list[dict], reach: float) -> dict | None:
    """Der Umriss des Fundes selbst, sonst der nächste innerhalb von reach Metern."""
    here = (e["lon"], e["lat"])
    own = next((s for s in found if s["osm"] == e.get("osm")), None)
    return own or min((s for s in found if distance_m(centroid(s["pts"]), here) < reach), key=lambda s: distance_m(centroid(s["pts"]), here), default=None)


def church(e: dict, near: list[dict]) -> tuple[dict, list[str]]:
    """Schiff mit Satteldach entlang der Längsachse, Turm am westlichen (bei Nord-Süd-Lage südlichen) Ende."""
    fr, kit = Frame(e["lon"], e["lat"]), Kit()
    halls = [s for s in near if s["closed"] and (s["tags"].get("building") in NAVES
                                                  or s["tags"].get("amenity") == "place_of_worship" and s["tags"].get("building", "no") != "no")]
    hall = _closest(e, halls, 80)
    if hall is None:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keinen Umriss der Kirche.")
    heading = oriented_dims(hall["pts"][:-1])[2]
    a = math.radians(90 - heading)
    ux, uy = math.cos(a), math.sin(a)                                   # Längsachse, soll nach Osten zeigen, fast Nord-Süd nach Norden
    if (uy if abs(ux) < .2 else ux) < 0:
        a, ux, uy = a + math.pi, -ux, -uy
    ring = fr.ring(hall["pts"])
    along, across = [x * ux + y * uy for x, y in ring], [y * ux - x * uy for x, y in ring]
    lo, hi, mid = min(along), max(along), (min(across) + max(across)) / 2
    length, width = hi - lo, max(across) - min(across)
    rot = round((-math.degrees(a) + 90) % 180 - 90, 1) or 0

    def box(u: float, l: float, w: float) -> dict:
        return {"shape": "box", "l": round(l, 2), "w": round(w, 2), "rot": rot, "x": round(u * ux - mid * uy, 2), "y": round(u * uy + mid * ux, 2)}

    wall, rise = min(14.0, max(5.0, width * .55)), min(9.0, max(2.0, width * .45))
    stone, tiles = ("putz", "#d5cfc0"), ("dachziegel", "#7a4a3a")
    kit.add("Kirchenschiff", box((lo + hi) / 2, length, width), wall, wall=stone, roof=tiles, kind="gable", rise=rise, items=window_band)

    towers = [s for s in near if s is not hall and (s["tags"].get("tower:type") == "bell_tower" or s["tags"].get("building") == "bell_tower"
                                                     or s["tags"].get("building:part") == "tower" or s["tags"].get("man_made") == "tower")
              and (point_in_ring(centroid(s["pts"]), hall["pts"]) or distance_m(centroid(s["pts"]), centroid(hall["pts"])) < length / 2 + 15)]
    tower = max(towers, key=lambda s: _height(s["tags"], 0)[0], default=None)
    high, known = _height(tower["tags"], 0) if tower else (0, False)
    if not known:                                                       # die Höhe einer Kirche meint die Turmspitze
        high, known = _height(hall["tags"], 0)
    if not known:
        high = max(22.0, (wall + rise) * 1.6)
    side = min(10.0, max(3.0, width * .55))
    at = box(lo + side / 2, side, side)
    if tower and tower["closed"]:
        side = min(14.0, max(3.0, oriented_dims(tower["pts"][:-1])[1]))
        x, y = fr.ring([centroid(tower["pts"])])[0]
        at = {**at, "l": round(side, 2), "w": round(side, 2), "x": round(x, 2), "y": round(y, 2)}
    kit.add("Turm", dict(at), high * .72, wall=stone, roof=tiles)
    kit.add("Turmspitze", dict(at), high * .28, high * .72, wall=tiles, roof=tiles, top=.05)
    return _recipe(e, fr, kit, "generic"), ["Kirchenschiff nach dem Umriss von OpenStreetMap, Höhe des Schiffs geschätzt",
                                            f"Turmhöhe {round(high)} m " + ("aus der Karte" if known else "geschätzt")]


def heliport(e: dict, near: list[dict]) -> tuple[dict, list[str]]:
    """Platte mit H und Windsack. Nur ein Bauwerk: X-Plane bekommt damit keinen Startplatz."""
    fr, kit = Frame(e["lon"], e["lat"]), Kit()
    pads = [s for s in near if s["tags"].get("aeroway") in ("helipad", "heliport")]
    own = _closest(e, pads, 80)
    if own is None:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keinen Landeplatz.")
    if own["tags"]["aeroway"] == "heliport" and own["closed"]:          # ein eingezeichneter Landepunkt darin zählt
        own = next((s for s in pads if s["tags"]["aeroway"] == "helipad" and point_in_ring(centroid(s["pts"]), own["pts"])), own)
    size = min(40.0, max(12.0, math.sqrt(_area(own["pts"])))) if own["closed"] else 22.0
    cx, cy = fr.ring([centroid(own["pts"])])[0]

    def put(name: str, u: float, v: float, l: float, w: float, h: float, z: float, colour: str, **more) -> None:
        kit.add(name, {"shape": "box", "l": round(l, 2), "w": round(w, 2), "x": round(cx + u, 2), "y": round(cy + v, 2)}, h, z,
                wall=("farbe", colour), roof=("farbe", colour), **more)

    put("Heliportplatte", 0, 0, size, size, .3, 0, "#6f7275")
    for u in (-size * .16, size * .16):
        put("H-Balken", u, 0, size * .09, size * .5, .05, .3, "#f2f2f0")
    put("H-Balken", 0, 0, size * .23, size * .09, .05, .3, "#f2f2f0")
    edge = size / 2 + 2
    put("Windsackmast", edge, edge, .25, .25, 6, 0, "#b8bdc0")
    put("Windsack", edge + 1.3, edge, 2.4, .7, .7, 5.2, "#e8792b", top=.6)
    notes = ["Platte mit H und Windsack" + ("" if own["closed"] else ", Größe geschätzt"), "Nur ein Bauwerk, kein Startplatz für Hubschrauber"]
    if own["tags"].get("location") == "roof" or own["tags"].get("level") not in (None, "0"):
        notes.append("Liegt laut Karte auf einem Gebäude, steht hier am Boden")
    return _recipe(e, fr, kit, "generic"), notes


def attraction(e: dict, near: list[dict]) -> tuple[dict, list[str]]:
    """Burgen, Schlösser, Denkmäler: die Gebäudeumrisse selbst oder innerhalb ihres Geländes, hochgezogen."""
    fr, kit = Frame(e["lon"], e["lat"]), Kit()
    built = [s for s in near if s["closed"] and (s["tags"].get("building", "no") != "no" or s["tags"].get("building:part", "no") != "no")]
    area = next((s for s in near if s["osm"] == e.get("osm") and s["closed"]), None)
    chosen = [s for s in built if area and (s is area or point_in_ring(centroid(s["pts"]), area["pts"]))]
    if not chosen:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keinen Gebäudeumriss.")
    usual = 12.0 if area["tags"].get("historic") == "castle" or area["tags"].get("building") in ("castle", "palace") else 9.0
    chosen.sort(key=lambda s: -_area(s["pts"]) * _height(s["tags"], usual)[0])
    guess = 0
    for s in chosen[:MAX_PARTS]:
        h, known = _height(s["tags"], usual)
        guess += not known
        shape = shape_of(fr.ring(s["pts"]))
        if not shape:
            continue
        rise = min(6.0, shape["w"] * .4, h * .3) if shape["shape"] == "box" and area["tags"].get("historic") != "monument" else 0
        kit.add(s["tags"].get("name") or "Gebäude", shape, h - rise, wall=("ziegel", "#a89a86") if usual > 9 else ("putz", "#d5cfc0"),
                roof=("dachziegel", "#6e4438") if rise else ("pappe", "#77787a"), kind="gable" if rise else "flat", rise=rise or 1.5,
                items=window_rows() if h - rise >= 5 else None)
    if not kit.bodies:
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt hier keinen Gebäudeumriss.")
    dropped = len(chosen) - len(kit.bodies)
    return _recipe(e, fr, kit, "generic"), [f"{len(kit.bodies)} Bauteil{'e' if len(kit.bodies) != 1 else ''} nach OpenStreetMap",
                                            *([f"{guess} Höhen geschätzt"] if guess else []),
                                            *([f"{dropped} weitere Bauten fehlen, die auffälligsten haben Vorrang"] if dropped else [])]


# ------------------------------------------------------------------ Vorlage aus einer fertigen Landmarke

FINISH = {"glass": "glas", "windows": "putz", "brick": "ziegel", "brickwindows": "ziegel", "metal": "trapez", "plates": "trapez", "concrete": "beton", "plain": "farbe"}


def convert(e: dict) -> tuple[dict, list[str]]:
    """Fertige Landmarke als bearbeitbare Vorlage. Einfache Formen bleiben genau, Fachwerk und Sonderformen werden vereinfacht."""
    fr, kit, p = Frame(e["lon"], e["lat"], float(e.get("heading") or 0)), Kit(), e.get("params") or {}
    if e["model"] == "osm_parts":
        for q in sorted(p["parts"], key=lambda q: -(q["h"] - q["min"]) * _area_l([tuple(v) for v in q["ring"]]))[:photomodel.MAX_BODIES]:
            rise = q["roof_h"] if q["roof"] in ("gabled", "pyramidal", "hipped", "skillion", "cone", "dome", "round") else 0
            pts, mat = [(v[0], -v[1]) for v in q["ring"]], FINISH.get(q["kind"], "beton")
            pointed = q["roof"] in ("pyramidal", "cone", "dome", "hipped") and rise
            sh = shape_of(pts)
            if not sh:
                continue
            gable = rise and not pointed and sh["shape"] == "box"
            low = q["h"] - (rise if gable or pointed else 0)
            kit.add("Bauteil", sh, max(.1, low - q["min"]), q["min"], wall=(mat, q["color"]), roof=("dachziegel" if gable else "pappe", q["roof_color"]),
                    kind="gable" if gable else "flat", rise=rise or 1.5, items=window_rows() if q["kind"] in ("windows", "brickwindows") else None)
            if pointed and len(kit.bodies) < photomodel.MAX_BODIES:
                kit.add("Dachspitze", dict(sh), rise, low, wall=("farbe", q["roof_color"]), roof=("farbe", q["roof_color"]), top=.03 if q["roof"] != "hipped" else .4)
        return _recipe(e, fr, kit, "generic"), ["Aus den Bauteilen von OpenStreetMap übernommen"]
    if e["model"] == "tower":
        (cx, cz), pr = p.get("center", (0, 0)), p["profile"]
        def seg(r0: float, r1: float, z0: float, z1: float, mat: str, col: str) -> None:
            if z1 - z0 > .02:
                kit.add("Schaft", {"shape": "ngon", "n": 24, "d": round(2 * r0, 2), "x": cx, "y": -cz}, z1 - z0, z0, wall=(mat, col), roof=(mat, col), top=round(max(.02, r1 / r0), 3))
        for (r0, z0, *_), (r1, z1, mat, col) in zip(pr, pr[1:]):
            seg(max(.05, r0), r1, z0, z1, FINISH.get(mat, "beton"), col)
        for z0, z1, r, col in p.get("mast") or []:
            seg(r, r, z0, z1, "farbe", col)
        return _recipe(e, fr, kit, "tower"), ["Form der Vorlage übernommen"]
    mesh = landmarks.build_mesh(e).json("")
    pos = mesh["pos"] if "pos" in mesh else [v for part in mesh["parts"] for v in part["pos"]]
    pts = [(pos[i], -pos[i + 2], pos[i + 1]) for i in range(0, len(pos), 3)]
    top = max(q[2] for q in pts)
    for i in range(6):                          # Scheiben: Breite und Tiefe je Höhenband
        z0, z1 = top * i / 6, top * (i + 1) / 6
        band = [q for q in pts if z0 - top / 12 <= q[2] <= z1 + top / 12]
        if len(band) < 3:
            continue
        xs, ys = [q[0] for q in band], [q[1] for q in band]
        kit.add(f"Teil {i + 1}", {"shape": "box", "l": round(max(.5, max(xs) - min(xs)), 2), "w": round(max(.5, max(ys) - min(ys)), 2),
                                   "x": round((max(xs) + min(xs)) / 2, 2), "y": round((max(ys) + min(ys)) / 2, 2)}, z1 - z0, z0, wall=("farbe", "#b3ada2"), roof=("farbe", "#8c8c88"))
    return _recipe(e, fr, kit, "generic"), ["Diese Sonderform lässt sich im Baukasten nur vereinfacht als gestapelte Quader öffnen"]


def _recipe(e: dict, fr: Frame, kit: Kit, category: str) -> dict:
    return photomodel.check({"version": 1, "name": e["name"], "category": category, "photos": [], "bodies": kit.bodies[:photomodel.MAX_BODIES], "site": fr.site(),
                             "replaces": [], "landmark": e["id"]})


MAKERS = {"lock": lock, "stadium": stadium, "industry": works, "power": works, "harbour": lambda e, near: works(e, near, True),
          "church": church, "heliport": heliport, "attraction": attraction}


def design(e: dict, cache: Path) -> tuple[dict, list[str]]:
    """Vorlage und Hinweise zu einer Landmarke; Anlagen werden aus der Karte aufgebaut, alles andere umgewandelt."""
    if e.get("kind") in MAKERS:
        return MAKERS[e["kind"]](e, _near(e, cache, min(RADIUS[e["kind"]], max(200.0, float(e.get("reach") or 0) + 60))))
    return convert(e)


# ------------------------------------------------------------------ Farben aus Fotos

def palette(paths: Iterable[Path]) -> dict[str, str] | None:
    """Häufigste Bauwerksfarben in der Mitte der Fotos: wall (hell) und accent (dunkel). Himmel, Grün und Wasser zählen nicht."""
    seen: Counter[tuple[int, int, int]] = Counter()
    for p in paths:
        try:
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
        except (OSError, ValueError):
            continue
        w, h = im.size
        im = im.crop((w // 6, h // 4, w - w // 6, h - h // 5)).resize((96, 64), Image.Resampling.BOX)
        for r, g, b in im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata():
            lo, hi = min(r, g, b), max(r, g, b)
            if hi < 40 or lo > 238 or (b >= r + 8 and b >= g) or (g > r + 6 and g > b + 6):
                continue
            seen[(r // 24, g // 24, b // 24)] += 1
    if sum(seen.values()) < 400:
        return None
    common = [tuple(min(255, v * 24 + 12) for v in c) for c, _ in seen.most_common(8)]
    light = next((c for c in common if sum(c) > 380), None)
    dark = next((c for c in common if 150 < sum(c) <= 380), None)
    out = {k: "#%02x%02x%02x" % c for k, c in (("wall", light), ("accent", dark)) if c}
    return out or None


PLAIN = ("Wasser", "Spielfeld", "Kran", "Tor ", "Glas", "Tank", "Mast", "Kammer", "Rang", "H-Balken", "Heliportplatte", "Windsack")


def recolor(recipe: dict, tones: dict[str, str]) -> int:
    """Wandfarben der Vorlage an die Fotos angleichen; Wasser, Wiese, Stahl und Flächen mit Foto bleiben."""
    n = 0
    for b in recipe["bodies"]:
        if any(w in b.get("name", "") for w in ("Wasser", "Spielfeld", "Kran", "Tor ", "Glas")):
            continue
        for key, spec in b["faces"].items():
            if key.startswith("w") and not any(i.get("type") == "photo" for i in spec.get("items") or []):
                tone = tones.get("accent" if spec.get("mat") in ("ziegel", "trapez") else "wall")
                if tone:
                    spec["color"] = tone
                    n += 1
    return n
