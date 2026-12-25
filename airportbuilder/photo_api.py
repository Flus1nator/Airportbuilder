"""API für „Gebäude aus Fotos“ sowie Weitergabe von Bibliothekseinträgen als ZIP-Datei."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from . import photo_search, photomodel, phototex, userlib
from .geo import centroid, clean_ring, oriented_dims, point_in_ring, to_local
from .library_api import _item, building_from_item, find_model, ui_item
from .models import place_ring
from .project import CATEGORY_LABELS, Project, ProjectBuilding
from .replace import covered

if TYPE_CHECKING:
    from .server import AppState

NEIGHBOR_M = 1.0                # so nah gelten Gebäude als aneinandergebaut
FILES = re.compile(r"^[\w.-]{1,120}\.(obj|png|jpg|dds|fac|agp|json)$", re.IGNORECASE)
MAX_ZIP, MAX_UNPACKED = 300_000_000, 800_000_000


def _photo_ids(recipe: dict) -> set[str]:
    """Alle Fotos, die eine Vorlage braucht (auch für „Retusche verwerfen“)."""
    ids = {str(p.get("id")) for p in recipe.get("photos") or []}
    for b in recipe.get("bodies") or []:
        for spec in (b.get("faces") or {}).values():
            for it in spec.get("items") or []:
                ids |= {str(x["photo"]) for x in (it, it.get("raw") or {}) if x.get("photo")}
    return ids


# ------------------------------------------------------------------ Vorlage beginnen und anzeigen

def _body_from_building(pb: ProjectBuilding, origin: tuple[float, float], heading: float, n: int) -> dict:
    """Baukörper aus einem Grundriss der Karte, im Koordinatensystem der Vorlage."""
    ring = clean_ring([tuple(p) for p in pb.ring], min_seg_m=0.3, collinear_tol_m=0.05)
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)
    pts = [(x * c - y * s, x * s + y * c) for x, y in to_local(ring, origin)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    label = pb.name or CATEGORY_LABELS.get(pb.category, pb.category)
    b = {"id": f"k{n}", "name": label, "x": round(mx, 2), "y": round(my, 2), "rot": 0, "z": 0, "faces": {}}
    ln, wd = max(xs) - min(xs), max(ys) - min(ys)
    area = abs(photomodel._area(pts))
    if len(pts) == 4 and area > 0.97 * ln * wd:
        b.update(shape="box", l=round(ln, 2), w=round(wd, 2))
    else:
        b.update(shape="poly", pts=[[round(x - mx, 2), round(y - my, 2)] for x, y in pts])
    kind = {"Pultdach": "shed", "Satteldach": "gable", "Bogendach": "arch"}.get(pb.roof, "flat")
    if b["shape"] != "box" and kind != "shed":
        kind = "flat"
    height, rise = float(pb.height_m), 0.0
    if kind != "flat":
        rise = round(min(wd, ln) * (.22 if kind == "gable" else .1 if kind == "shed" else .18), 1)
        if pb.height_source != "nrw-traufe":            # gemessen wurde der höchste Punkt
            height = max(2.0, height - rise)
    b["h"] = round(height, 2)
    b["roof"] = {"type": kind, "h": rise or 1.5, "dir": 0 if ln >= wd else 90, "over": 0.3, "thick": 0.2}
    return b


def _touching(a: list, b: list) -> bool:
    from .base import _distance_to_ring, _Shape
    sa, sb = _Shape(a), _Shape(b)
    if sa.w - sb.e > 2e-5 or sb.w - sa.e > 2e-5 or sa.s - sb.n > 1e-5 or sb.s - sa.n > 1e-5:
        return False
    return min([_distance_to_ring(p, b) for p in a] + [_distance_to_ring(p, a) for p in b]) < NEIGHBOR_M


def api_photo_start(st: "AppState", body: dict) -> dict:
    """Neue Vorlage: leer oder aus einem Gebäude der Karte (mit Vorschlägen aus angebauten Gebäuden)."""
    if not body.get("building") and not body.get("target"):
        b = {"id": "k1", "name": "Hauptgebäude", "shape": "box", "x": 0, "y": 0, "rot": 0, "z": 0, "l": 20, "w": 12, "h": 6,
             "roof": {"type": "flat", "h": 1.5, "dir": 0, "over": .3, "thick": .2}, "faces": {}}
        return {"recipe": {"version": 1, "name": "", "category": "hangar", "photos": [], "bodies": [b], "site": None,
                           "replaces": []}, "neighbors": []}
    project = Project.from_json(body["project"])
    wanted = body.get("building") or (body.get("target") or {}).get("building")
    if wanted:
        pb = next((x for x in project.buildings if x.id == wanted), None)
    else:                                   # Gebäude der Ausgangsszenerie oder eines Imports
        m = find_model(st, body)
        pb = ProjectBuilding(id="", ring=[list(p) for p in m.ring], category=m.category, height_m=m.height or 6.0, name=m.name)
    ring = clean_ring([tuple(p) for p in pb.ring]) if pb else []
    if len(ring) < 3:
        raise ValueError("Das Gebäude hat keinen gültigen Grundriss.")
    # Längsachse waagerecht; „vorne“ ist die Seite, die eher nach Süden zeigt (später drehbar)
    heading = (oriented_dims(ring)[2] - 90) % 360
    if 90 < heading < 270:
        heading = (heading + 180) % 360
    at = centroid(ring)
    first = _body_from_building(pb, at, heading, 1)
    size = math.prod(oriented_dims(ring)[:2])
    near = []                               # near: vermutlich Teil desselben Bauwerks (nicht viel größer)
    for x in project.buildings:
        r = clean_ring([tuple(p) for p in x.ring])
        if x.id != pb.id and not x.obj and len(r) >= 3 and _touching(ring, r) and not point_in_ring(centroid(r), ring):
            nb = _body_from_building(x, at, heading, len(near) + 2)
            ln, wd, _ = oriented_dims(r)
            near.append({"id": x.id, "near": ln * wd <= 1.2 * size, "label": f"{nb['name']}, {ln:.0f} × {wd:.0f} m, {x.height_m:.1f} m hoch".replace(".", ","), "body": nb})
    return {"recipe": {"version": 1, "name": pb.name, "category": pb.category, "photos": [], "bodies": [first],
                       "site": {"icao": project.icao, "lon": at[0], "lat": at[1], "heading": round(heading, 2)},
                       "replaces": [pb.id] if pb.id else []}, "neighbors": near,
            "sure_roof": pb.height_source.startswith("nrw")}


def api_photo_add(st: "AppState", body: dict) -> dict:
    data = base64.b64decode(str(body.get("data") or "").split(",")[-1])
    if len(data) > 80_000_000:
        raise ValueError("Das Foto ist größer als 80 MB.")
    return {**st.photos.add(data), "name": str(body.get("name") or "Foto")[:80]}


def api_photo_scene(st: "AppState", body: dict) -> dict:
    """Geometrie und Bilder der Vorlage für die 3D-Ansicht."""
    recipe = body["recipe"]
    faces = photomodel.build(recipe)
    folder = st.cache_dir / "fotobau"
    _trim(folder)
    out, problems = [], []
    for f in faces:
        tex = None
        if f.kind not in photomodel.SOLID:
            try:
                tex = st.textures.key(phototex.preview_png(f, st.photos, folder))
            except ValueError as ex:
                problems.append(f"{f.label}: {ex}")
        rgb = phototex.solid_color(f)
        out.append({"key": f.key, "label": f.label, "kind": f.kind, "w": round(f.w, 2), "h": round(f.h, 2),
                    "quad": [[round(a / f.w, 4), round(b / f.h, 4)] for a, b in f.quad],
                    "tex": tex, "color": "#%02x%02x%02x" % rgb, "pos": f.mesh.pos, "nrm": f.mesh.nrm, "uv": f.mesh.uv,
                    "idx": f.mesh.idx})
    x0, x1, y0, y1, h = photomodel.bounds(faces)
    return {"faces": out, "problems": problems, "size": [round(x1 - x0, 1), round(y1 - y0, 1), round(h, 1)],
            "center": [round((x0 + x1) / 2, 2), round((y0 + y1) / 2, 2)]}


def _trim(folder: Path, keep: int = 600) -> None:
    """Alte Vorschaubilder löschen."""
    files = list(folder.glob("*.png")) if folder.is_dir() else []
    if len(files) > keep:
        for p in sorted(files, key=lambda p: p.stat().st_mtime)[:len(files) - keep // 2]:
            p.unlink(missing_ok=True)


def api_photo_ratio(st: "AppState", body: dict) -> dict:
    return {"ratio": round(phototex.photo_ratio(body["quad"], st.photos.open(body["photo"]).size), 4)}


def api_photo_rectify(st: "AppState", body: dict) -> dict:
    return phototex.rectified(st.photos, body["photo"], body["quad"], float(body["ratio"]))


# ------------------------------------------------------------------ Speichern und Öffnen

def _zones(bodies: list[dict], site: dict) -> list[list[float]]:
    """Bereiche (Süd, West, Nord, Ost), in denen der Bau vorhandene Objekte ersetzt: je Baukörper ein Rechteck."""
    out = []
    for b in bodies:
        a = math.radians(-float(b.get("rot") or 0))       # Drehung im Uhrzeigersinn
        c, s = math.cos(a), math.sin(a)
        pts = [(b["x"] + x * c - y * s, b["y"] + x * s + y * c) for x, y in photomodel.footprint(b)]
        if b["h"] + b["z"] < 2 or abs(photomodel._area(pts)) < 4:
            continue
        ring = place_ring(pts, (float(site["lon"]), float(site["lat"])), float(site["heading"]))
        lons, lats = [p[0] for p in ring], [p[1] for p in ring]
        box = [round(v, 7) for v in (min(lats), min(lons), max(lats), max(lons))]
        if not any(o[0] <= box[0] and o[1] <= box[1] and o[2] >= box[2] and o[3] >= box[3] for o in out):
            out.append(box)
    return out


def api_photo_save(st: "AppState", body: dict) -> dict:
    """Modell mit Texturen schreiben und in der eigenen Bibliothek ablegen (id: vorhandenen Eintrag ersetzen)."""
    recipe = photomodel.check(body["recipe"])
    faces = photomodel.build(recipe)
    limit = 2048 if recipe.get("quality") == "2048" else phototex.MAX_ATLAS
    sheet = phototex.atlas(faces, st.photos, limit)
    x0, x1, y0, y1, h = photomodel.bounds(faces)
    center = ((x0 + x1) / 2, (y0 + y1) / 2)
    old = _item(body["id"]) if body.get("id") else None
    draft = bool(body.get("draft"))
    if old and draft and not old.get("draft"):          # Bibliothek bleibt unverändert, bis alles zusammen übernommen wird
        old = None
    iid = old["id"] if old else userlib.new_id()
    cat = recipe.get("category") if recipe.get("category") in CATEGORY_LABELS else "generic"
    item = {"id": iid, "name": str(recipe.get("name") or "").strip()[:80] or "Gebäude aus Fotos", "category": cat, "subtype": "",
            "height_m": round(h, 1), "facade": None, "parts": [], "origin": "OpenStreetMap" if body.get("landmark") else "Eigene Fotos", "photo": True, "offset": None,
            "ring": [[round(x, 3), round(y, 3)] for x, y in ((-(x1 - x0) / 2, -(y1 - y0) / 2), ((x1 - x0) / 2, -(y1 - y0) / 2),
                                                            ((x1 - x0) / 2, (y1 - y0) / 2), (-(x1 - x0) / 2, (y1 - y0) / 2))]}
    if draft:
        item["draft"] = True
    if recipe.get("landmark"):
        item["landmark"] = str(recipe["landmark"])
    if lines := photo_search.credits([p for p in recipe.get("photos") or [] if p.get("license")]):
        item["credits"] = lines
    if old and old.get("created"):
        item["created"] = old["created"]
    if recipe.get("site"):
        s = recipe["site"]
        lon, lat = place_ring([center], (float(s["lon"]), float(s["lat"])), float(s["heading"]))[0]
        item["site"] = {"icao": str(s.get("icao") or ""), "lon": lon, "lat": lat, "heading": float(s["heading"])}
        if recipe.get("landmark"):
            item["zones"] = _zones(recipe["bodies"], s)
    stage = userlib.staging_dir(iid)
    try:
        def png(img, suffix: str) -> str:
            buf = io.BytesIO()
            img.save(buf, "PNG", compress_level=6)
            # Name nach Inhalt: X-Plane und die Vorschau laden geänderte Texturen dadurch sicher neu
            name = f"textur_{hashlib.sha1(buf.getvalue()).hexdigest()[:8]}{suffix}.png"
            (stage / name).write_bytes(buf.getvalue())
            return name

        names = png(sheet.color, ""), png(sheet.normal, "_NML"), png(sheet.lit, "_LIT") if sheet.lit is not None else None
        (stage / "modell.obj").write_text(photomodel.obj8(faces, sheet.place, center, *names), encoding="utf-8", newline="\n")
        (stage / userlib.RECIPE).write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
        for pid in _photo_ids(recipe):
            if not st.photos.path(pid).is_file():
                raise ValueError("Ein verwendetes Foto fehlt. Bitte neu laden.")
            shutil.copyfile(st.photos.path(pid), stage / f"foto_{pid}.jpg")
        item["obj"] = userlib.ref(iid, "modell.obj")
        item = userlib.commit(item, stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    userlib.register(st.library())
    tris = sum(len(f.mesh.idx) for f in faces) // 3
    return {"item": ui_item(item), "texture": list(sheet.color.size), "triangles": tris, "scale": round(sheet.ppm, 2)}


def api_photo_open(st: "AppState", body: dict) -> dict:
    """Vorlage eines Bibliothekseintrags zum Weiterbearbeiten."""
    it = _item(body["id"])
    folder = userlib.item_dir(it["id"])
    try:
        recipe = photomodel.check(json.loads((folder / userlib.RECIPE).read_text(encoding="utf-8")))
    except (OSError, ValueError) as ex:
        raise ValueError("Zu diesem Eintrag gibt es keine bearbeitbare Vorlage.") from ex
    for pid in _photo_ids(recipe):
        st.photos.adopt(folder / f"foto_{pid}.jpg", pid)
    recipe["name"], recipe["category"] = it["name"], it["category"]      # könnte umbenannt worden sein
    return {"recipe": recipe, "id": it["id"], "retouched": bool(it.get("retouched"))}


def api_photo_place(st: "AppState", body: dict) -> dict:
    """Gespeichertes Gebäude an seinen Standort setzen; die nachgebauten Gebäude der Karte werden weggelassen."""
    it = _item(body["id"])
    site, project = it.get("site"), body["project"]
    if not site or site.get("icao") != project["icao"]:
        raise ValueError("Zu diesem Gebäude gehört kein Standort an diesem Airport.")
    new = building_from_item(it, site["lon"], site["lat"], site["heading"])
    out = {"building": new, "remove": [], "exclude": [], "choices": {}, "import": None}
    placed = [b for b in project["buildings"] if userlib.ref_id(b.get("obj")) == it["id"]]
    ids = {b["id"] for b in project["buildings"]}
    wanted = [i for i in body.get("replaces") or [] if i in ids]
    wanted += [i for i in covered(project, new) if i not in wanted]
    before = next((b for b in placed if b.get("instead")), None)
    new["instead"] = list(dict.fromkeys([*(before["instead"] if before else []), *("building:" + i for i in wanted)]))
    if before:
        out["remove"].append(before["id"])
    out["exclude"] = [i for i in wanted if i not in out["remove"]]
    return out


# ------------------------------------------------------------------ Weitergabe als ZIP

def api_library_export(st: "AppState", body: dict) -> dict:
    """Eintrag als ZIP in den Download-Ordner legen."""
    it = _item(body["id"])
    folder = userlib.item_dir(it["id"])
    target = Path.home() / "Downloads"
    if not target.is_dir():
        target = userlib.base_dir()
    stem = re.sub(r"[^\w-]+", "_", it["name"]).strip("_")[:60] or "Gebaeude"
    p, n = target / f"{stem}.zip", 1
    while p.exists():
        n += 1
        p = target / f"{stem}_{n}.zip"
    with zipfile.ZipFile(p, "x", zipfile.ZIP_STORED) as z:
        for f in sorted(folder.iterdir()):
            if f.is_file() and FILES.match(f.name):
                z.write(f, f.name)
    return {"path": str(p)}


def api_library_import(st: "AppState", body: dict) -> dict:
    """ZIP eines Bibliothekseintrags aufnehmen. Nur bekannte Dateiarten ohne Unterordner."""
    data = base64.b64decode(str(body.get("data") or "").split(",")[-1])
    if len(data) > MAX_ZIP:
        raise ValueError("Die ZIP-Datei ist zu groß.")
    bad = ValueError("Das ist keine ZIP-Datei aus der Airportbuilder-Bibliothek.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > 500 or sum(i.file_size for i in infos) > MAX_UNPACKED or not all(FILES.match(i.filename) for i in infos):
            raise bad
        item = json.loads(z.read("item.json"))
        files = {i.filename: z.read(i) for i in infos if i.filename != "item.json"}
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, NotImplementedError) as ex:
        raise bad from ex
    if not isinstance(item, dict):
        raise bad
    iid = userlib.new_id()
    item = {**item, "id": iid, "name": str(item.get("name") or "Gebäude")[:80]}
    for k in ("facade", "obj"):
        item[k] = userlib._own(item.get(k), iid)
    item["parts"] = [userlib._own(p, iid) for p in item.get("parts") or []]
    main = item["obj"] or item["facade"]
    own = [p for p in (main, *item["parts"]) if userlib.ref_id(p)]
    try:
        ring = [(float(p[0]), float(p[1])) for p in item["ring"]]
        float(item["height_m"])
        ok = len(ring) >= 3 and isinstance(main, str) and all(p.rsplit("/", 1)[1] in files for p in own)
    except (KeyError, TypeError, ValueError, IndexError):
        ok = False
    if not ok:
        raise bad
    if item.get("category") not in CATEGORY_LABELS:
        item["category"] = "generic"
    stage = userlib.staging_dir(iid)
    try:
        for name, raw in files.items():
            (stage / name).write_bytes(raw)
        item = userlib.commit(item, stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    userlib.register(st.library())
    return {"item": ui_item(item)}


ROUTES = {
    "/api/photo_start": api_photo_start, "/api/photo_add": api_photo_add, "/api/photo_scene": api_photo_scene,
    "/api/photo_ratio": api_photo_ratio, "/api/photo_rectify": api_photo_rectify, "/api/photo_save": api_photo_save,
    "/api/photo_open": api_photo_open, "/api/photo_place": api_photo_place,
    "/api/library_export": api_library_export, "/api/library_import": api_library_import,
}
