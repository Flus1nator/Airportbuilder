"""0.13.0: Vorschläge verbessern, gemerkte Gebäude, eigene Landmarken aus Umrissen der Karte."""

import json
import math
from types import SimpleNamespace

import pytest

from airportbuilder import landmark_scan, landmark_sites, landmarks, landmarks_api, library_api, photo_api, photomodel, refine, userlib

LAT, LON = 51.66, 7.0
MX, MY = 111320 * math.cos(math.radians(LAT)), 111320


def way(ident, tags, pts):
    return {"type": "way", "id": ident, "tags": tags, "geometry": [{"lon": LON + x / MX, "lat": LAT + y / MY} for x, y in [*pts, pts[0]]]}


def rect(x, y, l, w):
    return [(x, y), (x + l, y), (x + l, y + w), (x, y + w)]


def bounds(x):
    lats, lons = [p["lat"] for p in x["geometry"]], [p["lon"] for p in x["geometry"]]
    return {"minlat": min(lats), "maxlat": max(lats), "minlon": min(lons), "maxlon": max(lons)}


def as_nodes(x):
    """Dieselbe Fläche, wie sie der Kartenausschnitt liefert: Punkte einzeln, Weg mit Nummern."""
    ids = [x["id"] * 100 + i for i in range(len(x["geometry"]) - 1)]
    return [{"type": "node", "id": i, **p} for i, p in zip(ids, x["geometry"])] + [{**x, "nodes": [*ids, ids[0]]}]


LOCK = [way(1, {"waterway": "lock", "lock": "yes", "lock_name": "Schleuse Testdorf", "area": "yes", "name": "Große Kammer"}, rect(0, 0, 220, 12)),
        way(2, {"building": "yes"}, rect(40, 30, 12, 8))]


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(userlib, "base_dir", lambda: tmp_path / "bibliothek")
    monkeypatch.setattr(landmarks, "fetch_osm", lambda *a, **k: {"elements": [e for x in LOCK for e in as_nodes(x)]})
    return SimpleNamespace(settings={}, root=tmp_path / "xp", cache_dir=tmp_path, library=lambda: SimpleNamespace(entries={}), log=lambda m: None)


def hall(**kw):
    return {"version": 1, "name": "Halle", "category": "hangar", "photos": [], "site": None, "replaces": [], "bodies": [
        {"id": "k1", "name": "Halle", "shape": "box", "x": 0, "y": 0, "rot": 0, "z": 0, "l": 30, "w": 20, "h": 8,
         "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "faces": {}, **kw}]}


def top(recipe):
    return photomodel.bounds(photomodel.build(recipe))[4]


def test_refine_height_and_roof():
    d = refine.api_refine(None, {"recipe": hall(), "wants": {"height": 12}})
    assert top(d["recipe"]) == pytest.approx(12, abs=.3)
    d = refine.api_refine(None, {"recipe": hall(), "wants": {"roof": "gable"}})
    assert d["recipe"]["bodies"][0]["roof"]["type"] == "gable" and top(d["recipe"]) == pytest.approx(top(hall()), abs=.4)


def test_refine_openings_and_details_leave_the_input_alone():
    src = hall()
    before = json.dumps(src)
    d = refine.api_refine(None, {"recipe": src, "wants": {"windows": True, "details": True}})
    kinds = {i["type"] for b in d["recipe"]["bodies"] for f in b["faces"].values() for i in f.get("items") or []}
    assert "gate" in kinds and len(d["recipe"]["bodies"]) > 1 and len(d["notes"]) == 2
    assert json.dumps(src) == before


def test_refine_needs_a_wish():
    with pytest.raises(ValueError):
        refine.api_refine(None, {"recipe": hall(), "wants": {}})


def test_zones_follow_position_and_rotation():
    body = photomodel.check(hall(x=100, rot=90))["bodies"]
    (s, w, n, e), = photo_api._zones(body, {"lon": LON, "lat": LAT, "heading": 0})
    assert ((w + e) / 2 - LON) * MX == pytest.approx(100, abs=1)
    assert (e - w) * MX == pytest.approx(20, abs=1) and (n - s) * MY == pytest.approx(30, abs=1)


def test_lock_is_found_and_designed(st):
    found = landmark_scan._sites([{**x, "bounds": bounds(x)} for x in LOCK], {"lock"})
    assert [(e["cat"], e["chambers"]) for e in found] == [("lock", 1)] and "Testdorf" in found[0]["name"]
    recipe, notes = landmark_sites.design(found[0], st.cache_dir)
    names = " ".join(b["name"] for b in recipe["bodies"])
    assert "Kammerwand" in names and "Tor" in names and notes
    photomodel.build(photomodel.check(recipe))


def test_kept_buildings_stay_drafts_until_taken_over(st, monkeypatch):
    monkeypatch.setattr(userlib, "register", lambda lib: None)
    iid = "m0123456789"
    userlib.write_item(userlib.item_dir(iid), {"id": iid, "name": "Halle", "draft": True, "ring": [[0, 0], [1, 0], [1, 1]]})
    assert library_api.api_library_keep(st, {"ids": ["fremd"]}) == {"kept": []}
    assert library_api.api_library_keep(st, {"ids": [iid]}) == {"kept": [iid]}
    assert "draft" not in userlib.load_item(iid)


def test_deleted_library_model_does_not_block_a_landmark(st, monkeypatch):
    landmarks.save_state({**landmarks.load_state(), "models": {"osm_way_1": "mweg"}})
    seen = {}
    monkeypatch.setattr(photo_api, "api_photo_save", lambda s, b: seen.update(b) or {"item": {"id": "mneu"}})
    monkeypatch.setattr(landmarks, "with_model", lambda e, s=None: e)
    landmarks_api._save_recipe(st, {"id": "osm_way_1"}, hall())
    assert not seen["id"] and seen["draft"] and landmarks.load_state()["models"]["osm_way_1"] == "mneu"
