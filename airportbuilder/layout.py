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
               6: "Runway Guard (Wig-Wag)"}
BEACON_TYPES = {0: "keine", 1: "Ziviler Flughafen (weiß-grün)", 2: "Wasserflugplatz", 3: "Heliport",
                4: "Militär"}
POINT_CODES = {"18": "beacon", "19": "windsock", "21": "light", "14": "viewpoint"}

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


def parse_layout(airport: Airport) -> dict[str, Any]:
    """Liefert {'features': GeoJSON-FeatureCollection, 'runways': [...], 'center': [lat, lon]}."""
    feats: list[dict] = []
    runways: list[dict] = []
    nodes_1201: dict[str, tuple[float, float]] = {}
    pending_edges: list[tuple[str, str, str, str]] = []

    chain_kind: str | None = None
    chain_props: dict = {}
    rings: list[list[list[float]]] = []
    cur: list[dict] = []
    lights_on_chain = False

    def flush_chain():
        nonlocal chain_kind, rings, cur, chain_props, lights_on_chain
        if chain_kind and rings:
            if chain_kind == "pavement" or chain_kind == "boundary":
                feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": rings},
                              "properties": {**chain_props, "kind": chain_kind}})
            else:
                for r in rings:
                    feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": r},
                                  "properties": {**chain_props, "kind": chain_kind, "lit": lights_on_chain}})
        chain_kind, rings, cur, chain_props, lights_on_chain = None, [], [], {}, False

    rwy_idx = 0
    for line_no, line in enumerate(airport.lines):
        tok = line.split()
        if not tok:
            continue
        code = tok[0]
        if code in ("111", "112", "113", "114", "115", "116") and chain_kind:
            lat, lon = _f(tok, 1), _f(tok, 2)
            ctrl = (_f(tok, 4), _f(tok, 3)) if code in ("112", "114", "116") else None
            cur.append({"p": (lon, lat), "c": ctrl})
            attrs = _line_attrs(tok, 5 if ctrl else 3)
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
                                         "line": line_no}})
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
                        "light_types": LIGHT_TYPES, "beacon_types": BEACON_TYPES}}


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


def apply_edits(airport: Airport, edits: dict[str, Any] | None) -> Airport:
    """Wendet Bearbeitungen (Runway-Beleuchtung, verschobene/gelöschte/neue Punkte) auf eine Kopie an."""
    ap = copy.deepcopy(airport)
    if not edits:
        return ap
    lines = ap.lines
    # Runways
    rwy_lines = [i for i, l in enumerate(lines) if l.split()[:1] == ["100"]]
    for idx_s, change in (edits.get("runways") or {}).items():
        idx = int(idx_s)
        if idx >= len(rwy_lines):
            continue
        tok = lines[rwy_lines[idx]].split()
        for key, field in RWY_FIELDS.items():
            if key in change and key in ("centre_lights", "edge_lights"):
                tok[field] = str(int(change[key]))
        for e, off in enumerate(END_OFFSETS):
            for key in ("approach_lights", "tdz", "reil"):
                k = f"end{e}_{key}"
                if k in change:
                    tok[off + RWY_END_FIELDS[key]] = str(int(change[k]))
        lines[rwy_lines[idx]] = " ".join(tok)
    # verschobene oder gelöschte Punkte
    delete: set[int] = set()
    for p in edits.get("points") or []:
        i = int(p["line"])
        if i >= len(lines):
            continue
        tok = lines[i].split()
        if p.get("deleted"):
            delete.add(i)
            continue
        if "lat" in p and "lon" in p:
            tok[1], tok[2] = _fmt(p["lat"]), _fmt(p["lon"])
        if tok[0] == "21":
            for key, f in (("light_type", 3), ("heading", 4), ("angle", 5)):
                if key in p:
                    tok[f] = str(p[key])
        lines[i] = " ".join(tok)
    if delete:
        lines[:] = [l for i, l in enumerate(lines) if i not in delete]
    # neue Punkte vor dem Taxi-Routing-Netz einfügen (oder ans Ende)
    new_lines = []
    for a in edits.get("added") or []:
        c = int(a["code"])
        if c == 21:
            new_lines.append(f"21 {_fmt(a['lat'])} {_fmt(a['lon'])} {int(a.get('light_type', 2))} "
                             f"{float(a.get('heading', 0)):.2f} {float(a.get('angle', 3.0)):.2f} "
                             f"{a.get('runway', '')} {LIGHT_TYPES.get(int(a.get('light_type', 2)), 'PAPI')}")
        elif c == 19:
            new_lines.append(f"19 {_fmt(a['lat'])} {_fmt(a['lon'])} {int(a.get('lit', 1))} {a.get('name', 'Windsack')}")
        elif c == 18:
            new_lines.append(f"18 {_fmt(a['lat'])} {_fmt(a['lon'])} {int(a.get('beacon_type', 1))} {a.get('name', 'Beacon')}")
    if new_lines:
        insert_at = next((i for i, l in enumerate(lines) if l.split()[:1] in (["1200"], ["1201"], ["1300"])), len(lines))
        lines[insert_at:insert_at] = new_lines
    return ap
