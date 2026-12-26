"""Reiter „Tools“ in der Oberfläche: schalten, ordnen, zusammenführen, Deepdive. Geprüft wird, was auf der Platte liegt."""
import json
import shutil
from pathlib import Path

from airportbuilder import landmarks, scenery_ini

from ..pack_fixture import REL, one_tower, overlay, three, tower

A = "+50+007.dsf:0"
LIGHT, SMALL = "Insel Leuchtfeuer", "Insel Kleinkram"
SET = "b_Airportbuilder_Landmarken"


def cs(app) -> Path:
    return app.root / "Custom Scenery"


def ini(app) -> bytes:
    return (cs(app) / "scenery_packs.ini").read_bytes()


def listed(app, pack: Path) -> Path:
    """Paket oben in die Liste, so wie X-Plane es beim Start einträgt."""
    scenery_ini.register(app.root, [pack], "top")
    return pack


def line(name, on=True):
    return f"SCENERY_PACK{'' if on else '_DISABLED'} Custom Scenery/{name}/"


def test_two_packs_off_is_one_change_that_can_be_undone(app, ui):
    before = ini(app)
    ui.tools_step("pt-list")
    for name in (LIGHT, SMALL):
        ui.check(f"{ui.tool_row(name)} input", False)
    assert ui.text("#pt-count") == "2 Änderungen vorgemerkt" and ini(app) == before
    ui.tool_apply()
    assert line(LIGHT, False) in app.ini() and line(SMALL, False) in app.ini()
    done, = app.changes()
    ui.tool_undo(done["id"])
    assert ini(app) == before


def test_global_airports_cannot_be_switched(ui):
    ui.tools_step("pt-list")
    assert ui.page.locator(f"{ui.tool_row('Globale Airports')} input").is_disabled()


def test_order(app, ui):
    ui.tools_step("pt-list")
    ui.click(f'{ui.tool_row(LIGHT)} [data-pt="down"]')
    ui.tool_apply()
    lines = app.ini()
    assert lines.index(line(SMALL)) < lines.index(line(LIGHT)) < lines.index(line("Insel Vorrat"))


def test_zip_into_the_set(app, ui, tmp_path):
    one_tower(tmp_path / "quelle", "Nord")
    path = shutil.make_archive(str(tmp_path / "nord"), "zip", tmp_path / "quelle")
    ui.tools_step("pt-merge")
    ui.fill("#pt-source", path)
    ui.click("#pt-source-add")
    ui.click("#pt-merge")
    ui.idle()
    ui.tool_import()
    d = json.loads((cs(app) / SET / landmarks.MARKER).read_text(encoding="utf-8"))
    assert len(d["landmarks"]) == 1 and len(app.changes()) == 1


def test_two_packs_into_a_new_one(app, ui):
    a, b = listed(app, one_tower(cs(app), "Nord")), listed(app, one_tower(cs(app), "Ost", lon=7.6, size=20))
    ui.tools_step("pt-merge")
    for p in (a, b):
        ui.fill("#pt-source", str(p))
        ui.click("#pt-source-add")
    ui.check("#pt-to-new")
    assert ui.page.locator("#pt-merge").is_disabled()                   # ohne Namen
    ui.fill("#pt-name", "NRW zusammen")
    ui.click("#pt-merge")
    ui.idle()
    ui.tool_import()
    assert (cs(app) / "NRW zusammen" / REL).is_file() and a.is_dir() and b.is_dir()
    assert line("Nord", False) in app.ini() and line("Ost", False) in app.ini() and line("NRW zusammen") in app.ini()


def test_deepdive_off_and_on_again_is_byte_for_byte(app, ui):
    p = listed(app, three(cs(app)))
    original = (p / REL).read_bytes()
    ui.tool_dive(p)
    assert ui.page.locator("#pt-tree li[data-key]").count() == 3
    ui.check(f"{ui.tool_leaf(A)} input", False)
    ui.tool_apply()
    assert (p / REL).read_bytes() != original
    assert not ui.page.locator(f"{ui.tool_leaf(A)} input").is_checked()
    ui.check(f"{ui.tool_leaf(A)} input")
    ui.tool_apply()
    assert (p / REL).read_bytes() == original


def test_one_tick_switches_the_whole_region(ui, app):
    ui.tool_dive(listed(app, three(cs(app))))
    ui.check('#pt-tree li[data-node="t+50+007"] input', False)
    assert not any(ui.page.locator("#pt-tree li[data-key] input").nth(i).is_checked() for i in range(3))
    assert ui.text("#pt-count") == "3 Änderungen vorgemerkt"


def test_check(ui, app):
    p = overlay(cs(app), "Kaputt", "OBJECT_DEF objects/fehlt.obj\nOBJECT 0 7.2 50.2 0\n", {})
    ui.tool_dive(listed(app, p))
    ui.click("#pt-check")
    ui.idle()
    assert "Modell fehlt" in ui.text("#pt-tree") and "1 von 1 Einträgen sind auffällig." in ui.text("#pt-notes")


def test_update_keeps_the_switch(app, ui, tmp_path):
    p = listed(app, three(cs(app)))
    ui.tool_dive(p)
    ui.check(f"{ui.tool_leaf(A)} input", False)
    ui.tool_apply()
    fresh = three(tmp_path / "v2")
    (fresh / "neu.txt").write_text("Fassung 2")
    ui.click("#pt-update")
    ui.fill("#pt-newer", str(fresh))
    ui.click("#pt-newer-go")
    ui.idle()
    ui.tool_import()
    assert (p / "neu.txt").is_file() and not ui.page.locator(f"{ui.tool_leaf(A)} input").is_checked()


def test_changing_a_foreign_model_leaves_the_pack_alone(app, ui):
    p = listed(app, one_tower(cs(app), "Nord"))
    original = (p / REL).read_bytes()
    ui.tool_dive(p)
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    ui.click('.pt-pop [data-do="edit"]')
    assert ui.dialog().startswith("In dein Landmarken-Set übernehmen?")
    ui.answer("Übernehmen")
    ui.idle()
    assert ui.made() == 1 and (p / REL).read_bytes() == original
    ui.area("tools")
    assert ui.text("#pt-count") == "1 Änderung vorgemerkt"             # das Original wird erst mit „Übernehmen“ aus


def test_split_an_own_group(app, ui):
    ui.make_landmarks(2)
    ui.group_mode("Leuchttürme")
    ui.commit_landmarks()
    marker = cs(app) / SET / landmarks.MARKER
    assert len(json.loads(marker.read_text(encoding="utf-8"))["groups"]) == 1
    ui.tool_dive(cs(app) / SET)
    assert "Gruppe: Leuchttürme" in ui.text("#pt-tree")
    ui.click("#pt-split")
    ui.answer("Alle einzeln")
    assert "Gruppe: Leuchttürme" not in ui.text("#pt-tree")
    ui.tool_apply()
    d = json.loads(marker.read_text(encoding="utf-8"))
    assert d["groups"] == [] and len(d["landmarks"]) == 2
