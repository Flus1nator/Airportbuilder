"""Gebäudetyp und -höhe aus OSM-Tags und Grundriss ableiten."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .geo import LonLat, centroid, clean_ring, oriented_dims, signed_area_m2
from .osm import OsmFeature

SKIP_BUILDING_VALUES = {"roof", "carport", "ruins", "construction", "no", "collapsed", "demolished", "bridge"}
LEVEL_HEIGHT_M = 3.2

DEFAULT_HEIGHTS = {
    "terminal": 15.0,
    "hangar": 8.0,
    "industrial": 8.0,
    "office": 10.0,
    "commercial": 5.0,
    "residential": 7.0,
    "small": 3.0,
    "tower": 12.0,
    "generic": 5.0,
}

TOWER_NAME = re.compile(r"\btower\b|\bturm\b|kontrollturm|flugleitung", re.IGNORECASE)
HANGAR_NAME = re.compile(r"hangar|halle\b|flugzeughalle|werft", re.IGNORECASE)


@dataclass
class Building:
    osm_id: str
    ring: list[LonLat]          # CCW, ohne Schlusspunkt
    category: str
    height_m: float
    height_source: str          # "osm-height", "osm-levels", "schaetzung"
    area_m2: float
    name: str = ""
    facade: str | None = None
    length_m: float = 0.0
    width_m: float = 0.0
    heading_deg: float = 0.0     # Kurs der Längsachse
    obj: str | None = None       # statt Facade als Objekt dargestellt (z. B. Tower)
    polys: list[list[LonLat]] = field(default_factory=list)  # tatsächlich geschriebene Geometrie
    model_height_m: float | None = None  # Höhe, die X-Plane mit der Facade tatsächlich zeigt
    placement: str = ""          # "grundriss" oder "linie"
    dsf_height: int | None = None  # Höhenparameter in der DSF (an die Facade angeglichen)
    subtype: str = ""            # Unterkategorie (subtypes.py)
    parts: list[str] = field(default_factory=list)     # weitere Objekte an derselben Stelle (mehrteilige Modelle)
    agl: float | None = None     # Höhe für OBJECT_AGL (Tower mit einstellbarer Höhe)
    direction: float | None = None      # vom Nutzer festgelegte Ausrichtung
    pos: LonLat | None = None    # exakte Objektposition (importierte Modelle), sonst Mittelpunkt

    @property
    def center(self) -> LonLat:
        return centroid(self.ring)


def categorize(tags: dict[str, str]) -> str:
    b = tags.get("building", "").lower()
    a = tags.get("aeroway", "").lower()
    if (a in ("control_tower", "tower") or tags.get("man_made") == "tower" or b in ("control_tower", "tower")
            or TOWER_NAME.search(tags.get("name", ""))):
        return "tower"
    if a == "terminal" or b in ("terminal", "train_station", "transportation"):
        return "terminal"
    if a == "hangar" or b == "hangar" or HANGAR_NAME.search(tags.get("name", "")):
        return "hangar"
    if b in ("industrial", "warehouse", "manufacture", "storage", "depot", "service", "hut_industrial"):
        return "industrial"
    if b in ("office", "government"):
        return "office"
    if b in ("commercial", "retail", "public", "civic", "fire_station", "clubhouse",
             "hotel", "hospital", "school", "university", "supermarket"):
        return "commercial"
    if b in ("house", "residential", "apartments", "detached", "semidetached_house", "terraced", "dormitory"):
        return "residential"
    if b in ("garage", "garages", "shed", "hut", "kiosk", "cabin", "toilets", "container", "guardhouse"):
        return "small"
    return "generic"


def refine_category(category: str, area_m2: float, length_m: float, width_m: float, n_vertices: int) -> str:
    """Unbestimmte Gebäude (building=yes) an Flugplätzen nach Form einordnen."""
    if category == "hangar" and width_m < 9:
        return "small"
    if category != "generic":
        return category
    if area_m2 >= 350 and width_m >= 12 and n_vertices <= 6:
        return "hangar"          # große, einfache Rechtecke sind an Flugplätzen meist Hallen
    if area_m2 < 120 and width_m <= 9:
        return "small"           # Garagen, Schuppen, Kioske
    return "commercial"          # Vereinsheime, Werkstätten, Büros


_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def parse_length_m(value: str | None) -> float | None:
    """'12', '12 m', '12.5m', '40 ft', '40\'' -> Meter."""
    if not value:
        return None
    m = _NUM.search(value)
    if not m:
        return None
    num = float(m.group().replace(",", "."))
    low = value.lower()
    if "ft" in low or "'" in value or "feet" in low:
        num *= 0.3048
    return num if num > 0 else None


def estimate_height(tags: dict[str, str], category: str, area_m2: float, width_m: float = 0.0) -> tuple[float, str]:
    for key in ("height", "building:height"):
        h = parse_length_m(tags.get(key))
        if h:
            minh = parse_length_m(tags.get("min_height")) or 0.0
            return max(2.5, h - minh), "osm-height"
    levels = parse_length_m(tags.get("building:levels"))
    if levels:
        roof = parse_length_m(tags.get("roof:levels")) or 0.0
        return max(2.5, (levels + 0.5 * roof) * LEVEL_HEIGHT_M + 0.5), "osm-levels"
    base = DEFAULT_HEIGHTS.get(category, DEFAULT_HEIGHTS["generic"])
    side = math.sqrt(max(area_m2, 1.0))
    if category == "hangar":
        # Traufhöhe wächst mit der Spannweite: Segelflughalle ~6 m, Werfthalle bis ~18 m.
        span = width_m if width_m else side
        base = min(18.0, max(5.0, span * 0.28))
    elif category == "commercial":
        base = 4.0 if area_m2 < 300 else 7.0
    elif category == "terminal":
        base = min(25.0, max(10.0, side * 0.12))
    elif category in ("industrial", "generic") and area_m2 > 2000:
        base = min(15.0, base + side * 0.05)
    return round(base, 1), "schaetzung"


def from_osm(feat: OsmFeature, min_area_m2: float = 15.0) -> Building | None:
    tags = feat.tags
    if tags.get("building", "").lower() in SKIP_BUILDING_VALUES:
        return None
    if tags.get("location") == "underground" or tags.get("layer", "0").startswith("-"):
        return None
    ring = clean_ring(feat.outer)
    if len(ring) < 3:
        return None
    area = abs(signed_area_m2(ring))
    if area < min_area_m2:
        return None
    length, width, heading = oriented_dims(ring)
    category = refine_category(categorize(tags), area, length, width, len(ring))
    height, src = estimate_height(tags, category, area, width)
    return Building(
        osm_id=feat.osm_id,
        ring=ring,
        category=category,
        height_m=height,
        height_source=src,
        area_m2=round(area, 1),
        name=tags.get("name", ""),
        length_m=round(length, 1),
        width_m=round(width, 1),
        heading_deg=round(heading, 1),
    )
