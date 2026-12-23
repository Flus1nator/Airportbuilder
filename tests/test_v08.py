"""0.8: Gebäude in der 3D-Vorschau ersetzen, Gebäude aus Fotos, Weitergabe als ZIP."""
import base64
import io
import json
import math
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from airportbuilder import library_api as la
from airportbuilder import photo_api as pa
from airportbuilder import photomodel, phototex, replace, userlib
from airportbuilder.builder import build_project
from airportbuilder.geo import centroid, distance_m, oriented_dims, to_local
from airportbuilder.models import place_ring
from airportbuilder.project import Project, ProjectBuilding

from .dsf_fixture import fake_dsftool
from .test_v06 import _state, load, xp  # noqa: F401 (Fixture)
from .test_v07 import add_models, png, project

AT = (7.15, 50.866)


@pytest.fixture
def st(xp):  # noqa: F811
    add_models(xp)
    return _state(xp)


def box(bid="k1", **kw):
    return {"id": bid, "name": "Bau", "shape": "box", "x": 0, "y": 0, "rot": 0, "z": 0, "l": 20, "w": 10, "h": 5,
            "roof": {"type": "flat", "h": 1.5, "dir": 0, "over": 0, "thick": 0.2}, "faces": {}, **kw}


def recipe(*bodies, **kw):
    return {"version": 1, "name": "Mein Bau", "category": "hangar", "photos": [], "bodies": list(bodies) or [box()],
            "site": None, "replaces": [], **kw}


def photo(st, color=(200, 40, 40), size=(400, 300)):
    return pa.api_photo_add(st, {"name": "x.png", "data": png(color, size)})


def m_ring(w, d, heading=0.0, at=AT):
    return [list(p) for p in place_ring([(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)], at, heading)]


def pb(i, ring, category="commercial", height_m=6.0):
    return ProjectBuilding(id=i, ring=ring, category=category, height_m=height_m, source="nrw")


def saved(st, **kw):
    return pa.api_photo_save(st, {"recipe": recipe(**kw)})["item"]


# ------------------------------------------------------------------ Geometrie

@pytest.mark.parametrize("shape", [
    {}, {"rot": 33}, {"shape": "round", "w": 6, "l": 15}, {"shape": "ngon", "n": 8, "d": 6, "top": 1.3},
    {"shape": "poly", "pts": [[0, 0], [8, 0], [8, 8], [5, 8], [5, 14], [0, 14]]},
    {"roof": {"type": "shed", "h": 1, "dir": 180, "over": .4, "thick": .2}},
    {"roof": {"type": "gable", "h": 2, "dir": 0, "over": .4, "thick": .2}},
    {"roof": {"type": "arch", "h": 2, "dir": 90, "over": 0, "thick": .2}}, {"rail": {"h": 1, "out": -.2}}])
def test_front_faces_point_outwards(shape):
    """X-Plane zeigt nur Dreiecke, deren Ecken von außen gesehen im Uhrzeigersinn laufen."""
    n = 0
    for f in photomodel.build(recipe(box(**shape))):
        m = f.mesh
        for i in range(0, len(m.idx), 3):
            a, b, c = ([m.pos[3 * k + j] for j in range(3)] for k in m.idx[i:i + 3])
            u, v = [b[j] - a[j] for j in range(3)], [c[j] - a[j] for j in range(3)]
            cr = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            nrm = m.nrm[3 * m.idx[i]:3 * m.idx[i] + 3]
            assert sum(x * y for x, y in zip(cr, nrm)) < 0, f.key
            n += 1
        assert all(-1e-3 <= t <= 1 + 1e-3 for t in m.uv), f.key
        assert all(abs(math.hypot(*m.nrm[k:k + 3]) - 1) < 1e-2 for k in range(0, len(m.nrm), 3))
    assert n > 9


