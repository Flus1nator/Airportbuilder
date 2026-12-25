"""0.11.0: erst erzeugen, dann importieren; rückgängig machen, Backup, Szenerie-Check, Ortho-Kacheln, Routenplaner."""
import json
import time
from pathlib import Path

import pytest

from airportbuilder import base as bs
from airportbuilder import changes, changes_api, custompack, ortho_tiles, scenery_ini
from airportbuilder.builder import build_project
from airportbuilder.project import Project

from .dsf_fixture import fake_dsftool
from .test_ortho import _pack
from .test_v06 import OFFICE, _state, by_name, load, make_pack, pb, xp  # noqa: F401 (Fixture)


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "X-Plane 12"
    (r / "Custom Scenery").mkdir(parents=True)
    (r / "Custom Scenery" / "scenery_packs.ini").write_text(
        "I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/a EDLM/\nSCENERY_PACK *GLOBAL_AIRPORTS*\n"
        "SCENERY_PACK Custom Scenery/zOrtho4XP_+51+007/\n")
    return r


@pytest.fixture
def settings(tmp_path):
    return {"backup_dir": str(tmp_path / "Platte D" / "Backup"), "backup_on": True}


def made(settings, root, groups, title="Region Mallorca"):
    """Änderung mit je einem kleinen Paket pro Gruppe."""
    c = changes.new(settings, root, title)
    names = {"orthos": "zAirportbuilder_Ortho_+39+002", "overlays": "yAirportbuilder_Overlays", "landmarks": "b_Airportbuilder_Landmarken",
             "airport": "Airportbuilder_EDXX"}
    for g in groups:
        p = c.folder / "pakete" / changes.free_name(names[g], settings, root)
        (p / "Earth nav data").mkdir(parents=True)
        (p / "inhalt.txt").write_text(c["id"] + g)
        changes.set_group(c, g, [p], "1 Stück", **({"replace": True} if g == "airport" else {}))
    return c


def listed(root):
    return [x for x in (root / "Custom Scenery" / "scenery_packs.ini").read_text().splitlines() if x.startswith("SCENERY")][1:]


def packs(root):
    return sorted(d.name for d in (root / "Custom Scenery").iterdir() if d.is_dir())


# ------------------------------------------------------------------ Protokoll

def test_import_then_undo_leaves_no_trace(root, settings):
    before = (root / "Custom Scenery" / "scenery_packs.ini").read_text()
    c = made(settings, root, ["orthos", "overlays", "landmarks"])
    assert c["title"].startswith("Region Mallorca_20") and packs(root) == []
    assert (root / "Custom Scenery" / "scenery_packs.ini").read_text() == before
    changes.import_groups(c, ["orthos", "overlays", "landmarks"], settings, root, lambda m: None)
    assert [x.split("/")[-2] if "/" in x else x for x in listed(root)] == [
        "b_Airportbuilder_Landmarken", "a EDLM", "SCENERY_PACK *GLOBAL_AIRPORTS*", "yAirportbuilder_Overlays",
        "zAirportbuilder_Ortho_+39+002", "zOrtho4XP_+51+007"]
    assert not c.folder.exists() and all(g["state"] == "importiert" for g in changes.load(c["id"])["groups"].values())
    changes.undo_groups(c, ["orthos", "overlays", "landmarks"], "delete", settings, root, lambda m: None)
    assert packs(root) == [] and (root / "Custom Scenery" / "scenery_packs.ini").read_text() == before
    changes.forget(c)
    assert not changes.all_changes()


def test_groups_can_be_undone_separately_and_come_back_from_backup(root, settings):
    c = made(settings, root, ["orthos", "landmarks"])
    changes.import_groups(c, ["orthos", "landmarks"], settings, root, lambda m: None)
    moved = []
    changes.undo_groups(c, ["orthos"], "backup", settings, root, lambda m: None, changes.Mover(moved.append))
    assert packs(root) == ["b_Airportbuilder_Landmarken"] and sum(moved) == c["groups"]["orthos"]["size"]
    kept = Path(c["groups"]["orthos"]["items"][0]["where"])
    assert kept.is_relative_to(settings["backup_dir"]) and (kept / "inhalt.txt").is_file()
    changes.import_groups(changes.load(c["id"]), ["orthos"], settings, root, lambda m: None)
    assert "zAirportbuilder_Ortho_+39+002" in packs(root) and not kept.exists()


