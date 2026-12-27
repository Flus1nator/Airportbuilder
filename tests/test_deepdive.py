"""Deepdive über mehrere Pakete: Ausschnitt, Gruppen, Prüfregeln, Reparaturen, Übernehmen in ein Zielpaket."""
import pytest

from airportbuilder import changes, landmark_pack, pack_check, pack_collect, pack_groups, pack_items, packtools_api, scenery_ini, work

from .disk_fixture import tree
from .pack_fixture import REL, one_tower, overlay, state, three, tower
from .test_packtools import A, B, C, bring, line, put_ini, undo

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def items(st, p, **kw):
    return {i["key"]: i for i in packtools_api.api_open(st, {"source": str(p), **kw})["items"]}


def test_big_pack_asks_for_the_map_section(st, monkeypatch):
    p = three(st.cs)
    monkeypatch.setattr(pack_items, "MAX_ITEMS", 2)
    assert "big" in packtools_api.api_open(st, {"source": str(p)})
    d = packtools_api.api_open(st, {"source": str(p), "area": [50.15, 7.15, 50.35, 7.35]})
    assert d["partial"] and [i["key"] for i in d["items"]] == [A, B]
    with pytest.raises(ValueError, match="zu groß"):
        packtools_api.api_open(st, {"source": str(p), "area": [40, 0, 50, 10]})
    with pytest.raises(ValueError, match="keine Objekte"):
        packtools_api.api_open(st, {"source": str(p), "area": [50.8, 7.8, 50.9, 7.9]})


def test_section_edit_keeps_what_was_off_elsewhere(st):
    p = three(st.cs)
    put_ini(st, line(p.name))
    bring(st, packtools_api.api_apply(st, {"source": str(p), "off": [C]}))
    bring(st, packtools_api.api_apply(st, {"source": str(p), "on": [], "off": [A]}))
    assert {k for k, i in items(st, p).items() if not i["on"]} == {A, C}
    bring(st, packtools_api.api_apply(st, {"source": str(p), "on": [C], "off": []}))
    assert {k for k, i in items(st, p).items() if not i["on"]} == {A}


def test_deleted_objects_are_gone_until_undone(st):
    p = three(st.cs)
    put_ini(st, line(p.name))
    before = tree(p)
    ident = bring(st, packtools_api.api_apply(st, {"source": str(p), "on": [], "off": [], "deleted": [A]}))
    assert set(items(st, p)) == {B, C}
    later = bring(st, packtools_api.api_apply(st, {"source": str(p), "off": [B]}))        # spätere Bearbeitung holt es nicht zurück
    assert set(items(st, p)) == {B, C}
    undo(st, later)
    undo(st, ident)
    assert tree(p) == before


def test_several_packs_are_edited_in_one_change(st):
    a, b = one_tower(st.cs, "Alpha"), one_tower(st.cs, "Beta", 7.3)
    put_ini(st, line("Alpha"), line("Beta"))
    r = packtools_api.api_apply(st, {"packs": [{"source": str(p), "on": [], "off": [A]} for p in (a, b)]})
    ident = bring(st, r)
    assert not items(st, a)[A]["on"] and not items(st, b)[A]["on"]
    undo(st, ident)
    assert items(st, a)[A]["on"] and items(st, b)[A]["on"]


def test_objects_have_a_kind_and_can_be_grouped_across_packs(st):
    a, b = three(st.cs), one_tower(st.cs, "Beta", 7.21)
    assert {i["kind"] for i in items(st, a).values()} == {"Türme", "Häuser"}
    pack_collect.api_collect(st, {"name": "Chemiepark Marl", "target": "gruppe", "parts": [{"source": str(a), "keys": [A, C]}, {"source": str(b), "keys": [A]}]})
    d = packtools_api.api_open(st, {"source": str(a)})
    name = {g["id"]: g["name"] for g in d["groups"]}
    assert [name.get(i["group"], "") for i in d["items"]] == ["Chemiepark Marl", "", "Chemiepark Marl"]
    pack_collect.api_ungroup(st, {"parts": [{"source": str(a), "keys": [A, C]}]})
    assert packtools_api.api_open(st, {"source": str(a)})["groups"] == [] and len(pack_groups.load()) == 1


def test_group_moves_into_a_new_pack_and_back(st):
    a, b = one_tower(st.cs, "Alpha"), one_tower(st.cs, "Beta", 7.21)
    put_ini(st, line("Alpha"), line("Beta"))
    before = tree(st.cs)
    ident = bring(st, pack_collect.api_collect(st, {"name": "Marl", "target": "neu", "parts": [{"source": str(p), "keys": [A]} for p in (a, b)]}))
    d = packtools_api.api_open(st, {"source": str(st.cs / "Marl")})
    assert len(d["items"]) == 2 and [g["name"] for g in d["groups"]] == ["Marl"]
    assert not items(st, a)[A]["on"] and not items(st, b)[A]["on"]
    undo(st, ident)
    assert {k: v for k, v in tree(st.cs).items() if ".bak" not in k} == {k: v for k, v in before.items() if ".bak" not in k}


