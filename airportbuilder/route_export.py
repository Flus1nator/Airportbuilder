"""Flugrouten schreiben: X-Plane-FMS (.fms), MSFS (.pln), Little Navmap (.lnmpln), GPX, KML und Garmin (.fpl)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from .geo import distance_m
from .route import Route, Waypoint

TITLES = {"fms": "X-Plane, FMS und GPS", "pln": "MSFS und FSX", "lnmpln": "Little Navmap", "gpx": "GPX", "kml": "Google Earth", "fpl": "Garmin und ForeFlight"}
FMS_DIR = Path("Output") / "FMS plans"
PREFIX = "APB_"                                 # daran erkennt man im Simulator die Routen aus dem Airportbuilder


def _code(p: Waypoint) -> str:
    return re.sub(r"[^A-Z0-9]", "", p.name.upper().split(" ")[0]) if p.name else ""


def base_name(route: Route, airports: list[dict]) -> str:
    """Start- und Ziel-ICAO. Endet die Route nicht an einem Flugplatz, zählt der nächste im Umkreis von 10 km."""
    def code(p: Waypoint) -> str:
        if p.airport and _code(p):
            return _code(p)[:7]
        near = min(airports, key=lambda a: distance_m((a["lon"], a["lat"]), (p.lon, p.lat)), default=None)
        if near and distance_m((near["lon"], near["lat"]), (p.lon, p.lat)) < 10_000:
            return near["icao"] or near["id"]
        return "ZZZZ"                           # wie im Flugplan: Ort ohne Kennung
    return code(route.points[0]) + code(route.points[-1])


def _today() -> date:
    return date.today()


def next_name(base: str, folder: Path, taken: Iterable[str] = ()) -> str:
    """APB_ + Start und Ziel + Tag: APB_EGLCEGLL20261226, am selben Tag danach APB_EGLCEGLL20261226_2 ..."""
    used = {n.upper() for n in taken} | ({f.stem.upper() for f in folder.glob("*.fms")} if folder.is_dir() else set())
    name = f"{PREFIX}{base}{_today():%Y%m%d}"
    return next(n for i in range(1, 10_000) if (n := name if i == 1 else f"{name}_{i}") not in used)


def _names(route: Route) -> list[str]:
    """Eindeutige Kennungen aus höchstens fünf Zeichen für Punkte ohne Namen."""
    out, n = [], 0
    for p in route.points:
        c = _code(p)
        if p.airport or p.kind in ("fix", "vor", "ndb"):
            out.append(c or "WPT")
        else:
            n += 1
            out.append(f"WP{n:03d}")
    return out


def _alt(route: Route, i: int) -> float:
    p = route.points[i]
    if i in (0, len(route.points) - 1) and p.airport:
        return p.alt_ft or 0.0
    return p.alt_ft or route.cruise_ft or 0.0


def to_fms(route: Route, name: str, cycle: str = "") -> str:
    pts, last = route.points, len(route.points) - 1
    ids = [_code(p) for p in pts]
    out = ["I", "1100 Version", f"CYCLE {cycle or f'{datetime.now():%y}01'}"]
    out.append(("ADEP " if pts[0].airport else "DEP ") + (ids[0] if pts[0].airport else _latlon(pts[0])))
    out.append(("ADES " if pts[last].airport else "DES ") + (ids[last] if pts[last].airport else _latlon(pts[last])))
    out.append(f"NUMENR {len(pts)}")
    for i, p in enumerate(pts):
        known = {"ndb": 2, "vor": 3, "fix": 11}.get(p.kind)
        typ, ident = (1, ids[i]) if p.airport else (known, ids[i]) if known else (28, _latlon(p))
        via = "ADEP" if i == 0 and p.airport else "ADES" if i == last and p.airport else p.via if p.via and p.via != "DCT" else "DRCT"
        out.append(f"{typ} {ident} {via} {_alt(route, i):.6f} {p.lat:.6f} {p.lon:.6f}")
    return "\n".join(out) + "\n"


def _latlon(p: Waypoint) -> str:
    return f"{p.lat:+07.3f}_{p.lon:+08.3f}"


def _dms(v: float, pos: str, neg: str) -> str:
    s = round(abs(v) * 360000)
    return f"{pos if v >= 0 else neg}{s // 360000}° {s // 6000 % 60}' {s % 6000 / 100:.2f}\""


def _world(p: Waypoint, alt: float) -> str:
    return f"{_dms(p.lat, 'N', 'S')},{_dms(p.lon, 'E', 'W')},{alt:+010.2f}"


def to_pln(route: Route, name: str, cycle: str = "") -> str:
    pts, ids = route.points, _names(route)
    kinds = {"fix": "Intersection", "vor": "VOR", "ndb": "NDB"}
    rows = []
    for i, p in enumerate(pts):
        typ = "Airport" if p.airport else kinds.get(p.kind, "User")
        via = f"\n            <ATCAirway>{escape(p.via)}</ATCAirway>" if p.via and p.via != "DCT" else ""
        icao = "" if typ == "User" else f"\n            <ICAO><ICAOIdent>{ids[i]}</ICAOIdent></ICAO>"
        rows.append(f"""        <ATCWaypoint id="{ids[i]}">
            <ATCWaypointType>{typ}</ATCWaypointType>
            <WorldPosition>{escape(_world(p, _alt(route, i)))}</WorldPosition>{via}{icao}
        </ATCWaypoint>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<SimBase.Document Type="AceXML" version="1,0">
    <Descr>AceXML Document</Descr>
    <FlightPlan.FlightPlan>
        <Title>{escape(name)}</Title>
        <FPType>{'VFR' if route.vfr else 'IFR'}</FPType>
        <CruisingAlt>{route.cruise_ft or 5000:.0f}</CruisingAlt>
        <DepartureID>{ids[0]}</DepartureID>
        <DepartureLLA>{escape(_world(pts[0], _alt(route, 0)))}</DepartureLLA>
        <DestinationID>{ids[-1]}</DestinationID>
        <DestinationLLA>{escape(_world(pts[-1], _alt(route, len(pts) - 1)))}</DestinationLLA>
        <Descr>{escape(name)}, erstellt mit Airportbuilder</Descr>
        <DepartureName>{escape(pts[0].name or ids[0])}</DepartureName>
        <DestinationName>{escape(pts[-1].name or ids[-1])}</DestinationName>
        <AppVersion><AppVersionMajor>11</AppVersionMajor><AppVersionBuild>282174</AppVersionBuild></AppVersion>
