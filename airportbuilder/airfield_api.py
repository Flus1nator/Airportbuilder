"""Schnittstelle für Rollfeld und Bäume: 3D-Vorschau, Karte und Übernahme aus einer anderen Szenerie."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import builder, forests, trees
from .airfield import field
from .aptdat import extract_airport
from .base import pack_folder
from .layout import TAKE, parse_layout, runway_lighting, take_rows
from .project import Project

if TYPE_CHECKING:
    from .server import AppState


def api_field(st: "AppState", body: dict) -> dict:
    """Linien, Lichter und Schilder nach allen Bearbeitungen."""
    ap = st.airport(str(body["icao"]))
    lat, lon = ap.reference_point()
    return {**field(ap, body.get("edits") or {}, (lon, lat)), "origin": [lon, lat]}


def api_take(st: "AppState", body: dict) -> dict:
    """Linien, Schilder oder Lichter aus der apt.dat eines installierten Pakets übernehmen. Ohne kinds: zurück zu den eigenen."""
    ap = st.airport(str(body["icao"]))
    kinds = [k for k in TAKE if k in (body.get("kinds") or [])]
    if not kinds:
        return {"taken": {}, "runways": {}, "counts": {}, "layout": parse_layout(ap)}
    pack = str(body.get("pack") or "")
    source = extract_airport(pack_folder(st.root, ap.icao, pack) / "Earth nav data" / "apt.dat", ap.icao)
    if source is None:
        raise ValueError(f"In „{pack}“ steht kein Layout für {ap.icao}.")
    found = take_rows(source, kinds)
    runways = runway_lighting(ap, source) if "lights" in kinds else {}
    if not found["kinds"] and not runways:
        raise ValueError(f"„{pack}“ enthält davon nichts für {ap.icao}.")
    taken = {"pack": pack, "kinds": found["kinds"], "rows": found["rows"]}
    st.log(f"{ap.icao}: aus „{pack}“ übernommen: " + ", ".join(f"{n} {LABEL[k]}" for k, n in found["counts"].items()))
    return {"taken": taken, "runways": runways, "counts": found["counts"], "layout": parse_layout(ap, {"taken": taken})}


LABEL = {"lines": "Linien", "signs": "Schilder", "lights": "Lichter"}


def api_trees(st: "AppState", body: dict) -> dict:
    """Bäume im Umkreis und in den Anflugflächen, wie sie nach dem Bauen stehen."""
    project = Project.from_json(body["project"])
    ap = st.airport(project.icao)
    prep = builder.prepare(project, st.root, st.library(), ap)
    plan = builder.tree_plan(project, prep, st.root, st.library(), ap, bool(st.settings.get("exclude_autogen", True)), st.log)
    return trees.preview(plan, project.trees)


def api_tree_areas(st: "AppState", body: dict) -> dict:
    """Anflugflächen und Angaben zu den eigenen Flächen für die Karte, dazu die wählbaren Waldarten."""
    lib = forests.library(st.library(), st.root)
    return {**trees.overview(st.airport(str(body["icao"])), body.get("trees")), "kinds": forests.KINDS, "library": lib.names(),
            "radii": trees.RADII}


ROUTES = {"/api/field": api_field, "/api/field_take": api_take, "/api/trees": api_trees, "/api/tree_areas": api_tree_areas}
