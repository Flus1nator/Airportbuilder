"""Schritt „Landmarken“: Gruppen bilden, teilen und gemeinsam bearbeiten, fremde Szenerien und Objekte dazunehmen."""

from __future__ import annotations

import base64
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from . import landmark_groups, landmark_import, landmarks, landmarks_api, photo_api, userlib
from .geo import distance_m

if TYPE_CHECKING:
    from .server import AppState

MAX_ADDED = 200                                 # so viele Objekte nimmt „Weitere Objekte“ ohne Auswahl auf


# ------------------------------------------------------------------ Gruppen

def _entries(st: "AppState", ids: list[str]) -> list[dict]:
    return [landmarks_api._find(st, i) for i in dict.fromkeys(ids)]


def _info(st: "AppState", group: dict) -> dict:
    items = _entries(st, group["members"])
    span = landmark_groups.span_m(items)
    lat, lon = landmark_groups.centre(items)
    return {"group": group, "span_m": round(span), "fits": landmark_groups.fits_view(items), "lat": lat, "lon": lon}


def api_group(st: "AppState", body: dict) -> dict:
    """Gruppe bilden oder ändern ({name, ids, id?}). Ohne ids: nur Länge und Mitte einer vorhandenen Gruppe."""
    if not body.get("ids"):
        return _info(st, landmark_groups.find(st.root, str(body["id"])))
    items = _entries(st, [str(i) for i in body["ids"]])
    group = landmark_groups.make(str(body.get("name") or ""), items, str(body.get("id") or ""))
    state = landmarks.load_state()
    landmark_groups.store(state, group)
    landmarks.save_state(state)
    return {**landmarks_api.api_list(st, {}), **_info(st, group)}


def api_group_split(st: "AppState", body: dict) -> dict:
    """Noch nicht importierte Gruppe aufteilen: ids einzeln, der Rest bleibt eine Gruppe. Ohne ids alles einzeln.

    Importierte Gruppen teilt der Reiter „Tools“, weil sich dabei X-Plane ändert."""
    state = landmarks.load_state()
    group = next((g for g in state["groups"] if g["id"] == str(body["id"])), None)
    if group is None:
        raise ValueError("Diese Gruppe ist schon importiert. Aufteilen lässt sie sich im Reiter „Tools“.")
    rest, single = landmark_groups.split(group, [str(i) for i in body["ids"]] if body.get("ids") is not None else None)
    state["groups"] = [g for g in state["groups"] if g["id"] != group["id"]] + ([rest] if rest else [])
    landmarks.save_state(state)
    return {**landmarks_api.api_list(st, {}), "single": single}


def _recipes(st: "AppState", group: dict) -> list[dict]:
    out = []
    for e in _entries(st, group["members"]):
        if landmarks.own_model(e["id"]) is None and (e.get("raw") or e.get("model") == "own"):
            raise ValueError(f"„{e['name']}“ ist ein fertiges Modell aus einer anderen Szenerie. Bitte die Landmarken einzeln bearbeiten.")
        out.append(landmarks_api.api_recipe(st, {"id": e["id"]})["recipe"])
    return out


def api_group_recipe(st: "AppState", body: dict) -> dict:
    """Alle Landmarken einer Gruppe als eine Vorlage für den Baukasten."""
    group = landmark_groups.find(st.root, str(body["id"]))
    if not landmark_groups.fits_view(_entries(st, group["members"])):
        raise ValueError("Die Gruppe ist länger als 4 km. Bitte die Landmarken einzeln bearbeiten.")
    return {"recipe": landmark_groups.join(group["name"], _recipes(st, group)), "id": None, "notes": [], "neighbors": []}


def api_group_save(st: "AppState", body: dict) -> dict:
    """Bearbeitete Gruppe speichern: Jede geänderte Landmarke bekommt ihre Baukörper zurück."""
    group = landmark_groups.find(st.root, str(body["id"]))
    recipes, edited = _recipes(st, group), dict(body["recipe"])
    parts = landmark_groups.part(group["name"], recipes, edited)        # prüft alles, bevor etwas geschrieben wird
    changed = 0
    for ident, recipe in zip(group["members"], parts):
        if recipe is None:
            continue
        had = landmarks.own_model(ident)
        item = photo_api.api_photo_save(st, {"recipe": {**recipe, "landmark": ident, "quality": edited.get("quality")}, "id": had and had["id"], "draft": True})["item"]
        landmarks_api.api_use(st, {"id": ident, "item": item["id"]})
        changed += 1
    state = landmarks.load_state()
    landmark_groups.store(state, {**group, "name": str(edited.get("name") or group["name"]).strip()[:80] or group["name"]})
    landmarks.save_state(state)
    return {**landmarks_api.api_list(st, {}), "changed": changed}


# ------------------------------------------------------------------ Szenerien und Objekte dazunehmen

