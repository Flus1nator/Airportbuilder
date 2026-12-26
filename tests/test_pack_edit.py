"""Pakete zusammenführen, einzelne Einträge schalten und übernehmen, dazu die Änderungsart „Pakete“."""
import json
import shutil
from pathlib import Path

import pytest

from airportbuilder import changes, custompack, landmark_import, landmark_pack, landmarks, pack_edit, pack_items, scenery_ini
from airportbuilder.dsfread import dsf_bytes, read_dsf
from airportbuilder.pack_edit import merge, rewrite

from .disk_fixture import tree
from .pack_fixture import REL, one_tower, overlay, state, three, tower

QUIET = lambda m: None  # noqa: E731
A, B, C = (f"+50+007.dsf:{n}" for n in range(3))


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def placed(pack):
    return [it.path for it in read_dsf(pack / REL).items]


def put(new, pack):
    """Nebenkopie einsetzen, so wie es der Import tut."""
    for rel in pack_edit.differences(pack, new):
        if (new / rel).is_file():
            (pack / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(new / rel, pack / rel)
        else:
            (pack / rel).unlink()


# ------------------------------------------------------------------ Zusammenführen

def test_same_file_names_do_not_overwrite_each_other(st, tmp_path):
    a, b = one_tower(tmp_path, "Nord", size=10), one_tower(tmp_path, "Süd", lon=7.6, size=20)
    out = tmp_path / "neu"
    assert merge([a, b], out, st.tool, QUIET).items == 2
    paths = placed(out)
    assert paths == ["quellen/Nord/objects/turm.obj", "quellen/Süd/objects/turm.obj"]
    assert [(out / p).read_bytes() for p in paths] == [(p / "objects/turm.obj").read_bytes() for p in (a, b)]


def test_textures_are_found_after_merging(st, tmp_path):
    out = tmp_path / "neu"
    merge([one_tower(tmp_path, "Nord"), one_tower(tmp_path, "Süd", lon=7.6, size=20)], out, st.tool, QUIET)
    for p in placed(out):
        tex = next(x.split()[1] for x in (out / p).read_text().splitlines() if x.startswith("TEXTURE"))
        assert ((out / p).parent / tex).is_file()


def test_same_landmark_twice_is_kept_once(st, tmp_path):
    a, b = one_tower(tmp_path, "Nord"), one_tower(tmp_path, "Süd", lon=7.20002)
    r = merge([a, b], tmp_path / "neu", st.tool, QUIET)
    assert (r.items, len(r.doubled)) == (1, 1) and "turm" in r.doubled[0].lower()


def test_twins_inside_one_pack_stay(st, tmp_path):
    p = overlay(tmp_path, "Zwilling", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.20002 50.2 0\n", {"objects/turm.obj": tower()})
    assert merge([p], tmp_path / "neu", st.tool, QUIET).items == 2


def test_exclusions_of_all_packs_survive(st, tmp_path):
    a = three(tmp_path, "West")
    b = overlay(tmp_path, "Ost", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.8 50.8 0\n", {"objects/turm.obj": tower(20)},
                "PROPERTY sim/exclude_fac 7.79/50.79/7.81/50.81\n")
    out = tmp_path / "neu"
    merge([a, b], out, st.tool, QUIET)
    assert {k for k, _ in read_dsf(out / REL).properties} >= {"sim/exclude_obj", "sim/exclude_fac"}


@pytest.mark.parametrize("extra", ["library.txt", "Earth nav data/apt.dat"])
def test_library_and_airport_packs_are_refused(st, tmp_path, extra):
    p = one_tower(tmp_path, "Nord")
    (p / extra).write_text("x")
    with pytest.raises(ValueError, match="bleibt ein eigenes Paket"):
        merge([p, one_tower(tmp_path, "Süd")], tmp_path / "neu", st.tool, QUIET)
    assert not (tmp_path / "neu").exists()


def test_sources_with_the_same_folder_name(st, tmp_path):
    out = tmp_path / "neu"
    merge([one_tower(tmp_path / "a", "Turm"), one_tower(tmp_path / "b", "Turm", lon=7.7, size=20)], out, st.tool, QUIET)
    assert sorted(d.name for d in (out / "quellen").iterdir()) == ["Turm", "Turm_2"]


def test_library_references_stay(st, tmp_path):
    out = tmp_path / "neu"
    merge([three(tmp_path)], out, st.tool, QUIET)
    assert placed(out) == ["quellen/Region_West/objects/turm.obj", "lib/airport/buildings/office_1.obj", "quellen/Region_West/objects/halle.fac"]


def test_failed_merge_leaves_nothing_behind(st, tmp_path, monkeypatch):
    monkeypatch.setattr(pack_edit, "compile_dsf", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("voll")))
    with pytest.raises(RuntimeError):
        merge([one_tower(tmp_path, "Nord")], tmp_path / "neu", st.tool, QUIET)
    assert not (tmp_path / "neu").exists() and not (tmp_path / "neu.neu").exists()


# ------------------------------------------------------------------ Schalten und verschieben

def test_switched_off_item_is_gone_and_comes_back(st, tmp_path):
    p = three(tmp_path)
    before, new = tree(p), tmp_path / "neu"
    assert [str(x).replace("\\", "/") for x in rewrite(p, new, {A}, {}, st.tool)] == [REL]
    assert tree(p) == before                                    # erst der Import ändert das Paket
    put(new, p)
    assert placed(p) == ["lib/airport/buildings/office_1.obj", "objects/halle.fac"]
    rewrite(p, new, set(), {}, st.tool)
    put(new, p)
    assert {k: v for k, v in tree(p).items() if v != "Ordner"} == {k: v for k, v in before.items() if v != "Ordner"}


def test_moved_facade_turns_with_its_outline(st, tmp_path):
    p, new = three(tmp_path), tmp_path / "neu"
    rewrite(p, new, set(), {C: (7.5, 50.5, 90)}, st.tool)
    w = next(it for it in read_dsf(new / REL).items if it.kind == "poly").windings[0]
    assert w[0] == pytest.approx((7.5, 50.5), abs=2e-5)
    assert w[1][0] == pytest.approx(7.5, abs=3e-5) and w[1][1] < 50.4995        # die Ostkante zeigt nach Süden


def test_moving_over_the_tile_border_is_refused(st, tmp_path):
    with pytest.raises(ValueError, match="Kachel"):
        rewrite(three(tmp_path), tmp_path / "neu", set(), {A: (8.1, 50.2, 0)}, st.tool)


def test_updated_pack_is_the_new_original(st, tmp_path):
    p, new = three(tmp_path), tmp_path / "neu"
    rewrite(p, new, {A}, {}, st.tool)
    put(new, p)
    fresh = one_tower(tmp_path, "Neufassung", lon=7.9)
    shutil.copy2(fresh / REL, p / REL)
    assert [(i.key, i.on) for i in pack_items.read(p, st).items] == [(A, True)]


def test_swapped_airport_building_stays_swapped(st, tmp_path):
    p, new = three(tmp_path), tmp_path / "neu"
    text = custompack.decompile_dsf(None, p / REL, None)
    drop = [it for it in read_dsf(p / REL).items if it.path.endswith("turm.obj")]
    (p / custompack.BACKUP / REL).parent.mkdir(parents=True)
    shutil.copy2(p / REL, p / custompack.BACKUP / REL)
    txt = tmp_path / "t.txt"
    txt.write_text(pack_edit.change_text(text, drop, [])[0], encoding="utf-8")
    pack_edit.compile_dsf(None, txt, p / REL)
    custompack._save_state(p, {REL: custompack._sha(p / REL)})
    rewrite(p, new, {B}, {}, st.tool)
    put(new, p)
    assert placed(p) == ["objects/halle.fac"]                                       # der Turm bleibt getauscht, das Büro ist aus
    assert custompack.original_dsf(p, p / REL) == p / custompack.BACKUP / REL       # „Flughafen“ erkennt seine Fassung weiter
    assert "lib/airport/buildings/office_1.obj" not in [i.path for i in read_dsf(p / custompack.BACKUP / REL).items]
    rewrite(p, new, set(), {}, st.tool)
    put(new, p)
    assert sorted(placed(p)) == ["lib/airport/buildings/office_1.obj", "objects/halle.fac"]


# ------------------------------------------------------------------ Übernehmen

def import_entries(st, entries, title="Landmarken"):
    c = changes.new(st.settings, st.root, title)
    out = c.folder / "pakete" / landmarks.PACK
    out.parent.mkdir(parents=True)
    landmarks.build_pack(st.root, entries, out, None, QUIET)
    c["landmarks"] = entries
    changes.set_group(c, "landmarks", [out], kind="shared", ids=[e["id"] for e in entries])
    changes.import_groups(c, ["landmarks"], st.settings, st.root, QUIET)
    return c


def own_paths(st):
    return placed(landmark_pack.folder(st.root))


def test_taken_landmark_survives_the_next_rebuild(st, tmp_path):
    first = landmark_import.take(st, pack_items.read(one_tower(tmp_path, "Nord"), st), [A])
    import_entries(st, first)
    import_entries(st, landmark_import.take(st, pack_items.read(one_tower(tmp_path, "Süd", lon=7.6, size=20), st), [A]))
    paths = own_paths(st)
    assert len(paths) == 2 and all((landmark_pack.folder(st.root) / p).is_file() for p in paths)


def test_facade_survives_a_rebuild(st, tmp_path):
    entries = landmark_import.take(st, pack_items.read(three(tmp_path), st), [B, C])
    assert all(e.get("raw") for e in entries)
    import_entries(st, entries)
    import_entries(st, landmark_import.take(st, pack_items.read(one_tower(tmp_path, "Süd", lon=7.6), st), [A]))
    paths = own_paths(st)
    fac = next(p for p in paths if p.endswith(".fac"))
    assert (landmark_pack.folder(st.root) / fac).is_file() and "lib/airport/buildings/office_1.obj" in paths


def test_same_model_at_two_places_keeps_both_places(st, tmp_path):
    p = overlay(tmp_path, "Reihe", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.3 50.3 0\n", {"objects/turm.obj": tower()})
    entries = landmark_import.take(st, pack_items.read(p, st), [A, B])
    assert entries[0]["item"] == entries[1]["item"]
    shown = [landmarks.with_model(e) for e in entries]
    assert [round(e["lon"], 2) for e in shown] == [7.2, 7.3]


def test_exclusion_covers_only_the_footprint(st, tmp_path):
    e, = landmark_import.take(st, pack_items.read(three(tmp_path), st), [A])
    s, w, n, o = e["zones"][0]
    assert (n - s) * 111_000 < 15 and (o - w) * 71_000 < 15


def test_edit_of_the_own_set_survives_the_next_import(st, tmp_path):
    one, two = (landmark_import.take(st, pack_items.read(one_tower(tmp_path, n, lon=x, size=s), st), [A])[0]
                for n, x, s in (("Nord", 7.2, 10), ("Ost", 7.4, 12)))
    import_entries(st, [one, two])
    state = landmarks.load_state()
    state["edits"] = {one["id"]: {"off": True}, two["id"]: {"lat": 50.45, "lon": 7.45, "heading": 30}}
    landmarks.save_state(state)
    landmark_pack.refresh(st.settings, st.root, QUIET)
    import_entries(st, landmark_import.take(st, pack_items.read(one_tower(tmp_path, "Süd", lon=7.6, size=20), st), [A]))
    items = read_dsf(landmark_pack.folder(st.root) / REL).items
    assert len(items) == 2 and not any(one["id"] in i.path for i in items)
    moved = next(i for i in items if two["id"] in i.path)
    assert (moved.lon, moved.lat) == pytest.approx((7.45, 50.45), abs=2e-5)
    info = pack_items.read(landmark_pack.folder(st.root), st)
    assert info.own and [i.on for i in info.items if i.key == one["id"]] == [False]


# ------------------------------------------------------------------ Änderungsart „Pakete“

INI = ["I", "1000 Version", "SCENERY", "", "SCENERY_PACK Custom Scenery/Alpha/", "SCENERY_PACK Custom Scenery/Beta/",
       "SCENERY_PACK *GLOBAL_AIRPORTS*", "# eigene Notiz", "SCENERY_PACK Custom Scenery/zOrtho/"]


def line(name, on=True):
    return f"SCENERY_PACK{'' if on else '_DISABLED'} Custom Scenery/{name}/"


def test_undo_of_a_switch_keeps_foreign_lines(st):
    scenery_ini.ini_path(st.root).write_text("\n".join(INI) + "\n")
    after = [line("Alpha", False) if x == line("Alpha") else x for x in INI]
    c = changes.new(st.settings, st.root, "Alpha aus")
    changes.set_packs(c, INI, after, [])
    changes.import_groups(c, ["packs"], st.settings, st.root, QUIET)
    assert scenery_ini.read(st.root) == after
    scenery_ini.write(st.root, [*after[:4], "SCENERY_PACK D:/Fremd/", *after[4:]])          # X-Plane trägt inzwischen etwas ein
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert scenery_ini.read(st.root) == [*INI[:4], "SCENERY_PACK D:/Fremd/", *INI[4:]]


@pytest.mark.parametrize("after", [
    [*INI[:4], INI[5], INI[4], *INI[6:]],                                                   # verschoben
    [*INI[:5], *INI[6:]],                                                                   # entfernt
    [*INI[:4], line("Neu"), *INI[4:]],                                                      # ergänzt
    [*INI[:4], line("Beta", False), INI[4], *INI[6:]],                                      # verschoben und ausgeschaltet
])
def test_patch_there_and_back(after):
    foreign = [*INI[:4], "SCENERY_PACK D:/Fremd/", *INI[4:]]
    assert scenery_ini.patch(INI, INI, after) == after
    assert scenery_ini.patch(after, after, INI) == INI
    there = scenery_ini.patch(foreign, INI, after)
    assert [x for x in there if "Fremd" not in x] == after
    assert [x for x in scenery_ini.patch(there, after, INI) if "Fremd" not in x] == INI


def test_patch_respects_what_the_user_did_since():
    after = [line("Alpha", False) if x == line("Alpha") else x for x in INI]
    without = [x for x in after if "Alpha" not in x]
    assert scenery_ini.patch(without, after, INI) == without


def tools_change(st, pack, off, tmp_path):
    c = changes.new(st.settings, st.root, "Deepdive")
    new = c.folder / "pakete" / pack.name
    rewrite(pack, new, off, {}, st.tool)
    changes.set_packs(c, [], [], [(new, pack)])
    return c


def test_edit_of_a_foreign_pack_can_be_undone_byte_for_byte(st, tmp_path):
    p = three(st.cs)
    before = tree(p)
    c = tools_change(st, p, {A}, tmp_path)
    changes.import_groups(c, ["packs"], st.settings, st.root, QUIET)
    assert "objects/turm.obj" not in placed(p)
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert tree(p) == before


def test_crash_between_two_files_is_undone_at_the_next_start(st, tmp_path, monkeypatch):
    p = three(st.cs)
    before = tree(p)
    c, real, n = tools_change(st, p, {A}, tmp_path), changes._put, []

    class PowerCut(BaseException):
        pass

    def put_once(src, f):
        n.append(f)
        if len(n) == 2:
            raise PowerCut
        real(src, f)

    with monkeypatch.context() as m:
        m.setattr(changes, "_put", put_once)
        m.setattr(changes, "_merge_out", lambda *a: (_ for _ in ()).throw(PowerCut()))              # auch das Aufräumen fällt aus
        with pytest.raises(PowerCut):
            changes.import_groups(c, ["packs"], st.settings, st.root, QUIET)
    assert tree(p) != before
    changes.settle_packs(st.root, QUIET)
    assert tree(p) == before
    assert not changes.partial(changes.load(c["id"]))


def test_new_pack_is_listed_and_gone_after_undo(st, tmp_path):
    scenery_ini.ini_path(st.root).write_text("\n".join(INI) + "\n")
    c = changes.new(st.settings, st.root, "Zusammen")
    out = c.folder / "pakete" / "NRW zusammen"
    out.parent.mkdir(parents=True)
    merge([one_tower(tmp_path, "Nord")], out, st.tool, QUIET)
    changes.set_packs(c, INI, [line("Alpha", False) if x == line("Alpha") else x for x in INI], [], [out])
    changes.import_groups(c, ["packs"], st.settings, st.root, QUIET)
    lines = scenery_ini.read(st.root)
    assert line("NRW zusammen") in lines and line("Alpha", False) in lines
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert scenery_ini.read(st.root) == INI and not (st.cs / "NRW zusammen").exists()


def test_state_file_names_every_item(st, tmp_path):
    p, new = three(tmp_path), tmp_path / "neu"
    rewrite(p, new, {A, B}, {}, st.tool)
    d = json.loads((new / pack_items.BACKUP / "state.json").read_text())
    assert set(d[REL]["off"]) == {A, B} and dsf_bytes(new / pack_items.BACKUP / REL) == dsf_bytes(p / REL)


# ------------------------------------------------------------------ Funde der Gegenprüfung

def packs_active(st, c):
    changes.import_groups(c, ["packs"], st.settings, st.root, QUIET)
    return c


def test_missing_side_copy_stops_the_import(st, tmp_path):
    p = three(st.cs)
    before = tree(p)
    c = tools_change(st, p, {A}, tmp_path)
    shutil.rmtree(c["groups"]["packs"]["items"][0]["where"])
    with pytest.raises(ValueError, match="fehlen oder sind beschädigt"):
        packs_active(st, c)
    assert tree(p) == before


def test_damaged_side_copy_stops_the_import(st, tmp_path):
    p = three(st.cs)
    before = tree(p)
    c = tools_change(st, p, {A}, tmp_path)
    f = next(Path(c["groups"]["packs"]["items"][0]["where"]).rglob("*.dsf"))
    f.write_bytes(f.read_bytes()[:20])
    with pytest.raises(ValueError, match="fehlen oder sind beschädigt"):
        packs_active(st, c)
    assert tree(p) == before


def test_edit_of_a_new_pack_blocks_removing_that_pack(st, tmp_path):
    first = changes.new(st.settings, st.root, "Zusammen")
    out = first.folder / "pakete" / "NRW zusammen"
    out.parent.mkdir(parents=True)
    merge([three(tmp_path, "Nord")], out, st.tool, QUIET)
    changes.set_packs(first, [], [], [], [out])
    packs_active(st, first)
    second = packs_active(st, tools_change(st, st.cs / "NRW zusammen", {A}, tmp_path))
    with pytest.raises(ValueError, match="Deepdive"):
        changes.undo_groups(first, ["packs"], "delete", st.settings, st.root, QUIET)
    changes.undo_groups(second, ["packs"], "delete", st.settings, st.root, QUIET)
    changes.undo_groups(first, ["packs"], "delete", st.settings, st.root, QUIET)
    assert not (st.cs / "NRW zusammen").exists()


def test_undo_after_the_pack_was_removed_creates_nothing(st, tmp_path):
    p = three(st.cs)
    c = packs_active(st, tools_change(st, p, {A}, tmp_path))
    shutil.rmtree(p)
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert not p.exists()


def test_undo_keeps_state_together_with_an_updated_dsf(st, tmp_path):
    p = three(st.cs)
    c = packs_active(st, tools_change(st, p, {A}, tmp_path))
    (p / REL).write_bytes((p / REL).read_bytes() + b"neu")                      # der Hersteller hat etwas eingespielt
    now = tree(p)
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert tree(p) == now


def test_later_switch_of_the_same_line_blocks_undo(st):
    scenery_ini.ini_path(st.root).write_text("\n".join(INI) + "\n")
    off = [line("Alpha", False) if x == line("Alpha") else x for x in INI]
    other = [line("Beta", False) if x == line("Beta") else x for x in INI]

    def switch(title, old, new):
        c = changes.new(st.settings, st.root, title)
        changes.set_packs(c, old, new, [])
        return packs_active(st, c)

    first, side = switch("Alpha aus", INI, off), switch("Beta aus", INI, other)
    changes.undo_groups(side, ["packs"], "delete", st.settings, st.root, QUIET)
    second = switch("Alpha wieder an", off, INI)
    with pytest.raises(ValueError, match="Alpha wieder an"):
        changes.undo_groups(first, ["packs"], "delete", st.settings, st.root, QUIET)
    changes.undo_groups(second, ["packs"], "delete", st.settings, st.root, QUIET)
    changes.undo_groups(first, ["packs"], "delete", st.settings, st.root, QUIET)
    assert scenery_ini.read(st.root) == INI


def test_tile_added_by_the_airport_tab_is_refused(st, tmp_path):
    p = three(tmp_path)
    custompack._save_state(p, {REL: custompack._sha(p / REL)})                   # im Stand, aber ohne Sicherung
    with pytest.raises(ValueError, match="Flughafen"):
        rewrite(p, tmp_path / "neu", {A}, {}, st.tool)


def test_dsf_in_a_subfolder_is_not_offered(st, tmp_path):
    p = three(tmp_path)
    side = p / "Earth nav data" / "winter" / "+50+000" / "+50+007.dsf"
    side.parent.mkdir(parents=True)
    shutil.copy2(p / REL, side)
    info = pack_items.read(p, st)
    assert len(info.items) == 3 and any("nicht lädt" in n for n in info.notes)


def test_unreadable_state_is_not_taken_for_untouched(st, tmp_path):
    p = three(tmp_path)
    d = p / pack_items.BACKUP
    d.mkdir()
    (d / "state.json").write_text("{kaputt", encoding="utf-8")
    with pytest.raises(ValueError, match="nicht lesbar"):
        rewrite(p, tmp_path / "neu", {A}, {}, st.tool)


def test_airport_restore_is_refused_while_tools_changed_the_pack(st, tmp_path):
    p = three(st.cs)
    assert changes.edited_by(p) is None
    c = packs_active(st, tools_change(st, p, {A}, tmp_path))
    assert changes.edited_by(p) == c["title"] and c["title"].startswith("Deepdive")
    changes.undo_groups(c, ["packs"], "delete", st.settings, st.root, QUIET)
    assert changes.edited_by(p) is None
