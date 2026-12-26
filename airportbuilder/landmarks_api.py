"""Schritt „Landmarken“: Ausschnitt oder Route untersuchen, auswählen, erzeugen, ansehen, importieren."""

from __future__ import annotations

import base64
import hashlib
import io
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, changes_api, landmark_groups, landmark_scan, landmark_sites, landmarks, landmesh, library_api, photo_api, photo_search, scenery_search, userlib
from .geo import clean_ring, expand_bbox, to_local
from .imagery import find_textures
from .landmesh import textures
from .scene import box_mesh

if TYPE_CHECKING:
    from .server import AppState

_lock = threading.Lock()                        # nur ein Bau gleichzeitig
KEYS = ("id", "name", "group", "from", "scale", "heading", "cat", "size", "reach", "chambers", "contains", "item", "draft", "photos", "made_note", "kind", "lat", "lon", "height", "default_height", "estimated", "source", "note", "custom", "status", "info")


def _public(e: dict) -> dict:
    out = {k: e[k] for k in KEYS if k in e}
    if e.get("raw") or e.get("model") == "own":             # übernommenes Modell: lib = Eintrag der Bibliothek, falls es eigene Dateien hat
        out["foreign"], out["lib"] = True, userlib.ref_id(e["raw"][0]["path"]) if e.get("raw") else e.get("item")
    return out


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


def _groups(st: AppState) -> list[dict]:
    try:
        return landmark_groups.known(st.root)
    except ValueError:
        return []


def _find(st: AppState, ident: str) -> dict:
    e = st.scan.get(ident) or st.region_marks.get(ident) or next((e for e in landmarks.entries() if e["id"] == ident), None)
    if e is None:
        e = landmarks.load_state()["made"].get(ident)
    if e is None:
        e = next((e for c in changes.all_changes() for e in c.get("landmarks") or [] if e["id"] == ident), None)
    if e is None:
        raise ValueError("Die Landmarke gibt es nicht (mehr).")
    e = landmarks.with_model(landmark_scan.complete(e, st.cache_dir))
    if ident in st.scan:
        st.scan[ident] = {**st.scan[ident], **e}
    return e


def api_list(st: AppState, body: dict) -> dict:
    cats = [{"id": k, "title": v, "color": landmark_scan.CAT_COLORS[k]} for k, v in landmark_scan.CATS.items()]
    try:
        built = _built(st)
    except ValueError:                          # noch kein X-Plane-Ordner: die Kategorien braucht die Seite trotzdem
        built = []
    return {"items": [_public(e) for e in st.scan.values()], "built": built, "made": _made(st), "cats": cats, "groups": _groups(st)}


def api_scan(st: AppState, body: dict) -> dict:
    """Ausschnitt (bbox) oder Umgebung einer Route untersuchen: Landmarken und vorhandene Szenerie."""
    st.log_lines.clear()
    route = [(float(a), float(b)) for a, b in body["route"]] if body.get("route") else None
    box = tuple(float(v) for v in body["bbox"]) if body.get("bbox") else None
    if not route and (box is None or len(box) != 4):
        raise ValueError("Es fehlt der Ausschnitt.")
    d = landmark_scan.scan(st.root, st.cache_dir, box, route, min(15000.0, max(500.0, float(body.get("width_m") or 5000))), st.log,
                           bool(body.get("ends_only")), set(body.get("cats") or ()) or None)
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


def _raw_mesh(st: AppState, r: dict, e: dict) -> dict | None:
    """Netz einer übernommenen Platzierung. Facades haben kein festes Modell, gezeigt wird ihr Umriss als Körper."""
    path = r["path"].lower()
    if path.endswith(".obj"):
        return st.meshes.obj_json(r["path"], st.library())
    if path.endswith(".fac") and r.get("windings") and len(r["windings"][0]) >= 3:
        ring = clean_ring([(p[0], p[1]) for p in r["windings"][0]])
        if len(ring) >= 3:
            return box_mesh(to_local(ring, (e["lon"], e["lat"])), max(1.0, float(r.get("param") or e["height"]))).to_json(st.textures.key)
    return None


def api_mesh(st: AppState, body: dict) -> dict:
    """Netz, Textur und Luftbilder der Umgebung für die Vorschau. original: das übernommene Modell, auch wenn es schon ersetzt ist."""
    e = _find(st, str(body["id"]))
    if body.get("original"):
        e = next((x for x in landmarks.load_state()["custom"] if x["id"] == e["id"]), e)
    if e.get("model") == "site" and not e.get("item"):
        raise ValueError(f"„{e['name']}“ ist noch nicht erzeugt.")
    return _mesh_of(st, e, [] if body.get("plain") else _around(st, e))


