"""Rollfeld für die 3D-Vorschau: Markierungslinien, Befeuerung, Schilder, Windsack und Leuchtfeuer in Metern."""

from __future__ import annotations

import math
import re
from typing import Any

from .aptdat import Airport
from .geo import meters_per_degree
from .layout import (APPROACH_LIGHTS, BEACON_TYPES, EDGE_LIGHTS, LIGHT_TYPES, LINE_LIGHTS, LINE_TYPES, SIGN_SIZES, SIGN_TYPES,
                     _bezier, _elements, _f, _line_attrs, edited_rows, length_m)

WHITE, AMBER, RED, GREEN, BLUE = "#fff6dc", "#ffb52e", "#ff3b30", "#3ddc6a", "#4d7dff"

# Lichterketten: (Abstand in m, Farben der Reihe nach). Die apt.dat nennt keinen Abstand, die Werte sind geschätzt.
CHAIN_LIGHTS = {101: (15, [GREEN]), 102: (20, [BLUE]), 103: (3, [AMBER]), 104: (3, [AMBER]), 105: (15, [GREEN, AMBER]),
                106: (20, [RED]), 107: (15, [GREEN]), 108: (15, [GREEN, AMBER])}
_ARROWS = {"^u": "↑", "^d": "↓", "^l": "←", "^r": "→", "^lu": "↖", "^ru": "↗", "^ld": "↙", "^rd": "↘"}
_WORDS = {"no-entry": "⊖", "critical": "ILS", "safety": "▤", "hazard": "▨", "comma": ",", "r1": "I", "r2": "II", "r3": "III", "|": "|", "_": " ", "*": "·"}


def sign_faces(text: str) -> dict[str, list[dict[str, str]]]:
    """Schildtext der apt.dat in Felder zerlegen: {"front": [{"s": Art, "t": Text}], "back": [...]}.
    Arten: Y Richtung, R Gebot, L Standort, B Entfernung."""
    faces: dict[str, list[dict[str, str]]] = {"front": [], "back": []}
    side, style = "front", "Y"

    def add(t: str) -> None:
        face = faces[side]
        if face and face[-1]["s"] == style:
            face[-1]["t"] += t
        elif t.strip():
            face.append({"s": style, "t": t})

    for part in re.findall(r"\{[^}]*\}|[^{}]+", text):
        if not part.startswith("{"):
            add(part.replace("_", " "))
            continue
        for word in part[1:-1].split(","):
            w = word.strip()
            if w == "@@":
                side, style = "back", "Y"
            elif re.fullmatch(r"@[YRLB]", w):
                style = w[1]
            else:
                add(_ARROWS.get(w) or _WORDS.get(w) or ("" if w.startswith("@") else w))
    return faces