def test_move_between_drives_keeps_the_source_on_failure(root, settings, monkeypatch, tmp_path):
    src = tmp_path / "quelle"
    (src / "a").mkdir(parents=True)
    (src / "a" / "x.dds").write_bytes(b"1" * 5000)
    real = changes.os.stat
    monkeypatch.setattr(changes.os, "stat", lambda p, **k: type("S", (), {"st_dev": len(str(p)), **{
        n: getattr(real(p, **k), n) for n in dir(real(p, **k)) if n.startswith("st_") and n != "st_dev"}})())
    dst = tmp_path / "ziel" / "paket"
    copy = changes.shutil.copy2
    monkeypatch.setattr(changes.shutil, "copy2", lambda *a, **k: (_ for _ in ()).throw(OSError("Platte voll")))
    with pytest.raises(OSError):
        changes.Mover().move(src, dst)
    assert (src / "a" / "x.dds").is_file() and list(dst.parent.iterdir()) == []
    monkeypatch.setattr(changes.shutil, "copy2", copy)
    changes.Mover().move(src, dst)
    assert (dst / "a" / "x.dds").stat().st_size == 5000 and not src.exists() and [p.name for p in dst.parent.iterdir()] == ["paket"]


def test_only_own_marked_folders_are_removed(root, settings):
    c = made(settings, root, ["landmarks"])
    changes.import_groups(c, ["landmarks"], settings, root, lambda m: None)
    p = root / "Custom Scenery" / "b_Airportbuilder_Landmarken"
    (p / changes.MARK).unlink()
    with pytest.raises(ValueError, match="keine Markierung"):
        changes.undo_groups(c, ["landmarks"], "delete", settings, root, lambda m: None)
    assert (p / "inhalt.txt").is_file()


def test_backup_switched_off_or_missing(root, settings):
    c = made(settings, root, ["landmarks"])
    changes.import_groups(c, ["landmarks"], settings, root, lambda m: None)
    for s in ({**settings, "backup_on": False}, {}):
        with pytest.raises(ValueError, match="Backup"):
            changes.undo_groups(c, ["landmarks"], "backup", s, root, lambda m: None)
    with pytest.raises(ValueError, match="Custom Scenery"):
        changes.check_folders({"xplane_root": str(root), "backup_dir": str(root / "Custom Scenery" / "Backup")})


def test_overlays_never_without_orthos(root, settings):
    c = made(settings, root, ["orthos", "overlays"])
    with pytest.raises(ValueError, match="zusammen"):
        changes.import_groups(c, ["overlays"], settings, root, lambda m: None)
    changes.import_groups(c, ["orthos", "overlays"], settings, root, lambda m: None)
    with pytest.raises(ValueError, match="Overlays mit auswählen"):
        changes.undo_groups(c, ["orthos"], "delete", settings, root, lambda m: None)


def test_replaced_airport_comes_back(root, settings):
    own = root / "Custom Scenery" / "Airportbuilder_EDXX"
    first = made(settings, root, ["airport"], "Airport EDXX")
    changes.import_groups(first, ["airport"], settings, root, lambda m: None)
    time.sleep(0.01)
    second = changes.new(settings, root, "Airport EDXX neu")
    p = second.folder / "pakete" / own.name
    p.mkdir(parents=True)
    (p / "inhalt.txt").write_text("neu")
    changes.set_group(second, "airport", [p], "", replace=True)
    changes.import_groups(second, ["airport"], settings, root, lambda m: None)
    assert (own / "inhalt.txt").read_text() == "neu"
    with pytest.raises(ValueError, match="zuerst diese spätere"):
        changes.undo_groups(first, ["airport"], "delete", settings, root, lambda m: None)
    changes.undo_groups(second, ["airport"], "delete", settings, root, lambda m: None)
    assert (own / "inhalt.txt").read_text() == first["id"] + "airport" and "Airportbuilder_EDXX" in " ".join(listed(root))
    changes.undo_groups(first, ["airport"], "delete", settings, root, lambda m: None)
    assert not own.exists() and "Airportbuilder_EDXX" not in " ".join(listed(root))


