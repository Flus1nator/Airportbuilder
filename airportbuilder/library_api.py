"""API der Oberfläche für eigene Bibliothek, Modellwahl und Textur-Editor.

Ein Ziel ("target") ist ein erzeugtes Gebäude {"building": id}, ein Original der Ausgangsszenerie
{"base": Schlüssel}, ein importiertes Modell {"import": Import-ID, "index": n} oder ein Eintrag der
eigenen Bibliothek {"library": id}."""

from __future__ import annotations

import base64
import math
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import userlib
from .claude_api import public_settings
from .assets import apply_patches, copy_model, textures, uv_triangles
from .buildings import DEFAULT_HEIGHTS, Building
from .geo import centroid, offset_point, oriented_box, oriented_dims, point_in_ring, to_local
from .models import assets_of, is_object, model_info, place_ring
from .project import CATEGORY_LABELS, Project, ProjectBuilding
from .subtypes import get

if TYPE_CHECKING:
    from .server import AppState


@dataclass
class Model:
    """Ein Gebäude mit allem, was zum Speichern oder Bearbeiten nötig ist."""
    name: str
    category: str
    subtype: str
    height: float
    main: str                               # Pfad wie in der DSF
    ring: list                              # Grundriss auf der Karte
    heading: float
    parts: list[str] = field(default_factory=list)
    pos: tuple[float, float] | None = None
    files: list[Path] = field(default_factory=list)     # echte Dateien, Hauptmodell zuerst
    local: bool = False                     # liegt in einem Paket/Import, muss also kopiert werden
    origin: str = ""
    library_id: str | None = None

    @property
    def object(self) -> bool:
        return is_object(self.main)


def _item(iid: str) -> dict:
    it = next((i for i in userlib.items() if i["id"] == iid), None)
    if it is None:
        raise ValueError("Der Eintrag ist in der eigenen Bibliothek nicht (mehr) vorhanden.")
    return it


def resolved_building(st: "AppState", pb: ProjectBuilding) -> Building:
    """Gebäude mit dem Modell, das beim Bauen verwendet würde."""
    from .builder import assign_facades, upgrade_references
    b = pb.to_building()
    if b is None:
        raise ValueError("Das Gebäude hat keinen gültigen Grundriss.")
    lib = st.library()
    upgrade_references([b], lib)
    userlib.drop_missing([b], lib)
    assign_facades([b], lib)
    if not (b.obj or b.facade):
        raise ValueError("Für dieses Gebäude gibt es kein passendes X-Plane-Modell.")
    return b