""" + "\n".join(rows) + "\n    </FlightPlan.FlightPlan>\n</SimBase.Document>\n"


def to_lnmpln(route: Route, name: str, cycle: str = "") -> str:
    ids = _names(route)
    kinds = {"fix": "WAYPOINT", "vor": "VOR", "ndb": "NDB"}
    rows = []
    for i, p in enumerate(route.points):
        typ = "AIRPORT" if p.airport else kinds.get(p.kind, "USER")
        via = f"\n        <Airway>{escape(p.via)}</Airway>" if p.via and p.via != "DCT" else ""
        rows.append(f"""      <Waypoint>
        <Name>{escape(p.name or ids[i])}</Name>
        <Ident>{ids[i]}</Ident>
        <Type>{typ}</Type>{via}
        <Pos Lon="{p.lon:.6f}" Lat="{p.lat:.6f}" Alt="{_alt(route, i):.2f}"/>
      </Waypoint>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<LittleNavmap xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation="https://www.littlenavmap.org/schema/lnmpln.xsd">
  <Flightplan>
    <Header>
      <FlightplanType>{'VFR' if route.vfr else 'IFR'}</FlightplanType>
      <CruisingAlt>{route.cruise_ft or 5000:.0f}</CruisingAlt>
      <CruisingAltF>{route.cruise_ft or 5000:.6f}</CruisingAltF>
      <CreationDate>{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</CreationDate>
      <FileVersion>1.2</FileVersion>
      <ProgramName>Airportbuilder</ProgramName>
    </Header>
    <Waypoints>
""" + "\n".join(rows) + "\n    </Waypoints>\n  </Flightplan>\n</LittleNavmap>\n"


def to_gpx(route: Route, name: str, cycle: str = "") -> str:
    ids = _names(route)
    rows = "\n".join(f'    <rtept lat="{p.lat:.6f}" lon="{p.lon:.6f}"><ele>{_alt(route, i) * 0.3048:.1f}</ele>'
                     f"<name>{escape(p.name or ids[i])}</name></rtept>" for i, p in enumerate(route.points))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Airportbuilder" xmlns="http://www.topografix.com/GPX/1/1">\n'
            f"  <rte>\n    <name>{escape(name)}</name>\n{rows}\n  </rte>\n</gpx>\n")


def to_kml(route: Route, name: str, cycle: str = "") -> str:
    ids = _names(route)
    line = " ".join(f"{p.lon:.6f},{p.lat:.6f},{_alt(route, i) * 0.3048:.1f}" for i, p in enumerate(route.points))
    marks = "\n".join(f"    <Placemark><name>{escape(p.name or ids[i])}</name><Point><coordinates>{p.lon:.6f},{p.lat:.6f}</coordinates></Point></Placemark>"
                      for i, p in enumerate(route.points))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n  <Document>\n'
            f"    <name>{escape(name)}</name>\n    <Placemark><name>{escape(name)}</name><LineString><tessellate>1</tessellate>"
            f"<altitudeMode>absolute</altitudeMode><coordinates>{line}</coordinates></LineString></Placemark>\n{marks}\n  </Document>\n</kml>\n")


def to_fpl(route: Route, name: str, cycle: str = "") -> str:
    ids = _names(route)
    kinds = {"fix": "INT", "vor": "VOR", "ndb": "NDB"}
    typ = ["AIRPORT" if p.airport else kinds.get(p.kind, "USER WAYPOINT") for p in route.points]
    seen, table = set(), []
    for p, i, t in zip(route.points, ids, typ):
        if (i, t) not in seen:
            seen.add((i, t))
            table.append(f"    <waypoint><identifier>{i}</identifier><type>{t}</type><country-code></country-code>"
                         f"<lat>{p.lat:.6f}</lat><lon>{p.lon:.6f}</lon><comment></comment></waypoint>")
    legs = "\n".join(f"    <route-point><waypoint-identifier>{i}</waypoint-identifier><waypoint-type>{t}</waypoint-type>"
                     "<waypoint-country-code></waypoint-country-code></route-point>" for i, t in zip(ids, typ))
    return ('<?xml version="1.0" encoding="utf-8"?>\n<flight-plan xmlns="http://www8.garmin.com/xmlschemas/FlightPlan/v1">\n'
            f"  <created>{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</created>\n  <waypoint-table>\n" + "\n".join(table)
            + f"\n  </waypoint-table>\n  <route>\n    <route-name>{escape(name[:25])}</route-name>\n    <flight-plan-index>1</flight-plan-index>\n"
            + legs + "\n  </route>\n</flight-plan>\n")


WRITERS = {"fms": to_fms, "pln": to_pln, "lnmpln": to_lnmpln, "gpx": to_gpx, "kml": to_kml, "fpl": to_fpl}


def write(route: Route, fmt: str, name: str, cycle: str = "") -> str:
    if fmt not in WRITERS:
        raise ValueError("Dieses Format gibt es nicht.")
    if len(route.points) < 2:
        raise ValueError("Eine Route braucht mindestens zwei Punkte.")
    return WRITERS[fmt](route, name, cycle)
