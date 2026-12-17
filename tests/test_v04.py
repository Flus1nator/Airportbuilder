"""Version 0.4: Texturaufbereitung, Bibliothekszuordnung, Bearbeiten importierter Objekte, 3D-Vorschau."""

import io
import json
import urllib.request

import pytest

from airportbuilder.geo import distance_m
from airportbuilder.imports import apply_imports, imports_base
from airportbuilder.library import closest_path, load_library, parse_library_exports
from airportbuilder.mesh3d import facade_meshes, parse_facade, parse_obj8
from airportbuilder.msfs import import_msfs
from airportbuilder.objmap import pick, resolve, suggest, variants
from airportbuilder.texfx import Material, render_textures, target_size

from .msfs_fixture import LIB_GUID, make_package

LAT, LON = 50.86, 7.14


def _png(size, color=(120, 120, 120, 255)):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", size, color)
    ImageDraw.Draw(im).rectangle((2, 2, size[0] // 2, size[1] // 2), fill=(30, 30, 30, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ Texturen

def test_target_size():
    assert target_size(256, 256) == (1024, 1024)
    assert target_size(512, 256) == (2048, 1024)
    assert target_size(2048, 2048) == (2048, 2048)
    assert target_size(1024, 1024) == (2048, 2048)


def test_render_textures_makes_xp12_maps():
    r = render_textures(_png((64, 64)), Material(metallic=1.0, roughness=0.25), lit_data=_png((64, 64)))
    assert r["albedo"].size == (256, 256) and r["src_px"] == 64 and r["px"] == 256
    n = r["normal"]
    assert n.mode == "RGBA" and n.size == (256, 256)
    # Blau = Metall (voll), Alpha = Glanz (1 - Rauheit, dunkle Stellen etwas matter)
    assert n.getchannel("B").getextrema() == (255, 255)
    assert 100 < n.getchannel("A").getextrema()[1] <= 192
    # Kanten im Bild erzeugen Neigung in der Normal-Map, Flächen bleiben flach (128)
    r_lo, r_hi = n.getchannel("R").getextrema()
    assert r_lo < 120 or r_hi > 136
    assert r["lit"].size == (256, 256)


def test_import_writes_normal_maps_and_library(tmp_path):
    out = tmp_path / "imp"
    data = import_msfs(make_package(tmp_path, LAT, LON), out, log=lambda m: None)
    s = data["summary"]
    assert s["textures_upgraded"] and s["library_types"] == 1
    assert data["library"][0]["guid"] == str(LIB_GUID)
    obj = (out / data["objects"][0]["objs"][0]).read_text()
    assert "TEXTURE_NORMAL ../textures/halle" in obj and "NORMAL_METALNESS" in obj and "GLOBAL_specular 1.0" in obj
    nml = obj.split("TEXTURE_NORMAL ../textures/")[1].split()[0]
    assert (out / "textures" / nml).is_file()
    from PIL import Image
    assert Image.open(out / "textures" / "halle.png").size == (32, 32)    # 8 px -> 4x


def test_import_without_enhance(tmp_path):
    data = import_msfs(make_package(tmp_path, LAT, LON), tmp_path / "imp", log=lambda m: None, enhance=False)
    obj = (tmp_path / "imp" / data["objects"][0]["objs"][0]).read_text()
    assert "TEXTURE_NORMAL" not in obj and not data["summary"]["textures_upgraded"]


# ------------------------------------------------------------------ Library / Zuordnung

LIB = """A
800
LIBRARY
EXPORT lib/airport/Common_Elements/Vehicles/airside_operations/car_01.obj v/car1.obj
EXPORT lib/airport/Common_Elements/Vehicles/airside_operations/car_02.obj v/car2.obj
EXPORT lib/airport/Common_Elements/Vehicles/airside_operations/van_01.obj v/van1.obj
EXPORT lib/airport/aircraft/gliders/ask_21_D5236.obj a/ask.obj
EXPORT lib/airport/landscape/windsock.obj l/ws.obj
DEPRECATED
EXPORT lib/airport/Common_Elements/Vehicles/old_car_1.obj v/old.obj
EXPORT lib/airport/aircraft/GA/Cessna_172.obj a/c172.obj
PUBLIC
EXPORT lib/airport/hangars/flat/white_1.fac f/h.fac
"""


def _lib(tmp_path):
    p = tmp_path / "X" / "Resources" / "default scenery" / "airport scenery" / "library.txt"
    p.parent.mkdir(parents=True)
    p.write_text(LIB)
    return tmp_path / "X"


def test_deprecated_sections(tmp_path):
    root = _lib(tmp_path)
    dep = set()
    parse_library_exports(root / "Resources" / "default scenery" / "airport scenery" / "library.txt", ".obj", dep)
    assert dep == {"lib/airport/Common_Elements/Vehicles/old_car_1.obj", "lib/airport/aircraft/GA/Cessna_172.obj"}
    lib = load_library(root)
    assert "lib/airport/aircraft/GA/Cessna_172.obj" not in lib.current_objects()
    assert lib.facades == ["lib/airport/hangars/flat/white_1.fac"]
    # alter Pfad -> aktuelles Objekt mit gleichem Wort; ohne Gemeinsamkeit kein Ersatz
    assert lib.xp12_path("lib/airport/Common_Elements/Vehicles/old_car_1.obj").endswith("car_01.obj")
    assert lib.xp12_path("lib/airport/aircraft/GA/Cessna_172.obj") is None
    assert closest_path("lib/x/y/z.obj", []) is None


def test_suggest_and_variants():
    objs = ["lib/airport/Common_Elements/Vehicles/airside_operations/car_01.obj",
            "lib/airport/Common_Elements/Vehicles/airside_operations/car_02.obj",
            "lib/airport/Common_Elements/Vehicles/airside_operations/van_01.obj",
            "lib/airport/aircraft/gliders/ask_21_D5236.obj", "lib/airport/landscape/windsock.obj"]
    assert suggest("ASO_Car_Sedan01", objs)[0].endswith("car_01.obj")
    assert suggest("Generic_Glider_Trailer", objs)[1] == "Segelflug-Anhänger"
    assert suggest("ASK21_static", objs)[0].endswith("ask_21_D5236.obj")
    assert suggest("Windsock_Pole", objs)[0].endswith("windsock.obj")
    assert suggest("Human_Pilot_02", objs) == (None, "Person")
    assert suggest("unbekannt", objs) == (None, "")
    assert len(variants(objs[0], objs)) == 2
    m = {"xp": objs[0], "vary": True}
    assert {pick(m, objs, f"g:{i}") for i in range(20)} == set(objs[:2])


def test_resolve_user_map_upgrades_old_path(tmp_path):
    lib = load_library(_lib(tmp_path))
    user = {"g1": {"xp": "lib/airport/Common_Elements/Vehicles/old_car_1.obj", "vary": False}}
    r = resolve("g1", user, {}, lib.current_objects(), lib.xp12_path)
    assert r["source"] == "eigene" and r["xp"].endswith("car_01.obj") and r["upgraded_from"].endswith("old_car_1.obj")
    r = resolve("g2", {}, {"g2": "Car_Hatchback"}, lib.current_objects(), lib.xp12_path)
    assert r["source"] == "name" and r["vary"] and r["xp"].endswith(("car_01.obj", "car_02.obj"))
    assert resolve("g3", {}, {}, lib.current_objects())["xp"] is None


# ------------------------------------------------------------------ Importierte Objekte bearbeiten

def _entry(tmp_path):
    cache = tmp_path / "local" / "Airportbuilder" / "cache"
    out = imports_base(cache) / "EDXX" / "msfs_test"
    import_msfs(make_package(tmp_path, LAT, LON), out, log=lambda m: None)
    return cache, {"id": "msfs_test", "dir": str(out), "enabled": True, "replace_generated": True,
                   "use_library": True, "title": "t", "edits": {}}


def _near():
    from airportbuilder.buildings import Building
    return Building("nrw:1", [(LON - 0.00005, LAT - 0.00005), (LON + 0.00005, LAT - 0.00005),
                              (LON + 0.00005, LAT + 0.00005), (LON - 0.00005, LAT + 0.00005)], "hangar", 6, "x", 80)


def test_excluded_import_brings_back_generated(tmp_path):
    cache, entry = _entry(tmp_path)
    keep, extra, replaced, _ = apply_imports([_near()], [entry], cache, log=lambda m: None)
    assert replaced == {"nrw:1"} and len(extra) == 1
    for state in ("excluded", "replaced"):
        entry["edits"] = {"o:0": {"state": state}}
        keep, extra, replaced, _ = apply_imports([_near()], [entry], cache, log=lambda m: None)
        assert not replaced and [b.osm_id for b in keep] == ["nrw:1"] and not extra


def test_moved_and_rotated_import(tmp_path):
    cache, entry = _entry(tmp_path)
    new = (LON + 0.001, LAT + 0.0005)
    entry["edits"] = {"o:0": {"lon": new[0], "lat": new[1], "heading": 0}}
    keep, extra, replaced, _ = apply_imports([_near()], [entry], cache, log=lambda m: None)
    assert not replaced                                   # Modell steht jetzt woanders
    b = extra[0]
    assert distance_m(b.pos, new) < 0.01 and b.heading_deg == 0
    from airportbuilder.geo import oriented_box
    _, length, width, heading = oriented_box(b.ring)      # Kurs 0: 20 m lange Achse Ost-West
    assert abs(length - 20) < 0.2 and abs(heading % 180 - 90) < 1


def test_library_objects_mapped(tmp_path):
    cache, entry = _entry(tmp_path)
    objs = ["lib/airport/Common_Elements/Vehicles/airside_operations/car_01.obj"]
    user = {str(LIB_GUID): {"xp": objs[0], "vary": False, "heading_offset": 180}}
    _, extra, _, _ = apply_imports([], [entry], cache, log=lambda m: None, user_map=user, names={}, objects=objs)
    lib = [b for b in extra if b.osm_id.endswith(":L0")]
    assert len(lib) == 1 and lib[0].obj == objs[0] and lib[0].heading_deg == 180.0
    entry["edits"] = {"l:0": {"state": "excluded"}}
    _, extra, _, _ = apply_imports([], [entry], cache, log=lambda m: None, user_map=user, names={}, objects=objs)
    assert not [b for b in extra if b.osm_id.endswith(":L0")]
    entry["edits"], entry["use_library"] = {}, False
    _, extra, _, _ = apply_imports([], [entry], cache, log=lambda m: None, user_map=user, names={}, objects=objs)
    assert not [b for b in extra if b.osm_id.endswith(":L0")]


# ------------------------------------------------------------------ 3D

FAC = """A
1000
FACADE
RING 1
TEXTURE wall.png
SHADER_ROOF
TEXTURE roof.png
ROOF_SCALE 10 10
FLOOR f
ROOF_HEIGHT 4.0
SEGMENT 0
MESH 0 20000 1 4 6
VERTEX 0 0 0 0 0 1 0 0
VERTEX 0 4 0 0 0 1 0 1
VERTEX 0 4 -5 0 0 1 1 1
VERTEX 0 0 -5 0 0 1 1 0
IDX 0 1 2 0 2 3
WALL 0 10000 0 0 x
SPELLING 0
SPELLING 0 0
"""


def test_facade_mesh(tmp_path):
    p = tmp_path / "f.fac"
    p.write_text(FAC)
    (tmp_path / "wall.png").write_bytes(_png((8, 8)))
    fac = parse_facade(p)
    assert fac.ring and fac.wall_tex == tmp_path / "wall.png" and fac.roof_tex is None
    walls, roof = facade_meshes(fac, [[(0, 0), (20, 0), (20, 10), (0, 10)]], 4)
    # 20-m-Wand: Spelling "0 0" (10 m) gestreckt auf 20 m; 10-m-Wand: "0 0" passt genau
    assert len(walls.idx) // 3 == 4 * 2 * 2
    xs, zs = walls.pos[0::3], walls.pos[2::3]
    assert min(xs) == 0 and max(xs) == 20 and min(zs) == -10 and max(zs) == 0
    assert max(walls.pos[1::3]) == 4 and roof.pos[1] == 4 and len(roof.idx) == 6


def test_obj8_first_lod(tmp_path):
    p = tmp_path / "o.obj"
    p.write_text("I\n800\nOBJ\nTEXTURE t.png\nPOINT_COUNTS 4 0 0 6\n"
                 "VT 0 0 0 0 1 0 0 0\nVT 1 0 0 0 1 0 1 0\nVT 1 0 -1 0 1 0 1 1\nVT 0 0 -1 0 1 0 0 1\n"
                 "IDX 0\nIDX 1\nIDX 2\nIDX 0\nIDX 2\nIDX 3\n"
                 "ATTR_LOD 0 1000\nTRIS 0 3\nATTR_LOD 1000 5000\nTRIS 3 3\n")
    (tmp_path / "t.dds").write_bytes(b"x")
    m = parse_obj8(p)
    assert len(m.idx) == 3 and len(m.pos) == 9 and m.texture == tmp_path / "t.dds"


def test_server_scene_and_libmap(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    import airportbuilder.project as proj
    from .fixtures import OVERPASS
    monkeypatch.setattr(proj, "fetch_overpass", lambda *a, **k: OVERPASS)
    from airportbuilder.server import start_server
    from .test_v02 import _xplane
    root = _xplane(tmp_path)
    lib = root / "Resources" / "default scenery" / "airport scenery"
    (lib / "objects").mkdir()
    (lib / "objects" / "car.obj").write_text("I\n800\nOBJ\nPOINT_COUNTS 3 0 0 3\nVT 0 0 0 0 1 0 0 0\n"
                                             "VT 1 0 0 0 1 0 1 0\nVT 0 0 -1 0 1 0 0 1\nIDX 0\nIDX 1\nIDX 2\nTRIS 0 3\n")
    with open(lib / "library.txt", "a") as f:
        f.write("EXPORT lib/airport/Common_Elements/Vehicles/airside_operations/car_01.obj objects/car.obj\n")
    srv, st, url = start_server()
    base = url.split("/?")[0]

    def call(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data=data, headers={"X-Token": st.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    try:
        call("/api/settings", {"xplane_root": str(root), "use_nrw": False})
        pkg = make_package(tmp_path, 50.865, 7.141)
        d = call("/api/open", {"icao": "EDXX"})
        proj_json = d["project"]
        imp = call("/api/import", {"icao": "EDXX", "source": str(pkg)})
        assert imp["types"][0]["guid"] == str(LIB_GUID) and imp["types"][0]["xp"] is None
        assert len(imp["library"]) == 1 and not imp["old_format"]
        proj_json["imports"] = [imp["entry"]]
        car = "lib/airport/Common_Elements/Vehicles/airside_operations/car_01.obj"
        m = call("/api/libmap", {"guid": str(LIB_GUID), "xp": car, "vary": False})
        assert m["mapping"]["xp"] == car and m["mapping"]["source"] == "eigene"
        with pytest.raises(urllib.error.HTTPError):
            call("/api/libmap", {"guid": str(LIB_GUID), "xp": "lib/gibt/es/nicht.obj"})
        sc = call("/api/scene", {"project": proj_json})
        kinds = {o["kind"] for o in sc["objects"]}
        assert {"import", "library"} <= kinds and sc["buildings"]
        assert all(b["meshes"] for b in sc["buildings"])
        lib_obj = next(o for o in sc["objects"] if o["kind"] == "library")
        assert lib_obj["id"] == f"imp:{imp['entry']['id']}:l:0" and lib_obj["ref"] == car
        mesh = call("/api/mesh?ref=" + urllib.parse.quote(car))
        assert len(mesh["idx"]) == 3
        imp_obj = next(o for o in sc["objects"] if o["kind"] == "import")
        mesh = call("/api/mesh?ref=" + urllib.parse.quote(imp_obj["ref"]))
        assert mesh["tex"] and len(mesh["idx"]) > 0
        with urllib.request.urlopen(f"{base}/api/tex?k={mesh['tex']}&t={st.token}") as r:
            assert r.read()[:4] == b"\x89PNG"
        with pytest.raises(urllib.error.HTTPError):
            call("/api/mesh?ref=" + urllib.parse.quote("imports/../../etc/passwd"))
        rep = call("/api/import_replace", {"project": proj_json, "entry_id": imp["entry"]["id"], "index": 0})
        assert rep["building"]["category"] == "hangar" and rep["building"]["source"] == "import"
        with urllib.request.urlopen(f"{base}/static/viewer.js") as r:
            assert r.headers["Content-Type"].startswith("text/javascript")
    finally:
        srv.shutdown()


def test_fix_up_axis_rights_z_up_model():
    from airportbuilder.msfs import MeshPart, fix_up_axis
    # Quader 4 x 6 (Höhe) x 2, mit Z-oben exportiert: Höhe zeigt nach -z, Fassade (+y-Seite)
    # nach oben. Boden liegt bei z = 0.
    def v(x, y, z):
        return (x, y, z, 0.0, 0.0, 0.0, 1.0, 0.0)
    tri_floor = (v(0, -1, 0), v(4, -1, 0), v(4, 1, 0))
    tri_roof = (v(0, -1, -6), v(4, 1, -6), v(4, -1, -6))
    tri_front = (v(0, 1, 0), v(0, 1, -6), v(4, 1, -6))   # Fassade, Normale +y
    part = MeshPart(texture="t.png", lit=None, blend=False, tris=[tri_floor, tri_roof, tri_front])
    assert fix_up_axis([part])
    ys = [p[1] for t in part.tris for p in t]
    assert min(ys) == pytest.approx(0) and max(ys) == pytest.approx(6)
    front = part.tris[2]
    assert all(p[2] == pytest.approx(-1) for p in front)       # Fassade zeigt jetzt nach vorn (-z)
    assert front[0][5:] == pytest.approx((0.0, 0.0, -1.0))     # Normale (0,1,0) -> (0,0,-1)
    # Ein normales Y-oben-Modell bleibt unverändert.
    ok = MeshPart(texture="t.png", lit=None, blend=False, tris=[(v(0, 0, 0), v(4, 0, 0), v(4, 6, 0))])
    assert not fix_up_axis([ok])


def test_reimport_replaces_previous_entry():
    from airportbuilder.project import Project, add_import
    old = {"id": "msfs_a", "source": "C:\\\\MSFS\\\\edlb\\\\", "title": "EDLB", "enabled": False,
           "summary": {"converted": 3}, "edits": {"o:1": {"state": "excluded"}}}
    other = {"id": "msfs_b", "source": "C:/x/eddg", "title": "EDDG", "summary": {"converted": 5}}
    new = {"id": "msfs_c", "source": "c:/msfs/edlb", "title": "EDLB", "enabled": True,
           "summary": {"converted": 3}, "edits": {}}
    res = add_import([old, other], new)
    assert [e["id"] for e in res] == ["msfs_b", "msfs_c"]
    assert res[-1]["edits"] == {"o:1": {"state": "excluded"}} and res[-1]["enabled"] is False
    # Projekte aus 0.4.1 mit doppeltem Eintrag werden beim Laden bereinigt.
    p = Project.from_json({"icao": "EDLB", "imports": [old, other, new]})
    assert [e["id"] for e in p.imports] == ["msfs_b", "msfs_c"]
    # Andere Modellzahl: alte Bearbeitungen passen nicht mehr und werden nicht übernommen.
    new2 = dict(new, summary={"converted": 4})
    assert add_import([old], new2)[-1]["edits"] == {}