def find_model(st: "AppState", body: dict) -> Model:
    target = body.get("target") or {}
    lib = st.library()
    if target.get("library"):
        it = _item(target["library"])
        main = it.get("obj") or it["facade"]
        return Model(it["name"], it["category"], it.get("subtype", ""), it["height_m"], main, [], 0.0,
                     it.get("parts") or [], files=_real(st, [main, *(it.get("parts") or [])]),
                     local=bool(userlib.ref_id(main)), origin=it.get("origin", ""), library_id=it["id"])
    project = Project.from_json(body["project"])
    where = f"{project.icao} {st.airport(project.icao).name}".strip()
    if target.get("building"):
        pb = next((x for x in project.buildings if x.id == target["building"]), None)
        if pb is None:
            raise ValueError("Gebäude nicht gefunden.")
        b = resolved_building(st, pb)
        main = b.obj or b.facade
        sub = get(pb.category, pb.subtype)
        name = pb.name or (sub.label if sub else CATEGORY_LABELS.get(pb.category, pb.category))
        ring, pos = [list(p) for p in pb.ring], b.pos
        info = model_info(lib, b.obj) if b.obj and not b.parts else None
        if info is not None:                 # fertiges Modell: seine Grundfläche zählt, nicht der alte Grundriss
            pos = b.pos or b.center
            ring = [list(p) for p in place_ring(info.corners(), pos, b.heading_deg)]
        return Model(name, pb.category, pb.subtype, pb.height_m, main, ring, b.heading_deg,
                     b.parts, pos, _real(st, [main, *b.parts]), bool(userlib.ref_id(main)), where,
                     userlib.ref_id(main))
    if target.get("base"):
        from .base import load_base
        from .imports import replacement_category
        base = load_base(st.root, st.airport(project.icao), project.base, lib)
        item = next((i for i in base.items if i.key == target["base"]), None) if base else None
        if item is None:
            raise ValueError("Das Gebäude gibt es in der Ausgangsszenerie nicht (mehr).")
        path = item.item.path.replace("\\", "/")
        real = base.assets.resolve(item.item.path)
        if real is None or len(item.ring) < 3:
            raise ValueError("Die Modelldatei dieses Gebäudes wurde nicht gefunden.")
        # Library-Modelle genügen als Verweis, Dateien aus dem Paket müssen kopiert werden
        virtual = path in lib.real_paths or path in base.assets._custom_libs()
        in_pack = base.folder is not None and real.is_relative_to(base.folder)
        cat, _ = replacement_category({"name": path, "ring": item.ring, "height_m": item.height})
        obj = is_object(path)
        return Model(item.name, cat, "", round(max(2.0, item.height), 1), path, [list(p) for p in item.ring],
                     item.item.heading if obj else oriented_dims(item.ring)[2], [],
                     (item.item.lon, item.item.lat) if obj else None, [real], in_pack or not virtual,
                     f"{where}, {base.title}")
    if target.get("import"):
        from .builder import default_cache_dir
        from .imports import _moved, load_import_data, object_edit, replacement_category
        entry = next((e for e in project.imports if e.get("id") == target["import"]), None)
        data = load_import_data(entry or {}, default_cache_dir())
        if data is None:
            raise ValueError("Import nicht gefunden.")
        o = data["objects"][int(target["index"])]
        lon, lat, hdg, ring = _moved(o, object_edit(entry, f"o:{int(target['index'])}"))
        if len(ring) < 3 or not o["objs"]:
            raise ValueError("Das Modell hat keine Grundfläche.")
        refs = [f"imports/{entry['id']}/{r}" for r in o["objs"]]
        files = [st.meshes.resolve_ref(r, lib) for r in refs]
        if None in files:
            raise ValueError("Die Modelldateien des Imports fehlen. Bitte neu importieren.")
        cat, _ = replacement_category(o)
        return Model(o["name"], cat, "", o["height_m"], refs[0], [list(p) for p in ring], hdg, refs[1:], (lon, lat),
                     files, True, f"{where}, Import {entry.get('title', '')}")
    raise ValueError("Kein Gebäude gewählt.")


def _real(st: "AppState", refs: list[str]) -> list[Path]:
    a = assets_of(st.library())
    files = [a.resolve(r) for r in refs]
    if None in files:
        raise ValueError(f"Die Modelldatei {refs[files.index(None)]} wurde nicht gefunden.")
    return files


def _shape(m: Model) -> dict:
    """Grundriss unabhängig von Ort und Ausrichtung."""
    c = centroid([tuple(p) for p in m.ring])
    h = math.radians(m.heading)

    def turn(x: float, y: float) -> list[float]:            # Drehung zurück auf Kurs 0
        return [round(x * math.cos(h) - y * math.sin(h), 3), round(x * math.sin(h) + y * math.cos(h), 3)]

    out = {"ring": [turn(x, y) for x, y in to_local([tuple(p) for p in m.ring], c)], "offset": None}
    if m.pos:
        out["offset"] = turn(*to_local([m.pos], c)[0])
    return out


def _new_item(m: Model, name: str | None) -> dict:
    return {"id": userlib.new_id(), "name": (name or "").strip() or m.name, "category": m.category,
            "subtype": m.subtype, "height_m": m.height, "facade": None if m.object else m.main,
            "obj": m.main if m.object else None, "parts": list(m.parts), "origin": m.origin, **_shape(m)}