def _around(st: AppState, e: dict) -> list[dict]:
    """Luftbilder der Umgebung. Ohne X-Plane-Ordner oder Luftbilder bleibt der Boden grün."""
    ortho = []
    try:
        for t in find_textures(st.root, expand_bbox([e["lat"]], [e["lon"]], 400)):
            st.ortho[t.key] = t.path
            s, w, n, o = t.bounds
            ortho.append({"key": t.key, "bounds": [[s, w], [n, o]], "zoom": t.zoom})
    except (OSError, ValueError):
        pass
    return ortho


def _mesh_of(st: AppState, e: dict, ortho: list[dict]) -> dict:
    out = {"name": e["name"], "height": e["height"], "lat": e["lat"], "lon": e["lon"], "heading": e.get("heading") or 0,
           "source": e.get("source", ""), "ortho": ortho}
    if e.get("item"):
        d = st.meshes.obj_json(userlib.load_item(e["item"])["obj"], st.library())
        if not d:
            raise ValueError("Das Modell konnte nicht gelesen werden.")
        return {**out, "scale": e.get("scale") or 1, "triangles": len(d["idx"]) // 3, "note": "Eigenes Modell", "mesh": d, "tex": d.get("tex")}
    if e.get("raw"):
        found = [d for d in (_raw_mesh(st, r, e) for r in e["raw"]) if d]
        if not found:
            raise ValueError(f"„{e['name']}“ hat keine 3D-Vorschau. In X-Plane steht es wie im ursprünglichen Paket.")
        flat = " Hier als einfacher Körper gezeigt." if any(r["path"].lower().endswith(".fac") for r in e["raw"]) else ""
        return {**out, "heading": 0 if flat else out["heading"], "scale": e.get("scale") or 1, "triangles": sum(len(d["idx"]) for d in found) // 3,
                "note": "Aus einem vorhandenen Paket." + flat, "mesh": found[0], "tex": found[0].get("tex"),
                "more": [{"mesh": d, "tex": d.get("tex")} for d in found[1:]]}
    mesh = landmarks.build_mesh(e)
    return {**out, "triangles": mesh.triangles, "note": e.get("note", ""), "mesh": mesh.json(""), "texture": _png(textures(mesh)[0])}


def foreign_mesh(st: AppState, e: dict, raw: dict) -> dict:
    """Netz eines Objekts, das nicht zu den Landmarken gehört, mit denselben Feldern wie api_mesh."""
    e = {**e, "id": "", "raw": [raw]}
    return _mesh_of(st, e, _around(st, e))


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
    if near and distance_m((near["lon"], near["lat"]), (lon, lat)) > 150_000:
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
                if e.get("model") == "site" and not e.get("item"):
                    e = _make(st, e, [])
                elif not e.get("item") and not e.get("raw"):
                    landmarks.build_mesh(e)
                items.append({k: v for k, v in e.items() if k not in ("status", "info", "score", "tags")})
            except ValueError as ex:
                skipped.append(str(ex))
                st.log(f"Ausgelassen: {ex}")
        if not items:
            raise ValueError(" ".join(skipped) or "Es ist keine Landmarke ausgewählt.")
        change, fresh = None, False
        if body.get("change"):
            try:
                c = changes.load(str(body["change"]))
            except ValueError as ex:                # inzwischen gelöscht: die Landmarken bekommen eine eigene Änderung
                st.log(str(ex))
            else:
                if c["groups"] and c["groups"].get("landmarks", {}).get("state", changes.READY) == changes.READY:
                    change = c
        if change is None:
            change, fresh = changes.new(st.settings, st.root, str(body.get("title") or "") or region(st, items)), True
        try:
            groups = landmark_groups.restrict(landmarks.load_state()["groups"], [e["id"] for e in items])
            _write(st, change, items, groups)
        except BaseException:
            if fresh:
                changes.discard(change)
            raise
    finally:
        _lock.release()
    return {**api_list(st, {}), "change": change["id"], "count": len(items), "skipped": skipped}


# ------------------------------------------------------------------ Prüfen, erzeugen, übernehmen

def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^\w]+", name.casefold()) if len(w) > 3]


