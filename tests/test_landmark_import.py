"""Fremde Szenerien und Objekte als Landmarken: Art erkennen, auswählen, übernehmen, ändern, ersetzen."""
import base64
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from airportbuilder import landmark_group_api, landmark_import, landmarks, landmarks_api, photo_api, userlib
from airportbuilder.landmarks import MARKER

from .fsx_fixture import make_fsx_package
from .msfs_fixture import make_package
from .dsf_fixture import box_obj
from .pack_fixture import one_tower, overlay, state, tower

AT_AIRPORT, FAR = (7.140000, 50.866000), (7.900000, 50.100000)          # EDXX des Übungsordners und weit weg davon


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def two(base: Path, name: str = "Zwei") -> Path:
    placed = "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {lon} {lat} 90\n" for lon, lat in (AT_AIRPORT, FAR))
    return overlay(base, name, placed, {"objects/turm.obj": tower(), "objects/turm.png": "bild"})


def scan(st, source) -> dict:
    return landmark_group_api.api_import_scan(st, {"source": str(source)})


def take(st, source, keys, **more) -> dict:
    return landmark_group_api.api_import_take(st, {"source": str(source), "keys": keys, **more})


def far_one(st, tmp_path) -> dict:
    """Die übernommene Landmarke abseits des Flughafens."""
    r = take(st, two(tmp_path), [scan(st, tmp_path / "Zwei")["items"][1]["key"]])
    return next(e for e in landmarks.load_state()["custom"] if e["id"] == r["added"][0])


# ------------------------------------------------------------------ Art erkennen und auswählen

def test_xplane_is_recognised_and_only_outside_airports_ticked(st, tmp_path):
    d = scan(st, two(tmp_path))
    assert d["simulator"] == "X-Plane" and d["title"] == "Zwei"
    assert [(x["airport"], x["tick"]) for x in d["items"]] == [(True, False), (False, True)]
    assert all(x["name"] and x["key"] for x in d["items"])


def test_xplane_zip_is_recognised(st, tmp_path):
    two(tmp_path / "quelle")
    z = shutil.make_archive(str(tmp_path / "paket"), "zip", tmp_path / "quelle")
    assert scan(st, z)["simulator"] == "X-Plane"


@pytest.mark.parametrize("sim,build", [("MSFS", make_package), ("FSX", make_fsx_package)])
def test_msfs_and_fsx_are_recognised_and_taken(st, tmp_path, sim, build):
    pkg = build(tmp_path, FAR[1], FAR[0])
    d = scan(st, pkg)
    assert d["simulator"] == sim and d["items"] and d["items"][0]["tick"]
    r = take(st, pkg, [d["items"][0]["key"]])
    e = next(e for e in landmarks.load_state()["custom"] if e["id"] == r["added"][0])
    assert e["raw"] and all(userlib.ref_id(x["path"]) for x in e["raw"])
    assert (e["lat"], e["lon"]) == pytest.approx((FAR[1], FAR[0]), abs=1e-4)


def test_a_second_import_replaces_the_first(st, tmp_path):
    e = far_one(st, tmp_path)
    again = scan(st, tmp_path / "Zwei")
    assert [x["known"] for x in again["items"]] == [False, True]
    take(st, tmp_path / "Zwei", [again["items"][1]["key"]])
    assert [x["id"] for x in landmarks.load_state()["custom"]] == [e["id"]]


def test_nothing_chosen(st, tmp_path):
    with pytest.raises(ValueError, match="nichts zum Übernehmen"):
        take(st, two(tmp_path), [])


@pytest.mark.parametrize("zipped", [False, True])
def test_encrypted_msfs_package_is_named(st, tmp_path, zipped):
    d = tmp_path / "kauf" / "paket"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"title": "Kauf"}), encoding="utf-8")
    (d / "scenery.fsarchive").write_bytes(b"\x00" * 64)
    source = shutil.make_archive(str(tmp_path / "kauf_zip"), "zip", tmp_path / "kauf") if zipped else d
    with pytest.raises(ValueError, match="verschlüsselt"):
        scan(st, source)


def test_folder_without_scenery(st, tmp_path):
    (tmp_path / "leer").mkdir()
    with pytest.raises(ValueError, match="keine Szenerie"):
        scan(st, tmp_path / "leer")


# ------------------------------------------------------------------ Übernommenes ändern

def test_move_turn_and_scale(st, tmp_path):
    e = far_one(st, tmp_path)
    r = landmark_group_api.api_adjust(st, {"id": e["id"], "lat": 50.101, "lon": 7.901, "heading": 450, "scale": 2})
    new = next(x for x in landmarks.load_state()["custom"] if x["id"] == e["id"])
    assert (new["lat"], new["lon"], new["heading"], new["scale"]) == (50.101, 7.901, 90, 2)
    assert new["height"] == pytest.approx(2 * e["height"], abs=.2)
    assert any(x["id"] == e["id"] and x.get("scale") == 2 for x in r["made"])


