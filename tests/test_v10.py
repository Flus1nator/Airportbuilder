"""Landmarken: Netze, Katalog, OSM-3D-Teile, Prüfung der Szenerie, eigenes Paket, Reiter."""
import shutil
import json
import re
import time
from pathlib import Path

import numpy as np
import pytest

from airportbuilder import builder, changes, changes_api, landmark_models, landmark_scan, landmarks, landmarks_api, landmesh
from airportbuilder.dsf import dsf_text, tile_relpath
from airportbuilder.dsfread import read_dsf
from airportbuilder.geo import offset_point
from airportbuilder.landmesh import Mesh, triangulate
from airportbuilder.mesh3d import parse_obj8

from . import dsf_fixture
from .dsf_fixture import fake_dsftool, text_to_dsf
from .test_v06 import _state, xp  # noqa: F401 (Fixture)

SQUARE = [(-5, -5), (5, -5), (5, 5), (-5, 5)]


@pytest.fixture
def st(xp, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(landmarks, "settings_path", lambda: tmp_path / "daten" / "settings.json")
    s = _state(xp)
    fake_dsftool(monkeypatch)
    monkeypatch.setattr(landmarks, "find_dsftool", builder.find_dsftool)
    monkeypatch.setattr(landmarks, "compile_dsf", builder.compile_dsf)
    return s


def entry(ident):
    return next(e for e in landmarks.catalog() if e["id"] == ident)


# ------------------------------------------------------------------ Netze

def outward(mesh, centre):
    """Anteil der Dreiecke, deren sichtbare Seite (X-Plane: im Uhrzeigersinn) zur Normalen passt."""
    p = np.array([q for part in mesh.parts.values() for q in part.pos]).reshape(-1, 3, 3)
    n = np.array([q for part in mesh.parts.values() for q in part.nrm]).reshape(-1, 3, 3).sum(1)
    face = -np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    out = p.mean(1) - np.asarray(centre)
    return (np.einsum("ij,ij->i", face, n) > 0).all() and (np.einsum("ij,ij->i", face, out) > 0).all()


@pytest.mark.parametrize("ring", [SQUARE, SQUARE[::-1], SQUARE + SQUARE[:1]])
def test_solids_are_closed_and_face_outward(ring):
    m = Mesh()
    m.prism(ring, 0, 10, ("plain", "#808080"), floor=True)
    assert m.triangles == 12 and outward(m, (0, 5, 0))
    for build in (lambda q: q.tube((0, 0, 0), (0, 9, 0), 2, ("metal", "#808080"), 8, caps=True),
                  lambda q: q.ellipsoid((0, 4, 0), (2, 3, 2), ("metal", "#808080")),
                  lambda q: q.lathe((0, 0), [(0, 0), (3, 0), (3, 6), (0, 9)], ("concrete", "#808080"))):
        q = Mesh()
        build(q)
        assert outward(q, (0, 4, 0))


def test_triangulation_covers_concave_outline():
    ring = [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)]
    for r in (ring, ring[::-1]):
        tris = triangulate(r)
        assert sum(abs(landmesh.area([r[k] for k in t])) for t in tris) == pytest.approx(64)
    assert triangulate([(0, 0), (10, 10), (10, 0), (0, 10)]) is not None     # überschlagen: kein Absturz


def test_tiled_walls_stay_inside_their_strip():
    m = Mesh()
    m.prism(SQUARE, 0, 23.0, ("windows", "#aaaaaa"), ("plain", "#555555"))
    m.prism(SQUARE, 30, 31, ("lamp", "#ffeecc"))
    v = np.array(m.json("")["uv"]).reshape(-1, 2)[:, 1]
    rows = np.floor((1 - v) * landmesh.texture_height(3) / landmesh.ROW)
    assert set(rows) == {0, 1, 2}
    day, night = landmesh.textures(m)
    assert day.size == (256, 256) and night is not None
    q = Mesh()
    q.prism(SQUARE, 0, 5, ("plain", "#aaaaaa"))
    assert landmesh.textures(q)[1] is None                                  # nichts leuchtet: kein Nachtbild


@pytest.mark.parametrize("value,expected", [("Red", "#a03028"), ("#ABC", "#aabbcc"), ("quatsch", "#8a8d8c"), (None, "#8a8d8c"),
                                            ("#12345", "#8a8d8c")])
def test_osm_colours(value, expected):
    assert landmesh.color(value) == expected


# ------------------------------------------------------------------ Katalog