def _photos(st: AppState, e: dict) -> tuple[list[dict], str]:
    """Freie Fotos zu einer Landmarke. match: Der Name steht im Titel, das Foto zeigt also vermutlich wirklich das Bauwerk."""
    if not _words(e["name"]) or e["name"] in ("Leuchtturm", "Windmühle", "Wasserturm", "Schornstein", "Kühlturm", "Sendeturm", "Aussichtsturm", "Gebäude", "Hafen",
                                              "Kraftwerk", "Anlage", "Schleuse", "Heliport"):
        return [], ""
    if not (st.settings.get("photo_sources") or {}).get("commons", True):
        return [], ""
    try:
        # nur Wikimedia: Openverse erlaubt ohne Anmeldung bloß wenige Suchen am Tag, die bleiben für „Fotos suchen“
        found = photo_search.search(e["name"], e["lat"], e["lon"], cache=st.cache_dir, sources=("commons",), log=st.log)["photos"]
    except (ValueError, OSError) as ex:
        return [], str(ex)
    words = _words(e["name"])
    for p in found:
        title = p["title"].casefold()
        p["match"] = all(w in title for w in words)
    return sorted(found, key=lambda p: not p["match"])[:24], ""


def api_check(st: AppState, body: dict) -> dict:
    """Ausgewählte Funde genauer prüfen: Lässt sich das Bauwerk aufbauen, gibt es Fotos?"""
    st.log_lines.clear()

    def one(ident: str) -> dict:
        try:
            e = _find(st, ident)
        except ValueError as ex:
            return {"id": ident, "ok": False, "error": str(ex)}
        out = {"id": ident, "name": e["name"], "cat": e.get("cat") or "sights", "ok": True}
        try:
            if e.get("item"):
                notes = ["Dein eigenes Modell liegt schon vor"]
            elif e.get("model") == "site":
                recipe, notes = landmark_sites.design(e, st.cache_dir)
                out["parts"] = len(recipe["bodies"])
            else:
                landmarks.build_mesh(e)
                notes = [e.get("note") or "Form und Höhe sind bekannt"]
        except (ValueError, OSError) as ex:
            return {**out, "ok": False, "error": str(ex)}
        photos, problem = _photos(st, e)
        st.log(f"Geprüft: {e['name']}")
        return {**out, "notes": notes, "photos": photos, "photo_error": problem, "match": sum(p["match"] for p in photos)}

    ids = list(dict.fromkeys(str(i) for i in body.get("ids") or []))[:80]
    if not ids:
        raise ValueError("Es ist kein Fund ausgewählt.")
    with ThreadPoolExecutor(4) as pool:
        return {"items": list(pool.map(one, ids))}


def api_scenery(st: AppState, body: dict) -> dict:
    """Fertige Szenerien zu ausgewählten Funden. Läuft nach der Prüfung nebenher und hält sie nicht auf."""
    ids = list(dict.fromkeys(str(i) for i in body.get("ids") or []))[:80]
    cache = st.cache_dir

    def one(ident: str) -> tuple[str, dict] | None:
        try:
            e = _find(st, ident)
        except ValueError:
            return None
        return ident, scenery_search.search_landmark(e["name"], str(body.get("region") or ""), cache, st.log)

    with ThreadPoolExecutor(4) as pool:
        return {"items": dict(x for x in pool.map(one, ids) if x)}


def _save_recipe(st: AppState, e: dict, recipe: dict) -> dict:
    """Vorlage als gemerktes Gebäude ablegen und der Landmarke zuordnen."""
    state = landmarks.load_state()
    had = landmarks.own_model(e["id"], state)            # in der Bibliothek gelöscht: neues Modell
    item = photo_api.api_photo_save(st, {"recipe": recipe, "id": had and had["id"], "draft": True})["item"]
    state["models"][e["id"]] = item["id"]
    landmarks.save_state(state)
    return landmarks.with_model(e, state)


def _make(st: AppState, e: dict, photo_ids: list[str]) -> dict:
    """Anlage aus der Karte aufbauen. Passende Fotos geben die Wandfarben vor und liegen für „Aus Fotos bauen“ bereit."""
    recipe, notes = landmark_sites.design(e, st.cache_dir)
    if photo_ids:
        got = photo_search.api_photo_fetch(st, {"ids": photo_ids[:4]})["photos"]
        recipe["photos"] = got
        tones = landmark_sites.palette([st.photos.path(p["id"]) for p in got])
        if tones and landmark_sites.recolor(recipe, tones):
            notes.append(f"Wandfarben aus {len(got)} Foto{'s' if len(got) != 1 else ''}")
    return {**_save_recipe(st, e, recipe), "made_note": ", ".join(notes), "photos": len(photo_ids[:4])}