def test_scale_is_written_into_the_model(st, tmp_path):
    e = far_one(st, tmp_path)
    landmark_group_api.api_adjust(st, {"id": e["id"], "scale": 2})
    new = next(x for x in landmarks.load_state()["custom"] if x["id"] == e["id"])
    out = tmp_path / "gebaut"
    landmarks.build_pack(st.root, [new], out, None, lambda m: None)
    obj = next(out.rglob("*.obj")).read_text(encoding="utf-8")
    assert max(float(x.split()[2]) for x in obj.splitlines() if x.startswith("VT ")) == pytest.approx(60)       # der Turm ist 30 m hoch


@pytest.mark.parametrize("body", [{"scale": .05}, {"scale": 11}, {"lat": 95}])
def test_impossible_values_are_refused(st, tmp_path, body):
    e = far_one(st, tmp_path)
    with pytest.raises(ValueError):
        landmark_group_api.api_adjust(st, {"id": e["id"], **body})
    assert next(x for x in landmarks.load_state()["custom"] if x["id"] == e["id"]) == e


def test_a_taken_object_has_a_texture_to_change(st, tmp_path):
    e = far_one(st, tmp_path)
    shown = next(x for x in landmarks_api.api_list(st, {})["made"] if x["id"] == e["id"])
    assert shown["foreign"] and userlib.load_item(shown["lib"])


def test_the_original_lies_as_a_shadow_in_the_kit(st, tmp_path):
    e = far_one(st, tmp_path)
    d = landmarks_api.api_recipe(st, {"id": e["id"]})
    assert d["shadow"] == e["id"] and d["recipe"]["landmark"] == e["id"]
    body, = d["recipe"]["bodies"]
    assert (body["l"], body["w"], body["h"]) == pytest.approx((10, 10, e["height"]), abs=.5)


def test_replaced_by_an_own_model_it_is_not_moved_here(st, tmp_path):
    e = far_one(st, tmp_path)
    own = landmark_import.from_library(st, library_item(st, tmp_path), None, None)
    landmarks_api.api_use(st, {"id": e["id"], "item": own["item"]})
    with pytest.raises(ValueError, match="eigenes Modell"):
        landmark_group_api.api_adjust(st, {"id": e["id"], "heading": 10})


def test_left_out(st, tmp_path):
    e = far_one(st, tmp_path)
    r = landmarks_api.api_drop(st, {"id": e["id"]})
    assert e["id"] not in [x["id"] for x in r["made"]]


def test_own_set_is_not_a_source(st, tmp_path):
    pack = st.cs / landmarks.PACK
    shutil.copytree(one_tower(tmp_path, "x"), pack)
    (pack / MARKER).write_text(json.dumps({"landmarks": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="Tools"):
        scan(st, pack)


# ------------------------------------------------------------------ Weitere Objekte

def library_zip(base: Path, site: bool = True) -> Path:
    """ZIP eines Gebäudes, wie ihn eine andere Sitzung aus der Bibliothek weitergibt."""
    item = {"id": "malt", "name": "Kran aus Sitzung 2", "category": "generic", "height_m": 30, "parts": [], "facade": None, "offset": None,
            "obj": "airportbuilder_library/malt/kran.obj", "ring": [[-5, -5], [5, -5], [5, 5], [-5, 5]]}
    if site:
        item["site"] = {"icao": "", "lon": FAR[0], "lat": FAR[1], "heading": 45}
    out = base / "kran.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("item.json", json.dumps(item))
        z.writestr("kran.obj", box_obj(10, 10, 30))
    return out


def library_item(st, base: Path) -> dict:
    data = base64.b64encode(library_zip(base).read_bytes()).decode("ascii")
    return userlib.load_item(photo_api.api_library_import(st, {"data": data})["item"]["id"])


def test_zip_from_another_session_joins_the_group(st, tmp_path):
    first = take(st, two(tmp_path), [x["key"] for x in scan(st, tmp_path / "Zwei")["items"]], group="Hafen")
    ident = first["group"]["id"]
    r = landmark_group_api.api_add_objects(st, {"source": str(library_zip(tmp_path)), "group": ident})
    added, = r["added"]
    g, = r["groups"]
    assert g["id"] == ident and g["name"] == "Hafen" and sorted(g["members"]) == sorted([*first["added"], added])
    assert added in [x["id"] for x in r["made"]]


def test_library_item_without_a_site_needs_a_place(st, tmp_path):
    with pytest.raises(ValueError, match="keinen Standort"):
        landmark_group_api.api_add_objects(st, {"source": str(library_zip(tmp_path, site=False))})


def test_add_objects_from_a_scenery_takes_all_shown_as_on(st, tmp_path):
    r = landmark_group_api.api_add_objects(st, {"source": str(two(tmp_path))})
    assert len(r["added"]) == 2


def test_more_than_the_limit_is_sent_to_the_selection(st, tmp_path, monkeypatch):
    monkeypatch.setattr(landmark_group_api, "MAX_ADDED", 1)
    with pytest.raises(ValueError, match="Szenerie importieren"):
        landmark_group_api.api_add_objects(st, {"source": str(two(tmp_path))})
    assert landmarks.load_state()["custom"] == []