def _along(pts: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    """Punkte im Abstand step entlang eines Linienzugs, der erste am Anfang."""
    out, rest = [], 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        d = math.hypot(x1 - x0, y1 - y0)
        while rest <= d and d:
            out.append((x0 + (x1 - x0) * rest / d, y0 + (y1 - y0) * rest / d))
            rest += step
        rest -= d
    return out


class _Local:
    """Grad in Meter: x nach Osten, z nach Süden."""

    def __init__(self, origin: tuple[float, float]) -> None:
        self.lon, self.lat = origin
        self.mx, self.my = meters_per_degree(origin[1])

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        return (lon - self.lon) * self.mx, -(lat - self.lat) * self.my


def _chain(el: list[tuple[int, str]], at: _Local) -> list[dict[str, Any]]:
    """Linienzug mit gleicher Markierung und gleichem Licht je Stück: [{"t": Linienart, "l": Lichter, "p": [(x, z)]}]."""
    out: list[dict[str, Any]] = []
    ring: list[dict[str, Any]] = []

    def close(closed: bool) -> None:
        n = len(ring)
        for i in range(n if closed else n - 1):
            a, b = ring[i], ring[(i + 1) % n]
            back = (2 * b["p"][0] - b["c"][0], 2 * b["p"][1] - b["c"][1]) if b["c"] else None
            pts = [b["p"]] if not a["c"] and not back else _bezier(a["p"], a["c"], back, b["p"])
            if out and out[-1].get("ring") is ring and (out[-1]["t"], out[-1]["l"]) == (a["t"], a["l"]):
                out[-1]["p"] += pts
            else:
                out.append({"t": a["t"], "l": a["l"], "p": [a["p"], *pts], "ring": ring})

    for _, line in el[1:]:
        tok = line.split()
        curved = tok[0] in ("112", "114", "116")
        attrs = _line_attrs(tok, 5 if curved else 3)
        ring.append({"p": at(_f(tok, 2), _f(tok, 1)), "c": at(_f(tok, 4), _f(tok, 3)) if curved else None,
                     "t": next((a for a in attrs if 0 < a < 100), 0), "l": next((a for a in attrs if 101 <= a <= 108), 0)})
        if tok[0] in ("113", "114", "115", "116"):
            close(tok[0] in ("113", "114"))
            ring = []
    return [{k: v for k, v in s.items() if k != "ring"} for s in out if s["t"] or s["l"]]


def _approach(kind: int, width: float) -> list[tuple[float, float, str]]:
    """Anflugbefeuerung vereinfacht: (Abstand vor der Schwelle, seitlicher Versatz, Farbe)."""
    out: list[tuple[float, float, str]] = []

    def bars(step: int, end: int, half: float, start: int = 0) -> None:
        for d in range(start or step, end + 1, step):
            out.extend((d, half * k / 2, WHITE) for k in range(-2, 3))

    def cross(d: float, half: float) -> None:
        out.extend((d, s * x, WHITE) for x in range(3, int(half) + 1, 3) for s in (-1, 1))

    if kind in (1, 2):
        bars(30, 900, 2)
        cross(300, 15)
        if kind == 2:
            out.extend((d, s * (width / 2 - 4 + x), RED) for d in range(30, 271, 30) for x in (0, 1.5, 3) for s in (-1, 1))
    elif kind in (3, 4):
        bars(30, 900, 1.2)
        for i, d in enumerate(range(150, 751, 150)):
            cross(d, 12 + i * 3.5)
        if kind == 4:
            out.extend((d, s * (9 + x), RED) for d in range(30, 271, 30) for x in (0, 1.5, 3) for s in (-1, 1))
    elif kind == 7:
        bars(30, 450, 2)
        cross(300, 15)
    elif kind in (5, 6, 8, 9, 10):
        bars(60, 420, 2)
        cross(300, 10)
    elif kind == 11:
        out.extend((d, 0, WHITE) for d in range(90, 451, 90))
        out.extend((0, s * (width / 2 + 12), WHITE) for s in (-1, 1))
    if kind in (5, 8, 12):
        out.extend((d, 0, WHITE) for d in range(480, 721, 60))
    return out


def _runway(tok: list[str], idx: int, at: _Local) -> tuple[dict, list[dict], list[dict]]:
    """Runway-Zeile: (Beschreibung, Lichter, weiße Markierungen als Rechtecke)."""
    width = _f(tok, 1)
    ends = [(_f(tok, o + 1), _f(tok, o + 2)) for o in (8, 17)]
    length = length_m(*ends[0], *ends[1])
    (ax, az), (bx, bz) = at(ends[0][1], ends[0][0]), at(ends[1][1], ends[1][0])
    ux, uz = ((bx - ax) / length, (bz - az) / length) if length else (0.0, 0.0)
    name = f"{tok[8]}/{tok[17]}"

    def pt(d: float, side: float) -> list[float]:
        """d Meter vom ersten Ende, side Meter nach rechts."""
        return [round(ax + ux * d - uz * side, 2), round(az + uz * d + ux * side, 2)]

    shown: dict[str, dict] = {}

    def light(key: str, label: str, d: float, side: float, colour: str) -> None:
        s = shown.setdefault(key, {"id": key, "kind": "runway", "runway": idx, "name": label, "p": [], "c": []})
        s["p"] += [*pt(d, side), 0.4]
        s["c"].append(colour)

    edge, centre = int(_f(tok, 6)), int(_f(tok, 5))
    if edge:
        n = max(1, round(length / 60))
        label = f"Runway {name}: Randbefeuerung {EDGE_LIGHTS.get(edge, edge)}"
        for i in range(n + 1):
            for s in (-1, 1):
                light(f"rwy:{idx}:edge", label, length * i / n, s * (width / 2 + 1.5), WHITE)
        count = max(6, int(width / 3))
        for i in range(count + 1):
            for d, colour in ((-1, GREEN), (length + 1, GREEN)):
                light(f"rwy:{idx}:edge", label, d, width * (i / count - .5), colour)
    if centre:
        for i in range(1, int(length // 15)):
            light(f"rwy:{idx}:edge", f"Runway {name}: Mittellinie", i * 15, 0, WHITE)
    paint: list[dict] = []

    def bar(d0: float, d1: float, side: float, w: float) -> None:
        paint.append({"p": [pt(d0, side - w / 2), pt(d1, side - w / 2), pt(d1, side + w / 2), pt(d0, side + w / 2)]})

    marks = [int(_f(tok, o + 5)) for o in (8, 17)]
    shift = [_f(tok, o + 3) for o in (8, 17)]
    for e, off in enumerate((8, 17)):
        def d_of(x: float, e: int = e) -> float:
            """x Meter hinter der Schwelle dieses Endes."""
            return shift[e] + x if e == 0 else length - shift[e] - x
        label = f"Runway {tok[off]}: "
        kind = int(_f(tok, off + 6))
        for x, side, colour in _approach(kind, width):
            light(f"rwy:{idx}:app{e}", label + f"Anflugbefeuerung {APPROACH_LIGHTS.get(kind, kind)}", d_of(-x), side, colour)
        if int(_f(tok, off + 8)):
            for s in (-1, 1):
                light(f"rwy:{idx}:app{e}", label + "REIL", d_of(0), s * (width / 2 + 12), WHITE)
        if int(_f(tok, off + 7)):
            for x in range(30, int(min(900, length / 2)) + 1, 30):
                for s in (-1, 1):
                    for k in (0, 1.5, 3):
                        light(f"rwy:{idx}:app{e}", label + "Aufsetzzone", d_of(x), s * (9 + k), WHITE)
        if marks[e] and width >= 10:
            count = max(2, int(width / 3.8) // 2)                    # Schwellenbalken je Seite
            for i in range(count):
                for s in (-1, 1):
                    bar(d_of(6), d_of(36), s * (1.8 + i * 3.6), 1.8)
            if marks[e] in (3, 5, 7) and length > 1200:
                for s in (-1, 1):
                    bar(d_of(300), d_of(345), s * (width / 2 * .55), 6)
    if any(marks) and int(_f(tok, 2)) not in (3, 4, 5, 12, 13):
        d = 60.0 + shift[0]
        while d + 30 < length - 60 - shift[1]:
            bar(d, d + 30, 0, .9)
            d += 50
    info = {"index": idx, "name": name, "edge_lights": edge, "centre_lights": centre, "length": round(length),
            "ends": [{"number": tok[o], "approach_lights": int(_f(tok, o + 6)), "tdz": int(_f(tok, o + 7)),
                      "reil": int(_f(tok, o + 8))} for o in (8, 17)]}
    return info, list(shown.values()), paint


def field(airport: Airport, edits: dict[str, Any] | None, origin: tuple[float, float]) -> dict[str, Any]:
    """Alles auf und neben den Rollwegen nach allen Bearbeitungen. origin: (lon, lat).

    lines: Linien und Flächenränder, lights: Lichter mit Farbe, signs: Schilder, points: PAPI, Windsack, Leuchtfeuer.
    "id" ist die Zeilennummer der apt.dat (negativ: selbst gesetzt), damit die Oberfläche das Element ändern kann."""
    at = _Local(origin)
    out: dict[str, Any] = {"lines": [], "lights": [], "signs": [], "points": [], "paint": [], "runways": []}
    for code, el in _elements(edited_rows(airport, edits)):
        ref, line = el[0]
        tok = line.split()
        if code in ("110", "120"):
            segs = _chain(el, at)
            if not segs:
                continue
            types, lit = sorted({s["t"] for s in segs if s["t"]}), sorted({s["l"] for s in segs if s["l"]})
            own = " ".join(tok[4:] if code == "110" else tok[1:])
            out["lines"].append({"id": ref, "edge": code == "110", "name": own, "types": types, "lights": lit,
                                 "segs": [{"t": s["t"], "p": [round(v, 2) for q in s["p"] for v in q]} for s in segs]})
            lamps: dict[str, Any] = {"id": ref, "kind": "line", "p": [], "c": [], "name": ", ".join(LINE_LIGHTS[x] for x in lit)}
            for s in segs:
                if s["l"]:
                    step, colours = CHAIN_LIGHTS[s["l"]]
                    for i, (x, z) in enumerate(_along(s["p"], step)):
                        lamps["p"] += [round(x, 2), round(z, 2), .25]
                        lamps["c"].append(colours[i % len(colours)])
            if lamps["c"]:
                out["lights"].append(lamps)
        elif code == "100" and len(tok) >= 26:
            info, lights, paint = _runway(tok, len(out["runways"]), at)
            out["runways"].append(info)
            out["lights"] += lights
            out["paint"] += paint
        elif code == "20" and len(tok) >= 7:
            x, z = at(_f(tok, 2), _f(tok, 1))
            text = "".join(tok[6:])
            out["signs"].append({"id": ref, "x": round(x, 2), "z": round(z, 2), "heading": _f(tok, 3), "size": int(_f(tok, 5, 2)),
                                 "text": text, **sign_faces(text)})
        elif code in ("18", "19", "21") and len(tok) >= 4:
            x, z = at(_f(tok, 2), _f(tok, 1))
            kind = {"18": "beacon", "19": "windsock", "21": "light"}[code]
            p: dict[str, Any] = {"id": ref, "kind": kind, "x": round(x, 2), "z": round(z, 2), "type": int(_f(tok, 3))}
            if code == "21":
                p.update(heading=_f(tok, 4), angle=_f(tok, 5, 3), runway=tok[6] if len(tok) > 6 else "",
                         name=LIGHT_TYPES.get(p["type"], "Licht"))
            else:
                p["name"] = "Windsack" if code == "19" else f"Leuchtfeuer: {BEACON_TYPES.get(p['type'], '?')}"
            if not (code == "18" and p["type"] == 0):
                out["points"].append(p)
    out["options"] = {"line_types": LINE_TYPES, "line_lights": LINE_LIGHTS, "sign_sizes": SIGN_SIZES, "sign_types": SIGN_TYPES,
                      "light_types": LIGHT_TYPES, "beacon_types": BEACON_TYPES, "edge_lights": EDGE_LIGHTS,
                      "approach_lights": APPROACH_LIGHTS}
    return out