def test_catalogue_is_complete_and_has_no_stadiums():
    items = landmarks.catalog()
    assert len({e["id"] for e in items}) == len(items) >= 18
    assert {"gasometer_oberhausen", "tetraeder_bottrop"} <= {e["id"] for e in items}
    assert not re.search("stadion|arena", " ".join(e["name"] for e in items).lower())
    for e in items:
        assert re.fullmatch("[a-z0-9_]+", e["id"]) and e["model"] in landmark_models.MODELS
        c = e["clear"]
        assert c is None or (c[0] < 0 < c[2] and c[1] < 0 < c[3])


@pytest.mark.parametrize("e", landmarks.catalog(), ids=lambda e: e["id"])
def test_every_landmark_builds(e):
    m = landmarks.build_mesh(e)
    p = m.points()
    assert np.isfinite(p).all() and 1 < m.triangles < landmarks.MAX_TRIANGLES
    assert p[:, 1].max() == pytest.approx(e["height"], abs=max(0.8, e["height"] * 0.02))
    assert p[:, 1].min() <= -1.0                                            # Fundament unter dem Einsetzpunkt


def scan_catalog(st, monkeypatch, elements=(), box=(51.0, 6.0, 52.0, 8.5)):
    monkeypatch.setattr(landmark_scan, "_race", lambda q, log, t: {"elements": list(elements)})
    monkeypatch.setattr(landmark_scan, "_wikidata", lambda *a: [])
    return landmarks_api.api_scan(st, {"bbox": box})


def test_estimated_height_can_be_changed(st, monkeypatch):
    scan_catalog(st, monkeypatch)
    assert landmarks_api.api_height(st, {"id": "consolidation", "height": 60})["item"]["height"] == 60
    e = next(x for x in landmarks.entries() if x["id"] == "consolidation")
    assert landmarks.build_mesh(e).points()[:, 1].max() == pytest.approx(60, abs=0.5)
    with pytest.raises(ValueError):
        landmarks_api.api_height(st, {"id": "consolidation", "height": 1000})
    with pytest.raises(ValueError, match="belegt"):
        landmarks_api.api_height(st, {"id": "tetraeder_bottrop", "height": 99})


# ------------------------------------------------------------------ OSM

def osm_data():
    """Turm aus zwei Teilen in einem Umriss, daneben ein Haus ohne Höhe."""
    els, ways = [], []

    def way(i, cx, r, tags):
        ids = []
        for k, (x, y) in enumerate(((-r, -r), (r, -r), (r, r), (-r, r))):
            lon, lat = offset_point((7.0, 51.0), cx + x, y)
            ids.append(i * 10 + k)
            els.append({"type": "node", "id": ids[-1], "lon": lon, "lat": lat})
        ways.append({"type": "way", "id": i, "nodes": ids + ids[:1], "tags": tags})

    way(1, 0, 10, {"building": "yes", "name": "Turm", "height": "40"})
    way(2, 0, 9, {"building:part": "yes", "height": "12 m", "building:material": "brick"})
    way(3, 0, 4, {"building:part": "yes", "height": "40,5", "min_height": "12", "roof:shape": "pyramidal", "roof:height": "5"})
    way(4, 60, 5, {"building": "house"})
    return {"elements": els + ways}


def test_parts_from_osm_become_a_landmark(st, monkeypatch):
    monkeypatch.setattr(landmarks, "fetch_osm", lambda *a, **k: osm_data())
    found = landmarks_api.api_osm(st, {"lat": 51.0, "lon": 7.0})["buildings"]
    assert [(b["name"], b["height"], b["parts"], b["detailed"]) for b in found] == [("Turm", 40.5, 2, True)]
    d = landmarks_api.api_add(st, {"osm": "way/1", "name": "Mein Turm"})
    assert any(i["id"] == d["added"] for i in d["items"])
    e = next(x for x in landmarks.entries() if x["id"] == d["added"])
    p = landmarks.build_mesh(e).points()
    assert e["name"] == "Mein Turm" and p[:, 1].max() == pytest.approx(40.5)
    assert np.ptp(p[:, 0]) == pytest.approx(18, abs=0.1)
    assert np.ptp(p[p[:, 1] > 36][:, 0]) == pytest.approx(0, abs=0.01)       # Pyramidendach läuft in der Spitze zu
    assert e["clear"][2] - e["clear"][0] == pytest.approx(26, abs=0.2)
    x, y = offset_point((e["lon"], e["lat"]), *(np.array([p[:, 0].max() + p[:, 0].min(), -p[:, 2].max() - p[:, 2].min()]) / 2))
    assert (x, y) == pytest.approx((7.0, 51.0), abs=2e-6)                   # steht genau auf dem Grundriss
    assert not any(i["id"] == d["added"] for i in landmarks_api.api_remove(st, {"id": d["added"]})["items"])


