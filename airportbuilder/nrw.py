"""Amtliches 3D-Gebäudemodell LoD2 von Geobasis NRW (CityGML, 1-km-Kacheln in UTM32).

Lizenz: Datenlizenz Deutschland – Zero – Version 2.0 (keine Bedingungen).
Quelle: https://www.opengeodata.nrw.de/produkte/geobasis/3dg/lod2_gml/lod2_gml/
"""

from __future__ import annotations

import math
import os
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .net import urlopen
from .utm import ll_to_utm, utm_to_ll

BASE_URL = "https://www.opengeodata.nrw.de/produkte/geobasis/3dg/lod2_gml/lod2_gml/"
USER_AGENT = "Airportbuilder (X-Plane scenery generator)"
# grobe Landesgrenzen von NRW für die Vorauswahl
NRW_BOUNDS = (50.3, 5.8, 52.6, 9.5)

NS = {
    "bldg": "http://www.opengis.net/citygml/building/1.0",
    "gml": "http://www.opengis.net/gml",
    "core": "http://www.opengis.net/citygml/1.0",
}
for _p, _u in NS.items():
    ET.register_namespace(_p, _u)

ROOF_TYPES = {
    "1000": "Flachdach", "2100": "Pultdach", "2200": "Versetztes Pultdach", "3100": "Satteldach",
    "3200": "Walmdach", "3300": "Krüppelwalmdach", "3400": "Mansardendach", "3500": "Zeltdach",
    "3600": "Kegeldach", "3700": "Kuppeldach", "3800": "Sheddach", "3900": "Bogendach",
    "4000": "Turmdach", "5000": "Mischform", "9999": "Sonstiges",
}


@dataclass
class Lod2Building:
    gml_id: str
    function: str
    roof_type: str
    measured_height: float | None
    eave_height: float | None
    ground_rings: list[list[tuple[float, float]]] = field(default_factory=list)  # lon/lat
    part: bool = False


def in_nrw(lat: float, lon: float) -> bool:
    s, w, n, e = NRW_BOUNDS
    return s <= lat <= n and w <= lon <= e


def tiles_for_bbox(south: float, west: float, north: float, east: float) -> list[tuple[int, int]]:
    corners = [ll_to_utm(la, lo) for la in (south, north) for lo in (west, east)]
    e0 = math.floor(min(c[0] for c in corners) / 1000)
    e1 = math.floor(max(c[0] for c in corners) / 1000)
    n0 = math.floor(min(c[1] for c in corners) / 1000)
    n1 = math.floor(max(c[1] for c in corners) / 1000)
    return [(e, n) for e in range(e0, e1 + 1) for n in range(n0, n1 + 1)]


def tile_filename(e_km: int, n_km: int) -> str:
    return f"LoD2_32_{e_km}_{n_km}_1_NW.gml"


