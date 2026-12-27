"""Airport-Layout aus apt.dat als GeoJSON für die Karte, plus Bearbeitung von Beleuchtung und Punkten."""

from __future__ import annotations

import copy
import math
from typing import Any

from .aptdat import Airport
from .geo import meters_per_degree

SURFACES = {1: "Asphalt", 2: "Beton", 3: "Gras", 4: "Schotter", 5: "Kies", 12: "Seegrund", 13: "Wasser",
            14: "Schnee/Eis", 15: "Transparent"}


def surface_name(code: int) -> str:
    """Belag; X-Plane 12 kennt zusätzlich viele Asphalt- (20–38) und Betonvarianten (50–57)."""
    return "Asphalt" if 20 <= code <= 38 else "Beton" if 50 <= code <= 57 else SURFACES.get(code, "?")


EDGE_LIGHTS = {0: "keine", 1: "LIRL (niedrig)", 2: "MIRL (mittel)", 3: "HIRL (hoch)"}
APPROACH_LIGHTS = {0: "keine", 1: "ALSF-I", 2: "ALSF-II", 3: "Calvert", 4: "Calvert ILS Cat II/III", 5: "SSALR",
                   6: "SSALF", 7: "SALS", 8: "MALSR", 9: "MALSF", 10: "MALS", 11: "ODALS", 12: "RAIL"}
REIL = {0: "keine", 1: "omnidirektional", 2: "unidirektional"}
LIGHT_TYPES = {1: "VASI", 2: "PAPI-4L", 3: "PAPI-4R", 4: "Space-Shuttle-PAPI", 5: "VASI dreifarbig",
               6: "Runway Guard (Wig-Wag)", 7: "APAPI links", 8: "APAPI rechts"}
BEACON_TYPES = {0: "keine", 1: "Ziviler Flughafen (weiß-grün)", 2: "Wasserflugplatz", 3: "Heliport",
                4: "Militär"}
POINT_CODES = {"18": "beacon", "19": "windsock", "21": "light", "14": "viewpoint"}

# Markierungen und Lichterketten (apt.dat 12.00, „Line Type Code“); 51 bis 59 sind 1 bis 9 mit schwarzem Rand
LINE_TYPES = {0: "keine", 1: "Rollweg-Mittellinie", 2: "Gelb gestrichelt", 3: "Rollwegrand, doppelt gelb",
              4: "Haltelinie vor der Runway", 5: "Andere Haltelinie", 6: "ILS-Haltelinie",
              7: "Mittellinie im Runway-Schutzbereich", 8: "Warteschlange", 9: "Warteschlange, doppelt",
              20: "Weiß durchgezogen", 21: "Weiß kariert", 22: "Weiß gestrichelt"}
LINE_TYPES.update({k + 50: LINE_TYPES[k] + ", schwarzer Rand" for k in range(1, 10)})
LINE_LIGHTS = {0: "keine", 101: "Mittellinie grün", 102: "Rand blau", 103: "Haltelinie gelb",
               104: "Runway-Haltelinie gelb, pulsierend", 105: "Mittellinie grün und gelb", 106: "Rand rot",
               107: "Abrollweg grün", 108: "Abrollweg grün und gelb"}
# Vorlagen für neue Schilder {Text der apt.dat: Bezeichnung}. Buchstaben und Zahlen passt der Nutzer danach an.
SIGN_TYPES = {
    "{@L}A": "Standort: Rollweg A", "{@Y}{^l}B": "Richtung: B nach links", "{@Y}B{^r}": "Richtung: B nach rechts",
    "{@L}A{@Y}{^l}B{^r}": "Standort A mit Richtung B", "{@L}A{@R}06-24": "Standort A mit Halt vor der Runway",
    "{@R}06-24": "Halt: Runway 06-24", "{@R}06CAT{r1}": "Halt: CAT I", "{@R}06CAT{r2}": "Halt: CAT II", "{@R}06CAT{r3}": "Halt: CAT III",
    "{@R}06CAT{r2}/{r3}": "Halt: CAT II/III", "{@R}{no-entry}": "Einfahrt verboten", "{@Y}{critical}": "Grenze der ILS-Schutzzone",
    "{@Y}{safety}": "Grenze der Runway-Schutzzone", "{@Y}{hazard}": "Ende des Rollwegs", "{@B}3": "Entfernung zum Runway-Ende (in 1000 Fuß)"}