def test_walls_face_the_right_way():
    faces = {f.key: f for f in photomodel.build(recipe())}
    assert faces["k1/w0"].label == "Vorne" and faces["k1/w0"].mesh.nrm[:3] == pytest.approx([0, 0, 1])     # Süden = +z
    assert faces["k1/w1"].mesh.nrm[:3] == pytest.approx([1, 0, 0])
    assert (faces["k1/w0"].w, faces["k1/w0"].h) == pytest.approx((20, 5))
    # Bild nicht gespiegelt: links im Bild ist von vorne gesehen links (Westen)
    m = faces["k1/w0"].mesh
    left = min(range(len(m.uv) // 2), key=lambda i: m.uv[2 * i])
    assert m.pos[3 * left] == pytest.approx(-10)


def test_roof_heights():
    b = photomodel.bounds(photomodel.build(recipe(box(roof={"type": "gable", "h": 2, "dir": 0, "over": 0, "thick": 0}))))
    assert b[4] == pytest.approx(7, abs=.05) and b[0] == pytest.approx(-10, abs=.05)


def test_same_face_is_shared_and_cycles_are_refused_or_ignored():
    r = recipe(box(faces={"w0": {"mat": "ziegel", "color": "#aa3322"}, "w2": {"same": "k1/w0"}}))
    faces = {f.key: f for f in photomodel.build(r)}
    assert faces["k1/w2"].spec["mat"] == "ziegel"
    loop = recipe(box(faces={"w0": {"same": "k1/w2"}, "w2": {"same": "k1/w0"}}))
    assert photomodel.build(loop)                                      # hängt nicht


def test_bad_recipes_are_refused():
    for bad in ({}, {"bodies": []}, recipe(box(), box()), recipe(*(box(f"k{i}") for i in range(99))), recipe(box(shape="x")), recipe(box("../a"))):
        with pytest.raises(ValueError):
            photomodel.check(bad)


# ------------------------------------------------------------------ Fotos

def test_photo_is_rectified_onto_the_wall(st):
    im = Image.new("RGB", (600, 400), (0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(100, 350), (300, 330), (300, 90), (100, 50)], fill=(220, 30, 30))      # linke Hälfte rot
    d.polygon([(300, 330), (460, 314), (460, 122), (300, 90)], fill=(30, 30, 220))     # rechte Hälfte blau
    buf = io.BytesIO()
    im.save(buf, "PNG")
    p = pa.api_photo_add(st, {"name": "a", "data": base64.b64encode(buf.getvalue()).decode()})
    r = recipe(box(faces={"w0": {"items": [{"type": "photo", "photo": p["id"], "quad": [[100, 350], [460, 314], [460, 122], [100, 50]], "rect": None}]}}),
               photos=[p])
    face = next(f for f in photomodel.build(r) if f.key == "k1/w0")
    img = phototex.render(face, (200, 50), st.photos).rgb
    assert img.getpixel((10, 25))[0] > 180 and img.getpixel((190, 25))[2] > 180
    for xy in ((2, 2), (197, 2), (2, 47), (197, 47)):                  # Ecken sitzen auf der Wand, kein schwarzer Rand
        assert max(img.getpixel(xy)) > 150


def test_photo_ratio_from_a_perspective_view():
    # Wand 8 x 3 m schräg von vorne; ohne Neigung ist die Brennweite nicht bestimmbar, dann gilt f = Bildbreite
    def shot(x, z):
        a = math.radians(35)
        cx, cy, cz = x * math.cos(a), z - 1.7, 12 + x * math.sin(a)
        return [640 + 1280 * cx / cz, 480 - 1280 * cy / cz]
    q = [shot(-4, 0), shot(4, 0), shot(4, 3), shot(-4, 3)]
    assert phototex.photo_ratio(q, (1280, 960)) == pytest.approx(8 / 3, rel=.02)


def test_photo_metadata_is_removed(st):
    ex = Image.Exif()
    ex[0x010F] = "GeheimeKamera"
    buf = io.BytesIO()
    Image.new("RGB", (50, 40), (1, 2, 3)).save(buf, "JPEG", exif=ex)
    assert b"GeheimeKamera" in buf.getvalue()
    p = pa.api_photo_add(st, {"name": "a", "data": base64.b64encode(buf.getvalue()).decode()})
    assert b"GeheimeKamera" not in st.photos.path(p["id"]).read_bytes()


def test_bad_photo_input(st):
    with pytest.raises(ValueError):
        pa.api_photo_add(st, {"data": base64.b64encode(b"kein Bild").decode()})
    with pytest.raises(ValueError):
        st.photos.path("../../etc/passwd")
    with pytest.raises(ValueError):
        phototex.quad_of([[0, 0], [10, 10], [10, 0], [0, 10]])        # überkreuzt


def test_umlauts_have_glyphs():
    f = phototex._font(True, 40)
    boxes = {ch: f.getmask(ch).getbbox() for ch in "ÄÖÜß°"}
    assert all(boxes.values()) and len({bytes(f.getmask(c)) for c in "ÄÖÜß°"}) == 5


# ------------------------------------------------------------------ Speichern, Öffnen, Einsetzen

def full_recipe(st):
    p = photo(st)
    q = [[10, 290], [390, 290], [390, 10], [10, 10]]
    raw = photo(st, (10, 200, 10))
    return recipe(box(faces={"w0": {"items": [
        {"type": "photo", "photo": p["id"], "quad": q, "rect": None, "raw": {"photo": raw["id"], "quad": q}},
        {"type": "window", "rect": [1, 1, 2, 1], "lit": True, "n": 3, "step": 3},
        {"type": "gate", "rect": [11, 0, 6, 4], "pattern": "schach"}, {"type": "door", "rect": [18, 0, 1, 2], "glass": True},
        {"type": "text", "text": "LOEMÜHLE", "rect": [2, 4, 8, .6], "italic": True},
        {"type": "area", "rect": [0, 0, 20, .3], "mat": "beton"}]}}),
        box("k2", shape="ngon", n=8, d=5, z=5.2, h=3, top=1.2), photos=[p, raw]), p, raw


def test_save_writes_model_textures_and_reopens(st):
    r, p, raw = full_recipe(st)
    d = pa.api_photo_save(st, {"recipe": r})
    it, folder = d["item"], userlib.item_dir(d["item"]["id"])
    obj = (folder / "modell.obj").read_text()
    assert obj.startswith("I\n800\nOBJ") or obj.startswith("A\n800\nOBJ")
    for key in ("TEXTURE ", "TEXTURE_LIT ", "TEXTURE_NORMAL"):
        name = next(ln for ln in obj.splitlines() if ln.startswith(key)).split()[-1]
        with Image.open(folder / name) as im:
            assert all(v & (v - 1) == 0 for v in im.size) and max(im.size) <= 4096
    assert "NORMAL_METALNESS" in obj
    ys = [float(ln.split()[2]) for ln in obj.splitlines() if ln.startswith("VT")]
    assert min(ys) >= -1e-6 and max(ys) == pytest.approx(it["height_m"], abs=.1)
    # Vorlage und alle Fotos (auch das unretuschierte) liegen dabei; geht auch auf einem anderen PC
    assert {f"foto_{p['id']}.jpg", f"foto_{raw['id']}.jpg"} <= {x.name for x in folder.iterdir()}
    for f in st.photos.folder.iterdir():
        f.unlink()
    o = pa.api_photo_open(st, {"id": it["id"]})
    assert o["recipe"]["bodies"] == r["bodies"] and st.photos.path(p["id"]).is_file()
    # Speichern unter derselben id ersetzt den Eintrag
    o["recipe"]["bodies"][0]["h"] = 9
    again = pa.api_photo_save(st, {"recipe": o["recipe"], "id": it["id"]})["item"]
    assert again["id"] == it["id"] and len(userlib.items()) == 1 and again["height_m"] > it["height_m"]
    assert len(list(folder.glob("textur_*"))) == 3                     # keine alten Texturen übrig


def test_scene_reports_missing_photo_instead_of_failing(st):
    r = recipe(box(faces={"w0": {"items": [{"type": "photo", "photo": "0" * 16, "quad": [[0, 9], [9, 9], [9, 0], [0, 0]], "rect": None}]}}))
    sc = pa.api_photo_scene(st, {"recipe": r})
    assert sc["problems"] and len(sc["faces"]) >= 5
    with pytest.raises(ValueError):
        pa.api_photo_save(st, {"recipe": r})
    assert userlib.items() == []                                       # nichts Halbes in der Bibliothek


def test_built_pack_has_model_but_no_photos(st, xp, monkeypatch, tmp_path):  # noqa: F811
    r, *_ = full_recipe(st)
    it = pa.api_photo_save(st, {"recipe": r})["item"]
    fake_dsftool(monkeypatch)
    b = la.building_from_item(it, *AT, 30)
    build_project(Project.from_json(project(b)), xp, tmp_path / "out")
    files = {x.name for x in (tmp_path / "out").rglob("*") if x.is_file()}
    assert "modell.obj" in files and any(n.startswith("textur_") for n in files)
    assert not any(n.startswith("foto_") or n in ("vorlage.json", "item.json") for n in files)


def test_start_from_map_building_keeps_place_and_size(st):
    a = pb("a", m_ring(30, 14, 20), category="hangar", height_m=7.0)
    at2 = place_ring([(0, 12)], AT, 20)[0]
    near = pb("n", m_ring(10, 10, 20, at2), category="small", height_m=12.0)
    far = pb("f", m_ring(10, 10, 20, (AT[0] + .002, AT[1])), category="small", height_m=5.0)
    d = pa.api_photo_start(st, {"project": project(a, near, far), "building": "a"})
    b = d["recipe"]["bodies"][0]
    assert b["shape"] == "box" and (b["l"], b["w"]) == pytest.approx((30, 14), abs=.1)
    assert [n["id"] for n in d["neighbors"]] == ["n"] and d["neighbors"][0]["body"]["y"] == pytest.approx(12, abs=.1)
    r = d["recipe"]
    r["bodies"].append({**d["neighbors"][0]["body"], "id": "k2"})
    r["replaces"].append("n")
    it = pa.api_photo_save(st, {"recipe": r})["item"]
    p = project(a, near, far)
    got = pa.api_photo_place(st, {"project": p, "id": it["id"], "replaces": r["replaces"]})
    assert set(got["exclude"]) == {"a", "n"} and got["remove"] == []
    # das Modell deckt beide Grundrisse wieder ab
    local = [q for x in (a, near) for q in to_local([tuple(c) for c in x.ring], AT)]
    ring = to_local([tuple(c) for c in got["building"]["ring"]], AT)
    for i in (0, 1):
        assert min(q[i] for q in local) > min(q[i] for q in ring) - .6 and max(q[i] for q in local) < max(q[i] for q in ring) + .6
    # zweites Einsetzen tauscht nur aus und vergisst die Originale nicht
    p["buildings"].append(got["building"])
    for x in p["buildings"]:
        x["excluded"] = x["id"] in ("a", "n")
    two = pa.api_photo_place(st, {"project": p, "id": it["id"], "replaces": r["replaces"]})
    assert two["remove"] == [got["building"]["id"]] and set(two["building"]["instead"]) == {"building:a", "building:n"}
    with pytest.raises(ValueError):
        pa.api_photo_place(st, {"project": {**p, "icao": "EDYY"}, "id": it["id"]})


# ------------------------------------------------------------------ Ersetzen

def test_replace_building_by_library_item(st):
    it = saved(st)
    a = pb("a", m_ring(30, 12, 65), height_m=6.0)
    d = replace.api_replace(st, {"project": project(a), "target": {"building": "a"}, "library": it["id"]})
    n = d["building"]
    assert d["exclude"] == ["a"] and n["instead"] == ["building:a"] and userlib.ref_id(n["obj"]) == it["id"]
    assert distance_m(centroid([tuple(p) for p in n["ring"]]), AT) < .5
    diff = (oriented_dims([tuple(p) for p in n["ring"]])[2] - oriented_dims([tuple(p) for p in a.ring])[2]) % 180
    assert min(diff, 180 - diff) < 1.5                                 # Längsachsen liegen aufeinander
    # Ersatz noch einmal ersetzen: Original bleibt gemerkt, der erste Ersatz verschwindet
    p = project(a)
    p["buildings"][0]["excluded"] = True
    p["buildings"].append(n)
    e = replace.api_replace(st, {"project": p, "target": {"building": n["id"]}, "library": it["id"]})
    assert e["remove"] == [n["id"]] and e["exclude"] == [] and e["building"]["instead"] == ["building:a"]


def test_replace_at_own_site_covers_all_rebuilt_buildings(st):
    it = saved(st, site={"icao": "EDXX", "lon": AT[0], "lat": AT[1], "heading": 40.0})
    left = pb("l", m_ring(9, 9, 40, place_ring([(-5, 0)], AT, 40)[0]))
    right = pb("r", m_ring(9, 9, 40, place_ring([(5, 0)], AT, 40)[0]))
    other = pb("o", m_ring(9, 9, 40, place_ring([(16, 0)], AT, 40)[0]))
    d = replace.api_replace(st, {"project": project(left, right, other), "target": {"building": "l"}, "library": it["id"]})
    assert set(d["exclude"]) == {"l", "r"} and d["building"]["heading"] == 40
    # daneben angeklickt: normal an der angeklickten Stelle einsetzen
    d = replace.api_replace(st, {"project": project(left, right, other), "target": {"building": "o"}, "library": it["id"]})
    assert d["exclude"] == ["o"]


def test_replace_by_xplane_facade_keeps_footprint(st):
    a = pb("a", m_ring(30, 12, 65), height_m=6.0)
    d = replace.api_replace(st, {"project": project(a), "target": {"building": "a"}, "fit": True, "category": "small", "subtype": "",
                                 "model": "lib/airport/buildings/utility/garage/6m/garage_1.fac"})
    assert d["building"]["ring"] == a.ring and d["building"]["height_m"] == 6.0
    assert Project.from_json({**project(a), "buildings": [d["building"]]}).buildings[0].instead == ["building:a"]


def test_replace_base_object(st, xp):  # noqa: F811
    it = saved(st)
    p = project(base={"kind": "default", "choices": {}})
    key = load(xp, p["base"]).items[0].key
    d = replace.api_replace(st, {"project": p, "target": {"base": key}, "library": it["id"]})
    assert d["choices"] == {key: "removed"} and d["building"]["instead"] == ["base:" + key]


# ------------------------------------------------------------------ Weitergabe

def test_zip_round_trip(st, monkeypatch, tmp_path):
    r, *_ = full_recipe(st)
    it = pa.api_photo_save(st, {"recipe": r})["item"]
    monkeypatch.setenv("HOME", str(tmp_path)), monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    z = Path(pa.api_library_export(st, {"id": it["id"]})["path"])
    assert z.parent.name == "Downloads" and Path(pa.api_library_export(st, {"id": it["id"]})["path"]) != z
    la.api_library_delete(st, {"id": it["id"]})
    new = pa.api_library_import(st, {"data": base64.b64encode(z.read_bytes()).decode()})["item"]
    assert new["id"] != it["id"] and userlib.ref_id(new["obj"]) == new["id"] and new["photo"]
    assert pa.api_photo_open(st, {"id": new["id"]})["recipe"]["bodies"] == r["bodies"]


def _zip(**files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, v in files.items():
            z.writestr(n, v)
    return base64.b64encode(buf.getvalue()).decode()


def test_zip_import_refuses_foreign_content(st):
    good = {"id": "x", "name": "A", "category": "hangar", "height_m": 5, "ring": [[0, 0], [1, 0], [1, 1]], "parts": [],
            "facade": None, "obj": "airportbuilder_library/x/a.obj"}
    for files in ({"a.txt": "x"}, {"item.json": "{"}, {"item.json": "[]"}, {"item.json": json.dumps(good)},
                  {"item.json": json.dumps(good), "../a.obj": "x"}, {"item.json": json.dumps(good), "a.obj": "x", "b.exe": "x"},
                  {"item.json": json.dumps({**good, "ring": []}), "a.obj": "x"}):
        with pytest.raises(ValueError):
            pa.api_library_import(st, {"data": _zip(**files)})
    with pytest.raises(ValueError):
        pa.api_library_import(st, {"data": base64.b64encode(b"nein").decode()})
    assert userlib.items() == []
