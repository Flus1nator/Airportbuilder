import json
from pathlib import Path

from airportbuilder.buildings import Building
from airportbuilder.geo import distance_m, oriented_box, signed_area_m2, to_local
from airportbuilder.imports import apply_imports, import_buildings, replaced_by_imports
from airportbuilder.msfs import import_msfs, read_package

from .msfs_fixture import LIB_GUID, MODEL_GUID, make_package

LAT, LON = 50.86, 7.14


def test_read_package(tmp_path):
    pkg = read_package(make_package(tmp_path, LAT, LON))
    assert pkg.title == "Testpaket"
    assert str(MODEL_GUID) in pkg.models and pkg.models[str(MODEL_GUID)].name == "TestHalle"
    assert len(pkg.placements) == 2
    p = pkg.placements[0]
    assert abs(p.lat - LAT) < 1e-6 and abs(p.lon - LON) < 1e-6 and abs(p.heading - 90) < 0.01
    assert pkg.placements[1].guid == str(LIB_GUID)


def test_import_converts_model(tmp_path):
    out = tmp_path / "imp"
    data = import_msfs(make_package(tmp_path, LAT, LON, hdg=90), out, log=lambda m: None)
    s = data["summary"]
    assert s["converted"] == 1 and s["library_objects_skipped"] == 1
    o = data["objects"][0]
    assert o["building"] and abs(o["height_m"] - 6) < 0.01
    obj = (out / o["objs"][0]).read_text()
    assert "TEXTURE ../textures/halle.png" in obj and (out / "textures" / "halle.png").is_file()
    zs = [float(l.split()[3]) for l in obj.splitlines() if l.startswith("VT")]
    assert min(zs) == -7 and max(zs) == 5            # z gespiegelt (MSFS Nord = +z, X-Plane Nord = -z)
    # Kurs 90: Modell-x (20 m) zeigt nach Süden, Dachüberstand (Nordseite des Modells) nach Osten
    _, length, width, heading = oriented_box([tuple(p) for p in o["ring"]])
    assert abs(length - 20) < 0.1 and abs(width - 12) < 0.1 and abs(heading % 180) < 1
    xs = [x for x, _ in to_local([tuple(p) for p in o["ring"]], (LON, LAT))]
    assert abs(max(xs) - 7) < 0.1 and abs(min(xs) + 5) < 0.1


def test_imports_replace_generated(tmp_path, monkeypatch):
    cache = tmp_path / "local" / "Airportbuilder" / "cache"
    from airportbuilder.imports import imports_base
    out = imports_base(cache) / "EDXX" / "msfs_test"
    import_msfs(make_package(tmp_path, LAT, LON), out, log=lambda m: None)
    entry = {"id": "msfs_test", "dir": str(out), "enabled": True, "replace_generated": True, "title": "t"}
    near = Building("nrw:1", [(LON - 0.00005, LAT - 0.00005), (LON + 0.00005, LAT - 0.00005),
                              (LON + 0.00005, LAT + 0.00005), (LON - 0.00005, LAT + 0.00005)], "hangar", 6, "x", 80)
    far = Building("nrw:2", [(p[0] + 0.01, p[1]) for p in near.ring], "hangar", 6, "x", 80)
    keep, extra, replaced, dirs = apply_imports([near, far], [entry], cache, log=lambda m: None)
    assert replaced == {"nrw:1"} and [b.osm_id for b in keep] == ["nrw:2"]
    assert len(extra) == 1 and extra[0].obj.startswith("imports/msfs_test/objects/") and distance_m(extra[0].pos, (LON, LAT)) < 0.1
    entry["replace_generated"] = False
    keep, _, replaced, _ = apply_imports([near, far], [entry], cache, log=lambda m: None)
    assert not replaced and len(keep) == 2


def test_build_with_import(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from airportbuilder.builder import build_project, default_cache_dir
    from airportbuilder.imports import new_import
    from airportbuilder.project import Project, ProjectBuilding
    from .test_v02 import _xplane
    root = _xplane(tmp_path)
    entry = new_import("EDXX", str(make_package(tmp_path, 50.865, 7.141)), default_cache_dir(), log=lambda m: None)
    ring = [[7.14095, 50.86495], [7.14105, 50.86495], [7.14105, 50.86505], [7.14095, 50.86505]]
    p = Project(icao="EDXX", buildings=[ProjectBuilding(id="nrw:1", ring=ring, category="hangar", height_m=6)],
                imports=[entry])
    res = build_project(p, root, tmp_path / "out", log=lambda m: None)
    txt = res.dsf_text_files[0].read_text()
    assert "OBJECT_DEF imports/" in txt and "nrw:1" not in txt
    assert any((tmp_path / "out" / "imports" / entry["id"] / "objects").glob("*.obj"))
    assert (tmp_path / "out" / "imports" / entry["id"] / "textures" / "halle.png").is_file()
    assert Project.from_json(p.to_json()).imports[0]["id"] == entry["id"]