SIGN_SIZES = {1: "klein", 2: "mittel", 3: "groß", 4: "Entfernungsschild groß", 5: "Entfernungsschild klein"}

NODES = ("111", "112", "113", "114", "115", "116")
CHAINS = ("110", "120", "130")
# Was sich aus der apt.dat einer anderen Szenerie übernehmen lässt: Zeilencodes je Gruppe
TAKE = {"lines": ("120",), "signs": ("20",), "lights": ("18", "19", "21")}
TAKEN = 1_000_000                       # Zeilennummern übernommener Zeilen beginnen hier, dahinter bleibt Platz für die eigenen

# Spaltenindex der Felder in einer 100er-Zeile (Land-Runway)
RWY_FIELDS = {"width": 1, "surface": 2, "centre_lights": 5, "edge_lights": 6}
RWY_END_FIELDS = {"number": 0, "lat": 1, "lon": 2, "displaced": 3, "overrun": 4, "markings": 5,
                  "approach_lights": 6, "tdz": 7, "reil": 8}
END_OFFSETS = (8, 17)


def _f(tok: list[str], i: int, default: float = 0.0) -> float:
    try:
        return float(tok[i])
    except (IndexError, ValueError):
        return default


def _offset(lat: float, lon: float, east_m: float, north_m: float) -> tuple[float, float]:
    mx, my = meters_per_degree(lat)
    return lat + north_m / my, lon + east_m / mx


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mx, my = meters_per_degree((lat1 + lat2) / 2)
    return math.degrees(math.atan2((lon2 - lon1) * mx, (lat2 - lat1) * my)) % 360


def length_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mx, my = meters_per_degree((lat1 + lat2) / 2)
    return math.hypot((lon2 - lon1) * mx, (lat2 - lat1) * my)


def runway_polygon(lat1: float, lon1: float, lat2: float, lon2: float, width: float) -> list[list[float]]:
    h = math.radians(bearing_deg(lat1, lon1, lat2, lon2))
    px, py = math.cos(h) * width / 2, -math.sin(h) * width / 2  # Querrichtung (Ost, Nord)
    a = _offset(lat1, lon1, px, py)
    b = _offset(lat2, lon2, px, py)
    c = _offset(lat2, lon2, -px, -py)
    d = _offset(lat1, lon1, -px, -py)
    return [[p[1], p[0]] for p in (a, b, c, d, a)]


def _bezier(p0, c0, c1, p1, steps: int = 8) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        if c0 is not None and c1 is not None:
            x = (1 - t) ** 3 * p0[0] + 3 * (1 - t) ** 2 * t * c0[0] + 3 * (1 - t) * t * t * c1[0] + t**3 * p1[0]
            y = (1 - t) ** 3 * p0[1] + 3 * (1 - t) ** 2 * t * c0[1] + 3 * (1 - t) * t * t * c1[1] + t**3 * p1[1]
        else:
            c = c0 if c0 is not None else c1
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1]
        pts.append((x, y))
    return pts


def _chain_to_coords(nodes: list[dict], closed: bool) -> list[list[float]]:
    """nodes: {'p': (lon,lat), 'c': (lon,lat)|None}. Liefert [lon,lat]-Liste mit gesampelten Bezierkurven."""
    if not nodes:
        return []
    out = [nodes[0]["p"]]
    n = len(nodes)
    rng = range(n if closed else n - 1)
    for i in rng:
        a, b = nodes[i], nodes[(i + 1) % n]
        c0 = a["c"]
        c1 = (2 * b["p"][0] - b["c"][0], 2 * b["p"][1] - b["c"][1]) if b["c"] is not None else None
        if c0 is None and c1 is None:
            out.append(b["p"])
        else:
            out.extend(_bezier(a["p"], c0, c1, b["p"]))
    return [[x, y] for x, y in out]


