"""Reiter „Tools“: Pakete schalten, ordnen, zusammenführen, Deepdive, Aufteilen. Geprüft wird, was auf der Platte liegt."""
import errno
import json
import os
import shutil
from pathlib import Path

import pytest

from airportbuilder import changes, landmark_import, landmark_pack, landmarks, landmarks_api, pack_check, pack_edit, pack_items, packtools_api, scenery_ini
from airportbuilder.dsfread import read_dsf
from airportbuilder.server import error_text

from . import dsf_fixture
from .disk_fixture import tree
from .dsf_fixture import text_to_dsf
from .pack_fixture import HEAD, REL, one_tower, overlay, state, three, tower

QUIET = lambda m: None  # noqa: E731
A, B, C, D = (f"+50+007.dsf:{n}" for n in range(4))


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def line(name, on=True):
    return f"SCENERY_PACK{'' if on else '_DISABLED'} Custom Scenery/{name}/"


def key(name):
    return f"Custom Scenery/{name}/"


def put_ini(st, *lines, end="\n") -> Path:
    f = scenery_ini.ini_path(st.root)
    f.write_bytes((end.join(("I", "1000 Version", "SCENERY", "", *lines)) + end).encode())
    return f


def bring(st, result: dict) -> str:
    c = changes.load(result["change"]["id"])
    changes.import_groups(c, list(c["groups"]), st.settings, st.root, QUIET)
    return c["id"]


def undo(st, ident: str) -> None:
    c = changes.load(ident)
    changes.undo_groups(c, list(c["groups"]), "delete", st.settings, st.root, QUIET)


def listed(st, *names):
    return [one_tower(st.cs, n) for n in names]


# ------------------------------------------------------------------ Liste, Schalten, Reihenfolge

OTHER = ("# eigene Notiz   ", "SCENERY_PACK *GLOBAL_AIRPORTS*", "SCENERY_PACK_SPEZIAL   etwas\tUnbekanntes")


@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_several_switches_are_one_change_and_unknown_lines_stay(st, end):
    listed(st, "Alpha", "Beta", "Gamma")
    f = put_ini(st, line("Alpha"), OTHER[0], line("Beta"), OTHER[1], OTHER[2], line("Gamma", False), end=end)
    before = f.read_bytes()
    r = packtools_api.api_list(st, {"off": [key("Alpha"), key("Beta")], "on": [key("Gamma")]})
    assert f.read_bytes() == before                             # erst der Import ändert X-Plane
    assert len(changes.all_changes()) == 1
    ident = bring(st, r)
    expected = before.replace(line("Alpha").encode(), line("Alpha", False).encode()).replace(
        line("Beta").encode(), line("Beta", False).encode()).replace(line("Gamma", False).encode(), line("Gamma").encode())
    assert f.read_bytes() == expected
    undo(st, ident)
    assert f.read_bytes() == before


def order(st):
    return [x for x in scenery_ini.read(st.root) if x.startswith("SCENERY_PACK")]


@pytest.mark.parametrize("move,expected", [
    ({"key": key("Gamma"), "before": key("Alpha")}, ["Gamma", "Alpha", "Beta", "Delta"]),
    ({"key": key("Alpha"), "before": key("Delta")}, ["Beta", "Gamma", "Alpha", "Delta"]),
    ({"key": key("Beta"), "before": ""}, ["Alpha", "Gamma", "Delta", "Beta"]),
])
def test_moving_one_keeps_the_order_of_all_others(st, move, expected):
    listed(st, "Alpha", "Beta", "Gamma", "Delta")
    put_ini(st, *map(line, ("Alpha", "Beta", "Gamma", "Delta")))
    ident = bring(st, packtools_api.api_list(st, {"moves": [move]}))
    assert order(st) == [line(n) for n in expected]
    undo(st, ident)
    assert order(st) == [line(n) for n in ("Alpha", "Beta", "Gamma", "Delta")]


def test_nothing_changed_is_refused(st):
    listed(st, "Alpha")
    put_ini(st, line("Alpha"))
    with pytest.raises(ValueError, match="nichts geändert"):
        packtools_api.api_list(st, {"on": [key("Alpha")]})
    assert changes.all_changes() == []


def test_global_airports_stay_on_and_unknown_entries_are_refused(st):
    listed(st, "Alpha")
    put_ini(st, line("Alpha"), "SCENERY_PACK *GLOBAL_AIRPORTS*")
    with pytest.raises(ValueError, match="bleiben eingeschaltet"):
        packtools_api.api_list(st, {"off": ["*GLOBAL_AIRPORTS*"]})
    with pytest.raises(ValueError, match="neu laden"):
        packtools_api.api_list(st, {"off": [key("Weg")]})


