"""Deepdive über mehrere Pakete: Ebenen, Prüfregeln, Vergleich in zwei 3D-Fenstern, Gruppen, Löschen, Abbrechen."""
import json

import pytest
from PIL import Image

from airportbuilder import landmarks, pack_items, work

from ..pack_fixture import REL, one_tower, overlay, three
from .test_packtools import A, SET, cs, line, listed


def picture(pack):
    Image.new("RGB", (32, 32), "#a33").save(pack / "objects/turm.png")
    return pack


@pytest.fixture
def pair(app):
    """Zwei Pakete mit je einem Turm, rund 6 m auseinander."""
    return [picture(listed(app, one_tower(cs(app), n, lon=x))) for n, x in (("Nord", 7.2), ("Ost", 7.20008))]


def open_both(ui) -> None:
    ui.tools_step("pt-dive")
    ui.click("#pt-many")
    for name in ("Nord", "Ost"):
        ui.page.locator("#ask-text label", has_text=name).locator("input").check()
    ui.answer("Öffnen")
    ui.page.locator("#pt-tree li[data-key]").nth(1).wait_for()
    ui.idle()


def both_marked(ui) -> None:
    for n in range(2):
        ui.page.locator("#pt-tree li[data-key] .lm-go").nth(n).click(modifiers=["Control"])
    assert "2 ausgewählt" in ui.text("#pt-marks")


def test_several_packs_with_chosen_levels(app, ui, pair):
    open_both(ui)
    assert ui.text("#pt-title") == "Deepdive: 2 Pakete"
    first = ui.page.locator("#pt-tree li").first
    assert "Region +50+007" in first.text_content()
    ui.pick('#pt-levels [data-level="0"]', "pack")
    assert "Nord" in ui.text("#pt-tree li:first-child") and "Region" not in ui.text("#pt-tree li:first-child")


def test_everything_in_the_map_section(app, ui, pair):
    far = listed(app, one_tower(cs(app), "Fern", lon=7.9))
    ui.tools_step("pt-dive")
    ui.look_at(50.2, 7.2, 15)
    ui.click("#pt-around")
    ui.page.locator("#pt-tree li[data-key]").nth(1).wait_for()
    ui.idle()
    assert ui.page.locator("#pt-tree li[data-key]").count() == 2 and far.name not in ui.text("#pt-tree")
    ui.look_at(50.2, 7.9, 15)
    ui.click("#pt-again")
    ui.idle()
    assert ui.page.locator("#pt-tree li[data-key]").count() == 1 and "Fern" in ui.text("#pt-title")      # sucht in allen Paketen neu


def test_several_packs_only_in_the_map_section(app, ui, pair):
    ui.tools_step("pt-dive")
    ui.look_at(50.2, 7.2, 15)
    ui.click("#pt-many")
    for name in ("Nord", "Ost"):
        ui.page.locator("#ask-text label", has_text=name).locator("input").check()
    ui.check("#pt-many-area")
    ui.answer("Öffnen")
    ui.page.locator("#pt-tree li[data-key]").nth(1).wait_for()
    ui.idle()
    assert ui.page.locator("#pt-again").is_visible()


def test_collision_is_compared_side_by_side_and_one_goes(app, ui, pair):
    ui.tool_dive(pair[0])
    ui.click("#pt-rules summary")
    ui.check('#pt-rules input[value="kollision"]', False)
    ui.check('#pt-rules input[value="mehrfach"]', False)
    ui.click("#pt-check")
    ui.idle()
    assert ui.page.locator("#pt-pairs").is_hidden()
    ui.check('#pt-rules input[value="kollision"]')
    ui.check('#pt-rules input[value="mehrfach"]')
    ui.click("#pt-check")
    ui.idle()
    ui.click("#pt-pairs")
    ui.page.wait_for_function("() => document.querySelectorAll('#p3-view canvas').length === 2 && document.querySelector('#p3-status').classList.contains('hidden')")
    assert "30 m hoch" in ui.text("#p3-head-a") and "Nord" in ui.text("#p3-head-a") and "Ost" in ui.text("#p3-head-b")
    ui.click('#p3-view [data-side="b"] [data-p3="off"]')
    assert "ausgeschaltet" in ui.text('#p3-view [data-side="b"] .p3-state')
    ui.click('#p3-view [data-side="b"] [data-p3="off"]')
    ui.click('#p3-view [data-side="b"] [data-p3="delete"]')
    ui.click("#p3-close")
    assert ui.text("#pt-count") == "1 Änderung vorgemerkt"
    before = (pair[1] / REL).read_bytes()
    ui.tool_apply()
    assert (pair[1] / REL).read_bytes() != before


def test_steps_through_the_pairs(app, ui):
    p = overlay(cs(app), "Doppelt", "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {x} 50.2 0\n" for x in (7.2, 7.2, 7.3, 7.3)),
                {"objects/turm.obj": (one_tower(cs(app), "Vorlage") / "objects/turm.obj").read_bytes(), "objects/turm.png": b"x"})
    ui.tool_dive(listed(app, picture(p)))
    ui.click("#pt-check")
    ui.idle()
    ui.click("#pt-pairs")
    ui.idle()
    assert "1 von 2" in ui.text("#p3-info")
    ui.click("#p3-next")
    assert "2 von 2" in ui.text("#p3-info")
    ui.click("#p3-prev")
    assert "1 von 2" in ui.text("#p3-info")
    ui.click('#p3-view [data-side="a"] [data-p3="off"]')
    ui.click('#p3-view [data-side="a"] [data-p3="delete"]')
    ui.click('#p3-view [data-side="a"] [data-p3="delete"]')
    ui.click("#p3-close")
    ui.click("#pt-repair")
    assert "doppelte Objekte ausschalten" in ui.dialog()
    ui.check("#ask-text .pt-fix", False)
    ui.check("#ask-text .pt-fix")
    ui.answer("Reparieren")
    ui.idle()
    ui.tool_import()
    ui.idle()
    ticks = ui.page.locator("#pt-tree li[data-key] input")
    assert [ticks.nth(i).is_checked() for i in range(4)].count(True) == 2


