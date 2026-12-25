"""Reiter „Landmarken“: Liste, 3D-Vorschau, Prüfung der Szenerie, eigene Landmarken aus OSM, Paket bauen."""

from __future__ import annotations

import base64
import io
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from . import landmarks
from .geo import expand_bbox
from .imagery import find_textures
from .landmesh import textures

if TYPE_CHECKING:
    from .server import AppState

_lock = threading.Lock()                        # nur ein Bau gleichzeitig


def _selected(state: dict) -> list[dict]:
    off = set(state["off"])
    return [e for e in landmarks.entries(state) if e["id"] not in off]


def _find(state: dict, ident: str) -> dict:
    for e in landmarks.entries(state):
        if e["id"] == ident:
            return e
    raise ValueError("Die Landmarke gibt es nicht (mehr).")


def _payload(st: AppState, state: dict) -> dict:
    off = set(state["off"])
    keys = ("id", "name", "group", "lat", "lon", "height", "default_height", "estimated", "source", "note", "custom")
    items = [{**{k: e[k] for k in keys if k in e}, "on": e["id"] not in off} for e in landmarks.entries(state)]
    pack = None
    try:
        out = landmarks.pack_dir(st.root)
        if (out / landmarks.MARKER).is_file():
            pack = str(out)
    except ValueError:                          # X-Plane-Ordner noch nicht gesetzt
        pass
    return {"items": items, "pack": pack}


def api_list(st: AppState, body: dict) -> dict:
    return _payload(st, landmarks.load_state())


def api_state(st: AppState, body: dict) -> dict:
    """Auswahl und geänderte Höhen speichern."""
    state = landmarks.load_state()
    known = {e["id"]: e for e in landmarks.entries(state)}
    if "off" in body:
        state["off"] = [i for i in body["off"] if i in known]
    for ident, h in (body.get("heights") or {}).items():
        if ident not in known or not known[ident].get("estimated"):
            continue
        if h is None:
            state["heights"].pop(ident, None)
        else:
            h = float(h)
            if not 5 <= h <= 400:
                raise ValueError("Die Höhe muss zwischen 5 und 400 m liegen.")
            state["heights"][ident] = round(h, 1)
    landmarks.save_state(state)
    return _payload(st, state)


def _png(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def api_mesh(st: AppState, body: dict) -> dict:
    """Netz, Textur und Luftbilder der Umgebung für die Vorschau."""
    e = _find(landmarks.load_state(), str(body["id"]))
    mesh = landmarks.build_mesh(e)
    ortho = []
    try:
        for t in find_textures(st.root, expand_bbox([e["lat"]], [e["lon"]], 400)):
            st.ortho[t.key] = t.path
            s, w, n, o = t.bounds
            ortho.append({"key": t.key, "bounds": [[s, w], [n, o]], "zoom": t.zoom})
    except (OSError, ValueError):               # ohne X-Plane-Ordner oder Luftbilder: grüner Boden
        pass
    return {"name": e["name"], "height": e["height"], "lat": e["lat"], "lon": e["lon"], "triangles": mesh.triangles,
            "source": e.get("source", ""), "note": e.get("note", ""), "mesh": mesh.json(""),
            "texture": _png(textures(mesh)[0]), "ortho": ortho}


def api_check(st: AppState, body: dict) -> dict:
    st.log_lines.clear()
    return {"status": landmarks.check(st.root, landmarks.entries(), st.cache_dir, st.log)}


def api_osm(st: AppState, body: dict) -> dict:
    """Gebäude rund um einen angeklickten Punkt, zur Auswahl als eigene Landmarke."""
    lat, lon = float(body["lat"]), float(body["lon"])
    found = landmarks.buildings_from_osm(landmarks.fetch_osm(lat, lon, cache=st.cache_dir))
    found = [b for b in found if b["known"] or b["name"]] or found      # namenlose Schuppen ohne Höhe weglassen
    st.landmark_choices = {b["osm"]: b for b in found}
    return {"buildings": [{k: b[k] for k in ("osm", "name", "height", "detailed", "known", "lat", "lon")}
                          | {"parts": len(b["parts"])} for b in found[:40]]}


def api_add(st: AppState, body: dict) -> dict:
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
    state["off"] = [i for i in state["off"] if i != e["id"]]
    landmarks.save_state(state)
    return {**_payload(st, state), "added": e["id"]}


def api_remove(st: AppState, body: dict) -> dict:
    state = landmarks.load_state()
    state["custom"] = [x for x in state["custom"] if x["id"] != body["id"]]
    landmarks.save_state(state)
    return _payload(st, state)


def api_build(st: AppState, body: dict) -> dict:
    if not _lock.acquire(blocking=False):
        raise ValueError("Die Landmarken werden gerade schon gebaut.")
    try:
        st.log_lines.clear()
        tool = st.settings.get("dsftool") or None
        res = landmarks.build_pack(st.root, _selected(landmarks.load_state()), Path(tool) if tool else None, st.log)
    finally:
        _lock.release()
    return {**res, "log": st.log_lines}


def api_unbuild(st: AppState, body: dict) -> dict:
    """Das Landmarken-Paket wieder aus Custom Scenery entfernen (Auswahl bleibt)."""
    return {"removed": landmarks.remove_pack(st.root), **_payload(st, landmarks.load_state())}


ROUTES = {"/api/landmarks": api_list, "/api/landmarks_state": api_state, "/api/landmarks_mesh": api_mesh,
          "/api/landmarks_check": api_check, "/api/landmarks_osm": api_osm, "/api/landmarks_add": api_add,
          "/api/landmarks_remove": api_remove, "/api/landmarks_build": api_build, "/api/landmarks_unbuild": api_unbuild}