def test_the_list_names_kinds_and_new_folders(st):
    listed(st, "Alpha", "Neu")
    put_ini(st, line("Alpha"), line("Fort"))
    rows = {r["name"]: r for r in packtools_api.api_packs(st, {})["packs"]}
    assert rows["Alpha"]["kind"] == "overlay" and rows["Fort"]["kind"] == "fehlt"
    assert not rows["Neu"]["listed"] and rows["Neu"]["on"]


def blocked_replace(monkeypatch, name: str, after: int = 0):
    """X-Plane läuft: Das Ersetzen von Dateien mit diesem Ende scheitert, so wie unter Windows bei offener Datei."""
    real, seen = os.replace, []

    def replace(src, dst, *a, **k):
        if str(dst).endswith(name):
            seen.append(dst)
            if len(seen) == after + 1:                          # nur diese eine Datei ist gerade offen
                raise PermissionError(errno.EACCES, "gesperrt", str(dst))
        return real(src, dst, *a, **k)
    monkeypatch.setattr(os, "replace", replace)


def test_running_xplane_leaves_the_list_untouched(st, monkeypatch):
    listed(st, "Alpha", "Beta")
    f = put_ini(st, line("Alpha"), line("Beta"))
    before = f.read_bytes()
    r = packtools_api.api_list(st, {"off": [key("Alpha"), key("Beta")]})
    with monkeypatch.context() as m:
        blocked_replace(m, "scenery_packs.ini")
        with pytest.raises((ValueError, PermissionError)) as ex:
            bring(st, r)
    assert "X-Plane" in error_text(ex.value) and f.read_bytes() == before


def two_tiles(base: Path) -> Path:
    p = three(base)
    head = HEAD.replace("sim/west 7", "sim/west 8").replace("sim/east 8", "sim/east 9")
    old, dsf_fixture.TILE = dsf_fixture.TILE, (50, 8)          # der Schreiber rechnet relativ zu seiner Kachel
    try:
        (p / "Earth nav data" / "+50+000" / "+50+008.dsf").write_bytes(text_to_dsf(head + "OBJECT_DEF objects/turm.obj\nOBJECT 0 8.6 50.6 0\n"))
    finally:
        dsf_fixture.TILE = old
    return p


def test_running_xplane_between_two_files_changes_nothing(st, monkeypatch):
    p = two_tiles(st.cs)
    before = tree(p)
    r = packtools_api.api_apply(st, {"source": str(p), "off": [A, "+50+008.dsf:0"]})
    with monkeypatch.context() as m:
        blocked_replace(m, ".dsf", after=1)
        with pytest.raises((ValueError, PermissionError)) as ex:
            bring(st, r)
    assert "X-Plane" in error_text(ex.value) and tree(p) == before


# ------------------------------------------------------------------ Zusammenführen

def own_set(st, base: Path, name: str = "Alt", lon: float = 7.4) -> None:
    """Ein Set mit einer Landmarke in X-Plane."""
    info = pack_items.read(one_tower(base, name, lon=lon), st)
    ids = [e["id"] for e in landmark_import.take(st, info, [A])]
    r = landmarks_api.api_commit(st, {"ids": ids, "xp": True, "lib": False})
    changes.import_groups(changes.load(r["change"]), ["landmarks"], st.settings, st.root, QUIET)
    state_ = landmarks.load_state()
    state_["made"] = {}
    landmarks.save_state(state_)


def placed_in_set(st):
    return read_dsf(landmark_pack.folder(st.root) / REL).items


@pytest.mark.parametrize("installed", [False, True])
def test_zip_into_the_set_is_one_change_and_goes_back_byte_for_byte(st, tmp_path, installed):
    own_set(st, tmp_path)
    if installed:
        source = one_tower(st.cs, "Nord")
        scenery_ini.register(st.root, [source], "top")
    else:
        one_tower(tmp_path / "quelle", "Nord")
        source = Path(shutil.make_archive(str(tmp_path / "nord"), "zip", tmp_path / "quelle"))
    before, ini = tree(landmark_pack.folder(st.root)), scenery_ini.ini_path(st.root).read_bytes()
    count = len(changes.all_changes())
    r = packtools_api.api_merge(st, {"sources": [str(source)], "target": "set"})
    assert len(changes.all_changes()) == count + 1 and tree(landmark_pack.folder(st.root)) == before
    ident = bring(st, r)
    assert len(placed_in_set(st)) == 2
    if installed:
        assert source.is_dir() and scenery_ini.disabled(st.root, source)        # abgeschaltet, nicht gelöscht
    undo(st, ident)
    assert tree(landmark_pack.folder(st.root)) == before
    assert scenery_ini.ini_path(st.root).read_bytes() == ini