def test_foreign_pack_is_changed_only_on_import(xp, tmp_path, monkeypatch):  # noqa: F811
    fake_dsftool(monkeypatch)
    pack = make_pack(xp)
    cfg = {"kind": "custom", "pack": "Fremd_EDXX", "fill_gaps": False, "choices": {}}
    key = next(b.key for b in load(xp, cfg).items if b.building)
    files = {f.relative_to(pack).as_posix(): f.read_bytes() for f in pack.rglob("*") if f.is_file()}
    c = changes.new({}, xp, "Airport EDXX")
    p = Project("EDXX", [pb("neu", OFFICE)], base={**cfg, "choices": {key: "removed"}})
    res = build_project(p, xp, log=lambda m: None, stage=c.folder / "pakete")
    now = lambda: {f.relative_to(pack).as_posix(): f.read_bytes() for f in pack.rglob("*") if f.is_file()}  # noqa: E731
    assert now() == files and res.edits == pack
    changes.set_merge(c, "airport", res.output_dir, res.edits, "1 Gebäude", res.own)
    changes.import_groups(c, ["airport"], {}, xp, lambda m: None)
    assert now() != files and custompack.is_modified(pack)
    changes.undo_groups(c, ["airport"], "delete", {}, xp, lambda m: None)
    assert now() == files and not c.folder.exists()


def test_packs_of_older_versions_are_adopted(root, settings):
    p = root / "Custom Scenery" / "zAirportbuilder_Ortho_+39+003"
    p.mkdir()
    (p / "airportbuilder_ortho.json").write_text("{}")
    (root / "Custom Scenery" / "zOrtho4XP_+51+007").mkdir()
    changes.adopt_old(settings, root)
    changes.adopt_old(settings, root)
    [c] = changes.all_changes()
    assert [i["name"] for i in c["groups"]["orthos"]["items"]] == [p.name] and c["title"].startswith("Vor Version")
    changes.undo_groups(c, ["orthos"], "delete", settings, root, lambda m: None)
    assert not p.exists() and (root / "Custom Scenery" / "zOrtho4XP_+51+007").is_dir()


# ------------------------------------------------------------------ Szenerie-Check

def test_scenery_check_finds_and_repairs(root):
    cs = root / "Custom Scenery"
    _pack(root, "zOrtho4XP_+51+007", (51, 7), False)
    _pack(root, "yOrtho4XP_Overlays", (51, 7), True)
    _pack(root, "zDoppelt_Mesh", (51, 7), False)
    for n in ("a EDLM", "z EDDG"):
        (cs / n / "Earth nav data").mkdir(parents=True)
        (cs / n / "Earth nav data" / "apt.dat").write_text("I")
    (cs / "OpenSceneryX").mkdir()
    (cs / "OpenSceneryX" / "library.txt").write_text("A")
    (cs / "scenery_packs.ini").write_text(
        "I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/zOrtho4XP_+51+007/\nSCENERY_PACK Custom Scenery/a EDLM/\n"
        "SCENERY_PACK *GLOBAL_AIRPORTS*\nSCENERY_PACK Custom Scenery/OpenSceneryX/\nSCENERY_PACK Custom Scenery/a EDLM/\n"
        "SCENERY_PACK_DISABLED Custom Scenery/Weg/\nSCENERY_PACK Custom Scenery/yOrtho4XP_Overlays/\nSCENERY_PACK Custom Scenery/zDoppelt_Mesh/\n")
    d = scenery_ini.check(root)
    kinds = sorted((p["kind"], p["pack"]) for p in d["problems"])
    assert kinds == [("doppelt", "a EDLM"), ("fehlt", "Weg"), ("neu", "z EDDG"), ("reihenfolge", "zOrtho4XP_+51+007"), ("verdeckt", "zDoppelt_Mesh")]
    scenery_ini.repair(root, {"fehlt|Weg"})
    names = [x.split(" ", 1)[1] for x in (cs / "scenery_packs.ini").read_text().splitlines() if x.startswith("SCENERY_")]
    assert names.index("Custom Scenery/a EDLM/") < names.index("*GLOBAL_AIRPORTS*") < names.index("Custom Scenery/yOrtho4XP_Overlays/") \
        < names.index("Custom Scenery/zOrtho4XP_+51+007/")
    assert names.index("Custom Scenery/z EDDG/") < names.index("*GLOBAL_AIRPORTS*") and "Custom Scenery/Weg/" in names
    assert not [p for p in scenery_ini.check(root)["problems"] if p["kind"] not in ("fehlt", "verdeckt")]
    scenery_ini.repair(root, set())
    assert "Weg" not in (cs / "scenery_packs.ini").read_text() and list(cs.glob("*.bak"))