@pytest.mark.parametrize("shape,roof", [("flat", 0), ("dome", 4), ("gabled", 3), ("skillion", 3), ("cone", 3), ("hipped", 3)])
def test_roof_shapes_keep_the_height(shape, roof):
    m = Mesh()
    landmark_models.osm_parts(m, [{"ring": [(-8, -4), (8, -4), (8, 4), (-8, 4)], "h": 12, "min": 0, "kind": "plain",
                                   "roof": shape, "roof_h": roof, "roof_dir": 90}])
    p = m.points()
    assert p[:, 1].max() == pytest.approx(12)
    if shape == "skillion":                                                 # fällt nach Osten ab
        assert p[p[:, 0] > 7][:, 1].max() == pytest.approx(9)


def test_bad_osm_values_are_harmless():
    part = landmarks._part({"building:part": "yes", "height": "hoch", "building:levels": "3"}, [(0, 0)] * 4, {}, False)
    assert part["h"] == pytest.approx(9.9)
    assert landmarks._part({"building:part": "yes"}, [(0, 0)] * 4, {}, False) is None
    swapped = landmarks._part({"height": "5", "min_height": "8"}, [(0, 0)] * 4, {}, False)
    assert 0 <= swapped["min"] < swapped["h"]


# ------------------------------------------------------------------ Paket und Szenerie

def finish(st):
    while not st.task.finished:
        time.sleep(0.01)
    assert not st.task.error, st.task.error


def test_pack_has_models_and_small_exclusions(st, monkeypatch):
    keep = ["gasometer_oberhausen", "bergbau_museum", "tetraeder_bottrop"]
    scan_catalog(st, monkeypatch)
    res = landmarks_api.api_build(st, {"ids": keep, "title": "Region Ruhr"})
    cs = st.root / "Custom Scenery"
    assert res["count"] == 3 and not list(cs.glob("b_*"))                    # erzeugt, aber noch nicht im Simulator
    assert [e["id"] for e in res["built"][0]["items"]] == keep
    landmarks_api.api_import(st, {"change": res["change"], "ids": keep})
    finish(st)
    out = cs / landmarks.PACK
    dsf = read_dsf(out / tile_relpath((51, 6)))
    assert {i.path for i in dsf.items} == {"objects/landmarken/gasometer_oberhausen.obj", "objects/landmarken/tetraeder_bottrop.obj"}
    zones = [v for k, v in dsf.properties if k.startswith("sim/exclude_")]
    assert len(zones) == 2                                                  # Objekte und Gebäude, nur am Gasometer
    w, s, e, n = map(float, zones[0].split("/"))
    assert 0 < e - w < 0.0013 and 0 < n - s < 0.0008
    for i in dsf.items:
        mesh = parse_obj8(out / i.path)
        assert mesh.texture and len(mesh.idx) // 3 == landmarks.build_mesh(entry(i.path[19:-4])).triangles
    assert scan_catalog(st, monkeypatch)["items"][0]["status"] == "importiert"
    # dieselbe Landmarke noch einmal: wird im selben Ordner aktualisiert, nicht doppelt hingestellt
    again = landmarks_api.api_build(st, {"ids": keep[:1]})
    landmarks_api.api_import(st, {"change": again["change"], "ids": keep[:1]})
    finish(st)
    assert [d.name for d in cs.glob("b_*")] == [landmarks.PACK] and sorted(landmarks.pack_ids(out)) == sorted(keep)
    # die erste Änderung geht zurück, die zweite bleibt stehen
    changes_api.api_undo(st, {"id": res["change"], "groups": ["landmarks"], "mode": "delete"})
    finish(st)
    assert landmarks.pack_ids(out) == keep[:1] and (cs / "scenery_packs.ini").read_text().count(landmarks.PACK) == 1