def test_the_same_pack_twice_adds_nothing(st, tmp_path):
    p = one_tower(tmp_path, "Nord")
    bring(st, packtools_api.api_merge(st, {"sources": [str(p)], "target": "set"}))
    count = len(changes.all_changes())
    with pytest.raises(ValueError, match="steht schon"):
        packtools_api.api_merge(st, {"sources": [str(p)], "target": "set"})
    assert len(changes.all_changes()) == count


def installed_pair(st):
    a, b = one_tower(st.cs, "Nord"), one_tower(st.cs, "Ost", lon=7.6, size=20)
    put_ini(st, line("Nord"), line("Ost"))
    return a, b


def test_new_pack_switches_the_sources_off_without_deleting(st):
    a, b = installed_pair(st)
    before, files = scenery_ini.ini_path(st.root).read_bytes(), tree(a, b)
    ident = bring(st, packtools_api.api_merge(st, {"sources": [str(a), str(b)], "target": "neu", "name": "NRW zusammen"}))
    assert (st.cs / "NRW zusammen" / REL).is_file() and line("NRW zusammen") in order(st)
    assert line("Nord", False) in order(st) and line("Ost", False) in order(st) and tree(a, b) == files
    undo(st, ident)
    assert not (st.cs / "NRW zusammen").exists() and scenery_ini.ini_path(st.root).read_bytes() == before


def test_disk_full_while_merging_leaves_everything_as_it_was(st, monkeypatch):
    a, b = installed_pair(st)
    before = tree(st.cs)

    def full(*args, **kw):
        raise OSError(errno.ENOSPC, "voll")
    monkeypatch.setattr(pack_edit, "compile_dsf", full)
    with pytest.raises(OSError):
        packtools_api.api_merge(st, {"sources": [str(a), str(b)], "target": "neu", "name": "NRW"})
    assert tree(st.cs) == before and changes.all_changes() == []


@pytest.mark.parametrize("name", ["", "zOrtho4XP_neu", landmarks.PACK, "Nord"])
def test_names_that_are_refused(st, name):
    a, b = installed_pair(st)
    with pytest.raises(ValueError):
        packtools_api.api_merge(st, {"sources": [str(a), str(b)], "target": "neu", "name": name})
    assert changes.all_changes() == []


def test_a_new_pack_needs_two_sources_and_the_set_is_no_source(st, tmp_path):
    a, _ = installed_pair(st)
    with pytest.raises(ValueError, match="mindestens zwei"):
        packtools_api.api_merge(st, {"sources": [str(a)], "target": "neu", "name": "X"})
    own_set(st, tmp_path)
    with pytest.raises(ValueError, match="Ziel"):
        packtools_api.api_merge(st, {"sources": [str(landmark_pack.folder(st.root))], "target": "set"})


# ------------------------------------------------------------------ Deepdive: ansehen, schalten, prüfen

def opened(st, p) -> dict:
    return packtools_api.api_open(st, {"source": str(p)})


def dive(st, p, **body) -> str:
    return bring(st, packtools_api.api_apply(st, {"source": str(p), **body}))


def test_the_tree_has_region_group_and_landmark(st):
    p = two_tiles(st.cs)
    d = opened(st, p)
    assert d["installed"] and not d["own"] and len(d["items"]) == 4
    assert {x["tile"] for x in d["items"]} == {"+50+007", "+50+008"}


def test_foreign_landmark_off_and_on_again_is_the_original_byte_for_byte(st):
    p = three(st.cs)
    original = (p / REL).read_bytes()
    dive(st, p, off=[A])
    assert [x["on"] for x in opened(st, p)["items"]] == [False, True, True]
    assert (p / REL).read_bytes() != original
    dive(st, p, off=[])
    assert (p / REL).read_bytes() == original and [x["on"] for x in opened(st, p)["items"]] == [True, True, True]


def test_earlier_moves_survive_a_later_switch(st):
    p = three(st.cs)
    dive(st, p, off=[], moved={A: {"lat": 50.25, "lon": 7.25, "heading": 30}})
    dive(st, p, off=[B])
    items = opened(st, p)["items"]
    assert (items[0]["lat"], items[0]["lon"], items[0]["heading"]) == pytest.approx((50.25, 7.25, 30), abs=1e-4)
    assert items[0]["home"] and not items[1]["on"]


def test_an_updated_vendor_file_is_the_new_original(st, tmp_path):
    p = three(st.cs)
    dive(st, p, off=[A])
    shutil.copy2(one_tower(tmp_path, "Neu", lon=7.9) / REL, p / REL)
    assert [x["on"] for x in opened(st, p)["items"]] == [True]


def test_a_pack_outside_custom_scenery_is_only_shown(st, tmp_path):
    p = three(tmp_path)
    assert not opened(st, p)["installed"]
    with pytest.raises(ValueError, match="Custom Scenery"):
        packtools_api.api_apply(st, {"source": str(p), "off": [A]})