def _line_attrs(tok: list[str], start: int) -> list[int]:
    out = []
    for t in tok[start:]:
        try:
            out.append(int(t))
        except ValueError:
            pass
    return out


def _elements(rows: list[tuple[int, str]]) -> list[tuple[str, list[tuple[int, str]]]]:
    """Zeilen zu Elementen zusammenfassen: (Zeilencode, Zeilen). Knoten gehören zur Linie oder Fläche davor."""
    out: list[tuple[str, list[tuple[int, str]]]] = []
    for ref, line in rows:
        code = (line.split(None, 1) or [""])[0]
        if code in NODES and out and out[-1][0] in CHAINS:
            out[-1][1].append((ref, line))
        else:
            out.append((code, [(ref, line)]))
    return out


def _insert(rows: list[tuple[int, str]], new: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Neue Zeilen vor dem Rollwegnetz und den Startpositionen einsetzen, sonst am Ende."""
    at = next((i for i, (_, l) in enumerate(rows) if l.split()[:1] in (["1200"], ["1201"], ["1300"])), len(rows))
    return rows[:at] + new + rows[at:]


def base_rows(airport: Airport, edits: dict[str, Any] | None = None) -> list[tuple[int, str]]:
    """(Zeilennummer, Zeile) des Layouts. Aus einer anderen Szenerie übernommene Gruppen ersetzen die eigenen."""
    rows = list(enumerate(airport.lines))
    taken = (edits or {}).get("taken") or {}
    if not taken.get("rows"):
        return rows
    gone = {c for k in taken.get("kinds") or [] for c in TAKE.get(k, ())}
    rows = [r for code, el in _elements(rows) if code not in gone for r in el]
    return _insert(rows, [(TAKEN + i, l) for i, l in enumerate(taken["rows"])])


def take_rows(source: Airport, kinds: list[str]) -> dict[str, Any]:
    """Gewählte Gruppen aus der apt.dat einer anderen Szenerie: {"kinds", "rows", "counts"}. Leere Gruppen fehlen."""
    rows: list[str] = []
    counts: dict[str, int] = {}
    els = _elements(list(enumerate(source.lines)))
    for kind in TAKE:
        found = [el for code, el in els if code in TAKE[kind]] if kind in kinds else []
        if found:
            counts[kind] = len(found)
            rows += [line for el in found for _, line in el]
    return {"kinds": list(counts), "rows": rows, "counts": counts}


def runway_lighting(target: Airport, source: Airport) -> dict[str, dict[str, int]]:
    """Befeuerung gleichnamiger Runways von source, als Bearbeitung für target."""
    theirs = {}
    for rw in parse_layout(source)["runways"]:
        for i, end in enumerate(rw["ends"]):
            theirs[end["number"]] = (rw, i)
    out = {}
    for rw in parse_layout(target)["runways"]:
        change: dict[str, int] = {}
        for i, end in enumerate(rw["ends"]):
            if end["number"] in theirs:
                other, k = theirs[end["number"]]
                change.update(edge_lights=other["edge_lights"], centre_lights=other["centre_lights"])
                change.update({f"end{i}_{f}": other["ends"][k][f] for f in ("approach_lights", "tdz", "reil")})
        if change:
            out[str(rw["index"])] = change
    return out


def parse_layout(airport: Airport, edits: dict[str, Any] | None = None) -> dict[str, Any]:
    """Liefert {'features': GeoJSON-FeatureCollection, 'runways': [...], 'center': [lat, lon]}.
    Aus edits zählt nur, was aus einer anderen Szenerie übernommen ist; alles Übrige zeichnet die Oberfläche selbst."""
    feats: list[dict] = []
    runways: list[dict] = []
    nodes_1201: dict[str, tuple[float, float]] = {}
    pending_edges: list[tuple[str, str, str, str]] = []

    chain_kind: str | None = None
    chain_props: dict = {}
    rings: list[list[list[float]]] = []
    cur: list[dict] = []
    lights_on_chain = False
    codes: set[int] = set()

    def flush_chain():
        nonlocal chain_kind, rings, cur, chain_props, lights_on_chain, codes
        chain_props["types"] = sorted(c for c in codes if 0 < c < 100)
        chain_props["lights"] = sorted(c for c in codes if c > 100)
        if chain_kind and rings:
            if chain_kind == "pavement" or chain_kind == "boundary":
                feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": rings},
                              "properties": {**chain_props, "kind": chain_kind}})
            else:
                for r in rings:
                    feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": r},
                                  "properties": {**chain_props, "kind": chain_kind, "lit": lights_on_chain}})
        chain_kind, rings, cur, chain_props, lights_on_chain, codes = None, [], [], {}, False, set()

    rwy_idx = 0
    for line_no, line in base_rows(airport, edits):
        tok = line.split()
        if not tok:
            continue
        code = tok[0]
        if code in NODES and chain_kind:
            lat, lon = _f(tok, 1), _f(tok, 2)
            ctrl = (_f(tok, 4), _f(tok, 3)) if code in ("112", "114", "116") else None
            cur.append({"p": (lon, lat), "c": ctrl})
            attrs = _line_attrs(tok, 5 if ctrl else 3)
            if code not in ("115", "116"):
                codes.update(attrs)
            if any(101 <= a <= 108 for a in attrs):
                lights_on_chain = True
            if code in ("113", "114"):
                rings.append(_chain_to_coords(cur, closed=True))
                cur = []
            elif code in ("115", "116"):
                rings.append(_chain_to_coords(cur, closed=False))
                cur = []
            continue
        if chain_kind:
            flush_chain()
        if code == "100" and len(tok) >= 26:
            lat1, lon1, lat2, lon2 = _f(tok, 9), _f(tok, 10), _f(tok, 18), _f(tok, 19)
            width = _f(tok, 1)
            rw = {
                "index": rwy_idx, "line": line_no, "name": f"{tok[8]}/{tok[17]}",
                "width": width, "surface": int(_f(tok, 2)), "surface_name": surface_name(int(_f(tok, 2))),
                "length": round(length_m(lat1, lon1, lat2, lon2)),
                "centre_lights": int(_f(tok, 5)), "edge_lights": int(_f(tok, 6)),
                "ends": [],
            }
            for off in END_OFFSETS:
                rw["ends"].append({
                    "number": tok[off], "lat": _f(tok, off + 1), "lon": _f(tok, off + 2),
                    "approach_lights": int(_f(tok, off + 6)), "tdz": int(_f(tok, off + 7)), "reil": int(_f(tok, off + 8)),
                })
            runways.append(rw)
            feats.append({"type": "Feature", "geometry": {"type": "Polygon",
                          "coordinates": [runway_polygon(lat1, lon1, lat2, lon2, width)]},
                          "properties": {"kind": "runway", "name": rw["name"], "index": rwy_idx,
                                         "surface": rw["surface_name"]}})
            rwy_idx += 1
        elif code == "102" and len(tok) >= 7:
            lat, lon = _f(tok, 2), _f(tok, 3)
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                          "properties": {"kind": "helipad", "name": tok[1]}})
        elif code in ("110", "120", "130"):
            chain_kind = {"110": "pavement", "120": "line", "130": "boundary"}[code]
            name = " ".join(tok[4:]) if code == "110" else " ".join(tok[1:])
            chain_props = {"name": name, "line": line_no}
            if code == "110":
                chain_props["surface"] = surface_name(int(_f(tok, 1)))
        elif code == "1201" and len(tok) >= 5:
            nodes_1201[tok[4]] = (_f(tok, 2), _f(tok, 1))
        elif code == "1202" and len(tok) >= 5:
            pending_edges.append((tok[1], tok[2], tok[4], " ".join(tok[5:]) if len(tok) > 5 else ""))
        elif code == "20" and len(tok) >= 7:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [_f(tok, 2), _f(tok, 1)]},
                          "properties": {"kind": "sign", "text": " ".join(tok[6:]), "heading": _f(tok, 3),
                                         "size": int(_f(tok, 5, 2)), "line": line_no}})
        elif code in POINT_CODES and len(tok) >= 3:
            kind = POINT_CODES[code]
            props: dict[str, Any] = {"kind": kind, "line": line_no, "code": int(code)}
            if code == "21":
                props.update(light_type=int(_f(tok, 3)), heading=_f(tok, 4), angle=_f(tok, 5),
                             runway=tok[6] if len(tok) > 6 else "",
                             name=LIGHT_TYPES.get(int(_f(tok, 3)), "Licht"))
            elif code == "19":
                props.update(lit=int(_f(tok, 3)), name=" ".join(tok[4:]) or "Windsack")
            elif code == "18":
                props.update(beacon_type=int(_f(tok, 3)), name=BEACON_TYPES.get(int(_f(tok, 3)), "Beacon"))
            elif code == "14":
                props.update(name="Tower-Sicht " + " ".join(tok[5:]))
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [_f(tok, 2), _f(tok, 1)]},
                          "properties": props})
        elif code == "1300" and len(tok) >= 4:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [_f(tok, 2), _f(tok, 1)]},
                          "properties": {"kind": "start", "heading": _f(tok, 3), "name": " ".join(tok[6:]),
                                         "line": line_no}})
    if chain_kind:
        flush_chain()

    for a, b, kind, name in pending_edges:
        if a in nodes_1201 and b in nodes_1201:
            feats.append({"type": "Feature", "geometry": {"type": "LineString",
                          "coordinates": [list(nodes_1201[a]), list(nodes_1201[b])]},
                          "properties": {"kind": "taxi_edge", "name": name,
                                         "runway": kind.startswith("runway")}})
    lat, lon = airport.reference_point()
    return {"icao": airport.icao, "name": airport.name, "center": [lat, lon],
            "runways": runways, "features": {"type": "FeatureCollection", "features": feats},
            "options": {"edge_lights": EDGE_LIGHTS, "approach_lights": APPROACH_LIGHTS, "reil": REIL,
                        "light_types": LIGHT_TYPES, "beacon_types": BEACON_TYPES, "line_types": LINE_TYPES,
                        "line_lights": LINE_LIGHTS, "sign_sizes": SIGN_SIZES, "sign_types": SIGN_TYPES}}


# ---------------------------------------------------------------- Vorschläge und Änderungen

def suggest_lighting(airport: Airport) -> dict[str, Any]:
    """Schlägt fehlende Beleuchtung vor. Ergebnis hat dasselbe Format wie die Bearbeitungen (edits)."""
    layout = parse_layout(airport)
    feats = layout["features"]["features"]
    has = {k: any(f["properties"]["kind"] == k for f in feats) for k in ("windsock", "beacon")}
    papi_rwys = {f["properties"].get("runway") for f in feats if f["properties"]["kind"] == "light"}
    edits: dict[str, Any] = {"runways": {}, "points": [], "added": [], "notes": []}
    paved = [r for r in layout["runways"] if r["surface_name"] in ("Asphalt", "Beton")]
    for rw in paved:
        change = {}
        if rw["edge_lights"] == 0 and rw["length"] >= 800:
            change["edge_lights"] = 2
        if change:
            edits["runways"][str(rw["index"])] = change
            edits["notes"].append(f"Runway {rw['name']}: Randbefeuerung MIRL")
        for i, end in enumerate(rw["ends"]):
            if end["number"] in papi_rwys or rw["length"] < 800:
                continue
            other = rw["ends"][1 - i]
            hdg = bearing_deg(end["lat"], end["lon"], other["lat"], other["lon"])
            # PAPI links der Bahn, 300 m hinter der Schwelle, 15 m neben dem Rand
            h = math.radians(hdg)
            along = min(300.0, rw["length"] / 4)
            east = math.sin(h) * along - math.cos(h) * (rw["width"] / 2 + 15)
            north = math.cos(h) * along + math.sin(h) * (rw["width"] / 2 + 15)
            lat, lon = _offset(end["lat"], end["lon"], east, north)
            edits["added"].append({"code": 21, "lat": lat, "lon": lon, "light_type": 2, "heading": round(hdg, 2),
                                   "angle": 3.0, "runway": end["number"]})
            edits["notes"].append(f"PAPI-4L für Runway {end['number']}")
    if layout["runways"] and not has["windsock"]:
        rw = layout["runways"][0]
        a, b = rw["ends"]
        mlat, mlon = (a["lat"] + b["lat"]) / 2, (a["lon"] + b["lon"]) / 2
        h = math.radians(bearing_deg(a["lat"], a["lon"], b["lat"], b["lon"]))
        off = rw["width"] / 2 + 60
        lat, lon = _offset(mlat, mlon, -math.cos(h) * off, math.sin(h) * off)
        edits["added"].append({"code": 19, "lat": lat, "lon": lon, "lit": 1, "name": "Windsack"})
        edits["notes"].append("Windsack neben der Bahnmitte")
    if not has["beacon"] and paved:
        starts = [f for f in feats if f["properties"]["kind"] == "start"]
        if starts:
            lon, lat = starts[0]["geometry"]["coordinates"]
        else:
            lat, lon = layout["center"]
        edits["added"].append({"code": 18, "lat": lat, "lon": lon, "beacon_type": 1, "name": "Beacon"})
        edits["notes"].append("Flugplatz-Beacon am Vorfeld")
    return edits


def _fmt(v: float) -> str:
    return f"{v:.8f}"


def _sign_text(text: Any) -> str:
    """Schildtext für die apt.dat: eine Zeile ohne Leerzeichen, denn dort endet das Feld."""
    return "".join(str(text or "").split()) or "{@Y}?"


def _edit_runways(rows: list[tuple[int, str]], changes: dict[str, dict]) -> None:
    at = [i for i, (_, l) in enumerate(rows) if l.split()[:1] == ["100"]]
    for idx, change in changes.items():
        if int(idx) >= len(at):
            continue
        ref, line = rows[at[int(idx)]]
        tok = line.split()
        for key in ("centre_lights", "edge_lights"):
            if key in change:
                tok[RWY_FIELDS[key]] = str(int(change[key]))
        for e, off in enumerate(END_OFFSETS):
            for key in ("approach_lights", "tdz", "reil"):
                if f"end{e}_{key}" in change:
                    tok[off + RWY_END_FIELDS[key]] = str(int(change[f"end{e}_{key}"]))
        rows[at[int(idx)]] = ref, " ".join(tok)


def _edit_point(line: str, p: dict) -> str:
    """Verschobenes oder geändertes Licht, Schild, Windsack oder Leuchtfeuer."""
    tok = line.split()
    if "lat" in p and "lon" in p:
        tok[1], tok[2] = _fmt(p["lat"]), _fmt(p["lon"])
    fields = {"21": (("light_type", 3), ("heading", 4), ("angle", 5)), "20": (("heading", 3), ("size", 5)),
              "19": (("lit", 3),), "18": (("beacon_type", 3),)}.get(tok[0], ())
    for key, f in fields:
        if key in p and f < len(tok):
            tok[f] = str(p[key])
    if tok[0] == "20" and "text" in p:
        tok[6:] = [_sign_text(p["text"])]
    return " ".join(tok)


def _edit_chain(el: list[tuple[int, str]], change: dict) -> list[tuple[int, str]]:
    """Art, Lichter oder Lage einer Linie ändern. Entfernt wird nur eine Linie; eine Fläche verliert ihren Rand."""
    line = el[0][1].split(None, 1)[0] == "120"
    if change.get("deleted") and line:
        return []
    if change.get("deleted"):
        change = {"type": 0, "light": 0}
    dlat, dlon = change.get("move") or (0, 0)
    out = el[:1]
    for ref, text in el[1:]:
        tok = text.split()
        n = 5 if tok[0] in ("112", "114", "116") else 3
        if (dlat or dlon) and line:
            for i in range(1, n, 2):
                tok[i], tok[i + 1] = _fmt(_f(tok, i) + dlat), _fmt(_f(tok, i + 1) + dlon)
        attrs = _line_attrs(tok, n)
        if tok[0] not in ("115", "116"):
            for key, old in (("type", [a for a in attrs if a < 100]), ("light", [a for a in attrs if a > 100])):
                if change.get(key) is not None:
                    attrs = [a for a in attrs if a not in old] + ([int(change[key])] if int(change[key]) else [])
        out.append((ref, " ".join(tok[:n] + [str(a) for a in sorted(attrs)])))
    return out


def _new_rows(a: dict) -> list[str]:
    """apt.dat-Zeilen eines selbst gesetzten Elements."""
    c = int(a["code"])
    if c == 120:
        nodes = [q for q in a.get("nodes") or [] if len(q) == 2]
        if len(nodes) < 2:
            return []
        attrs = "".join(f" {int(a[k])}" for k in ("type", "light") if int(a.get(k) or 0))
        rows = [f"120 {a.get('name') or 'Linie'}"]
        for i, (lat, lon) in enumerate(nodes):
            last = i == len(nodes) - 1
            rows.append(f"{115 if last else 111} {_fmt(lat)} {_fmt(lon)}{'' if last else attrs}")
        return rows
    at = f"{c} {_fmt(a['lat'])} {_fmt(a['lon'])}"
    if c == 21:
        kind = int(a.get("light_type", 2))
        return [f"{at} {kind} {float(a.get('heading', 0)):.2f} {float(a.get('angle', 3.0)):.2f} "
                f"{a.get('runway', '')} {LIGHT_TYPES.get(kind, 'PAPI')}"]
    if c == 20:
        return [f"{at} {float(a.get('heading', 0)):.2f} 0 {int(a.get('size', 2))} {_sign_text(a.get('text'))}"]
    if c == 19:
        return [f"{at} {int(a.get('lit', 1))} {a.get('name', 'Windsack')}"]
    if c == 18:
        return [f"{at} {int(a.get('beacon_type', 1))} {a.get('name', 'Beacon')}"]
    return []


def edited_rows(airport: Airport, edits: dict[str, Any] | None) -> list[tuple[int, str]]:
    """(Zeilennummer, Zeile) nach allen Bearbeitungen. Selbst gesetzte Elemente haben die Nummern -1, -2, …
    in der Reihenfolge von edits["added"]."""
    edits = edits or {}
    rows = base_rows(airport, edits)
    _edit_runways(rows, edits.get("runways") or {})
    points = {int(p["line"]): p for p in edits.get("points") or []}
    lines = {int(k): v for k, v in (edits.get("lines") or {}).items()}
    out: list[tuple[int, str]] = []
    for code, el in _elements(rows):
        ref = el[0][0]
        if ref in points and code in POINT_CODES | {"20": "sign"}:
            if not points[ref].get("deleted"):
                out.append((ref, _edit_point(el[0][1], points[ref])))
        elif ref in lines and code in ("110", "120"):
            out += _edit_chain(el, lines[ref])
        else:
            out += el
    new = [(-1 - i, text) for i, a in enumerate(edits.get("added") or []) for text in _new_rows(a)]
    return _insert(out, new) if new else out


def apply_edits(airport: Airport, edits: dict[str, Any] | None) -> Airport:
    """Wendet Bearbeitungen (Beleuchtung, Linien, Schilder, neue Elemente, Übernommenes) auf eine Kopie an."""
    ap = copy.deepcopy(airport)
    if edits:
        ap.lines = [line for _, line in edited_rows(airport, edits)]
    return ap


def _spot(el: list[tuple[int, str]]) -> tuple[float, float] | None:
    """Erster Punkt eines Elements: (Breite, Länge)."""
    for _, line in el:
        tok = line.split()
        if tok and (tok[0] in NODES or tok[0] in POINT_CODES or tok[0] == "20"):
            return _f(tok, 1), _f(tok, 2)
    return None


def transfer(source: Airport, target: Airport, edits: dict[str, Any]) -> tuple[Airport, list[str]]:
    """Bearbeitungen am Layout von source auf target (gleicher Flughafen, andere apt.dat) übertragen. Elemente gelten als
    dieselben, wenn sie an derselben Stelle liegen. Findet sich eines nicht, kommt die ganze Gruppe aus source.
    Liefert das neue Layout und die Namen der ganz ausgetauschten Gruppen."""
    theirs = [(code, el[0][0], at) for code, el in _elements(list(enumerate(target.lines))) if (at := _spot(el))]
    mine = {el[0][0]: (code, _spot(el)) for code, el in _elements(base_rows(source, edits))}
    kind_of = {c: k for k, codes in TAKE.items() for c in codes}
    taken = edits.get("taken") or {}
    whole = set(taken.get("kinds") or []) if taken.get("rows") else set()
    points, lines = [], {}

    def partner(ref: int) -> int | None:
        code, at = mine.get(ref, ("", None))
        near = [(length_m(*at, *b), n) for c, n, b in theirs if c == code] if at else []
        if near and min(near)[0] < 2.0:
            return min(near)[1]
        if code in kind_of:
            whole.add(kind_of[code])
        return None

    for p in edits.get("points") or []:
        if (n := partner(int(p["line"]))) is not None:
            points.append({**p, "line": n})
    for ref, change in (edits.get("lines") or {}).items():
        if (n := partner(int(ref))) is not None:
            lines[str(n)] = change
    new = {**edits, "points": points, "lines": lines, "taken": {}, "runways": {}}
    if whole:
        found = take_rows(apply_edits(source, {**edits, "added": []}), sorted(whole))
        gone = {c for k in whole for c in TAKE[k]}
        old = {el[0][0] for code, el in _elements(list(enumerate(target.lines))) if code in gone}
        new["points"] = [p for p in points if p["line"] not in old]
        new["lines"] = {k: v for k, v in lines.items() if int(k) not in old}
        new["taken"] = {"kinds": sorted(whole), "rows": found["rows"]}
    if edits.get("runways"):
        ends = {str(rw["index"]): [e["number"] for e in rw["ends"]] for rw in parse_layout(source)["runways"]}
        for rw in parse_layout(target)["runways"]:
            names = [e["number"] for e in rw["ends"]]
            for key, change in edits["runways"].items():
                if ends.get(str(key)) == names:
                    new["runways"][str(rw["index"])] = change
                elif ends.get(str(key)) == names[::-1]:     # andersherum eingetragen
                    new["runways"][str(rw["index"])] = {k.translate(str.maketrans("01", "10")) if k.startswith("end") else k: v for k, v in change.items()}
    return apply_edits(target, new), sorted(whole)


def changed(edits: dict[str, Any] | None) -> bool:
    """Weicht das Layout vom Original ab?"""
    e = edits or {}
    return any(e.get(k) for k in ("runways", "points", "added", "lines")) or bool((e.get("taken") or {}).get("rows"))