# ------------------------------------------------------------------ Ortho-Kacheln

def tile_pack(base, name, tile, zls):
    p = base / name
    f = p / custompack.tile_relpath(tile)
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    (p / "textures").mkdir()
    from airportbuilder.ortho_grid import cell_at
    for i, zl in enumerate(zls):
        c = cell_at(tile[0] + .3 + i / 10, tile[1] + .5, zl)
        (p / "textures" / f"{c.y}_{c.x}_BI{zl}.dds").write_bytes(b"d")
    return p


def test_tiles_are_listed_and_switched(root, settings):
    cs = root / "Custom Scenery"
    old = tile_pack(cs, "zOrtho4XP_+51+007", (51, 7), [16, 16, 18])
    far = tile_pack(Path(settings["backup_dir"]) / "Alt", "zOrtho4XP_+39+002", (39, 2), [17])
    c = changes.new(settings, root, "Route")
    new = tile_pack(c.folder / "pakete", "zAirportbuilder_Ortho_+51+007", (51, 7), [18])
    changes.set_group(c, "orthos", [new])
    get = lambda: {t["pack"]: (t["state"], t["own"], t["zl"]) for t in ortho_tiles.inventory(settings, root)}  # noqa: E731
    assert get() == {old.name: ("aktiv", False, {"16": 2, "18": 1}), new.name: ("erzeugt", True, {"18": 1}), far.name: ("backup", False, {"17": 1})}
    ortho_tiles.switch(settings, root, str(old), False)
    assert get()[old.name][0] == "inaktiv" and old.is_dir()
    ortho_tiles.switch(settings, root, str(old), True)
    with pytest.raises(ValueError, match="verknüpfen oder verschieben"):
        ortho_tiles.switch(settings, root, str(far), True)


def test_new_zoom_level_switches_the_old_tile_off_and_undo_brings_it_back(root, settings):
    old = tile_pack(root / "Custom Scenery", "zOrtho4XP_+51+007", (51, 7), [16])
    c = changes.new(settings, root, "Kachel")
    new = tile_pack(c.folder / "pakete", "zAirportbuilder_Ortho_+51+007", (51, 7), [18])
    changes.set_group(c, "orthos", [new])
    c["groups"]["orthos"]["items"][0]["replaces_ortho"] = [str(old)]
    changes.import_groups(c, ["orthos"], settings, root, lambda m: None)
    state = lambda: {t["pack"]: t["state"] for t in ortho_tiles.inventory(settings, root)}  # noqa: E731
    assert state() == {old.name: "inaktiv", new.name: "aktiv"}
    changes.undo_groups(c, ["orthos"], "delete", settings, root, lambda m: None)
    assert state() == {old.name: "aktiv"}


def test_own_overlay_follows_its_orthos(root, settings):
    cs = root / "Custom Scenery"
    p = tile_pack(cs, "zAirportbuilder_Ortho_+39+002", (39, 2), [18])
    over = _pack(root, "yAirportbuilder_Overlays", (39, 2), True) or cs / "yAirportbuilder_Overlays"
    over = cs / "yAirportbuilder_Overlays"
    dsf = next(over.rglob("*.dsf"))
    ortho_tiles.switch(settings, root, str(p), False)
    assert not dsf.exists()
    ortho_tiles.switch(settings, root, str(p), True)
    assert dsf.is_file()


class Everywhere:
    def touches(self, bounds):
        return True