def _copy_into(item: dict, m: Model, replace: dict[Path, bytes] | None = None) -> dict:
    """Dateien des Modells in den Eintrag kopieren (Originale bleiben unberührt)."""
    stage = userlib.staging_dir(item["id"])
    try:
        names = [userlib.ref(item["id"], n) for n in copy_model(m.files, stage, replace)]
        item["facade" if not m.object else "obj"] = names[0]
        item["parts"] = names[1:]
        source = userlib.item_dir(m.library_id) if m.library_id else None
        if source and (source / userlib.RECIPE).is_file():         # Gebäude aus Fotos bleibt weiter bearbeitbar
            for f in (source / userlib.RECIPE, *source.glob("foto_*")):
                shutil.copyfile(f, stage / f.name)
            item.update(photo=True, retouched=True, site=userlib.load_item(m.library_id).get("site"))
        return userlib.commit(item, stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def ui_item(it: dict) -> dict:
    sub = get(it["category"], it.get("subtype"))
    xs, ys = [p[0] for p in it["ring"]], [p[1] for p in it["ring"]]
    a, b = max(xs) - min(xs), max(ys) - min(ys)
    return {**it, "type_text": CATEGORY_LABELS.get(it["category"], it["category"]) + (f" · {sub.label}" if sub else ""),
            "size_text": f"{max(a, b):.0f} × {min(a, b):.0f} m, {it['height_m']:.0f} m hoch",
            "copied": bool(userlib.ref_id(it.get("obj") or it.get("facade")))}


def building_from_item(it: dict, lon: float, lat: float, heading: float = 0.0) -> dict:
    ring = place_ring([tuple(p) for p in it["ring"]], (lon, lat), heading)
    return ProjectBuilding(
        id=f"manual:{time.time_ns()}", ring=[list(p) for p in ring], category=it["category"],
        subtype=it.get("subtype", ""), height_m=it["height_m"], source="manual", name=it["name"],
        height_source="library", facade=it.get("facade"), obj=it.get("obj"), parts=it.get("parts") or [],
        heading=round(heading % 360, 1), offset=it.get("offset")).__dict__


# ------------------------------------------------------------------ Endpunkte

def api_library(st: "AppState", body: dict) -> dict:
    return {"items": [ui_item(i) for i in userlib.items()], "dir": str(userlib.base_dir()),
            "default_dir": str(userlib.default_dir())}


def api_library_add(st: "AppState", body: dict) -> dict:
    m = find_model(st, body)
    if m.library_id and (body.get("target") or {}).get("library"):
        raise ValueError("Der Eintrag liegt schon in der eigenen Bibliothek.")
    item = _new_item(m, body.get("name"))
    item = _copy_into(item, m) if m.local else userlib.commit(item, None)
    userlib.register(st.library())
    return {"item": ui_item(item)}


def api_library_update(st: "AppState", body: dict) -> dict:
    it = userlib.rename(body["id"], str(body.get("name") or ""), body.get("category"), body.get("subtype"))
    return {"item": ui_item({**it, "id": body["id"]})}


def api_library_keep(st: "AppState", body: dict) -> dict:
    """Gemerkte Gebäude (Entwürfe) endgültig in die Bibliothek übernehmen."""
    ids, kept = {str(i) for i in body.get("ids") or []}, []
    for it in userlib.items():
        if it["id"] in ids and it.pop("draft", None):
            userlib.write_item(userlib.item_dir(it["id"]), it)
            kept.append(it["id"])
    return {"kept": kept}


def api_library_delete(st: "AppState", body: dict) -> dict:
    from . import changes
    for c in changes.all_changes():
        g = c["groups"].get("landmarks")
        if g and g["state"] != changes.GONE and any(e.get("item") == body["id"] for e in c.get("landmarks") or []):
            raise ValueError(f"Dieses Modell gehört zu den Landmarken aus „{c['title']}“. Bitte dort zuerst rückgängig machen und endgültig löschen.")
    userlib.delete(body["id"])
    userlib.register(st.library())
    return {"deleted": body["id"]}


def api_library_dir(st: "AppState", body: dict) -> dict:
    """Bibliotheksordner prüfen und wechseln; auf Wunsch vorhandene Einträge mitnehmen."""
    from .settings import save_settings
    old = userlib.base_dir()
    new = userlib.check_dir(str(body.get("dir") or ""))
    pending = sum(1 for _ in userlib.items())
    if new.resolve() == old.resolve():
        pending = 0
    if pending and "copy" not in body:
        return {"ask": pending, "dir": str(new)}
    copied = userlib.copy_all(old, new) if body.get("copy") else 0
    st.settings["library_dir"] = "" if new.resolve() == userlib.default_dir().resolve() else str(new)
    save_settings(st.settings)
    if st._lib is not None:
        userlib.register(st._lib)
    return {"dir": str(new), "copied": copied, "settings": public_settings(st.settings)}


def api_place(st: "AppState", body: dict) -> dict:
    """Neues Gebäude an einer Stelle: aus der eigenen Bibliothek, als Kopie eines vorhandenen oder nach Typ."""
    lon, lat, heading = float(body["lon"]), float(body["lat"]), float(body.get("heading") or 0)
    if body.get("library"):
        return {"building": building_from_item(_item(body["library"]), lon, lat, heading)}
    if body.get("copy"):
        return {"building": building_from_item(body["copy"], lon, lat, heading)}
    cat, subkey = body["category"], body.get("subtype") or ""
    sub = get(cat, subkey)
    lib, path = st.library(), body.get("model")
    size = sub.size if sub else (20.0, 12.0)
    h = float(sub.height if sub else DEFAULT_HEIGHTS.get(cat, 5.0))
    half = [(-size[1] / 2, -size[0] / 2), (size[1] / 2, -size[0] / 2), (size[1] / 2, size[0] / 2), (-size[1] / 2, size[0] / 2)]
    pb = ProjectBuilding(id=f"manual:{time.time_ns()}", ring=[list(p) for p in place_ring(half, (lon, lat), heading)],
                         category=cat, subtype=subkey, height_m=h, height_source="schaetzung", heading=heading)
    if path:
        pb.obj, pb.facade = (path, None) if is_object(path) else (None, path)
    b = resolved_building(st, pb)
    m = model_info(lib, b.obj) if b.obj else None
    if m is not None:                       # Grundriss = Grundfläche des Modells
        pb.obj, pb.facade, pb.height_m = b.obj, None, round(m.shown(b.agl), 1)
        pb.ring = [list(p) for p in place_ring(m.corners(), (lon, lat), heading)]
        cx, cy = (m.x0 + m.x1) / 2, (m.y0 + m.y1) / 2
        pb.offset = [round(-cx, 3), round(-cy, 3)] if math.hypot(cx, cy) > 0.05 else None
    return {"building": pb.__dict__}


def api_copy(st: "AppState", body: dict) -> dict:
    """Gebäude als Kopiervorlage (Modell fest gewählt, damit die Kopie genauso aussieht)."""
    m = find_model(st, body)
    if m.local and not m.library_id:
        # Modelle aus Paketen und Importen gibt es anderswo nicht: über die eigene Bibliothek kopieren
        item = api_library_add(st, body)["item"]
        return {"copy": item, "label": item["name"], "heading": m.heading, "saved": True}
    own = next((b.get("name") for b in body["project"]["buildings"] if b["id"] == body["target"].get("building")), "")
    return {"copy": {**_new_item(m, None), "name": own or ""}, "label": m.name, "heading": m.heading, "saved": False}


def api_model_scene(st: "AppState", body: dict) -> dict:
    """Ein einzelnes Modell als kleine 3D-Szene für Vorschaubilder."""
    from .builder import assign_facades
    from .scene import building_scene
    lib, at = st.library(), (7.0, 51.0)
    if body.get("library"):
        pb = ProjectBuilding(**building_from_item(_item(body["library"]), *at))
    else:
        path, h = body["path"], float(body.get("height_m") or 8)
        ring = [tuple(p) for p in body.get("ring") or []]
        if len(ring) >= 3:
            _, length, width, _ = oriented_box(ring)
        else:
            length, width = 24.0, 14.0
        length, width = min(max(length, 3.0), 150.0), min(max(width, 2.5), 120.0)
        rect = [(-width / 2, -length / 2), (width / 2, -length / 2), (width / 2, length / 2), (-width / 2, length / 2)]
        pb = ProjectBuilding(id="x", ring=[list(offset_point(at, x, y)) for x, y in rect], category="generic", height_m=h)
        pb.obj, pb.facade = (path, None) if is_object(path) else (None, path)
    b = pb.to_building()
    if b is None:
        raise ValueError("Kein Grundriss.")
    assign_facades([b], lib)
    return building_scene([b], [], lib, st.meshes, at)


def api_texture_open(st: "AppState", body: dict) -> dict:
    """Texturen eines Gebäudes für den Editor."""
    from PIL import Image
    m = find_model(st, body)
    out = []
    for u in textures(m.files):
        try:
            with Image.open(u.path) as im:
                w, h = im.size
        except (OSError, ValueError, NotImplementedError):
            continue
        out.append({"key": st.textures.key(u.path), "name": u.path.name, "label": u.label, "w": w, "h": h,
                    "has_normal": bool(u.normals), "has_lit": bool(u.lits), "uv": uv_triangles(m.files, u.path)})
    if not out:
        raise ValueError("Dieses Modell hat keine eigene Textur, die sich bearbeiten lässt.")
    return {"name": m.name, "model": m.main, "textures": out, "own": bool(m.library_id), "library_id": m.library_id}


def api_texture_save(st: "AppState", body: dict) -> dict:
    """Bearbeitete Textur als eigenes Modell speichern. Originaldateien werden nur gelesen."""
    m = find_model(st, body)
    uses = {st.textures.key(u.path): u for u in textures(m.files)}
    replace: dict[Path, bytes] = {}
    for e in body.get("edits") or []:
        u = uses.get(e.get("key"))
        if u is None:
            raise ValueError("Die Textur gehört nicht (mehr) zu diesem Modell. Bitte den Editor neu öffnen.")
        patches = [{"x": p["x"], "y": p["y"], "png": base64.b64decode(p["png"])} for p in e.get("patches") or []]
        replace.update(apply_patches(u, patches, bool(body.get("flatten", True)), bool(body.get("unlit", True))))
    if not replace:
        raise ValueError("An der Textur wurde nichts verändert.")
    if body.get("overwrite") and m.library_id:
        item = _item(m.library_id)
    elif m.ring:
        item = _new_item(m, body.get("name"))
    else:                                    # aus der Bibliothek heraus: neuer Eintrag mit gleicher Form
        item = _item(m.library_id)
        item = {**item, "id": userlib.new_id(), "name": (body.get("name") or "").strip() or item["name"]}
        item.pop("created", None)
    item = _copy_into(item, m, replace)
    userlib.register(st.library())
    out: dict[str, Any] = {"item": ui_item(item), "source_model": m.main, "building": None}
    if m.ring:
        c = centroid([tuple(p) for p in m.ring])
        out["building"] = building_from_item(item, c[0], c[1], m.heading)
        out["building"]["ring"] = m.ring
    if (body.get("target") or {}).get("import"):         # der Import hat das erzeugte Gebäude bisher verdrängt
        out["exclude"] = [b["id"] for b in body["project"]["buildings"] if b.get("source") not in ("manual", "import")
                          and point_in_ring(centroid([tuple(p) for p in b["ring"]]), [tuple(p) for p in m.ring])]
    return out


ROUTES = {
    "/api/library": api_library, "/api/library_add": api_library_add, "/api/library_update": api_library_update,
    "/api/library_keep": api_library_keep, "/api/library_delete": api_library_delete, "/api/library_dir": api_library_dir, "/api/place": api_place,
    "/api/copy": api_copy, "/api/model_scene": api_model_scene, "/api/texture_open": api_texture_open,
    "/api/texture_save": api_texture_save,
}
