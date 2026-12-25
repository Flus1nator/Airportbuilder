"""Schritt „Landmarken“: Ausschnitt oder Route untersuchen, auswählen, erzeugen, ansehen, importieren."""

from __future__ import annotations

import base64
import io
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, changes_api, landmark_scan, landmarks
from .geo import expand_bbox
from .imagery import find_textures
from .landmesh import textures

if TYPE_CHECKING:
    from .server import AppState

_lock = threading.Lock()                        # nur ein Bau gleichzeitig
KEYS = ("id", "name", "group", "kind", "lat", "lon", "height", "default_height", "estimated", "source", "note", "custom", "status", "info")


def _public(e: dict) -> dict:
    return {k: e[k] for k in KEYS if k in e}


def _built(st: AppState) -> list[dict]:
    """Landmarken aller Änderungen, die noch auf den Import warten oder schon importiert sind."""
    out = []
    for c in changes.all_changes():
        g = c["groups"].get("landmarks")
        if g and g["state"] in (changes.READY, changes.SAVED, changes.ACTIVE) and c.get("landmarks") and c.get("root") == str(st.root):
            ids = set(landmarks.pack_ids(Path(g["items"][0]["where"])))
            out.append({"change": c["id"], "title": c["title"], "state": g["state"], "size": g["size"],
                        "items": [_public(e) for e in c["landmarks"] if e["id"] in ids]})
    return out


def _find(st: AppState, ident: str) -> dict:
    e = st.scan.get(ident) or next((e for e in landmarks.entries() if e["id"] == ident), None)
    if e is None:
        e = next((e for c in changes.all_changes() for e in c.get("landmarks") or [] if e["id"] == ident), None)
    if e is None:
        raise ValueError("Die Landmarke gibt es nicht (mehr).")
    e = landmark_scan.complete(e, st.cache_dir)
    if ident in st.scan:
        st.scan[ident] = {**st.scan[ident], **e}
    return e


def api_list(st: AppState, body: dict) -> dict:
    return {"items": [_public(e) for e in st.scan.values()], "built": _built(st)}


def api_scan(st: AppState, body: dict) -> dict:
    """Ausschnitt (bbox) oder Umgebung einer Route untersuchen: Landmarken und vorhandene Szenerie."""
    st.log_lines.clear()
    route = [(float(a), float(b)) for a, b in body["route"]] if body.get("route") else None
    box = tuple(float(v) for v in body["bbox"]) if body.get("bbox") else None
    if not route and (box is None or len(box) != 4):
        raise ValueError("Es fehlt der Ausschnitt.")
    d = landmark_scan.scan(st.root, st.cache_dir, box, route, min(15000.0, max(500.0, float(body.get("width_m") or 5000))), st.log,
                           bool(body.get("ends_only")))
    if not body.get("quiet"):                   # Prüfung einer einzelnen Kachel lässt die Vorschlagsliste in Ruhe
        st.scan = {e["id"]: e for e in d["items"]}
    return {**d, "items": [_public(e) for e in d["items"]]}


def api_height(st: AppState, body: dict) -> dict:
    """Geschätzte Höhe eines Vorschlags ändern."""
    ident, h = str(body["id"]), float(body["height"])
    e = st.scan.get(ident)
    if e is None or not e.get("estimated"):
        raise ValueError("Diese Höhe ist belegt und bleibt.")
    if not 5 <= h <= 400:
        raise ValueError("Die Höhe muss zwischen 5 und 400 m liegen.")
    h = round(h, 1)
    e = landmark_scan.with_height({**e, "height": h}, h)
    st.scan[ident] = e
    if e["kind"] == "katalog":
        state = landmarks.load_state()
        state["heights"][ident] = h
        landmarks.save_state(state)
    return {"item": _public(e)}


