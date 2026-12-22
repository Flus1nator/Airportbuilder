"""Importierte Fremd-Szenerien (z. B. MSFS) im Projekt verwalten und beim Bauen einsetzen."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

from .buildings import Building
from .geo import centroid, offset_point, point_in_ring, signed_area_m2, to_local
from .msfs import import_msfs
from .objmap import pick, resolve


def imports_base(cache_dir: Path) -> Path:
    return Path(cache_dir).parent / "imports"


def new_import(icao: str, source: str, cache_dir: Path, log=print, enhance: bool = True) -> dict:
    """Paket umwandeln und den Projekteintrag liefern."""
    iid = "msfs_" + uuid.uuid4().hex[:8]
    out = imports_base(cache_dir) / icao.upper() / iid
    data = import_msfs(source, out, log, enhance=enhance)
    return {"id": iid, "type": "msfs", "source": str(source), "dir": str(out),
            "title": data["summary"]["title"], "enabled": True, "replace_generated": True,
            "use_library": True, "summary": data["summary"], "edits": {}}


# Bearbeitungen je Objekt stehen im Projekteintrag unter "edits":
#   "o:<n>" = n-tes umgewandeltes Modell, "l:<n>" = n-te Platzierung eines Bibliotheksobjekts
#   {"state": "excluded" | "replaced", "lon": .., "lat": .., "heading": ..}
def object_edit(entry: dict, key: str) -> dict:
    return (entry.get("edits") or {}).get(key) or {}


def _moved(o: dict, ed: dict) -> tuple[float, float, float, list]:
    """Position, Kurs und Grundfläche nach Verschieben/Drehen im Editor."""
    lon, lat, hdg = o["lon"], o["lat"], o.get("heading", 0.0)
    ring = [tuple(p) for p in o.get("ring") or []]
    nlon, nlat = ed.get("lon", lon), ed.get("lat", lat)
    nh = ed.get("heading", hdg)
    if ring and ((nlon, nlat, nh) != (lon, lat, hdg)):
        import math
        d = math.radians(nh - hdg)
        c, s_ = math.cos(d), math.sin(d)
        local = to_local(ring, (lon, lat))
        # Drehung im Uhrzeigersinn um den Platzierungspunkt, dann verschieben
        ring = [offset_point((nlon, nlat), x * c + y * s_, -x * s_ + y * c) for x, y in local]
    return nlon, nlat, nh, ring


def load_import_data(entry: dict, cache_dir: Path) -> dict | None:
    d = Path(entry.get("dir", ""))
    base = imports_base(cache_dir).resolve()
    try:
        d = d.resolve()
    except OSError:
        return None
    if base not in d.parents or not (d / "import.json").is_file():
        return None
    return json.loads((d / "import.json").read_text(encoding="utf-8"))


def import_buildings(entry: dict, data: dict) -> list[Building]:
    """Je OBJ-Datei einer Platzierung ein Building mit festem Objekt und exakter Position."""
    out = []
    prefix = f"imports/{entry['id']}/"
    for k, o in enumerate(data["objects"]):
        ed = object_edit(entry, f"o:{k}")
        if ed.get("state") in ("excluded", "replaced"):
            continue
        lon, lat, hdg, ring = _moved(o, ed)
        for j, rel in enumerate(o["objs"]):
            r = ring if len(ring) >= 3 else [(lon, lat)] * 3
            b = Building(osm_id=f"{entry['id']}:{k}:{j}", ring=r, category="import",
                         height_m=o["height_m"], height_source="import", area_m2=0.0, name=o["name"],
                         heading_deg=hdg)
            b.obj = prefix + rel
            b.pos = (lon, lat)
            out.append(b)
    return out


def library_buildings(entry: dict, data: dict, user_map: dict, names: dict, objects: list[str],
                      xp12=None) -> tuple[list[Building], int]:
    """Platzierungen von MSFS-Bibliotheksobjekten, die einem X-Plane-Objekt zugeordnet sind."""
    out, open_ = [], 0
    cache: dict[str, dict] = {}
    for k, item in enumerate(data.get("library") or []):
        ed = object_edit(entry, f"l:{k}")
        if ed.get("state") == "excluded":
            continue
        g = item["guid"]
        if g not in cache:
            cache[g] = resolve(g, user_map, names, objects, xp12)
        m = cache[g]
        xp = pick(m, objects, f"{g}:{k}")
        if not xp:
            open_ += 1
            continue
        lon, lat = ed.get("lon", item["lon"]), ed.get("lat", item["lat"])
        hdg = (ed.get("heading", item["heading"]) + float(m.get("heading_offset") or 0)) % 360
        r = [offset_point((lon, lat), dx, dy) for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        b = Building(osm_id=f"{entry['id']}:L{k}", ring=r, category="import", height_m=2.0,
                     height_source="import", area_m2=0.0, name=m.get("name") or m.get("label") or g[:8],
                     heading_deg=round(hdg, 1))
        b.obj = xp
        b.pos = (lon, lat)
        out.append(b)
    return out, open_


def replaced_by_imports(buildings: list[Building], rings: list[list]) -> set[str]:
    """Erzeugte Gebäude, deren Mittelpunkt in einem importierten Gebäudemodell liegt."""
    hit = set()
    for b in buildings:
        c = centroid(b.ring)
        pts = [c] + list(b.ring)
        for r in rings:
            inside = sum(point_in_ring(p, r) for p in pts)
            if point_in_ring(c, r) or inside >= max(2, len(pts) // 2):
                hit.add(b.osm_id)
                break
    return hit


def import_rings(imports: list[dict], cache_dir: Path) -> list[list]:
    """Grundflächen der aktiven importierten Gebäude, die anderes an dieser Stelle ersetzen."""
    rings = []
    for entry in imports or []:
        if not entry.get("enabled", True) or not entry.get("replace_generated", True):
            continue
        data = load_import_data(entry, cache_dir)
        for k, o in enumerate((data or {}).get("objects") or []):
            ed = object_edit(entry, f"o:{k}")
            if o.get("building") and ed.get("state") not in ("excluded", "replaced"):
                rings.append(_moved(o, ed)[3])
    return rings


def apply_imports(buildings: list[Building], imports: list[dict], cache_dir: Path, log=print,
                  user_map: dict | None = None, names: dict | None = None, objects: list[str] | None = None,
                  xp12=None) -> tuple[list[Building], list[Building], set[str], list[tuple[dict, Path]]]:
    """(übrige erzeugte Gebäude, Import-Objekte, ersetzte IDs, zu kopierende Importordner).

    Mit objects (X-Plane-Library-Objekte) werden auch zugeordnete MSFS-Bibliotheksobjekte gesetzt."""
    extra: list[Building] = []
    dirs = []
    for entry in imports or []:
        if not entry.get("enabled", True):
            continue
        data = load_import_data(entry, cache_dir)
        if data is None:
            log(f"Import {entry.get('title') or entry.get('id')} nicht gefunden – bitte neu importieren.")
            continue
        extra += import_buildings(entry, data)
        if objects is not None and entry.get("use_library", True):
            lib_b, open_ = library_buildings(entry, data, user_map or {}, names or {}, objects, xp12)
            extra += lib_b
            if lib_b or open_:
                log(f"{entry.get('title')}: {len(lib_b)} MSFS-Bibliotheksobjekte als X-Plane-Objekte gesetzt, "
                    f"{open_} ohne Zuordnung.")
        dirs.append((entry, Path(entry["dir"])))
    replace_rings = import_rings(imports, cache_dir)
    replaced = replaced_by_imports(buildings, replace_rings) if replace_rings else set()
    return [b for b in buildings if b.osm_id not in replaced], extra, replaced, dirs


def replacement_category(o: dict) -> tuple[str, float]:
    """Gebäudetyp und Höhe für ein Airportbuilder-Gebäude anstelle eines importierten Modells."""
    area = abs(signed_area_m2([tuple(p) for p in o["ring"]])) if len(o.get("ring") or []) >= 3 else 0
    h = float(o.get("height_m") or 5)
    if "tower" in (o.get("name") or "").lower():
        return "tower", h
    if area >= 150 and h >= 4:
        return "hangar", round(max(3.0, h * 0.7), 1)     # Satteldach: Traufhöhe
    if area < 40:
        return "small", h
    return "commercial", h


def copy_imports(dirs: list[tuple[dict, Path]], out: Path, folder: str = "imports") -> None:
    target_base = out / folder
    if target_base.is_dir():
        shutil.rmtree(target_base)
    for entry, d in dirs:
        if not re.fullmatch(r"[A-Za-z0-9_]+", entry["id"]):
            continue
        for sub in ("objects", "textures"):
            if (d / sub).is_dir():
                shutil.copytree(d / sub, target_base / entry["id"] / sub)