def test_cells_for_another_zoom_level():
    from airportbuilder.ortho_grid import cell_at
    fine = [cell_at(39.5, 2.5, 16), cell_at(39.6, 2.6, 14)]
    area = lambda cells: sum(4.0 ** -c.zl for c in cells)  # noqa: E731
    whole = ortho_tiles.cells_for((39, 2), Everywhere(), 14)
    for zl in (15, 16, 17, 18):
        cells = ortho_tiles.cells_for((39, 2), Everywhere(), zl, fine)
        assert max(c.zl for c in cells) == zl and area(cells) == pytest.approx(area(whole))
        top = [c for c in cells if c.zl == zl]
        assert len(top) == {15: 4, 16: 4, 17: 4, 18: 16}[zl]
    assert {c.zl for c in ortho_tiles.cells_for((39, 2), Everywhere(), 16)} == {16}


# ------------------------------------------------------------------ Aufgaben im Hintergrund

def test_tasks_run_one_after_the_other(xp):  # noqa: F811
    st = _state(xp)
    st.task = changes_api.Task("Import")
    with pytest.raises(ValueError, match="läuft noch"):
        changes_api.start(st, "zweite", lambda t: None)
    st.task.finished = True

    def bad(t):
        raise ValueError("geht nicht")
    changes_api.start(st, "dritte", bad)
    while not st.task.finished:
        time.sleep(0.01)
    assert json.loads(json.dumps(changes_api.api_status(st, {})))["error"] == "geht nicht"


# ------------------------------------------------------------------ Routenplaner

FIX = """I
1200 Version - data cycle 2406, build 20251002, metadata FixXP1200

 50.200000000    7.500000000  AAAAA ENRT ED 1 A
 50.200000000    8.500000000  BBBBB ENRT ED 1 B
 50.900000000    8.500000000  CCCCC ENRT ED 1 C
 99
"""
NAV = """I
1200 Version - data cycle 2406

 3  50.200000000    9.500000000     1191    11630   130     -0.000  VVV ENRT ED TEST VOR/DME
 99
"""
AWY = """I
1100 Version - data cycle 2406

AAAAA ED 11 BBBBB ED 11 N 1  95 245 L1-L2
BBBBB ED 11   VVV ED  3 F 1  95 245 L1
AAAAA ED 11 CCCCC ED 11 N 2 245 660 U9
 99
"""


@pytest.fixture
def nav(root):
    d = root / "Resources" / "default data"
    d.mkdir(parents=True)
    for n, t in (("fix", FIX), ("nav", NAV), ("awy", AWY)):
        (d / f"earth_{n}.dat").write_text(t)
    return root


def wp(lat, lon, name="", airport=False):
    from airportbuilder.route import Waypoint
    return Waypoint(lat, lon, name, None, airport)


def test_route_follows_airways_of_the_right_level_and_direction(nav):
    from airportbuilder import navdata
    a, b = wp(50.2, 7.3, "EDAA", True), wp(50.2, 9.7, "EDBB", True)
    r = navdata.find(nav, a, b, 12000, False)
    assert [(p.name, p.via, p.kind) for p in r.points[1:-1]] == [("AAAAA", "DCT", "fix"), ("BBBBB", "L1", "fix"), ("VVV", "L1", "vor")]
    assert "2406" in r.notes[-1]
    back = navdata.airway_route(navdata.load(nav), b, a, 12000)              # Einbahnstraße
    assert "VVV" not in [p.name for p in back or []]
    assert navdata.find(nav, a, b, 3000, True).points == [a, b]
    custom = nav / "Custom Data"
    custom.mkdir()
    (custom / "earth_awy.dat").write_text("I\n1100 Version\n\n 99\n")       # eigene Daten gehen vor
    assert not any(p.via.startswith("L") for p in navdata.find(nav, a, b, 12000, False).points)


def test_shortest_order_keeps_the_ends():
    from airportbuilder.navdata import shorten
    from airportbuilder.route import Route
    ring = [wp(39, 2, "A"), wp(39, 3, "B"), wp(40, 3, "C"), wp(40, 2, "D"), wp(39, 2, "A")]
    mixed = [ring[0], ring[2], ring[1], ring[3], ring[4]]
    best = shorten(mixed)
    assert Route(best).length_m() == pytest.approx(Route(ring).length_m()) and best[0].name == best[-1].name == "A"