def test_old_landmark_folders_are_merged(st, monkeypatch):
    """0.11.0 legte je Änderung einen eigenen Ordner an (_2, _3)."""
    scan_catalog(st, monkeypatch)
    cs = st.root / "Custom Scenery"
    old = []
    for n, i in enumerate(("bergbau_museum", "tetraeder_bottrop")):
        c = changes.load(landmarks_api.api_build(st, {"ids": [i]})["change"])
        it = c["groups"]["landmarks"]["items"][0]
        name = landmarks.PACK + ("_2" if n else "")
        shutil.move(it["where"], cs / name)
        c["groups"]["landmarks"].update(state=changes.ACTIVE, items=[{"kind": "pack", "name": name, "where": str(cs / name), "target": str(cs / name), "size": 1, "done": True}])
        c["imported"] = {"landmarks": n + 1}
        c.save()
        old.append(c["id"])
    res = landmarks_api.api_build(st, {"ids": ["gasometer_oberhausen"]})
    landmarks_api.api_import(st, {"change": res["change"], "ids": ["gasometer_oberhausen"]})
    finish(st)
    assert [d.name for d in cs.glob("b_*")] == [landmarks.PACK]
    assert set(landmarks.pack_ids(cs / landmarks.PACK)) == {"bergbau_museum", "tetraeder_bottrop", "gasometer_oberhausen"}
    changes_api.api_undo(st, {"id": old[1], "groups": ["landmarks"], "mode": "delete"})
    finish(st)
    assert set(landmarks.pack_ids(cs / landmarks.PACK)) == {"bergbau_museum", "gasometer_oberhausen"}


def test_import_takes_only_the_ticked_landmarks(st, monkeypatch):
    scan_catalog(st, monkeypatch)
    res = landmarks_api.api_build(st, {"ids": ["gasometer_oberhausen", "bergbau_museum"]})
    landmarks_api.api_import(st, {"change": res["change"], "ids": ["bergbau_museum"]})
    finish(st)
    out = st.root / "Custom Scenery" / landmarks.PACK
    assert [p.name for p in out.glob("objects/landmarken/*.obj")] == ["bergbau_museum.obj"]
    changes_api.api_undo(st, {"id": res["change"], "groups": ["landmarks"], "mode": "delete"})
    finish(st)
    assert not out.exists() and landmarks.PACK not in (out.parent / "scenery_packs.ini").read_text()


def test_failed_build_keeps_the_old_pack(st, monkeypatch):
    scan_catalog(st, monkeypatch)
    res = landmarks_api.api_build(st, {"ids": ["bergbau_museum"]})
    out = Path(changes.load(res["change"])["groups"]["landmarks"]["items"][0]["where"])
    before = sorted(p.name for p in out.rglob("*"))

    def broken(*a, **k):
        raise RuntimeError("DSFTool-Fehler")

    monkeypatch.setattr(landmarks, "compile_dsf", broken)
    with pytest.raises(RuntimeError):
        landmarks_api.api_build(st, {"ids": ["bergbau_museum"], "change": res["change"]})
    assert sorted(p.name for p in out.rglob("*")) == before
    n = len(changes.all_changes())
    with pytest.raises(RuntimeError):
        landmarks_api.api_build(st, {"ids": ["bergbau_museum"]})
    assert len(changes.all_changes()) == n                                  # kein leerer Eintrag im Protokoll


# ------------------------------------------------------------------ Suche im Ausschnitt

def node(i, lat, lon, **tags):
    return {"type": "node", "id": i, "lat": lat, "lon": lon, "tags": {k.replace("__", ":"): v for k, v in tags.items()}}


def test_scan_offers_templates_and_never_stadiums(st, monkeypatch):
    found = scan_catalog(st, monkeypatch, [
        node(1, 47.01, 8.01, man_made="lighthouse", name="Leuchtturm A"),
        node(2, 47.02, 8.02, man_made="tower", tower__type="communication", height="120 m"),
        node(3, 47.03, 8.03, man_made="chimney", height="95"), node(4, 47.04, 8.04, man_made="chimney", height="12"),
        node(5, 47.05, 8.05, man_made="windmill"), node(6, 47.06, 8.06, man_made="tower", tower__type="cooling", height="150"),
        node(7, 47.07, 8.07, man_made="tower", tower__type="observation", material="wood", height="33"),
        node(8, 47.08, 8.08, building="stadium", height="60", name="Arena"), node(9, 47.09, 8.09, man_made="water_tower"),
        node(10, 47.02001, 8.02001, man_made="communications_tower", height="118")], (46.9, 7.9, 47.2, 8.2))["items"]
    assert sorted(int(e["id"].rsplit("_", 1)[1]) for e in found) == [1, 2, 3, 5, 6, 7, 9]      # 10 ist derselbe Turm wie 2
    for e in found:
        top = landmarks.build_mesh(st.scan[e["id"]]).points()[:, 1].max()
        assert top >= e["height"] - 1 and (e["kind"] == "windmill" or top == pytest.approx(e["height"], abs=1))
        assert e["status"] == "fehlt"
    assert next(e for e in found if e["kind"] == "lighthouse")["estimated"]
    e = landmarks_api.api_height(st, {"id": "osm_node_1", "height": 30})["item"]
    assert landmarks.build_mesh(st.scan[e["id"]]).points()[:, 1].max() == pytest.approx(30)