def _near_airport(st: "AppState", items: list) -> set[str]:
    """Schlüssel der Einträge auf oder an einem Flughafen; sie gehören eher in den Reiter „Flughafen“."""
    from .airports import load_index
    if not items:
        return set()
    try:
        index = load_index(st.root, st.cache_dir, st.log).values()
    except (OSError, ValueError):
        return set()
    s, n = min(i.lat for i in items) - .03, max(i.lat for i in items) + .03
    w, o = min(i.lon for i in items) - .06, max(i.lon for i in items) + .06
    ports = [(a["lon"], a["lat"]) for a in index if s <= a["lat"] <= n and w <= a["lon"] <= o]
    return {i.key for i in items if any(distance_m(p, (i.lon, i.lat)) < landmark_import.AIRPORT_M for p in ports)}


def api_import_scan(st: "AppState", body: dict) -> dict:
    """Szenerie aus X-Plane, MSFS oder FSX lesen. Die Art erkennt das Programm selbst."""
    st.log_lines.clear()
    sim, info, notes = landmark_import.open_scenery(st, str(body.get("source") or ""))
    if info.own:
        raise ValueError("Das ist dein eigenes Landmarken-Set. Bearbeiten lässt es sich im Reiter „Tools“.")
    near, known = _near_airport(st, info.items), {e["id"] for e in landmarks.entries()}
    rows = [{"key": i.key, "name": i.name, "path": i.path, "lat": i.lat, "lon": i.lon, "airport": i.key in near,
             "known": landmark_import.ident(info, i) in known, "tick": i.on and i.key not in near} for i in info.items]
    if not rows:
        raise ValueError("In dieser Szenerie stehen keine Objekte oder Gebäude.")
    return {"simulator": sim, "title": info.title, "items": rows, "notes": [*notes, *info.notes]}


def api_import_take(st: "AppState", body: dict) -> dict:
    """Gewählte Objekte ({source, keys, group}) als eigene Landmarken aufnehmen. In X-Plane ändert sich noch nichts."""
    st.log_lines.clear()
    _, info, _ = landmark_import.open_scenery(st, str(body.get("source") or ""))
    taken = landmark_import.take(st, info, [str(k) for k in body.get("keys") or []])
    return {**landmarks_api.api_list(st, {}), **_into_group(st, taken, body), "added": [e["id"] for e in taken]}


def _into_group(st: "AppState", taken: list[dict], body: dict) -> dict:
    """group: Kennung einer vorhandenen Gruppe oder der Name einer neuen."""
    want = str(body.get("group") or "").strip()
    if not want:
        return {}
    old = next((g for g in landmark_groups.known(st.root) if g["id"] == want), None)
    if old is None and len(taken) < 2:
        return {}
    group = landmark_groups.make(old["name"] if old else want, [*({"id": i} for i in (old or {"members": []})["members"]), *taken], old["id"] if old else "")
    state = landmarks.load_state()
    landmark_groups.store(state, group)
    landmarks.save_state(state)
    return {"groups": landmark_groups.known(st.root), "group": group}


def _library_zip(source: str) -> bytes | None:
    """ZIP eines einzelnen Gebäudes aus der Bibliothek (item.json obenauf), sonst None."""
    p = Path(source.strip().strip('"'))
    if p.suffix.lower() != ".zip" or not p.is_file():
        return None
    try:
        with zipfile.ZipFile(p) as z:
            return p.read_bytes() if "item.json" in z.namelist() else None
    except (OSError, zipfile.BadZipFile) as ex:
        raise ValueError("Die ZIP-Datei lässt sich nicht lesen.") from ex


def api_add_objects(st: "AppState", body: dict) -> dict:
    """Weitere Objekte für das Set: Ordner oder ZIP einer Szenerie, ein Bibliotheks-ZIP oder ein Eintrag der Bibliothek (item)."""
    st.log_lines.clear()
    item = str(body.get("item") or "")
    if not item and (data := _library_zip(str(body.get("source") or ""))):
        item = photo_api.api_library_import(st, {"data": base64.b64encode(data).decode("ascii")})["item"]["id"]
    if item:
        taken = [landmark_import.from_library(st, userlib.load_item(item), body.get("lat"), body.get("lon"))]
    else:
        _, info, _ = landmark_import.open_scenery(st, str(body.get("source") or ""))
        keys = [i.key for i in info.items if i.on]
        if len(keys) > MAX_ADDED:
            raise ValueError(f"Darin stehen {len(keys)} Objekte. Bitte über „Szenerie importieren …“ auswählen, welche dazukommen.")
        taken = landmark_import.take(st, info, keys)
    return {**landmarks_api.api_list(st, {}), **_into_group(st, taken, body), "added": [e["id"] for e in taken]}


def api_adjust(st: "AppState", body: dict) -> dict:
    """Übernommenes Objekt verschieben, drehen oder skalieren ({id, lat, lon, heading, scale})."""
    landmark_import.adjust(str(body["id"]), {k: body[k] for k in ("lat", "lon", "heading", "scale") if body.get(k) is not None})
    return landmarks_api.api_list(st, {})


ROUTES = {"/api/landmarks_group": api_group, "/api/landmarks_group_split": api_group_split, "/api/landmarks_group_recipe": api_group_recipe,
          "/api/landmarks_group_save": api_group_save, "/api/landmarks_import_scan": api_import_scan, "/api/landmarks_import_take": api_import_take,
          "/api/landmarks_add_objects": api_add_objects, "/api/landmarks_adjust": api_adjust}
