"""Flugrouten einlesen: X-Plane (.fms), Little Navmap (.lnmpln), GPX, KML und MSFS (.pln)."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field

from .geo import distance_m

FT_PER_M = 1 / 0.3048
FORMATS = ".fms, .lnmpln, .gpx, .kml, .pln"


@dataclass
class Waypoint:
    lat: float
    lon: float
    name: str = ""
    alt_ft: float | None = None             # geplante Höhe über Meer, falls die Datei eine nennt
    airport: bool = False
    kind: str = ""                          # fix | vor | ndb, sonst ein frei gesetzter Punkt
    via: str = ""                           # Luftstraße, die zu diesem Punkt führt


@dataclass
class Route:
    points: list[Waypoint]
    name: str = ""
    cruise_ft: float | None = None
    vfr: bool | None = None                 # None: die Datei sagt nichts dazu
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "Route":
        pts = [Waypoint(float(p["lat"]), float(p["lon"]), str(p.get("name") or ""),
                        None if p.get("alt_ft") is None else float(p["alt_ft"]), bool(p.get("airport")),
                        str(p.get("kind") or ""), str(p.get("via") or ""))
               for p in d.get("points") or []]
        cruise = d.get("cruise_ft")
        return cls(_checked(pts), str(d.get("name") or ""), None if cruise is None else float(cruise), d.get("vfr"))

    def length_m(self) -> float:
        return sum(distance_m((a.lon, a.lat), (b.lon, b.lat)) for a, b in zip(self.points, self.points[1:]))


def _checked(pts: list[Waypoint]) -> list[Waypoint]:
    for p in pts:
        if not (math.isfinite(p.lat) and math.isfinite(p.lon) and abs(p.lat) <= 85 and abs(p.lon) <= 180):
            raise ValueError(f"Wegpunkt {p.name or '?'} hat keine gültige Position.")
    for a, b in zip(pts, pts[1:]):
        if abs(a.lon - b.lon) > 180:
            raise ValueError("Routen über die Datumsgrenze werden nicht unterstützt.")
    return pts


def _xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:       # keine Entitäten auflösen
        raise ValueError("Die Datei enthält unerwartete XML-Definitionen.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as ex:
        raise ValueError(f"Die Datei ist kein gültiges XML: {ex}") from ex
    for el in root.iter():
        el.tag = str(el.tag).rsplit("}", 1)[-1]         # Namensräume spielen hier keine Rolle
    return root


def _num(s: str | None) -> float | None:
    try:
        v = float(str(s).strip())
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _fms(text: str) -> Route:
    pts = []
    for line in text.splitlines():
        t = line.split()
        # Version 1100: Typ Name Luftstraße Höhe Lat Lon; Version 3: Typ Name Höhe Lat Lon
        if len(t) < 5 or t[0] not in ("1", "2", "3", "11", "13", "28"):
            continue
        nums = [_num(x) for x in t[-3:]]
        if None in nums:
            continue
        alt, lat, lon = nums
        pts.append(Waypoint(lat, lon, t[1], alt if alt > 0 else None, t[0] == "1", {"2": "ndb", "3": "vor", "11": "fix"}.get(t[0], ""),
                            t[2] if len(t) > 6 or (len(t) == 6 and _num(t[2]) is None and t[2] not in ("ADEP", "ADES", "DRCT")) else ""))
    return Route(pts)


def _lnmpln(text: str) -> Route:
    root = _xml(text)
    pts = []
    for w in root.iter("Waypoint"):
        pos = w.find("Pos")
        if pos is None:
            continue
        lat, lon = _num(pos.get("Lat")), _num(pos.get("Lon"))
        if lat is None or lon is None:
            continue
        # "Alt" ist hier die Platzhöhe bzw. die von Little Navmap gerechnete Höhe, nicht die Planung
        pts.append(Waypoint(lat, lon, (w.findtext("Name") or w.findtext("Ident") or "").strip(), None,
                            (w.findtext("Type") or "").strip().upper() == "AIRPORT"))
    r = Route(pts, cruise_ft=_num(root.findtext(".//Header/CruisingAltF") or root.findtext(".//Header/CruisingAlt")))
    kind = (root.findtext(".//Header/FlightplanType") or "").strip().upper()
    r.vfr = {"VFR": True, "IFR": False}.get(kind)
    return r


def _gpx(text: str) -> Route:
    root = _xml(text)
    raw = list(root.iter("rtept")) or list(root.iter("trkpt")) or list(root.iter("wpt"))
    pts = []
    for p in raw:
        lat, lon, ele = _num(p.get("lat")), _num(p.get("lon")), _num(p.findtext("ele"))
        if lat is not None and lon is not None:
            pts.append(Waypoint(lat, lon, (p.findtext("name") or "").strip(), ele * FT_PER_M if ele else None))
    return Route(pts)


def _kml(text: str) -> Route:
    root = _xml(text)
    pts = []
    lines = [e for ls in root.iter("LineString") for e in ls.iter("coordinates")]
    for c in lines or root.iter("coordinates"):
        for tok in (c.text or "").split():
            v = [_num(x) for x in tok.split(",")]
            if len(v) >= 2 and None not in v[:2]:
                alt = v[2] * FT_PER_M if len(v) > 2 and v[2] else None
                pts.append(Waypoint(v[1], v[0], "", alt))
    return Route(pts)


def _dms(s: str) -> float | None:
    m = re.match(r"\s*([NSEW])\s*(\d+)\D+(\d+)\D+([\d.]+)", s)
    if not m:
        return None
    v = int(m[2]) + int(m[3]) / 60 + float(m[4]) / 3600
    return -v if m[1] in "SW" else v


def _pln(text: str) -> Route:
    root = _xml(text)
    pts = []
    for w in root.iter("ATCWaypoint"):
        part = (w.findtext("WorldPosition") or "").split(",")
        if len(part) < 2:
            continue
        lat, lon = _dms(part[0]), _dms(part[1])
        if lat is not None and lon is not None:
            pts.append(Waypoint(lat, lon, w.get("id") or "", None,
                                (w.findtext("ATCWaypointType") or "").strip() == "Airport"))
    r = Route(pts, cruise_ft=_num(root.findtext(".//CruisingAlt")))
    r.vfr = {"VFR": True, "IFR": False}.get((root.findtext(".//FPType") or "").strip().upper())
    return r


PARSERS = {"fms": _fms, "lnmpln": _lnmpln, "gpx": _gpx, "kml": _kml, "pln": _pln}


def parse_route(name: str, text: str) -> Route:
    ext = name.rsplit(".", 1)[-1].lower()
    if ext not in PARSERS:
        raise ValueError(f"Dieses Format kenne ich nicht. Möglich sind {FORMATS}.")
    r = PARSERS[ext](text.lstrip("\ufeff"))
    if len(r.points) < 2:
        raise ValueError("In der Datei stehen keine zwei Wegpunkte mit Position.")
    _checked(r.points)
    r.name = re.sub(r"\.[^.]+$", "", name)
    free = [p for p in r.points if p.alt_ft and not p.airport]         # an Plätzen steht die Platzhöhe
    ends = (r.points[0], r.points[-1])
    alts = [p.alt_ft for p in free if not any(p is e for e in ends)] or [p.alt_ft for p in free]
    if r.cruise_ft is None and alts:
        r.cruise_ft = max(alts)
    if r.vfr is None:
        r.notes.append("Die Datei nennt keine Flugregeln: bitte VFR oder IFR selbst wählen.")
    return r