@pytest.mark.parametrize("fmt", ["fms", "pln", "lnmpln", "gpx", "kml"])
def test_exported_routes_can_be_read_again(fmt):
    from airportbuilder import route_export
    from airportbuilder.route import Route, Waypoint, parse_route
    r = Route([wp(39.55, 2.73, "LEPA", True), Waypoint(-39.9, -3.1, "Cap <&> Süd", 1500), Waypoint(39.8, 3.0, "VVV", None, False, "vor", "L1"),
               wp(39.55, 2.73, "LEPA", True)], cruise_ft=2500, vfr=True)
    back = parse_route(f"x.{fmt}", route_export.write(r, fmt, "LEPALEPA01"))
    assert [(p.lat, p.lon) for p in back.points] == [pytest.approx((p.lat, p.lon), abs=1e-5) for p in r.points]
    if fmt in ("fms", "pln", "lnmpln"):
        assert [p.airport for p in back.points] == [True, False, False, True] and back.points[0].name == "LEPA"
    if fmt in ("pln", "lnmpln"):
        assert back.vfr is True and back.cruise_ft == 2500


def test_fms_file_matches_the_xplane_format():
    from airportbuilder import route_export
    from airportbuilder.route import Route, Waypoint
    t = route_export.to_fms(Route([wp(50, 7, "EDAA", True), Waypoint(50.5, 7.25, "Schloss"), Waypoint(51, 8, "BAM", 4000, False, "vor", "L1"),
                                   wp(51, 9, "EDBB", True)], cruise_ft=3000), "X", "2406").splitlines()
    assert t[:6] == ["I", "1100 Version", "CYCLE 2406", "ADEP EDAA", "ADES EDBB", "NUMENR 4"]
    assert t[6:] == ["1 EDAA ADEP 0.000000 50.000000 7.000000", "28 +50.500_+007.250 DRCT 3000.000000 50.500000 7.250000",
                     "3 BAM L1 4000.000000 51.000000 8.000000", "1 EDBB ADES 0.000000 51.000000 9.000000"]


def test_names_are_numbered_and_the_plan_can_be_undone(xp):  # noqa: F811
    from airportbuilder import route_api
    st = _state(xp)
    st.task = None
    r = {"points": [{"lat": 50.86, "lon": 7.14, "name": "EDXX", "airport": True}, {"lat": 50.9, "lon": 7.3, "name": "P"},
                    {"lat": 50.861, "lon": 7.141, "name": "Ende"}]}
    names = [route_api.api_save_fms(st, {"route": r})["name"] for _ in range(2)]
    assert names == ["EDXXEDXX01", "EDXXEDXX02"]
    f = xp / "Output" / "FMS plans" / "EDXXEDXX01.fms"
    assert f.is_file()
    c = next(c for c in changes.all_changes() if c["title"].startswith("Flugplan EDXXEDXX01"))
    data = f.read_bytes()                       # als Bytes, sonst ändert Windows die Zeilenenden
    f.write_bytes(data + b"x")
    with pytest.raises(ValueError, match="seither geändert"):
        changes.undo_groups(c, ["flightplan"], "delete", {}, xp, lambda m: None)
    f.write_bytes(data)
    changes.undo_groups(c, ["flightplan"], "delete", {}, xp, lambda m: None)
    assert not f.exists() and (f.parent / "EDXXEDXX02.fms").is_file()
    near = route_api.api_nearest(st, {"lat": 50.9, "lon": 7.2})["airports"]
    assert near[0]["icao"] == "EDXX" and len(near) <= 3


def test_simbrief_plan():
    from airportbuilder.route_api import parse_simbrief
    fix = lambda i, t, via, lat: {"ident": i, "type": t, "via_airway": via, "pos_lat": str(lat), "pos_long": "8.0", "altitude_feet": "31000"}  # noqa: E731
    r = parse_simbrief({"origin": {"icao_code": "EDDF", "pos_lat": "50.03", "pos_long": "8.57", "elevation": "364"},
                        "destination": {"icao_code": "LSZH", "pos_lat": "47.46", "pos_long": "8.55", "elevation": "1416"},
                        "general": {"initial_altitude": "31000"},
                        "navlog": {"fix": [fix("ANEKI", "wpt", "ANEK1L", 49.3), fix("TOC", "ltlg", "Y163", 49.1), fix("NATOR", "wpt", "Y163", 48.5),
                                           fix("LSZH", "apt", "DCT", 47.46)]}})
    assert [(p.name, p.via) for p in r.points] == [("EDDF", ""), ("ANEKI", "DCT"), ("NATOR", "Y163"), ("LSZH", "")] and r.cruise_ft == 31000