def test_scan_along_a_route_and_limits(st, monkeypatch):
    monkeypatch.setattr(landmark_scan, "_wikidata", lambda *a: [])
    asked = []
    monkeypatch.setattr(landmark_scan, "_race", lambda q, log, t: asked.append(q) or {"elements": [
        node(1, 47.0, 8.5, man_made="lighthouse"), node(2, 47.2, 8.5, man_made="lighthouse")]})
    d = landmarks_api.api_scan(st, {"route": [[47.0, 8.0], [47.0, 9.0]], "width_m": 5000})
    assert [e["id"] for e in d["items"]] == ["osm_node_1"] and "around:5000" in asked[0]
    with pytest.raises(ValueError, match="näher heranzoomen"):
        landmarks_api.api_scan(st, {"bbox": [40, 0, 50, 15]})


def test_existing_models_are_recognised():
    e = {"id": "x", "kind": "lighthouse"}
    none = {"replaced": [], "objects": []}
    assert landmark_scan.judge(e, none, {})["status"] == "fehlt"
    assert landmark_scan.judge(e, none, {"x": "Paket"})["status"] == "importiert"
    obj = {"path": "simHeaven/landmarks/lighthouse_12.obj", "pack": "simHeaven", "dist": 8}
    assert landmark_scan.judge(e, {"replaced": [], "objects": [obj]}, {})["status"] == "vorhanden"
    fac = {"path": "lib/tower.fac", "pack": "simHeaven", "height": 20}
    assert landmark_scan.judge(e, {"replaced": [fac], "objects": []}, {})["status"] == "einfach"


def test_check_reads_active_packs_only(st, monkeypatch):
    monkeypatch.setattr(dsf_fixture, "TILE", (51, 6))
    g = entry("gasometer_oberhausen")
    lon, lat = offset_point((g["lon"], g["lat"]), 3, 5)
    far = offset_point((g["lon"], g["lat"]), 70, 0)
    text = dsf_text((51, 6), []) + (f"OBJECT_DEF lib/tank.obj\nOBJECT 0 {lon:.7f} {lat:.7f} 0\n"
                                    f"OBJECT 0 {far[0]:.7f} {far[1]:.7f} 0\n")
    cs = st.root / "Custom Scenery"
    for name in ("simHeaven_Test", "Aus", "zOrtho4XP_+51+006"):
        f = cs / name / tile_relpath((51, 6))
        f.parent.mkdir(parents=True)
        f.write_bytes(text_to_dsf(text))
    (cs / "scenery_packs.ini").write_text("I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/simHeaven_Test/\n"
                                          "SCENERY_PACK_DISABLED Custom Scenery/Aus/\nSCENERY_PACK *GLOBAL_AIRPORTS*\n")
    for _ in range(2):                                                      # zweiter Lauf aus dem Zwischenspeicher
        s = landmarks.check(st.root, landmarks.entries(), st.cache_dir, st.log)
        assert [(r["path"], r["pack"]) for r in s["gasometer_oberhausen"]["replaced"]] == [("lib/tank.obj", "simHeaven_Test")]
        assert s["gasometer_oberhausen"]["around"] == 1 and not s["bergbau_museum"]["replaced"]


def test_preview_answer_is_plain_json(st):
    d = landmarks_api.api_mesh(st, {"id": "geleucht_moers"})
    assert json.loads(json.dumps(d))["texture"].startswith("data:image/png;base64,")
    assert len(d["mesh"]["pos"]) == len(d["mesh"]["nrm"]) and max(d["mesh"]["idx"]) < len(d["mesh"]["pos"]) // 3
    with pytest.raises(ValueError):
        landmarks_api.api_mesh(st, {"id": "gibtsnicht"})


def test_damaged_state_file_is_ignored(st):
    landmarks.state_path().parent.mkdir(parents=True, exist_ok=True)
    landmarks.state_path().write_text("{kaputt")
    assert len(landmarks.entries()) == len(landmarks.catalog())
