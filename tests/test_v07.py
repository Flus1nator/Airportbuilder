"""0.7: Flughäfen auf der Karte, Kopieren, eigene Bibliothek, Unterkategorien, Textur-Editor."""
import base64
import io
import json
import math

import pytest
from PIL import Image

from airportbuilder import airports, server, userlib
from airportbuilder import library_api as la
from airportbuilder.aptdat import extract_airport, global_apt_dat
from airportbuilder.assets import textures
from airportbuilder.builder import build_project
from airportbuilder.facades import placement_preview
from airportbuilder.geo import centroid, oriented_dims
from airportbuilder.library import load_library
from airportbuilder.project import Project, ProjectBuilding
from airportbuilder.subtypes import SUBTYPES

from .dsf_fixture import FLAT_FAC, box_obj, fake_dsftool, make_pack
from .test_v06 import HALL, OFFICE, _state, by_name, load, pb, rect, xp  # noqa: F401 (Fixture)

RED, BLUE = (200, 30, 30), (20, 40, 200)


def add_models(root):
    """Garagen, Tank und Tower mit Textur, Normal-Map und Nachtlicht."""
    d = root / "Resources" / "default scenery" / "airport"
    Image.new("RGB", (64, 32), RED).save(d / "objects" / "wand.png")
    Image.new("RGBA", (64, 32), (10, 200, 77, 99)).save(d / "objects" / "wand_NML.png")
    Image.new("RGB", (64, 32), (250, 250, 100)).save(d / "objects" / "wand_LIT.png")
    maps = "TEXTURE wand.png\nTEXTURE_NORMAL 1.5 wand_NML.png\nTEXTURE_LIT wand_LIT.png"
    for name, w, dp, h in (("tank", 12, 12, 9), ("tower", 6, 6, 14), ("trailer", 14, 4, 3)):
        (d / "objects" / f"{name}.obj").write_text(box_obj(w, dp, h).replace("TEXTURE none.png", maps))
    (d / "facades" / "garage.fac").write_text(FLAT_FAC.replace("RING 1", "RING 0"))
    with (d / "library.txt").open("a") as f:
        f.write("""EXPORT lib/airport/Common_Elements/Fuel_Storage/tank_1.obj objects/tank.obj
EXPORT lib/airport/control_towers/small/14m_Germany.obj objects/tower.obj
EXPORT lib/airport/Modern_Airports/Control_Towers/tower_1.obj objects/office.obj
EXPORT lib/US/suburban/Trailer1.obj objects/trailer.obj
EXPORT lib/airport/buildings/utility/garage/6m/garage_1.fac facades/garage.fac
""")
    return d


@pytest.fixture
def st(xp):  # noqa: F811
    add_models(xp)
    return _state(xp)


def project(*b, **kw):
    return Project("EDXX", list(b), base=kw.pop("base", {"kind": "none"}), **kw).to_json()