def api_make(st: AppState, body: dict) -> dict:
    """Ausgewählte Landmarken erzeugen und merken. In X-Plane und der Bibliothek ändert sich noch nichts."""
    if not _lock.acquire(blocking=False):
        raise ValueError("Die Landmarken werden gerade schon gebaut.")
    try:
        st.log_lines.clear()
        done, skipped, chosen = [], [], body.get("photos") or {}
        for i in body.get("ids") or []:
            try:
                e = _find(st, str(i))
                if e.get("model") == "site" and not e.get("item"):
                    e = _make(st, e, [str(p) for p in chosen.get(str(i)) or []])
                elif not e.get("item") and not e.get("raw"):
                    landmarks.build_mesh(e)
                done.append(e)
                st.log(f"Erzeugt: {e['name']}")
            except (ValueError, OSError) as ex:
                skipped.append(str(ex))
        if not done:
            raise ValueError(" ".join(skipped) or "Es ist keine Landmarke ausgewählt.")
        remember(done)
    finally:
        _lock.release()
    return {**api_list(st, {}), "count": len(done), "skipped": skipped}


def remember(done: list[dict]) -> None:
    """Erzeugte Landmarken merken: Sie stehen in „3D-Ansicht“ und „Importieren“."""
    state = landmarks.load_state()
    state["made"].update({e["id"]: {k: v for k, v in e.items() if k not in ("score", "tags")} for e in done})
    landmarks.save_state(state)


def _made(st: AppState) -> list[dict]:
    state, out = landmarks.load_state(), []
    for e in state["made"].values():
        it = landmarks.own_model(e["id"], state)
        if it is None and e.get("model") == "site":     # Modell gelöscht: nichts mehr da
            continue
        out.append(_public({**landmarks.with_model(e, state), "draft": bool(it and it.get("draft"))}))
    return out


def api_recipe(st: AppState, body: dict) -> dict:
    """Vorlage einer Landmarke für den Baukasten oder „Aus Fotos bauen“."""
    e = _find(st, str(body["id"]))
    if landmarks.own_model(e["id"]) is None and (e.get("raw") or e.get("model") == "own"):
        from . import landmark_import
        return {"recipe": landmark_import.own_recipe(e), "id": None, "neighbors": [], "shadow": e["id"],
                "notes": ["Das übernommene Modell liegt als Schatten im Baukasten. Ein fertiges Netz lässt sich nicht in Baukörper zerlegen"]}
    if e.get("item"):
        try:
            foreign = any(x["id"] == e["id"] and (x.get("raw") or x.get("model") == "own") for x in landmarks.load_state()["custom"])
            return {**photo_api.api_photo_open(st, {"id": e["item"]}), "notes": [], "shadow": e["id"] if foreign else None}
        except ValueError:                      # Eintrag ohne Vorlage
            e = {k: v for k, v in e.items() if k != "item"}
    recipe, notes = landmark_sites.design(e, st.cache_dir)
    return {"recipe": recipe, "id": None, "notes": notes, "neighbors": []}


def api_use(st: AppState, body: dict) -> dict:
    """Gespeichertes Gebäude als Modell einer Landmarke verwenden (nach dem Baukasten)."""
    ident, iid = str(body["id"]), str(body["item"])
    e = _find(st, ident)
    userlib.load_item(iid)
    state = landmarks.load_state()
    state["models"][ident] = iid
    state["made"][ident] = {k: v for k, v in landmarks.with_model(e, state).items() if k not in ("score", "tags")}
    landmarks.save_state(state)
    return api_list(st, {})


def api_drop(st: AppState, body: dict) -> dict:
    """Erzeugte Landmarken verwerfen ({id} oder {ids}), samt gemerkten Modellen. Einträge der Bibliothek bleiben."""
    state = landmarks.load_state()
    used = {x.get("item") for c in changes.all_changes() for x in c.get("landmarks") or []}
    deleted = False
    for ident in dict.fromkeys(str(i) for i in (body["ids"] if "ids" in body else [body["id"]])):
        state["made"].pop(ident, None)
        it = landmarks.own_model(ident, state)
        if it and it.get("draft") and it["id"] not in used:
            userlib.delete(it["id"])
            state["models"].pop(ident, None)
            deleted = True
        landmark_groups.release(state, [ident])
    if deleted:
        userlib.register(st.library())
    landmarks.save_state(state)
    return api_list(st, {})


