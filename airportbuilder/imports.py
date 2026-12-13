"""Importierte Fremd-Szenerien (z. B. MSFS) im Projekt verwalten und beim Bauen einsetzen."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

from .buildings import Building
from .geo import centroid, point_in_ring
from .msfs import import_msfs


def imports_base(cache_dir: Path) -> Path:
    return Path(cache_dir).parent / "imports"


def new_import(icao: str, source: str, cache_dir: Path, log=print) -> dict:
    """Paket umwandeln und den Projekteintrag liefern."""
    iid = "msfs_" + uuid.uuid4().hex[:8]
    out = imports_base(cache_dir) / icao.upper() / iid
    data = import_msfs(source, out, log)
    return {"id": iid, "type": "msfs", "source": str(source), "dir": str(out),
            "title": data["summary"]["title"], "enabled": True, "replace_generated": True,
            "summary": data["summary"]}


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
        for j, rel in enumerate(o["objs"]):
            ring = [tuple(p) for p in o["ring"]] if len(o["ring"]) >= 3 else [(o["lon"], o["lat"])] * 3
            b = Building(osm_id=f"{entry['id']}:{k}:{j}", ring=ring, category="import",
                         height_m=o["height_m"], height_source="import", area_m2=0.0, name=o["name"],
                         heading_deg=o["heading"])
            b.obj = prefix + rel
            b.pos = (o["lon"], o["lat"])
            out.append(b)
    return out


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


def apply_imports(buildings: list[Building], imports: list[dict], cache_dir: Path,
                  log=print) -> tuple[list[Building], list[Building], set[str], list[tuple[dict, Path]]]:
    """(übrige erzeugte Gebäude, Import-Objekte, ersetzte IDs, zu kopierende Importordner)."""
    extra: list[Building] = []
    replace_rings: list[list] = []
    dirs = []
    for entry in imports or []:
        if not entry.get("enabled", True):
            continue
        data = load_import_data(entry, cache_dir)
        if data is None:
            log(f"Import {entry.get('title') or entry.get('id')} nicht gefunden – bitte neu importieren.")
            continue
        extra += import_buildings(entry, data)
        dirs.append((entry, Path(entry["dir"])))
        if entry.get("replace_generated", True):
            replace_rings += [[tuple(p) for p in o["ring"]] for o in data["objects"] if o.get("building")]
    replaced = replaced_by_imports(buildings, replace_rings) if replace_rings else set()
    return [b for b in buildings if b.osm_id not in replaced], extra, replaced, dirs


def copy_imports(dirs: list[tuple[dict, Path]], out: Path) -> None:
    target_base = out / "imports"
    if target_base.is_dir():
        shutil.rmtree(target_base)
    for entry, d in dirs:
        if not re.fullmatch(r"[A-Za-z0-9_]+", entry["id"]):
            continue
        for sub in ("objects", "textures"):
            if (d / sub).is_dir():
                shutil.copytree(d / sub, target_base / entry["id"] / sub)