def png(color, size=(8, 8)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def snapshot(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ Flughäfen

APT = """I
1200 Version

1 420 1 0 AAAA Große Basis Air Base
1302 icao_code AAAA
1302 city Berg
100 60.00 2 0 0.25 1 2 1 09L 51.0 8.0 0 0 2 0 0 0 27R 51.0 8.055 0 0 2 0 0 0
1300 51.0 8.01 90.0 gate heavy|jets A1
1301 E airline
1300 51.0 8.02 90.0 misc fighters M1
1301 F military
1054 118305 Tower

1 100 0 0 GRAS Wiesenplatz
100 20.00 3 0 0.25 0 0 0 18 50.0 7.0 0 0 0 0 0 0 36 50.004 7.0 0 0 0 0 0 0

17 30 0 0 HELI Klinikum
102 H1 50.1 7.1 90 10 10 1 0 0 0.25 0

1 10 0 0 ZUUU [X] Alter Platz
100 20.00 3 0 0.25 0 0 0 18 50.0 7.5 0 0 0 0 0 0 36 50.004 7.5 0 0 0 0 0 0

99
"""


def test_airport_index_and_profile(tmp_path):
    root = tmp_path / "XP"
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    apt.parent.mkdir(parents=True)
    apt.write_text(APT, encoding="utf-8")
    (root / "Custom Scenery" / "Mein GRAS" / "Earth nav data").mkdir(parents=True)
    (root / "Custom Scenery" / "Mein GRAS" / "Earth nav data" / "apt.dat").write_text(
        "I\n1200 Version\n\n1 100 0 0 GRAS Wiesenplatz\n100 20.00 3 0 0.25 0 0 0 18 50.0 7.0 0 0 0 0 0 0 36 50.004 7.0 0 0 0 0 0 0\n99\n")
    m = airports.markers(root, tmp_path / "c", lambda s: None)
    rows = {r[0]: r for r in m["airports"]}
    assert set(rows) == {"AAAA", "GRAS", "HELI"}                       # geschlossene Plätze fehlen
    assert m["keys"][rows["AAAA"][5]] == "heavy" and m["keys"][rows["GRAS"][5]] == "light" and m["keys"][rows["HELI"][5]] == "heli"
    assert m["uses"][rows["AAAA"][6]] == "gemischt" and rows["GRAS"][8] == 1 and rows["AAAA"][8] == 0
    p = airports.profile(root, tmp_path / "c", "aaaa")
    assert p["rwy"][0]["surface_name"] == "Beton" and 3700 < p["rwy"][0]["length"] < 4000 and p["elev_m"] == 128
    assert p["city"] == "Berg" and p["tower"] and p["class_text"].startswith("Airlines")
    assert airports.profile(root, tmp_path / "c", "GRAS")["packs"][0]["name"] == "Mein GRAS"
    for i in rows:
        assert airports.cached_airport(root, i) == extract_airport(global_apt_dat(root), i)
    with pytest.raises(ValueError):
        airports.profile(root, tmp_path / "c", "NIXX")
    # geänderte Datei: Verzeichnis wird neu gelesen
    apt.write_text(APT.replace("Wiesenplatz", "Neuer Name, länger"), encoding="utf-8")
    assert airports.profile(root, tmp_path / "c", "GRAS")["name"].startswith("Neuer")


# ------------------------------------------------------------------ Unterkategorien

def test_subtypes_choose_matching_models(st):
    lib = st.library()
    for cat, sub, path in (("generic", "tank", "Fuel_Storage/tank_1.obj"), ("small", "garage", "garage_1.fac"),
                           ("tower", "small", "14m_Germany.obj"), ("tower", "modern", "tower_1.obj")):
        r = server.api_facades(st, {"category": cat, "subtype": sub, "ring": rect(HALL, 10, 7), "height_m": 5})
        assert r["auto"].endswith(path) and r["auto"] in r["suggested"], (cat, sub)
    # alle Tower zur Auswahl, wenn keine Art gewählt ist
    r = server.api_facades(st, {"category": "tower", "ring": rect(HALL, 8, 8), "height_m": 14})
    assert len(r["suggested"]) == 2
    assert SUBTYPES["generic"].keys() >= {"garage", "barracks", "tank", "radio", "water_tower"}
    assert server.api_facades(st, {"category": "generic", "include_all": True})["all"]
    # unbekannte Art aus einer neueren Version stört nicht
    assert server.api_facades(st, {"category": "generic", "subtype": "gibtsnicht", "ring": rect(HALL, 10, 7)})["auto"]
    assert lib.all_models()


def test_model_follows_long_side(st):
    """Ein quer gebautes Modell liegt längs im Grundriss, nicht quer dazu."""
    b = pb("t", HALL, 4, 14)
    b.category, b.subtype = "residential", "trailer"
    r = la.resolved_building(st, b)
    assert r.obj.endswith("Trailer1.obj")
    out = placement_preview([r], st.library())["t"]["outlines"][0]
    length, width, heading = oriented_dims(out)
    assert length == pytest.approx(14, abs=.1) and width == pytest.approx(4, abs=.1) and heading % 180 == pytest.approx(0, abs=1)


# ------------------------------------------------------------------ Kopieren, Einsetzen, Bibliothek

def test_copy_keeps_look_shape_and_direction(st):
    b = pb("halle", HALL, 30, 12)
    p = project(b)
    c = la.api_copy(st, {"project": p, "target": {"building": "halle"}})
    assert not c["saved"] and c["copy"]["facade"] and c["copy"]["name"] == ""
    n = la.api_place(st, {"copy": c["copy"], "lon": 7.2, "lat": 50.9, "heading": c["heading"]})["building"]
    assert centroid([tuple(q) for q in n["ring"]]) == pytest.approx((7.2, 50.9), abs=1e-6)
    assert oriented_dims([tuple(q) for q in n["ring"]]) == pytest.approx(oriented_dims([tuple(q) for q in b.ring]), abs=.1)
    first = la.resolved_building(st, b)
    assert la.resolved_building(st, ProjectBuilding(**n)).facade == first.facade
    turned = la.api_place(st, {"copy": c["copy"], "lon": 7.2, "lat": 50.9, "heading": c["heading"] + 45})["building"]
    diff = oriented_dims([tuple(q) for q in turned["ring"]])[2] - oriented_dims([tuple(q) for q in n["ring"]])[2]
    assert diff % 180 == pytest.approx(45, abs=.5)


def test_library_item_is_used_at_another_airport(st, tmp_path):
    b = pb("tank", HALL, 30, 12, name="Mein Tank")
    b.category, b.subtype = "generic", "tank"
    it = la.api_library_add(st, {"project": project(b), "target": {"building": "tank"}, "name": "Tank EDXX"})["item"]
    assert it["obj"].endswith("tank_1.obj") and not it["copied"] and "12 × 12 m" in it["size_text"]
    n = la.api_place(st, {"library": it["id"], "lon": 7.9, "lat": 51.2, "heading": 90})["building"]
    assert n["subtype"] == "tank" and n["obj"] == it["obj"] and n["heading"] == 90
    assert la.api_library_update(st, {"id": it["id"], "name": "Neu"})["item"]["name"] == "Neu"
    assert la.api_library(st, {})["items"][0]["name"] == "Neu"
    la.api_library_delete(st, {"id": it["id"]})
    assert la.api_library(st, {})["items"] == []
    for bad in ("../x", "", "a/b"):
        with pytest.raises(ValueError):
            la.api_library_delete(st, {"id": bad})


def test_place_new_model_by_type(st):
    n = la.api_place(st, {"category": "tower", "subtype": "small", "lon": 7.14, "lat": 50.87, "heading": 30})["building"]
    assert n["obj"].endswith("14m_Germany.obj") and n["height_m"] == 14
    assert oriented_dims([tuple(q) for q in n["ring"]])[0] == pytest.approx(6, abs=.1)
    g = la.api_place(st, {"category": "small", "subtype": "garage", "lon": 7.14, "lat": 50.87})["building"]
    assert not g["obj"] and g["height_m"] == 3


def test_library_folder_can_be_changed(st, tmp_path):
    b = pb("a", HALL)
    la.api_library_add(st, {"project": project(b), "target": {"building": "a"}, "name": "Eins"})
    old, new = userlib.base_dir(), tmp_path / "Meine Bibliothek"
    assert la.api_library_dir(st, {"dir": str(new)})["ask"] == 1
    assert userlib.base_dir() == old                                   # erst nach der Antwort
    r = la.api_library_dir(st, {"dir": str(new), "copy": True})
    assert r["copied"] == 1 and userlib.base_dir() == new
    assert [i["name"] for i in la.api_library(st, {})["items"]] == ["Eins"] and any(old.iterdir())
    la.api_library_dir(st, {"dir": "", "copy": False})
    assert userlib.base_dir() == userlib.default_dir()
    with pytest.raises(ValueError):
        la.api_library_dir(st, {"dir": "relativ/ordner"})


# ------------------------------------------------------------------ Textur-Editor

def _edit(st, p, target, **kw):  # noqa: F811
    o = la.api_texture_open(st, {"project": p, "target": target})
    t = o["textures"][0]
    return o, la.api_texture_save(st, {"project": p, "target": target, "name": "Ohne Werbung",
                                       "edits": [{"key": t["key"], "patches": [{"x": 4, "y": 6, "png": png(BLUE)}]}], **kw})


def test_texture_edit_never_touches_originals(st, xp, monkeypatch):  # noqa: F811
    fake_dsftool(monkeypatch)
    before = snapshot(xp / "Resources")
    b = pb("tank", HALL, 12, 12)
    b.category, b.subtype = "generic", "tank"
    p = project(b)
    o, r = _edit(st, p, {"building": "tank"})
    t = o["textures"][0]
    assert (t["w"], t["h"], t["has_normal"], t["has_lit"]) == (64, 32, True, True) and t["uv"]
    assert snapshot(xp / "Resources") == before
    d = userlib.item_dir(r["item"]["id"])
    use = textures([d / r["item"]["obj"].rsplit("/", 1)[-1]])[0]
    assert use.path.parent == d and "_ab" in use.path.name
    im = Image.open(use.path)
    assert im.getpixel((6, 8)) == BLUE and im.getpixel((40, 20)) == RED
    nml, lit = Image.open(next(iter(use.normals))), Image.open(next(iter(use.lits))).convert("RGB")
    assert nml.getpixel((8, 10)) == pytest.approx((128, 128, 77, 99), abs=6) and nml.getpixel((50, 25)) == (10, 200, 77, 99)
    assert max(lit.getpixel((8, 10))) < 20 and lit.getpixel((50, 25)) == (250, 250, 100)
    # im Projekt verwenden und bauen: Modell und Textur liegen im Paket
    p["buildings"][0].update({k: r["building"][k] for k in ("obj", "facade", "parts", "offset", "heading")})
    res = build_project(Project.from_json(p), xp)
    pack = res.output_dir / userlib.PREFIX / r["item"]["id"]
    assert (pack / use.path.name).is_file() and not (pack / "item.json").exists()
    txt = "".join(f.read_text() for f in (res.output_dir / "dsf_text").glob("*.txt")) if (res.output_dir / "dsf_text").is_dir() else ""
    assert not txt or r["item"]["obj"] in txt
    # Bibliothekseintrag gelöscht: Bau läuft weiter, mit Hinweis und Ersatzmodell
    la.api_library_delete(st, {"id": r["item"]["id"]})
    res = build_project(Project.from_json(p), xp)
    assert any("eigenen Bibliothek" in w for w in res.warnings) and not (res.output_dir / userlib.PREFIX).exists()


def test_edit_own_copy_again(st):
    b = pb("tank", HALL, 12, 12)
    b.category, b.subtype = "generic", "tank"
    _, first = _edit(st, project(b), {"building": "tank"})
    lib_target = {"library": first["item"]["id"]}
    p = project(b)
    o = la.api_texture_open(st, {"project": p, "target": lib_target})
    assert o["own"]
    e = [{"key": o["textures"][0]["key"], "patches": [{"x": 30, "y": 6, "png": png((1, 2, 3))}]}]
    r = la.api_texture_save(st, {"project": p, "target": lib_target, "edits": e, "overwrite": True})
    assert r["item"]["id"] == first["item"]["id"] and r["building"] is None
    d = userlib.item_dir(r["item"]["id"])
    im = Image.open(textures([d / r["item"]["obj"].rsplit("/", 1)[-1]])[0].path)
    assert im.getpixel((34, 10)) == (1, 2, 3) and im.getpixel((6, 8)) == BLUE       # beide Änderungen
    assert not [x for x in userlib.base_dir().iterdir() if "~" in x.name]
    with pytest.raises(ValueError, match="nichts verändert"):
        o = la.api_texture_open(st, {"project": p, "target": lib_target})
        la.api_texture_save(st, {"project": p, "target": lib_target, "edits": [
            {"key": o["textures"][0]["key"], "patches": []}]})


def test_original_from_pack_is_copied_and_replaced(st, xp):  # noqa: F811
    """Gebäude eines fremden Pakets: Dateien kopieren, Original und erzeugtes Gebäude weichen der neuen Fassung."""
    pack = make_pack(xp)
    Image.new("RGB", (32, 32), RED).save(pack / "objects" / "none.png")
    before = snapshot(pack)
    cfg = {"kind": "custom", "pack": pack.name, "choices": {}}
    key = next(b.key for n, b in by_name(load(xp, cfg)).items() if n.startswith("Halle A"))
    p = project(pb("nrw", HALL, 28, 18), base=cfg)
    c = la.api_copy(st, {"project": p, "target": {"base": key}})
    assert c["saved"] and userlib.ref_id(c["copy"]["obj"])             # ohne Kopie gäbe es das Modell anderswo nicht
    _, r = _edit(st, p, {"base": key})
    assert snapshot(pack) == before
    p["buildings"].append(r["building"])
    sc = server.api_scene(st, {"project": p})
    assert key not in [b["key"] for b in sc["base"]]
    shown = [o["id"] for o in sc["objects"] if o["kind"] == "generated"] + [b["id"] for b in sc["buildings"]]
    assert shown == [r["building"]["id"]]
    o = next(o for o in sc["objects"] if o["id"] == shown[0])
    orig = by_name(load(xp, cfg))
    ref = next(b for n, b in orig.items() if n.startswith("Halle A")).item
    assert o["heading"] == pytest.approx(ref.heading, abs=.1)
    lon, lat = sc["origin"]
    assert o["x"] == pytest.approx((ref.lon - lon) * 111195 * math.cos(math.radians(lat)), abs=.2)
    assert st.meshes.obj_json(o["ref"], st.library())["tex"]


def test_facade_texture_with_wall_and_roof(st, xp):  # noqa: F811
    d = xp / "Resources" / "default scenery" / "airport" / "facades"
    Image.new("RGB", (32, 32), RED).save(d / "none.png")
    b = pb("f", HALL)
    b.facade = "lib/airport/buildings/utility/flat_building_01.fac"
    o, r = _edit(st, project(b), {"building": "f"})
    assert o["textures"][0]["label"] == "Wand" and r["item"]["facade"].endswith("flat.fac") and not r["item"]["obj"]
    sc = la.api_model_scene(st, {"library": r["item"]["id"]})
    assert sc["buildings"][0]["meshes"] and not sc["buildings"][0]["fallback"]


def test_scene_of_agp_building(st):
    b = pb("g", OFFICE, 30, 20)
    b.obj = "lib/airport/Common_Elements/Hangars/Gray.agp"
    sc = server.api_scene(st, {"project": project(b)})
    assert len(sc["buildings"][0]["parts"]) == 2 and not sc["buildings"][0]["fallback"]


def test_project_from_older_version(st):
    """Projekte aus 0.6 kennen die neuen Felder nicht."""
    p = project(pb("alt", HALL))
    for k in ("subtype", "obj", "parts", "heading", "offset"):
        del p["buildings"][0][k]
    p = json.loads(json.dumps(p))
    assert server.api_scene(st, {"project": p})["buildings"][0]["id"] == "alt"
    assert server.api_placement(st, {"project": p})["items"]["alt"]["note"]