def _complete(path: Path) -> bool:
    """Ganze CityGML-Datei? Eine Wartungsseite oder ein abgebrochener Abruf ist keine."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 200))
            return f.read().rstrip().endswith(b"CityModel>")
    except OSError:
        return False


def fetch_tile(e_km: int, n_km: int, cache_dir: os.PathLike | str, max_age_days: float = 180) -> Path | None:
    name = tile_filename(e_km, n_km)
    path = Path(cache_dir) / "nrw_lod2" / name
    if path.is_file() and time.time() - path.stat().st_mtime < max_age_days * 86400 and _complete(path):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(BASE_URL + name, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=120) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None  # Kachel ohne Gebäude
        raise
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    if not _complete(tmp):
        tmp.unlink()
        raise ValueError(f"{name} ist unvollständig")
    tmp.replace(path)
    return path


def _poslist(el) -> list[tuple[float, float, float]]:
    vals = [float(v) for v in el.text.split()]
    return [(vals[i], vals[i + 1], vals[i + 2]) for i in range(0, len(vals) - 2, 3)]


def _to_ll(ring3: list[tuple[float, float, float]]) -> list[tuple[float, float]]:
    out = []
    for e, n, _ in ring3:
        lat, lon = utm_to_ll(e, n)
        out.append((lon, lat))
    return out


def _parse_building(el, part: bool) -> Lod2Building | None:
    gid = el.get(f"{{{NS['gml']}}}id", "")
    func = el.findtext("bldg:function", default="", namespaces=NS)
    roof = el.findtext("bldg:roofType", default="", namespaces=NS)
    mh = el.findtext("bldg:measuredHeight", default="", namespaces=NS)
    grounds = el.findall("bldg:boundedBy/bldg:GroundSurface//gml:exterior//gml:posList", NS)
    roofs = el.findall("bldg:boundedBy/bldg:RoofSurface//gml:posList", NS)
    rings3 = [_poslist(p) for p in grounds]
    if not rings3:
        rings3 = [_poslist(p) for p in el.findall("bldg:lod2TerrainIntersection//gml:posList", NS)]
    rings3 = [r for r in rings3 if len(r) >= 4]
    if not rings3:
        return None
    ground_z = min(z for r in rings3 for _, _, z in r)
    eave = None
    if roofs:
        roof_min = min(z for p in roofs for _, _, z in _poslist(p))
        eave = round(max(0.0, roof_min - ground_z), 2)
    return Lod2Building(
        gml_id=gid, function=func, roof_type=roof,
        measured_height=float(mh) if mh else None, eave_height=eave,
        ground_rings=[_to_ll(r) for r in rings3], part=part,
    )


def parse_citygml(path: os.PathLike | str) -> list[Lod2Building]:
    """Liefert je Gebäude bzw. Gebäudeteil einen Eintrag (Teile erben die Funktion)."""
    out: list[Lod2Building] = []
    tree = ET.parse(path)
    for b in tree.getroot().iter(f"{{{NS['bldg']}}}Building"):
        bid = b.get(f"{{{NS['gml']}}}id", "")
        func = b.findtext("bldg:function", default="", namespaces=NS)
        parts = b.findall("bldg:consistsOfBuildingPart/bldg:BuildingPart", NS)
        if parts:
            for p in parts:
                pb = _parse_building(p, part=True)
                if pb:
                    pb.function = pb.function or func
                    pb.gml_id = f"{bid}/{pb.gml_id}"
                    out.append(pb)
        else:
            pb = _parse_building(b, part=False)
            if pb:
                out.append(pb)
    return out


def category_for_function(code: str) -> str | None:
    """ALKIS-Gebäudefunktion -> Airportbuilder-Kategorie. None = nicht als Gebäude bauen."""
    if not code:
        return "generic"
    group, _, num = code.partition("_")
    try:
        n = int(num)
    except ValueError:
        return "generic"
    if group == "51009":           # sonstige Bauwerke: Überdachungen, Carports …
        return None
    if group == "51001":           # Türme
        return "tower"
    if group.startswith("5"):
        return None
    if group != "31001":
        return "generic"
    if n == 2431:
        return "terminal"
    if n in (2463, 2465):
        return "small"
    if n == 2464:
        return "hangar"
    if n == 2461:
        return "industrial"
    if 1000 <= n < 2000:
        return "residential"
    if 2000 <= n < 2100 or 3000 <= n < 4000:
        return "commercial"
    if 2100 <= n < 2200:
        return "office"
    if 2400 <= n < 2500:           # Verkehrsanlagen, am Flugplatz meist Hallen/Betriebsgebäude
        return "generic"
    if 2500 <= n < 2800:           # Versorgung, Land- und Forstwirtschaft
        return "industrial"
    return "generic"


def load_buildings(south: float, west: float, north: float, east: float,
                   cache_dir: os.PathLike | str, log=print) -> list[Lod2Building]:
    result: list[Lod2Building] = []
    for e, n in tiles_for_bbox(south, west, north, east):
        log(f"  NRW-LoD2-Kachel {tile_filename(e, n)} …")
        path = fetch_tile(e, n, cache_dir)
        if path is None:
            continue
        for b in parse_citygml(path):
            lon = sum(p[0] for p in b.ground_rings[0]) / len(b.ground_rings[0])
            lat = sum(p[1] for p in b.ground_rings[0]) / len(b.ground_rings[0])
            if south <= lat <= north and west <= lon <= east:
                result.append(b)
    return result