def _wd(q, c, lat, lon, h, **more):
    return {k: {"value": str(v)} for k, v in {"i": f"http://www.wikidata.org/entity/{q}", "c": f"http://www.wikidata.org/entity/{c}",
                                              "a": lat, "o": lon, "h": h, "de": q + "-Turm", **more}.items()}


def test_scan_uses_wikidata_when_openstreetmap_fails(tmp_path, monkeypatch):
    from airportbuilder import landmark_scan as ls
    rows = [_wd("Q1", "Q11166728", 46.9, 7.4, 120), _wd("Q2", "Q1440300", 46.8, 7.5, 12), _wd("Q3", "Q170477", 46.7, 7.6, 90, w=77)]

    def answer(cache, query, ask):
        if "wikibase" in query:
            return {"results": {"bindings": rows}}
        raise ValueError("überlastet")
    monkeypatch.setattr(ls, "_keep", answer)
    monkeypatch.setattr(ls.landmarks, "check", lambda root, items, cache, log: {e["id"]: {} for e in items})
    monkeypatch.setattr(ls.landmarks, "installed", lambda root: {})
    monkeypatch.setattr(ls, "judge", lambda e, s, have: {"status": "fehlt"})
    d = ls.scan(tmp_path, tmp_path, (46.5, 7.0, 47.0, 8.0), log=lambda t: None)
    assert [(e["name"], e["kind"], e["source"]) for e in d["items"]] == [
        ("Q1-Turm", "communication", "Wikidata"), ("Q3-Turm", "chimney", "Wikidata")]       # 12 m sind für einen Aussichtsturm zu wenig
    assert "Wikidata" in d["note"]


def test_scan_prefers_openstreetmap_position(tmp_path, monkeypatch):
    from airportbuilder import landmark_scan as ls
    osm = {"elements": [{"type": "node", "id": 5, "lat": 46.9, "lon": 7.4, "tags": {"man_made": "communications_tower", "height": "118", "name": "Sender"}}]}
    monkeypatch.setattr(ls, "_keep", lambda c, q, ask: {"results": {"bindings": [_wd("Q1", "Q11166728", 46.901, 7.4, 120)]}} if "wikibase" in q else osm)
    monkeypatch.setattr(ls.landmarks, "check", lambda root, items, cache, log: {e["id"]: {} for e in items})
    monkeypatch.setattr(ls.landmarks, "installed", lambda root: {})
    monkeypatch.setattr(ls, "judge", lambda e, s, have: {"status": "fehlt"})
    d = ls.scan(tmp_path, tmp_path, (46.5, 7.0, 47.0, 8.0), log=lambda t: None)
    assert [e["name"] for e in d["items"]] == ["Sender"] and not d["note"]


def test_landmarks_only_around_start_and_destination(tmp_path, monkeypatch):
    from airportbuilder import landmark_scan as ls
    asked = []

    def tower(n, lat, lon):
        return {"type": "node", "id": n, "lat": lat, "lon": lon, "tags": {"man_made": "communications_tower", "height": "90", "name": f"T{n}"}}

    def answer(cache, query, ask):
        asked.append(query)
        return {"results": {"bindings": []}} if "wikibase" in query else {"elements": [tower(1, 47.05, 7.0), tower(2, 47.0, 8.5), tower(3, 47.0, 10.05)]}
    monkeypatch.setattr(ls, "_keep", answer)
    monkeypatch.setattr(ls.landmarks, "check", lambda root, items, cache, log: {e["id"]: {} for e in items})
    monkeypatch.setattr(ls.landmarks, "installed", lambda root: {})
    monkeypatch.setattr(ls, "judge", lambda e, s, have: {"status": "fehlt"})
    route = [(47.0, 7.0), (47.0, 8.5), (47.0, 10.0)]
    names = lambda **k: sorted(e["name"] for e in ls.scan(tmp_path, tmp_path, None, route, 15000, lambda t: None, **k)["items"])  # noqa: E731
    assert names(ends_only=True) == ["T1", "T3"]
    assert sum("around:15000,47.0000,8.5" in q for q in asked) == 0
    assert names() == ["T1", "T2", "T3"]
