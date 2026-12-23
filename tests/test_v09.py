"""0.9.0: Gebäude selbstständig aus Fotos erzeugen, X-Plane-Szenerien importieren."""
import base64
import io
import math
import time
import zipfile

import cv2
import numpy as np
import pytest
from PIL import Image

from airportbuilder import auto_api, autobake, autofit, photomodel, userlib, vision, xpimport
from airportbuilder import photo_api as pa
from airportbuilder.builder import build_project
from airportbuilder.geo import centroid, to_local
from airportbuilder.project import Project

from .dsf_fixture import box_obj, fake_dsftool, text_to_dsf
from .test_v06 import _state, xp  # noqa: F401 (Fixture)
from .test_v07 import add_models, project
from .test_v08 import AT, box, m_ring, pb, recipe

SKY, GROUND = (230, 170, 90), (70, 90, 80)              # BGR
WALLS = {"w0": (60, 60, 220), "w1": (60, 200, 60), "w2": (200, 60, 200), "w3": (40, 200, 220), "roof": (60, 60, 60)}


@pytest.fixture
def st(xp):  # noqa: F811
    add_models(xp)
    return _state(xp)


def scene(cam, bodies, w=960, h=640):
    """Künstliches Foto: jede Wand einfarbig mit einem dunklen Tor in der unteren Mitte der Vorderseite."""
    mesh = autofit.mesh_of(bodies)
    y = np.arange(h)
    horizon = h / 2 + math.tan(cam[4]) * cam[6] * w
    im = np.where((y < horizon)[:, None, None], SKY, GROUND) * np.ones((h, w, 1))
    ids = autofit.idmap(np.array(cam), mesh, w, h)
    for i, key in enumerate(mesh[3]):
        im[ids == i + 1] = WALLS[key.split("/")[1]]
    return im.astype(np.uint8)


