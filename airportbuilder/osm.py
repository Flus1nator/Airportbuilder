"""Gebäude-Grundrisse und Flughafengrenze aus OpenStreetMap (Overpass API).

Daten © OpenStreetMap-Mitwirkende, Lizenz ODbL 1.0.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .geo import LonLat
from .net import reason, urlopen

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
USER_AGENT = "Airportbuilder/0.1 (X-Plane scenery generator)"


@dataclass
class OsmFeature:
    osm_id: str
    tags: dict[str, str]
    outer: list[LonLat]
    holes: list[list[LonLat]] = field(default_factory=list)


def build_query(south: float, west: float, north: float, east: float) -> str:
    bbox = f"{south:.6f},{west:.6f},{north:.6f},{east:.6f}"
    return (
        "[out:json][timeout:120];\n(\n"
        f'  way["building"]({bbox});\n'
        f'  relation["building"]["type"="multipolygon"]({bbox});\n'
        f'  way["aeroway"~"^(terminal|hangar)$"]({bbox});\n'
        f'  way["aeroway"="aerodrome"]({bbox});\n'
        f'  relation["aeroway"="aerodrome"]({bbox});\n'
        ");\nout geom;\n"
    )


def _fetch(query: str, timeout: float = 180) -> dict:
    data = urllib.parse.urlencode({"data": query}).encode()
    last_err: Exception | None = None
    for url in OVERPASS_ENDPOINTS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
                with urlopen(req, timeout=timeout) as resp:
                    d = json.loads(resp.read().decode("utf-8"))
                if "error" in str(d.get("remark", "")).lower():         # abgebrochene Abfrage: unvollständig und nichts zum Aufheben
                    raise ValueError(d["remark"])
                return d
            except Exception as e:  # noqa: BLE001 - Netzwerkfehler sammeln, nächsten Server probieren
                last_err = e
                time.sleep(2 + attempt * 3)
    raise RuntimeError(f"Die Gebäude ließen sich nicht laden: OpenStreetMap {reason(last_err)}")


def fetch_overpass(south: float, west: float, north: float, east: float,
                   cache_dir: os.PathLike | str | None = None, max_age_days: float = 30) -> dict:
    query = build_query(south, west, north, east)
    cache_file = None
    if cache_dir:
        key = hashlib.sha1(query.encode()).hexdigest()[:16]
        cache_file = Path(cache_dir) / f"overpass_{key}.json"
        if cache_file.is_file() and time.time() - cache_file.stat().st_mtime < max_age_days * 86400:
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except ValueError:                  # beim Schreiben abgebrochen
                pass
    result = _fetch(query)
    if cache_file:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(result), encoding="utf-8")
    return result


def _geom(member_or_way: dict) -> list[LonLat]:
    return [(p["lon"], p["lat"]) for p in member_or_way.get("geometry", []) if p]


def join_rings(segments: list[list[LonLat]]) -> list[list[LonLat]]:
    """Fügt offene Way-Stücke einer Multipolygon-Relation zu geschlossenen Ringen zusammen."""
    rings: list[list[LonLat]] = []
    open_segs = [list(s) for s in segments if len(s) >= 2]
    while open_segs:
        cur = open_segs.pop(0)
        progress = True
        while cur[0] != cur[-1] and progress:
            progress = False
            for i, seg in enumerate(open_segs):
                if seg[0] == cur[-1]:
                    cur += seg[1:]
                elif seg[-1] == cur[-1]:
                    cur += list(reversed(seg))[1:]
                elif seg[-1] == cur[0]:
                    cur = seg[:-1] + cur
                elif seg[0] == cur[0]:
                    cur = list(reversed(seg))[:-1] + cur
                else:
                    continue
                open_segs.pop(i)
                progress = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def parse_overpass(data: dict) -> tuple[list[OsmFeature], list[OsmFeature]]:
    """Liefert (Gebäude, Flughafengrenzen)."""
    buildings: list[OsmFeature] = []
    aerodromes: list[OsmFeature] = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        etype = el.get("type")
        feats: list[OsmFeature] = []
        if etype == "way":
            ring = _geom(el)
            if len(ring) >= 4 and ring[0] == ring[-1]:
                feats.append(OsmFeature(f"w{el['id']}", tags, ring))
        elif etype == "relation":
            members = el.get("members", [])
            outers = join_rings([_geom(m) for m in members if m.get("role") in ("outer", "")])
            inners = join_rings([_geom(m) for m in members if m.get("role") == "inner"])
            for n, ring in enumerate(outers):
                feats.append(OsmFeature(f"r{el['id']}_{n}", tags, ring, inners))
        for f in feats:
            if tags.get("aeroway") == "aerodrome":
                aerodromes.append(f)
            elif "building" in tags or tags.get("aeroway") in ("terminal", "hangar"):
                buildings.append(f)
    return buildings, aerodromes