def test_delete_and_show_together_in_3d(app, ui):
    p = picture(listed(app, three(cs(app))))
    ui.tool_dive(p)
    ui.page.locator(f"{ui.tool_leaf(A)} .lm-go").click(modifiers=["Control"])
    ui.page.locator(f"{ui.tool_leaf(A.replace(':0', ':1'))} .lm-go").click(modifiers=["Control"])
    ui.click('#pt-marks [data-marks="view"]')
    ui.page.wait_for_function("() => document.querySelector('#p3-status').classList.contains('hidden') && document.querySelector('#p3-view canvas')")
    assert "2" in ui.text("#p3-title") + ui.text("#p3-info")
    ui.click("#p3-close")
    ui.click('#pt-marks [data-marks="none"]')
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    ui.click('.pt-pop [data-do="del"]')
    assert "wird gelöscht" in ui.text(ui.tool_leaf(A))
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    ui.click('.pt-pop [data-do="del"]')
    assert ui.text("#pt-count") == "0 Änderungen vorgemerkt"
    ui.click(f"{ui.tool_leaf(A.replace(':0', ':1'))} .lm-go")
    ui.page.locator(f"{ui.tool_leaf(A)} .lm-go").click(modifiers=["Control"])
    ui.click('#pt-marks [data-marks="delete"]')
    ui.tool_apply()
    assert ui.page.locator("#pt-tree li[data-key]").count() == 1


def test_one_object_is_compared_from_its_window(app, ui, pair):
    open_both(ui)
    ui.click("#pt-check")
    ui.idle()
    ui.page.locator("#pt-tree li[data-key] .lm-go").first.click()
    ui.click('.pt-pop [data-do="pair"]')
    assert ui.page.locator("#p3-view").is_visible()
    ui.click("#p3-close")


def group(ui, name: str, target: str) -> None:
    both_marked(ui)
    ui.click('#pt-marks [data-marks="group"]')
    ui.fill("#pt-group-name", name)
    ui.check(f'[name="pt-into"][value="{target}"]')
    ui.answer("Gruppe bilden")
    ui.idle()


def test_group_only_in_the_deepdive(app, ui, pair):
    before = [(p / REL).read_bytes() for p in pair]
    open_both(ui)
    group(ui, "Chemiepark", "gruppe")
    assert "Gruppe: Chemiepark" in ui.text("#pt-tree") and app.changes() == []
    open_both(ui)
    assert "Gruppe: Chemiepark" in ui.text("#pt-tree") and [(p / REL).read_bytes() for p in pair] == before
    both_marked(ui)
    ui.click('#pt-marks [data-marks="single"]')
    ui.idle()
    assert "Gruppe: Chemiepark" not in ui.text("#pt-tree")


def test_group_moves_into_the_landmark_set(app, ui, pair):
    open_both(ui)
    group(ui, "Chemiepark", "set")
    ui.tool_import()
    ui.idle()
    d = json.loads((cs(app) / SET / landmarks.MARKER).read_text(encoding="utf-8"))
    assert [g["name"] for g in d["groups"]] == ["Chemiepark"] and len(d["landmarks"]) == 2


def test_group_moves_into_a_new_pack(app, ui, pair):
    open_both(ui)
    group(ui, "Chemiepark", "neu")
    ui.tool_import()
    ui.idle()
    assert (cs(app) / "Chemiepark" / REL).is_file() and line("Chemiepark") in app.ini()


def test_own_overlays_are_joined(app, ui):
    for n, lon in (("yAirportbuilder_Overlays_2", 7.2), ("yAirportbuilder_Overlays_3", 7.6)):
        listed(app, one_tower(cs(app), n, lon=lon))
        (cs(app) / n / landmarks.MARKER).unlink(missing_ok=True)
    ui.tools_step("pt-merge")
    ui.click("#pt-overlays")
    ui.idle()
    ui.tool_import()
    assert (cs(app) / "yAirportbuilder_Overlays" / REL).is_file() and line("yAirportbuilder_Overlays_2", False) in app.ini()


def test_hanging_pack_can_be_cancelled(app, ui, monkeypatch):          # simHeaven …-4-extras
    p = listed(app, three(cs(app)))

    def forever(*a, **kw):
        while True:
            work.step("Kachel 1")
            work.threading.Event().wait(.02)
    monkeypatch.setattr(pack_items, "read", forever)
    ui.tools_step("pt-dive")
    ui.fill("#pt-dive-path", str(p))
    ui.click("#pt-dive-open")
    ui.wait_for_text("#busy-text", "Kachel 1")                       # die Oberfläche fragt nach, ob es vorangeht
    ui.expect_error("Abgebrochen. Es wurde nichts geändert")
    ui.click("#busy-stop")
    ui.page.locator("#busy").wait_for(state="hidden")
    ui.idle()
    assert "Abgebrochen" in ui.page.locator("#log").text_content() and ui.page.locator("#pt-view").is_hidden()