def _to_library(st: AppState, e: dict) -> None:
    """Landmarke in die eigene Bibliothek: gemerktes Modell freigeben, Vorlagen als fertiges Modell ablegen."""
    if e.get("raw"):                            # steht seit der Übernahme schon in der Bibliothek
        return
    if e.get("item"):
        library_api.api_library_keep(st, {"ids": [e["item"]]})
        return
    mesh = landmarks.build_mesh(e)
    iid = "lm" + hashlib.sha1(e["id"].encode()).hexdigest()[:12]
    pos = mesh.json("")["pos"]
    x0, x1, z0, z1 = min(pos[::3]), max(pos[::3]), min(pos[2::3]), max(pos[2::3])
    r = [max(abs(x0), abs(x1)), max(abs(z0), abs(z1))]
    stage = userlib.staging_dir(iid)
    try:
        landmesh.write(mesh, stage, "modell")
        userlib.commit({"id": iid, "name": e["name"], "category": "tower" if e.get("model") == "tower" else "generic", "subtype": "", "height_m": e["height"], "facade": None,
                        "parts": [], "origin": "Landmarken", "landmark": e["id"], "offset": None, "obj": userlib.ref(iid, "modell.obj"),
                        "ring": [[round(a * r[0], 2), round(b * r[1], 2)] for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]}, stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def api_commit(st: AppState, body: dict) -> dict:
    """Landmarkenset übernehmen: in die Bibliothek und/oder als Paket für X-Plane bereitstellen (change = zum Importieren).

    change im Aufruf: noch nicht importierte Änderung, zu der sie gehören sollen, etwa die der Orthos."""
    made, want = landmarks.load_state()["made"], [str(i) for i in body.get("ids") or []]
    items = [_find(st, i) for i in want if i in made]
    if not items:
        raise ValueError("Es ist keine Landmarke ausgewählt.")
    if not body.get("lib") and not body.get("xp"):
        raise ValueError("Bitte ankreuzen, wohin das Landmarkenset soll.")
    if "group" in body:
        state, ids = landmarks.load_state(), [e["id"] for e in items]
        if body["group"]:
            old = next((g for g in landmark_groups.known(st.root) if g["id"] == body.get("group_id")), None)
            group = landmark_groups.make(str(body["group"]), [*items, *({"id": i} for i in (old or {"members": []})["members"])], old["id"] if old else "")
            landmark_groups.store(state, group)
        else:
            landmark_groups.release(state, ids)
        landmarks.save_state(state)
    out: dict = {"count": len(items), "change": None}
    if body.get("lib"):
        for e in items:
            _to_library(st, e)
        userlib.register(st.library())
    if body.get("xp"):
        out["change"] = api_build(st, {"ids": [e["id"] for e in items], "change": body.get("change"), "title": body.get("group") or ""})["change"]
    return {**api_list(st, {}), **out}


def _write(st: AppState, change: changes.Change, items: list[dict], groups: list[dict]) -> None:
    g = change["groups"].get("landmarks")
    name = g["items"][0]["name"] if g else landmarks.PACK
    out = Path(g["items"][0]["where"]) if g else change.folder / "pakete" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    landmarks.build_pack(st.root, items, out, _tool(st), st.log, None, groups)
    change["landmarks"], change["landmark_groups"] = items, groups
    count = f"{len(items)} Landmarke{'n' if len(items) != 1 else ''}"
    if len(groups) == 1 and len(groups[0]["members"]) == len(items):
        count = f"Gruppe „{groups[0]['name']}“ mit {count}"
    changes.set_group(change, "landmarks", [out], count,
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
        state, everything, groups = g["state"], c["landmarks"], c.get("landmark_groups") or []
        _write(st, c, items, landmark_groups.restrict(groups, want))
        c["groups"]["landmarks"]["state"] = state
        c["landmarks"], c["landmark_groups"] = everything, groups
        c.save()
    out = changes_api.api_import(st, {"id": c["id"], "groups": ["landmarks"]})
    state = landmarks.load_state()
    state["made"] = {k: v for k, v in state["made"].items() if k not in want}
    state["groups"] = [g for g in state["groups"] if set(g["members"]) & set(state["made"])]       # ganz importiert: steht jetzt in der Änderung
    landmarks.save_state(state)
    return out


ROUTES = {"/api/landmarks": api_list, "/api/landmarks_scan": api_scan, "/api/landmarks_height": api_height,
          "/api/landmarks_mesh": api_mesh, "/api/landmarks_osm": api_osm, "/api/landmarks_add": api_add,
          "/api/landmarks_remove": api_remove, "/api/landmarks_build": api_build, "/api/landmarks_import": api_import,
          "/api/landmarks_check": api_check, "/api/landmarks_make": api_make, "/api/landmarks_recipe": api_recipe, "/api/landmarks_use": api_use,
          "/api/landmarks_drop": api_drop, "/api/landmarks_commit": api_commit,
          "/api/landmarks_scenery": api_scenery}