def test_group_moves_into_the_landmark_set(st):
    a, b = one_tower(st.cs, "Alpha"), one_tower(st.cs, "Beta", 7.21)
    put_ini(st, line("Alpha"), line("Beta"))
    ident = bring(st, pack_collect.api_collect(st, {"name": "Marl", "target": "set", "parts": [{"source": str(p), "keys": [A]} for p in (a, b)]}))
    d = packtools_api.api_open(st, {"source": str(landmark_pack.folder(st.root))})
    assert len(d["items"]) == 2 and [g["name"] for g in d["groups"]] == ["Marl"] and len({i["group"] for i in d["items"]}) == 1
    # ein weiteres Objekt kommt in dieselbe Sammlung: Vorhandenes bleibt und steht nicht doppelt
    c = one_tower(st.cs, "Gamma", 7.22)
    own = [i["key"] for i in d["items"]]
    later = bring(st, pack_collect.api_collect(st, {"name": "Marl", "target": "set", "parts": [{"source": d["folder"], "keys": own}, {"source": str(c), "keys": [A]}]}))
    d = packtools_api.api_open(st, {"source": d["folder"]})
    assert len(d["items"]) == 3 and len({i["group"] for i in d["items"]}) == 1
    undo(st, later)
    undo(st, ident)
    assert items(st, a)[A]["on"]


def test_rules_can_be_chosen(st):
    p = overlay(st.cs, "Kaputt", "OBJECT_DEF objects/fehlt.obj\nOBJECT_DEF objects/turm.obj\nOBJECT_DEF objects/leer.obj\n"
                "OBJECT 0 7.1 50.2 0\nOBJECT 1 7.2 50.2 0\nOBJECT 1 7.2 50.2 0\nOBJECT 2 7.3 50.2 0\n",
                {"objects/turm.obj": tower(), "objects/turm.png": PNG, "objects/leer.obj": b"<html>404</html>"})

    def found(*rules):
        return pack_check.api_check(st, {"source": str(p), "rules": list(rules)})["items"]
    assert found("defekt") == {A: "Modell fehlt", "+50+007.dsf:3": "Modell defekt"}
    assert found("doppelt") == {B: "doppelt", C: "doppelt"} and found("texturen") == {}
    with pytest.raises(ValueError, match="Prüfregel"):
        found()


def test_same_and_colliding_objects_in_other_packs_are_paired(st):
    a, b = one_tower(st.cs, "Alpha", size=30), one_tower(st.cs, "Beta", size=30)
    c = overlay(st.cs, "Gamma", "OBJECT_DEF objects/fabrik.obj\nOBJECT 0 7.20005 50.2 0\nOBJECT 0 7.21 50.2 0\n", {"objects/fabrik.obj": tower(30), "objects/turm.png": PNG})
    put_ini(st, line("Alpha"), line("Beta"), line("Gamma"))
    d = pack_check.api_check(st, {"source": str(a), "rules": ["mehrfach"]})
    assert d["items"] == {A: "in mehreren Paketen"} and d["pairs"][A]["title"] == "Beta"
    d = pack_check.api_check(st, {"source": str(c), "rules": ["kollision"]})
    assert d["items"] == {A: "Kollision"} and d["pairs"][A]["key"] == A
    put_ini(st, line("Alpha"), line("Beta", False), line("Gamma"))
    assert pack_check.api_check(st, {"source": str(a), "rules": ["mehrfach"]})["items"] == {}


def test_exclusion_zone_of_a_pack_above_is_no_collision(st):
    three(st.cs, "Oben")                                    # schließt Objekte um 7.2/50.2 aus
    b = one_tower(st.cs, "Unten")
    put_ini(st, line("Oben"), line("Unten"))
    assert pack_check.api_check(st, {"source": str(b), "rules": ["mehrfach", "kollision"]})["items"] == {}
    put_ini(st, line("Unten"), line("Oben"))
    assert pack_check.api_check(st, {"source": str(b), "rules": ["mehrfach"]})["items"] == {A: "in mehreren Paketen"}


def test_repair_brings_back_a_misplaced_texture_and_can_be_undone(st):
    p = overlay(st.cs, "Halb", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.2 50.2 0\n", {"objects/turm.obj": tower(), "anderswo/Turm.png": PNG})
    put_ini(st, line("Halb"))
    before = tree(p)
    assert pack_check.api_check(st, {"source": str(p), "rules": ["texturen"]})["items"][A] == "Textur fehlt"
    ident = bring(st, pack_check.api_repair(st, {"source": str(p), "textures": True, "off": [B]}))
    assert (p / "objects/turm.png").read_bytes() == PNG and not items(st, p)[B]["on"]
    assert pack_check.api_check(st, {"source": str(p)})["items"] == {}
    undo(st, ident)
    assert tree(p) == before
    with pytest.raises(ValueError, match="nichts zu reparieren"):
        pack_check.api_repair(st, {"source": str(three(st.cs)), "textures": False})


def test_texture_repair_keeps_earlier_edits(st):
    p = overlay(st.cs, "Halb", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.3 50.2 0\n", {"objects/turm.obj": tower(), "x/turm.png": PNG})
    put_ini(st, line("Halb"))
    bring(st, packtools_api.api_apply(st, {"source": str(p), "off": [B]}))
    bring(st, pack_check.api_repair(st, {"source": str(p), "textures": True}))
    assert (p / pack_items.BACKUP / REL).is_file() and not items(st, p)[B]["on"]


def test_packs_in_the_map_section_are_listed(st):
    one_tower(st.cs, "Alpha")
    far = one_tower(st.cs, "Fern")
    (far / REL).rename(far / REL.replace("007", "009"))
    put_ini(st, line("Alpha"), line("Fern"))
    assert [p["name"] for p in packtools_api.api_around(st, {"area": [50.1, 7.1, 50.3, 7.3]})["packs"]] == ["Alpha"]


def test_reading_can_be_cancelled_and_leaves_no_change(st):
    p = three(st.cs)
    put_ini(st, line(p.name))
    with pytest.raises(work.Cancelled), work.running("x"):
        work.api_stop(st, {"job": "x"})
        packtools_api.api_apply(st, {"source": str(p), "off": [A]})
    assert not changes.all_changes() and scenery_ini.read(st.root)