def _png(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def api_mesh(st: AppState, body: dict) -> dict:
    """Netz, Textur und Luftbilder der Umgebung für die Vorschau."""
    e = _find(st, str(body["id"]))
    mesh = landmarks.build_mesh(e)
    ortho = []
    if not body.get("plain"):
        try:
            for t in find_textures(st.root, expand_bbox([e["lat"]], [e["lon"]], 400)):
                st.ortho[t.key] = t.path
                s, w, n, o = t.bounds
                ortho.append({"key": t.key, "bounds": [[s, w], [n, o]], "zoom": t.zoom})
        except (OSError, ValueError):           # ohne X-Plane-Ordner oder Luftbilder: grüner Boden
            pass
    return {"name": e["name"], "height": e["height"], "lat": e["lat"], "lon": e["lon"], "heading": e.get("heading") or 0,
            "triangles": mesh.triangles, "source": e.get("source", ""), "note": e.get("note", ""), "mesh": mesh.json(""),
            "texture": _png(textures(mesh)[0]), "ortho": ortho}


def api_osm(st: AppState, body: dict) -> dict:
    """Gebäude rund um einen angeklickten Punkt, zur Auswahl als eigene Landmarke."""
    lat, lon = float(body["lat"]), float(body["lon"])
    found = landmarks.buildings_from_osm(landmarks.fetch_osm(lat, lon, cache=st.cache_dir))
    found = [b for b in found if b["known"] or b["name"]] or found      # namenlose Schuppen ohne Höhe weglassen
    st.landmark_choices = {b["osm"]: b for b in found}
    return {"buildings": [{k: b[k] for k in ("osm", "name", "height", "detailed", "known", "lat", "lon")}
                          | {"parts": len(b["parts"])} for b in found[:40]]}


def api_add(st: AppState, body: dict) -> dict:
    """Angeklicktes Gebäude in die Vorschläge und dauerhaft in die eigene Liste aufnehmen."""
    b = st.landmark_choices.get(str(body["osm"]))
    if b is None:
        raise ValueError("Bitte zuerst auf der Karte ein Gebäude suchen.")
    e = landmarks.custom_entry(b)
    name = str(body.get("name") or "").strip()[:80]
    if name:
        e["name"] = name
    landmarks.build_mesh(e)                     # nur aufnehmen, was sich bauen lässt
    state = landmarks.load_state()
    state["custom"] = [x for x in state["custom"] if x["id"] != e["id"]] + [e]
    landmarks.save_state(state)
    have = landmarks.installed(st.root)
    st.scan[e["id"]] = {**e, "kind": "building", "status": "importiert" if e["id"] in have else "fehlt", "info": "Selbst ausgewählt."}
    return {**api_list(st, {}), "added": e["id"]}


def api_remove(st: AppState, body: dict) -> dict:
    state = landmarks.load_state()
    state["custom"] = [x for x in state["custom"] if x["id"] != body["id"]]
    landmarks.save_state(state)
    st.scan.pop(str(body["id"]), None)
    return api_list(st, {})


def _tool(st: AppState) -> Path | None:
    tool = st.settings.get("dsftool") or None
    return Path(tool) if tool else None


def region(st: AppState, items: list[dict]) -> str:
    """Name für das Änderungsprotokoll: nächster Ort mit Flughafen."""
    from .airports import load_index
    from .geo import distance_m
    if all(e.get("group") == "Mallorca" for e in items):
        return "Region Mallorca"
    lat, lon = sum(e["lat"] for e in items) / len(items), sum(e["lon"] for e in items) / len(items)
    try:
        near = min((a for a in load_index(st.root, st.cache_dir).values() if a["cls"] in ("heavy", "airline", "jet")),
                   key=lambda a: distance_m((a["lon"], a["lat"]), (lon, lat)), default=None)
    except (OSError, ValueError):
        near = None
    return f"Region {near['city'] or near['name']}" if near else "Landmarken"


def api_build(st: AppState, body: dict) -> dict:
    """Ausgewählte Vorschläge erzeugen. change: noch nicht importierte Änderung, zu der sie gehören sollen."""
    if not _lock.acquire(blocking=False):
        raise ValueError("Die Landmarken werden gerade schon gebaut.")
    try:
        st.log_lines.clear()
        ids = [str(i) for i in body.get("ids") or []]
        items, skipped = [], []
        for i in ids:
            try:
                e = _find(st, i)
                landmarks.build_mesh(e)
                items.append({k: v for k, v in e.items() if k not in ("status", "info", "score", "tags")})
            except ValueError as ex:
                skipped.append(str(ex))
                st.log(f"Ausgelassen: {ex}")
        if not items:
            raise ValueError(" ".join(skipped) or "Es ist keine Landmarke ausgewählt.")
        change, fresh = None, False
        if body.get("change"):
            c = changes.load(str(body["change"]))
            if c["groups"].get("landmarks", {}).get("state", changes.READY) == changes.READY and c["groups"]:
                change = c
        if change is None:
            change, fresh = changes.new(st.settings, st.root, str(body.get("title") or "") or region(st, items)), True
        try:
            _write(st, change, items)
        except BaseException:
            if fresh:
                changes.discard(change)
            raise
    finally:
        _lock.release()
    return {**api_list(st, {}), "change": change["id"], "count": len(items), "skipped": skipped}


def _write(st: AppState, change: changes.Change, items: list[dict]) -> None:
    g = change["groups"].get("landmarks")
    name = g["items"][0]["name"] if g else landmarks.PACK
    out = Path(g["items"][0]["where"]) if g else change.folder / "pakete" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    landmarks.build_pack(st.root, items, out, _tool(st), st.log)
    change["landmarks"] = items
    changes.set_group(change, "landmarks", [out], f"{len(items)} Landmarke{'n' if len(items) != 1 else ''}",
                      kind="shared", ids=[e["id"] for e in items])


def api_import(st: AppState, body: dict) -> dict:
    """Angekreuzte Landmarken importieren. Fehlen einige, wird das Paket vorher passend neu geschrieben."""
    c = changes.load(str(body["change"]))
    g = c["groups"].get("landmarks")
    if not g or g["state"] not in (changes.READY, changes.SAVED):
        raise ValueError("Diese Landmarken sind schon importiert.")
    want = {str(i) for i in body.get("ids") or []}
    items = [e for e in c.get("landmarks") or [] if e["id"] in want]
    if not items:
        raise ValueError("Es ist keine Landmarke ausgewählt.")
    if want != set(landmarks.pack_ids(Path(g["items"][0]["where"]))):
        st.log_lines.clear()
        state, everything = g["state"], c["landmarks"]
        _write(st, c, items)
        c["groups"]["landmarks"]["state"] = state
        c["landmarks"] = everything
        c.save()
    return changes_api.api_import(st, {"id": c["id"], "groups": ["landmarks"]})


ROUTES = {"/api/landmarks": api_list, "/api/landmarks_scan": api_scan, "/api/landmarks_height": api_height,
          "/api/landmarks_mesh": api_mesh, "/api/landmarks_osm": api_osm, "/api/landmarks_add": api_add,
          "/api/landmarks_remove": api_remove, "/api/landmarks_build": api_build, "/api/landmarks_import": api_import}