def truth(im, longest=1024):
    """Ersatz für das Netz: Klassen aus den bekannten Farben."""
    im = cv2.resize(im, (im.shape[1] // 2, im.shape[0] // 2), interpolation=cv2.INTER_NEAREST).astype(int)
    names = vision._names()
    lab = np.full(im.shape[:2], names.index("building"), np.uint8)
    lab[np.abs(im - SKY).sum(2) < 60] = names.index("sky")
    lab[np.abs(im - GROUND).sum(2) < 60] = names.index("road")
    return lab


# ------------------------------------------------------------------ Bilderkennung und Kamera

def test_network_runs_and_finds_sky():
    im = np.zeros((480, 640, 3), np.uint8)
    im[:300] = (235, 180, 110)
    im[300:] = (90, 95, 95)
    lab = vision.classes(im, 512)
    assert lab.shape[0] > 100 and lab.max() < 150 and len(vision._names()) == 150
    assert (vision.groups(lab)[: lab.shape[0] // 3] == vision.SKY).mean() > .8


def test_camera_projection_and_visible_faces():
    mesh = autofit.mesh_of([box()])                                     # 20 x 10 x 5 m
    cam = np.array([0, -30, 1.7, 0, 0, 0, 1.0])
    uv, z = autofit.project(cam, np.array([[0, -5, 1.7], [10, -5, 1.7], [0, -5, 4.2]]), 1000, 600)
    assert uv[0] == pytest.approx([500, 300]) and z[0] == pytest.approx(25)
    assert uv[1] == pytest.approx([900, 300]) and uv[2] == pytest.approx([500, 200])
    seen = {mesh[3][i - 1] for i in np.unique(autofit.idmap(cam, mesh, 1000, 600)) if i}
    assert seen == {"k1/w0"}


def test_cma_finds_minimum():
    goal = np.array([3., -2., .5])
    v, x = autofit.cma(lambda p: float((((p - goal) * [1, 5, 20]) ** 2).sum()), [0, 0, 0], [1, 1, 1], 2000)
    assert v < 1e-3 and x == pytest.approx(goal, abs=.05)


def test_tower_gets_a_cab_and_other_roofs_are_tried():
    low, high = box(), box("k2", l=8, w=8, h=13, x=14)
    assert auto_api.tower_candidate([low, high]) == "k2" and auto_api.tower_candidate([low]) is None
    s = autofit.Shape([low, high], "k2")
    b = s.build(s.x0)
    assert [x["id"] for x in b] == ["k1", "k2", "k2k"] and b[2]["z"] == pytest.approx(b[1]["h"] + .2)
    assert b[2]["z"] + b[2]["h"] == pytest.approx(13 * .93, abs=.01) and s.off(s.x0) == 0
    assert len(autofit.variants([low, high], "k2", True)) == 2
    assert [v[0][0]["roof"]["type"] for v in autofit.variants([low], None, False)] == ["flat", "gable"]
    photomodel.check({"bodies": b})


def _wait(st, seconds=400):
    end = time.time() + seconds
    while not (s := auto_api.api_auto_status(st, {}))["done"]:
        assert time.time() < end
        time.sleep(.1)
    return s


def test_building_from_photo_without_help(st, monkeypatch):
    """Nur Grundriss und ungefähre Höhe sind bekannt: Kamera, Höhe und Wandfarben müssen herauskommen."""
    monkeypatch.setenv("AIRPORTBUILDER_SERIAL", "1")
    monkeypatch.setattr(vision, "classes", truth)
    autofit._photo.cache_clear()
    im = scene([22, -27, 1.7, -.62, .06, 0, .9], [box(h=6.0)])
    data = base64.b64encode(cv2.imencode(".png", im)[1].tobytes()).decode()
    p = pa.api_photo_add(st, {"name": "a.png", "data": data})
    auto_api.api_auto_start(st, {"recipe": recipe(box(h=5.0)), "photos": [p], "sure_roof": True})
    with pytest.raises(ValueError):
        auto_api.api_auto_start(st, {"recipe": recipe(), "photos": [p]})
    s = _wait(st)
    assert not s["error"], s["error"]
    r = s["result"]
    assert r["photos"][0]["used"] and r["photos"][0]["lines"]
    b = r["recipe"]["bodies"][0]
    assert b["h"] == pytest.approx(6.0, abs=.6)
    for wall in ("w0", "w1"):
        spec = b["faces"][wall]
        assert spec["items"][0]["type"] == "photo"
        rgb = [int(spec["color"][i:i + 2], 16) for i in (1, 3, 5)]
        assert np.argmax(rgb) == {"w0": 0, "w1": 1}[wall]
    assert "items" not in b["faces"]["w2"]                              # Rückseite: nur Farbe
    it = pa.api_photo_save(st, {"recipe": {**r["recipe"], "name": "Auto"}})["item"]
    assert (userlib.item_dir(it["id"]) / "modell.obj").is_file()
    again = pa.api_photo_open(st, {"id": it["id"]})["recipe"]
    assert again["bodies"][0]["faces"]["w0"]["items"]
    # Auswahl ändern rechnet nur die Texturen neu; ganz ohne Foto geht es nicht
    with pytest.raises(ValueError):
        auto_api.api_auto_again(st, {"use": {p["id"]: False}})
    auto_api.api_auto_again(st, {"use": {p["id"]: True}})
    assert not _wait(st, 60)["error"]


def test_cancel_and_bad_input(st, monkeypatch):
    monkeypatch.setenv("AIRPORTBUILDER_SERIAL", "1")
    with pytest.raises(ValueError):
        auto_api.api_auto_start(st, {"recipe": recipe(), "photos": []})
    with pytest.raises(ValueError):
        auto_api.api_auto_again(st, {})
    job = auto_api.Job()
    job.stop.set()
    st.auto = job
    auto_api._work(st, job, [{"path": "x", "focal": None}], recipe(), True)
    assert job.done and job.error == "Abgebrochen."


def test_cars_are_replaced_by_the_wall():
    img = np.full((200, 400, 3), 220, np.uint8)
    img[140:, 100:200] = 10
    hole = np.zeros((200, 400), bool)
    hole[130:, 90:210] = True
    out = autobake._fill(img, hole, 60)
    assert out[150:, 110:190].mean() > 200 and (out[:100] == img[:100]).all()


def test_patch_takes_second_photo_only_where_it_fits():
    img, ok = np.full((120, 240, 3), 200, np.float32), np.ones((120, 240), bool)
    ok[40:80, 60:100] = ok[40:80, 160:200] = False
    other = np.full((120, 240, 3), 200, np.uint8)
    other[20:100, 140:220] = (0, 0, 255)                                # hier steht im zweiten Foto etwas davor
    _, got = autobake._patch(img, ok.copy(), other, np.ones((120, 240), bool), 40)
    assert got[60, 80] and not got[60, 180]


def test_walls_in_shade_get_the_same_brightness():
    b = {k: {"image": np.full((4, 4, 3), v, np.uint8), "color": np.array([v] * 3, float)} for k, v in
         (("k1/w0", 220), ("k1/w1", 110), ("k2/w0", 40), ("k2/w1", 30))}
    autobake.even_light(b)
    assert b["k1/w1"]["image"].mean() == pytest.approx(220, abs=2) and b["k2/w1"]["image"].mean() == 30


def test_focal_length_is_read_but_not_stored(st):
    im, buf = Image.new("RGB", (360, 240), (9, 90, 200)), io.BytesIO()
    ex = Image.Exif()
    ex.get_ifd(0x8769)[41989] = 28
    im.save(buf, "JPEG", exif=ex)
    p = pa.api_photo_add(st, {"name": "a.jpg", "data": base64.b64encode(buf.getvalue()).decode()})
    assert p["focal"] == pytest.approx(28 / 36, abs=.01)
    with Image.open(st.photos.path(p["id"])) as got:
        assert not got.getexif()


def test_start_from_object_of_the_base_scenery(st):
    p = project(pb("n", m_ring(10, 10, 0, (7.1403, 50.866)), height_m=5), base={"kind": "default"})
    from airportbuilder.base import load_base
    base = load_base(st.root, st.airport("EDXX"), p["base"], st.library())
    b = next(i for i in base.items if i.building and i.item.path.endswith("Gray.agp"))
    d = pa.api_photo_start(st, {"project": p, "target": {"base": b.key}})
    assert d["recipe"]["replaces"] == [] and d["recipe"]["site"]["icao"] == "EDXX" and not d["sure_roof"]
    assert sorted((d["recipe"]["bodies"][0]["l"], d["recipe"]["bodies"][0]["w"])) == pytest.approx([20, 30], abs=.2)


# ------------------------------------------------------------------ X-Plane-Szenerie importieren

DSF = """PROPERTY sim/overlay 1
PROPERTY sim/west 7
PROPERTY sim/east 8
PROPERTY sim/north 51
PROPERTY sim/south 50
OBJECT_DEF objects/Tower und Halle.obj
OBJECT_DEF lib/airport/vehicles/truck_1.obj
OBJECT_DEF lib/fehlt/nicht_da.obj
OBJECT 0 7.150000 50.866000 342.5
OBJECT 1 7.151000 50.866000 10
OBJECT 1 7.151200 50.866000 20
OBJECT 2 7.151300 50.866000 20
OBJECT 0 7.900000 50.100000 0
"""


def pack(folder):
    d = folder / "Meine Szenerie"
    (d / "Earth nav data" / "+50+000").mkdir(parents=True)
    (d / "objects").mkdir()
    (d / "Earth nav data" / "+50+000" / "+50+007.dsf").write_bytes(text_to_dsf(DSF.replace("OBJECT 0 7.900000 50.100000 0\n", "")))
    # Ursprung liegt absichtlich nicht in der Mitte des Modells
    obj = "\n".join(" ".join([t[0], str(float(t[1]) + 10), *t[2:]]) if (t := ln.split()) and t[0] == "VT" else ln
                    for ln in box_obj(24, 12, 9).splitlines())
    (d / "objects" / "Tower und Halle.obj").write_text(obj.replace("TEXTURE none.png", "TEXTURE wand.png\nTEXTURE_LIT wand_LIT.png"))
    for n in ("wand.png", "wand_LIT.png"):
        Image.new("RGB", (16, 16), (200, 30, 30)).save(d / "objects" / n)
    return d


def test_import_xplane_scenery(st, xp, tmp_path, monkeypatch):  # noqa: F811
    d = pack(tmp_path)
    s = xpimport.api_xp_scan(st, {"source": str(d), "icao": "EDXX"})
    assert s["xplane"] and s["placed"] and not s["installed"]
    rows = {g["path"]: g for g in s["groups"]}
    own, truck, gone = (rows[k] for k in ("objects/Tower und Halle.obj", "lib/airport/vehicles/truck_1.obj", "lib/fehlt/nicht_da.obj"))
    assert own["local"] and own["tick"] and own["building"] and truck["count"] == 2 and not truck["tick"] and gone["missing"]
    # ein Gebäude der Karte an derselben Stelle wird weggelassen
    first = xpimport.read_pack(st, d)[0][0].first
    ring, origin = first.ring, (first.item.lon, first.item.lat)
    old = pb("alt", m_ring(8, 8, 0, centroid(ring)))
    p = project(old, pb("fern", m_ring(8, 8, 0, (7.153, 50.866))))
    got = xpimport.api_xp_import(st, {"source": str(d), "project": p, "keys": [own["key"], truck["key"]], "place": True})
    assert got["new_items"] == 2 and len(got["buildings"]) == 3 and got["exclude"] == ["alt"]
    b = next(x for x in got["buildings"] if x["obj"].startswith("airportbuilder_library/"))
    assert b["instead"] == ["building:alt"] and b["heading"] == 342.5
    built = Project.from_json({**p, "buildings": [b]}).buildings[0].to_building()
    assert max(abs(v) for v in to_local([built.pos], origin)[0]) < .05      # Ursprung genau wie im Paket
    it = next(i for i in got["items"] if i["copied"])
    assert it["site"]["icao"] == "EDXX"
    names = {f.name for f in userlib.item_dir(it["id"]).iterdir()}
    assert {"wand.png", "wand_LIT.png"} <= names
    # zweiter Import: nichts doppelt
    p["buildings"] += got["buildings"]
    two = xpimport.api_xp_import(st, {"source": str(d), "project": p, "keys": [own["key"], truck["key"]], "place": True})
    assert two["new_items"] == 0 and two["buildings"] == [] and two["double"] == 3
    fake_dsftool(monkeypatch)
    build_project(Project.from_json(p), xp, tmp_path / "out")
    files = {x.name for x in (tmp_path / "out").rglob("*") if x.is_file()}
    assert "wand_LIT.png" in files and any(n.endswith(".obj") for n in files)
    with pytest.raises(ValueError):
        xpimport.api_xp_import(st, {"source": str(d), "project": p, "keys": [], "place": True})


def _zipped(path, d=None, **extra):
    with zipfile.ZipFile(path, "w") as z:
        for f in d.rglob("*") if d else ():
            z.write(f, f"{d.name}/{f.relative_to(d).as_posix()}")
        for k, v in extra.items():
            z.writestr(v, "x")
    return path


def test_import_from_zip_and_only_to_library(st, tmp_path):
    z = _zipped(tmp_path / "s.zip", pack(tmp_path))
    up = xpimport.api_xp_upload(st, {"data": base64.b64encode(z.read_bytes()).decode()})["path"]
    s = xpimport.api_xp_scan(st, {"source": up, "icao": "EDXX"})
    key = next(g["key"] for g in s["groups"] if g["local"])
    got = xpimport.api_xp_import(st, {"source": up, "project": project(), "keys": [key], "place": False})
    assert got["buildings"] == [] and len(userlib.items()) == 1


def test_zip_with_paths_outside_is_refused(st, tmp_path):
    for name in ("../boese.obj", "/abs/boese.obj", "C:/boese.obj"):
        z = _zipped(tmp_path / f"{len(name)}.zip", None, a=name)
        with pytest.raises(ValueError):
            xpimport.api_xp_scan(st, {"source": str(z), "icao": "EDXX"})
    assert not list(tmp_path.rglob("boese.obj")) and not list(st.cache_dir.rglob("boese.obj"))


def test_other_packages_are_left_to_the_msfs_import(st, tmp_path):
    (tmp_path / "msfs").mkdir()
    (tmp_path / "msfs" / "layout.json").write_text("{}")
    assert xpimport.api_xp_scan(st, {"source": str(tmp_path / "msfs"), "icao": "EDXX"}) == {"xplane": False}
    with pytest.raises(ValueError):
        xpimport.api_xp_scan(st, {"source": str(tmp_path / "fehlt"), "icao": "EDXX"})


def test_loose_models_go_to_the_library(st, tmp_path):
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "haus.obj").write_text(box_obj(12, 8, 6))
    s = xpimport.api_xp_scan(st, {"source": str(tmp_path / "m"), "icao": "EDXX"})
    assert s["xplane"] and not s["placed"] and s["groups"][0]["tick"]
    got = xpimport.api_xp_import(st, {"source": str(tmp_path / "m"), "project": project(), "keys": [s["groups"][0]["key"]], "place": True})
    assert got["buildings"] == [] and got["items"][0]["name"] and "site" not in got["items"][0]
