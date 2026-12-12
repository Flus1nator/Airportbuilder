"""Gebäudetyp und -höhe aus OSM-Tags und Grundriss ableiten."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .geo import LonLat, centroid, clean_ring, signed_area_m2
from .osm import OsmFeature

SKIP_BUILDING_VALUES = {"roof", "carport", "ruins", "construction", "no", "collapsed", "demolished", "bridge"}
LEVEL_HEIGHT_M = 3.2

DEFAULT_HEIGHTS = {
    "terminal": 15.0,
    "hangar": 12.0,
    "industrial": 8.0,
    "commercial": 10.0,
    "residential": 7.0,
    "small": 3.5,
    "tower": 30.0,
    "generic": 7.0,
}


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

    @property
    def center(self) -> LonLat:
        return centroid(self.ring)


def categorize(tags: dict[str, str]) -> str:
    b = tags.get("building", "").lower()
    a = tags.get("aeroway", "").lower()
    if a == "control_tower" or tags.get("man_made") == "tower" or b in ("control_tower", "tower"):
        return "tower"
    if a == "terminal" or b in ("terminal", "train_station", "transportation"):
        return "terminal"
    if a == "hangar" or b == "hangar":
        return "hangar"
    if b in ("industrial", "warehouse", "manufacture", "storage", "depot", "service", "hut_industrial"):
        return "industrial"
    if b in ("commercial", "office", "retail", "government", "public", "civic", "fire_station",
             "hotel", "hospital", "school", "university", "supermarket"):
        return "commercial"
    if b in ("house", "residential", "apartments", "detached", "semidetached_house", "terraced", "dormitory"):
        return "residential"
    if b in ("garage", "garages", "shed", "hut", "kiosk", "cabin", "toilets", "container", "guardhouse"):
        return "small"
    return "generic"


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


def estimate_height(tags: dict[str, str], category: str, area_m2: float) -> tuple[float, str]:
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
        # Große Hangars sind höher: grob 1/4 der Seitenlänge, begrenzt.
        base = min(28.0, max(7.0, side * 0.25))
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
    category = categorize(tags)
    height, src = estimate_height(tags, category, area)
    return Building(
        osm_id=feat.osm_id,
        ring=ring,
        category=category,
        height_m=height,
        height_source=src,
        area_m2=round(area, 1),
        name=tags.get("name", ""),
    )