def check(st, p) -> dict:
    return pack_check.api_check(st, {"source": str(p)})


def test_check_names_missing_files_and_double_places(st):
    p = overlay(st.cs, "Kaputt", "OBJECT_DEF objects/turm.obj\nOBJECT_DEF objects/fehlt.obj\nOBJECT_DEF objects/blass.obj\n"
                "OBJECT 0 7.2 50.2 0\nOBJECT 0 7.2 50.2 0\nOBJECT 1 7.3 50.3 0\nOBJECT 2 7.4 50.4 0\n",
                {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG", "objects/blass.obj": tower(texture="weg.png")})
    put_ini(st, line("Kaputt"))
    before = tree(p)
    found = check(st, p)["items"]
    assert found[C] == "Modell fehlt" and found[D] == "Textur fehlt" and "doppelt" in (found.get(A), found.get(B))
    assert tree(p) == before


def mesh(st) -> None:
    f = st.cs / "zOrtho_Test" / REL
    f.parent.mkdir(parents=True)
    f.write_bytes(text_to_dsf("PROPERTY sim/west 7\nPROPERTY sim/east 8\nPROPERTY sim/south 50\nPROPERTY sim/north 51\n"))


def test_objects_below_orthos_are_named(st):
    mesh(st)
    p = one_tower(st.cs, "Nord")
    put_ini(st, line("zOrtho_Test"), line("Nord"))
    r = check(st, p)
    assert r["items"] == {A: "unter Orthos"} and "zOrtho_Test" in r["notes"][0]
    put_ini(st, line("Nord"), line("zOrtho_Test"))
    assert check(st, p)["items"] == {}


def test_a_pack_not_yet_listed_is_loaded_above_the_orthos(st):
    mesh(st)
    p = one_tower(st.cs, "Neu")
    put_ini(st, line("zOrtho_Test"))                            # X-Plane trägt neue Ordner oben ein
    assert check(st, p)["items"] == {}


# ------------------------------------------------------------------ Aktualisieren und Übernehmen

def newer(base: Path) -> Path:
    """Neue Fassung von three(): dieselben Einträge, davor ein weiteres Objekt, so verschieben sich die Nummern."""
    p = three(base)
    (p / REL).write_bytes(text_to_dsf(
        HEAD + "OBJECT_DEF objects/turm.obj\nOBJECT_DEF lib/airport/buildings/office_1.obj\nPOLYGON_DEF objects/halle.fac\n"
        "OBJECT 0 7.6 50.6 0\nOBJECT 0 7.2 50.2 90\nOBJECT 1 7.3 50.3 0\n"
        "BEGIN_POLYGON 0 9 2\nBEGIN_WINDING\nPOLYGON_POINT 7.4 50.4\nPOLYGON_POINT 7.401 50.4\nPOLYGON_POINT 7.401 50.401\n"
        "POLYGON_POINT 7.4 50.401\nEND_WINDING\nEND_POLYGON\n"))
    return p


@pytest.mark.parametrize("zipped", [False, True])
def test_update_keeps_switches_and_moves(st, tmp_path, zipped):
    p = three(st.cs)
    put_ini(st, line(p.name))
    dive(st, p, off=[B], moved={A: {"lat": 50.25, "lon": 7.25, "heading": 30}})
    fresh = newer(tmp_path / "neu")
    source = shutil.make_archive(str(tmp_path / "v2"), "zip", tmp_path / "neu") if zipped else fresh
    before = tree(p)
    r = packtools_api.api_update(st, {"source": str(p), "newer": str(source)})
    assert tree(p) == before
    ident = bring(st, r)
    items = opened(st, p)["items"]
    assert len(items) == 4
    by_place = {(round(x["lat"], 2), round(x["lon"], 2)): x for x in items}
    assert by_place[50.25, 7.25]["on"] and not by_place[50.3, 7.3]["on"] and by_place[50.6, 7.6]["on"]
    undo(st, ident)
    assert tree(p) == before


def test_update_refuses_something_else(st, tmp_path):
    p = three(st.cs)
    other = overlay(tmp_path, "Fremd", "OBJECT_DEF objects/kran.obj\nOBJECT 0 7.2 50.2 0\n", {"objects/kran.obj": tower()})
    with pytest.raises(ValueError, match="neuen Fassung"):
        packtools_api.api_update(st, {"source": str(p), "newer": str(other)})
    assert changes.all_changes() == []


def test_taking_a_foreign_object_leaves_the_pack_as_it_is(st):
    p = three(st.cs)
    before = tree(p)
    r = packtools_api.api_take(st, {"source": str(p), "key": A})
    assert len(r["added"]) == 1 and r["added"][0] in [x["id"] for x in r["made"]] and tree(p) == before


# ------------------------------------------------------------------ Eigenes Set: schalten und aufteilen

def grouped_set(st, base: Path) -> tuple[list[str], str]:
    """Vier Landmarken als eine Gruppe in X-Plane."""
    placed = "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {7.2 + n / 100:.6f} 50.2 0\n" for n in range(4))
    info = pack_items.read(overlay(base, "Schleusen", placed, {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG"}), st)
    ids = [e["id"] for e in landmark_import.take(st, info, [i.key for i in info.items])]
    r = landmarks_api.api_commit(st, {"ids": ids, "xp": True, "lib": False, "group": "Schleusen"})
    changes.import_groups(changes.load(r["change"]), ["landmarks"], st.settings, st.root, QUIET)
    return ids, landmark_pack.groups(st.root)[0]["id"]


def set_groups(st):
    return json.loads((landmark_pack.folder(st.root) / landmarks.MARKER).read_text(encoding="utf-8"))["groups"]


def test_the_own_tree_names_the_group(st, tmp_path):
    ids, group = grouped_set(st, tmp_path)
    d = opened(st, landmark_pack.folder(st.root))
    assert d["own"] and [g["name"] for g in d["groups"]] == ["Schleusen"]
    assert {x["group"] for x in d["items"]} == {group} and sorted(x["key"] for x in d["items"]) == sorted(ids)


def test_split_all_locks_apart(st, tmp_path):
    ids, group = grouped_set(st, tmp_path)
    ident = dive(st, landmark_pack.folder(st.root), split=[{"group": group, "take": None}])
    assert set_groups(st) == [] and len(placed_in_set(st)) == 4
    undo(st, ident)
    assert [sorted(g["members"]) for g in set_groups(st)] == [sorted(ids)]


def test_two_out_and_the_rest_stays_a_group(st, tmp_path):
    ids, group = grouped_set(st, tmp_path)
    dive(st, landmark_pack.folder(st.root), split=[{"group": group, "take": ids[:2]}])
    assert [sorted(g["members"]) for g in set_groups(st)] == [sorted(ids[2:])] and len(placed_in_set(st)) == 4


def test_an_own_landmark_off_and_on(st, tmp_path):
    ids, _ = grouped_set(st, tmp_path)
    pack = landmark_pack.folder(st.root)
    dive(st, pack, off=[ids[0]])
    assert len(placed_in_set(st)) == 3
    dive(st, pack, off=[])
    assert len(placed_in_set(st)) == 4


def test_switching_everything_off_is_refused(st, tmp_path):
    ids, _ = grouped_set(st, tmp_path)
    with pytest.raises(ValueError, match="ganze Paket"):
        packtools_api.api_apply(st, {"source": str(landmark_pack.folder(st.root)), "off": ids})


def test_splitting_a_foreign_pack_is_refused(st):
    p = three(st.cs)
    with pytest.raises(ValueError, match="eigenen Landmarken-Set"):
        packtools_api.api_apply(st, {"source": str(p), "split": [{"group": "g", "take": None}]})


# ------------------------------------------------------------------ Nichts geht verloren (Funde der Gegenprüfung)

def updated(st, tmp_path, *lines):
    p = three(st.cs)
    put_ini(st, *(lines or (line(p.name),)))
    return p, tree(p), bring(st, packtools_api.api_update(st, {"source": str(p), "newer": str(newer(tmp_path / "neu"))}))


def test_undo_stops_when_the_old_version_is_out_of_reach(st, tmp_path):
    p, old, ident = updated(st, tmp_path)
    kept = Path(next(i["replaced"] for i in changes.load(ident)["groups"]["packs"]["items"] if i.get("replaced")))
    now = tree(p)
    kept.rename(tmp_path / "weg")
    with pytest.raises(ValueError, match="nicht erreichbar"):
        undo(st, ident)
    assert tree(p) == now
    (tmp_path / "weg").rename(kept)
    undo(st, ident)
    assert tree(p) == old


def test_a_new_version_of_a_switched_off_pack_stays_off(st, tmp_path):
    p, _, ident = updated(st, tmp_path, line("Region_West", False))
    assert scenery_ini.disabled(st.root, p)
    undo(st, ident)
    assert scenery_ini.disabled(st.root, p)


def test_a_failed_import_never_undoes_a_later_change(st, monkeypatch):
    listed(st, "Alpha", "Beta")
    put_ini(st, line("Alpha"), line("Beta"))
    first = packtools_api.api_list(st, {"off": [key("Alpha")]})
    with monkeypatch.context() as m:
        m.setattr(scenery_ini, "write", lambda *a: (_ for _ in ()).throw(PermissionError("gesperrt")))
        with pytest.raises(OSError):
            bring(st, first)
    bring(st, packtools_api.api_list(st, {"off": [key("Alpha")]}))
    changes.settle_packs(st.root, QUIET, st.settings)
    assert scenery_ini.disabled(st.root, st.cs / "Alpha")
    undo(st, first["change"]["id"])
    assert scenery_ini.disabled(st.root, st.cs / "Alpha")


def test_a_failed_import_leaves_nothing_to_take_back(st, monkeypatch):
    listed(st, "Alpha")
    put_ini(st, line("Alpha"))
    first = packtools_api.api_list(st, {"off": [key("Alpha")]})
    with monkeypatch.context() as m:
        m.setattr(scenery_ini, "write", lambda *a: (_ for _ in ()).throw(PermissionError("gesperrt")))
        with pytest.raises(OSError):
            bring(st, first)
    scenery_ini.switch(st.root, st.cs / "Alpha", False)                 # danach von Hand ausgeschaltet
    changes.settle_packs(st.root, QUIET, st.settings)                   # nächster Start
    assert scenery_ini.disabled(st.root, st.cs / "Alpha") and not changes.partial(changes.load(first["change"]["id"]))


def test_undo_works_without_the_file_in_the_work_folder(st):
    listed(st, "Alpha")
    put_ini(st, line("Alpha"))
    ident = bring(st, packtools_api.api_list(st, {"off": [key("Alpha")]}))
    Path(changes.load(ident)["groups"]["packs"]["items"][0]["where"]).unlink()
    undo(st, ident)
    assert not scenery_ini.disabled(st.root, st.cs / "Alpha")


@pytest.mark.parametrize("target", ["set", "neu"])
@pytest.mark.parametrize("extra", ["library.txt", "Earth nav data/apt.dat"])
def test_airports_and_libraries_are_no_source(st, target, extra):
    p, q = listed(st, "Platz", "Nord")
    (p / extra).write_text("I\n")
    with pytest.raises(ValueError, match="bleibt ein eigenes Paket"):
        packtools_api.api_merge(st, {"sources": [str(p), str(q)], "target": target, "name": "Neu"})
    assert changes.all_changes() == []


def test_a_source_with_ground_and_trees_stays_on(st, tmp_path):
    own_set(st, tmp_path)
    p = overlay(st.cs, "Hafen", "OBJECT_DEF objects/turm.obj\nPOLYGON_DEF objects/kai.pol\nOBJECT 0 7.2 50.2 90\n"
                "BEGIN_POLYGON 0 0 2\nBEGIN_WINDING\nPOLYGON_POINT 7.4 50.4\nPOLYGON_POINT 7.401 50.4\nPOLYGON_POINT 7.401 50.401\nEND_WINDING\nEND_POLYGON\n",
                {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG", "objects/kai.pol": "A\n850\nDRAPED_POLYGON\n"})
    scenery_ini.register(st.root, [p], "top")
    before = tree(p)
    r = packtools_api.api_merge(st, {"sources": [str(p)], "target": "set"})
    ident = bring(st, r)
    assert not scenery_ini.disabled(st.root, p) and [i.path for i in read_dsf(p / REL).items] == ["objects/kai.pol"]
    assert any("bleibt eingeschaltet" in n for n in r["notes"]) and len(placed_in_set(st)) == 2
    undo(st, ident)
    assert tree(p) == before


def test_the_same_landmark_in_two_sources_comes_once(st, tmp_path):
    a, b = one_tower(tmp_path / "a", "Nord"), one_tower(tmp_path / "b", "Süd", lon=7.20002)
    r = packtools_api.api_merge(st, {"sources": [str(a), str(b)], "target": "set"})
    bring(st, r)
    assert len(placed_in_set(st)) == 1 and any("schon in deinem Set" in n for n in r["notes"])


def test_twice_at_the_same_place_does_not_stop_the_transfer(st, tmp_path):
    p = overlay(tmp_path, "Doppelt", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.2 50.2 45\n",
                {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG"})
    r = packtools_api.api_merge(st, {"sources": [str(p)], "target": "set"})
    bring(st, r)
    assert sorted(round(i.heading) for i in placed_in_set(st)) == [0, 45] and not any("Modelldatei" in n for n in r["notes"])


def test_landmarks_and_their_sources_belong_together(st, tmp_path):
    own_set(st, tmp_path)
    source, = listed(st, "Nord")
    put_ini(st, line("Nord"))
    c = changes.load(packtools_api.api_merge(st, {"sources": [str(source)], "target": "set"})["change"]["id"])
    for only in ("landmarks", "packs"):
        with pytest.raises(ValueError, match="gehören zusammen"):
            changes.import_groups(c, [only], st.settings, st.root, QUIET)
    changes.import_groups(c, list(c["groups"]), st.settings, st.root, QUIET)
    with pytest.raises(ValueError, match="gehören zusammen"):
        changes.undo_groups(c, ["landmarks"], "delete", st.settings, st.root, QUIET)


def test_moving_next_to_a_new_folder_does_what_the_list_shows(st):
    listed(st, "Alpha", "Beta", "Neu")
    put_ini(st, line("Alpha"), line("Beta"))
    assert [r["name"] for r in packtools_api.api_packs(st, {})["packs"]] == ["Neu", "Alpha", "Beta"]
    bring(st, packtools_api.api_list(st, {"moves": [{"key": key("Beta"), "before": key("Neu")}]}))
    assert order(st) == [line("Beta"), line("Neu"), line("Alpha")]


def test_a_pack_listed_twice_is_switched_off_completely(st):
    listed(st, "Alpha")
    put_ini(st, line("Alpha"), line("Alpha"))
    bring(st, packtools_api.api_list(st, {"off": [key("Alpha")]}))
    assert order(st) == [line("Alpha", False)] * 2


def test_update_does_not_take_the_neighbour(st, tmp_path):
    files = {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG"}
    text = "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {7.2 + n * .002:.3f} 50.2 0\n" for n in range(3))
    p = overlay(st.cs, "Wind", text, files)
    put_ini(st, line("Wind"))
    dive(st, p, off=[A])
    fresh = overlay(tmp_path / "neu", "Wind", text.replace("OBJECT 0 7.200 50.2 0\n", ""), files)
    r = packtools_api.api_update(st, {"source": str(p), "newer": str(fresh)})
    bring(st, r)
    assert all(i["on"] for i in opened(st, p)["items"]) and any("nicht gefunden" in n for n in r["notes"])


def test_a_later_place_wins_over_an_earlier_move(st, tmp_path):
    own_set(st, tmp_path)
    folder = landmark_pack.folder(st.root)
    e, = landmark_pack.current(st.root).values()
    dive(st, folder, moved={e["id"]: {"lat": 50.25, "lon": 7.45, "heading": 90}})
    assert round(placed_in_set(st)[0].lon, 3) == 7.45
    landmark_import.adjust(e["id"], {"lat": 50.3, "lon": 7.3})
    r = landmarks_api.api_build(st, {"ids": [e["id"]]})
    changes.import_groups(changes.load(r["change"]), ["landmarks"], st.settings, st.root, QUIET)
    assert round(placed_in_set(st)[0].lon, 3) == 7.3


def test_a_member_built_again_with_something_else_stays_in_its_group(st, tmp_path):
    ids, _ = grouped_set(st, tmp_path)
    before = {g["id"]: set(g["members"]) for g in set_groups(st)}
    other = landmark_import.take(st, pack_items.read(one_tower(tmp_path / "x", "Extra", lon=7.8), st), [A])[0]["id"]
    r = landmarks_api.api_build(st, {"ids": [ids[0], other]})
    changes.import_groups(changes.load(r["change"]), ["landmarks"], st.settings, st.root, QUIET)
    assert {g["id"]: set(g["members"]) for g in set_groups(st)} == before


def test_a_locked_state_file_is_not_an_empty_state(st, monkeypatch):
    landmarks.save_state({**landmarks.load_state(), "off": ["x"]})
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", lambda p: (_ for _ in ()).throw(PermissionError("gesperrt")))
        with pytest.raises(OSError):
            landmarks.load_state()
    assert landmarks.load_state()["off"] == ["x"]


# ------------------------------------------------------------------ 0.15.1: Extrahieren, mehrere Pakete, Aufräumen nach dem Import

def test_extract_makes_an_own_pack_and_switches_off(st):
    p = three(st.cs)
    original = tree(p)
    r = packtools_api.api_extract(st, {"source": str(p), "keys": [A, C], "name": "Nur zwei"})
    assert not (st.cs / "Nur zwei").exists() and tree(p) == original, "vor dem Import ändert sich nichts"
    ident = bring(st, r)
    new = st.cs / "Nur zwei"
    assert sorted(i.path for i in read_dsf(new / REL).items) == ["objects/halle.fac", "objects/turm.obj"]
    assert (new / "objects" / "turm.obj").is_file() and (new / "objects" / "turm.png").read_bytes() == b"\x89PNG"
    assert "sim/exclude_obj" in dict(read_dsf(new / REL).properties), "die Ausschlusszone am Turm zieht mit um"
    assert [x["on"] for x in opened(st, p)["items"]] == [False, True, False]
    assert line("Nur zwei") in scenery_ini.read(st.root)
    undo(st, ident)
    assert tree(p) == original and not new.exists() and line("Nur zwei") not in scenery_ini.read(st.root)


def test_extract_keeps_a_moved_place_and_other_files_stay_behind(st):
    p = three(st.cs)
    (p / "objects" / "gross.png").write_bytes(b"x" * 1000)
    dive(st, p, moved={A: {"lat": 50.25, "lon": 7.25, "heading": 30}})
    bring(st, packtools_api.api_extract(st, {"source": str(p), "keys": [A], "name": "Turm"}))
    it, = read_dsf(st.cs / "Turm" / REL).items
    assert (round(it.lon, 4), round(it.lat, 4), round(it.heading)) == (7.25, 50.25, 30)
    assert not (st.cs / "Turm" / "objects" / "gross.png").exists()


def test_extract_from_the_own_set(st, tmp_path):
    ids, _ = grouped_set(st, tmp_path)
    pack = landmark_pack.folder(st.root)
    ident = bring(st, packtools_api.api_extract(st, {"source": str(pack), "keys": ids[:2], "name": "Zwei Schleusen"}))
    marker = json.loads((st.cs / "Zwei Schleusen" / landmarks.MARKER).read_text(encoding="utf-8"))
    assert sorted(marker["landmarks"]) == sorted(ids[:2]) and len(placed_in_set(st)) == 2
    undo(st, ident)
    assert len(placed_in_set(st)) == 4 and not (st.cs / "Zwei Schleusen").exists()
    with pytest.raises(ValueError, match="alle"):
        packtools_api.api_extract(st, {"source": str(pack), "keys": ids, "name": "Alles"})


def test_a_folder_with_several_packs_asks_which(st, tmp_path):
    one_tower(tmp_path / "viele", "Nord")
    one_tower(tmp_path / "viele", "West")
    packs = opened(st, tmp_path / "viele")["packs"]
    assert [p["name"] for p in packs] == ["Nord", "West"] and opened(st, packs[1]["folder"])["title"] == "West"


def test_list_is_tidied_after_an_import_and_can_be_taken_back(st, tmp_path):
    from airportbuilder import changes_api
    one_tower(st.cs, "Nord")
    away = tmp_path / "Laufwerk" / "zOrtho4XP_+50+007"
    f = put_ini(st, line("Nord"), line("Nord"), line("Gelöscht"), f"SCENERY_PACK {away}/")
    was = f.read_bytes()
    changes_api.tidy_ini(st)
    now = scenery_ini.read(st.root)
    assert now.count(line("Nord")) == 1 and line("Gelöscht") not in now
    assert f"SCENERY_PACK {away}/" in now, "vielleicht ist nur das Laufwerk nicht angeschlossen"
    c, = changes.all_changes()
    assert c["title"].startswith("scenery_packs.ini aufgeräumt")
    changes_api.tidy_ini(st)
    assert len(changes.all_changes()) == 1, "ohne Anlass entsteht kein Eintrag"
    undo(st, c["id"])
    assert f.read_bytes() == was


# ------------------------------------------------------------------ Eigene Overlays liegen in einem Paket

ROADS = "NETWORK_DEF lib/g10/roads.net\nBEGIN_SEGMENT 0 1 7 7.1 50.1 0\nEND_SEGMENT 8 7.2 50.2 0\n"


def own_overlay(st, name, tile="+50+007"):
    p = overlay(st.cs, name, ROADS, {"airportbuilder_paket.json": '{"change": "x", "group": "overlays"}'})
    if tile != "+50+007":
        (p / REL).rename(p / REL.replace("+50+007", tile))
    return p


def test_own_overlays_are_joined_with_their_roads_and_come_apart_again(st):
    parts = [own_overlay(st, "yAirportbuilder_Overlays"), own_overlay(st, "yAirportbuilder_Overlays_2", "+50+008"), own_overlay(st, "yAirportbuilder_Overlays_3", "+50+009")]
    put_ini(st, *(line(p.name) for p in parts))
    before, road = tree(st.cs), (parts[1] / REL.replace("007", "008")).read_bytes()
    ident = bring(st, packtools_api.api_merge(st, {"sources": [str(p) for p in parts], "target": "neu", "name": "egal"}))
    assert (parts[0] / REL.replace("007", "008")).read_bytes() == road and len(list(parts[0].rglob("*.dsf"))) == 3
    text = scenery_ini.ini_path(st.root).read_text()
    assert line("yAirportbuilder_Overlays") in text and line("yAirportbuilder_Overlays_2", False) in text and line("yAirportbuilder_Overlays_3", False) in text
    undo(st, ident)
    assert {k: v for k, v in tree(st.cs).items() if ".bak" not in k} == {k: v for k, v in before.items() if ".bak" not in k}


def test_new_pack_keeps_roads_of_a_tile_only_one_source_has(st):
    own = overlay(st.cs, "Strassen", ROADS, {})
    (own / REL).rename(own / REL.replace("007", "008"))
    out = st.root.parent / "neu"
    report = pack_edit.merge([own, one_tower(st.cs, "Turm")], out, st.tool)
    assert (out / REL.replace("007", "008")).read_bytes() == (own / REL.replace("007", "008")).read_bytes()
    assert not any("Straßen" in n for n in report.notes) and (out / REL).is_file()
