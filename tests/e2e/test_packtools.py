"""Reiter „Tools“ in der Oberfläche: schalten, ordnen, zusammenführen, Deepdive. Geprüft wird, was auf der Platte liegt."""
import json
import shutil
from pathlib import Path

from PIL import Image

from airportbuilder import landmark_pack, landmarks, scenery_ini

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


def test_long_names_stay_beside_the_arrows(app, ui):
    name = "b_Airportbuilder_Landmarken_Nordrhein_Westfalen"
    listed(app, one_tower(cs(app), name))
    ui.tools_step("pt-list")
    row = ui.page.locator(ui.tool_row(name))
    text, arrow = row.locator(".lm-text > :first-child").bounding_box(), row.locator('[data-pt="up"]').bounding_box()
    assert text["x"] + text["width"] <= arrow["x"]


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


def zipped(tmp_path, folder: Path) -> str:
    return shutil.make_archive(str(tmp_path / f"paket_{folder.name}"), "zip", folder.parent, folder.name)


def test_filter_and_reset_of_the_list(app, ui):
    ui.tools_step("pt-list")
    ui.fill("#pt-filter", "leucht")
    names = ui.page.locator("#pt-list li").all_text_contents()
    assert names and all("leucht" in n.lower() for n in names)
    ui.fill("#pt-filter", "")
    ui.check(f"{ui.tool_row(LIGHT)} input", False)
    ui.click("#pt-list-reset")
    ui.idle()
    assert ui.page.locator(f"{ui.tool_row(LIGHT)} input").is_checked() and ui.text("#pt-count") == "0 Änderungen vorgemerkt"


def test_sources_from_the_browser_and_from_xplane(app, ui, tmp_path):
    listed(app, one_tower(cs(app), "Nord"))
    path = zipped(tmp_path, one_tower(tmp_path / "quelle", "Ost", lon=7.6))
    ui.tools_step("pt-merge")
    ui.page.locator('#pt-merge-pick option', has_text="Nord").wait_for(state="attached")
    ui.page.locator("#pt-merge-pick").press("ArrowDown")                            # das einzige andere Paket; die Auswahl springt danach zurück
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#pt-source-zip")
    chooser.value.set_files(path)
    ui.page.wait_for_function("() => document.querySelectorAll('#pt-sources li').length === 2")
    ui.check("#pt-to-new")
    assert ui.page.locator("#pt-name").is_visible()
    ui.check("#pt-to-set")
    assert ui.page.locator("#pt-name").is_hidden()
    ui.click('#pt-sources [data-i="0"]')
    assert "Nord" not in ui.text("#pt-sources") and ui.page.locator("#pt-sources li").count() == 1


def test_zip_is_opened_for_reading_and_closed(ui, tmp_path):
    path = zipped(tmp_path, three(tmp_path / "quelle"))
    ui.tools_step("pt-dive")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#pt-dive-zip")
    chooser.value.set_files(path)
    ui.page.locator("#pt-tree li[data-key]").first.wait_for()
    ui.idle()
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    assert ui.page.locator('.pt-pop [data-do="toggle"]').count() == 0           # ein ZIP lässt sich nur ansehen
    ui.click("#pt-dive-close")
    assert ui.page.locator("#pt-view").is_hidden()


def test_turned_object_and_view_in_3d(app, ui):
    p = listed(app, three(cs(app)))
    Image.new("RGB", (64, 64), "#a33").save(p / "objects/turm.png")
    ui.tool_dive(p)
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    ui.click('.pt-pop [data-do="view"]')
    ui.model_shown()
    ui.click("#lm-close")
    ui.page.locator(".pt-pop .pt-heading").fill("180")
    ui.page.locator(".pt-pop .pt-heading").press("Tab")
    assert ui.text("#pt-count") == "1 Änderung vorgemerkt"
    ui.tool_apply()
    placed = next(x for x in ui.page.evaluate("() => PT.D.items") if x["key"].endswith(":0") and abs(x["heading"] - 180) < .1)
    assert abs(placed["lat"] - 50.2) < 1e-4


def test_opened_entry_lies_beside_the_panel(app, ui):
    ui.tool_dive(listed(app, three(cs(app))))
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    pop = ui.page.locator(".pt-pop")
    pop.wait_for()
    free = ui.page.evaluate("() => document.querySelector('#pt-view').getBoundingClientRect().right")
    assert pop.bounding_box()["x"] >= free                  # sofort, nicht erst nach dem Schwenk der Karte
    assert ui.page.evaluate("() => map.getZoom()") >= 14


def test_update_from_a_zip_of_the_browser(app, ui, tmp_path):
    p = listed(app, three(cs(app)))
    fresh = three(tmp_path / "v2")
    (fresh / "neu.txt").write_text("Fassung 2")
    path = zipped(tmp_path, fresh)
    ui.tool_dive(p)
    ui.click("#pt-update")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#pt-newer-zip")
    chooser.value.set_files(path)
    ui.tool_import()
    assert (p / "neu.txt").is_file()


def test_some_are_taken_out_of_a_group(app, ui):
    ui.make_landmarks(3)
    ui.group_mode("Leuchttürme")
    ui.commit_landmarks()
    ui.tool_dive(cs(app) / SET)
    ui.click("#pt-split")
    ui.page.locator("#pt-split-list .pt-one").first.check()
    ui.answer("Angekreuzte herauslösen")
    ui.tool_apply()
    d = json.loads((cs(app) / SET / landmarks.MARKER).read_text(encoding="utf-8"))
    g, = d["groups"]
    assert len(g["members"]) == 2 and len(d["landmarks"]) == 3


def test_deepdive_is_back_after_a_restart(app, ui):
    p = listed(app, three(cs(app)))
    ui.tool_dive(p)
    ui.check(f"{ui.tool_leaf(A)} input", False)
    ui.click('[data-save="tools"]')
    ui.idle()
    app.restart()
    ui.open()
    ui.area("tools")
    ui.click('[data-restore="tools"]')
    ui.page.locator("#pt-tree li[data-key]").first.wait_for()
    ui.idle()
    assert not ui.page.locator(f"{ui.tool_leaf(A)} input").is_checked() and ui.text("#pt-count") == "1 Änderung vorgemerkt"


def test_steps_can_be_ticked_off(ui):
    ui.tools_step("pt-list")
    ui.click('[data-go="pt-check"]')
    for step in ("pt-check", "pt-list", "pt-merge", "pt-dive"):
        dot = ui.page.locator(f'[data-done="{step}"]')
        was = dot.get_attribute("aria-pressed")
        dot.click()
        assert dot.get_attribute("aria-pressed") != was, step


def test_the_group_to_split_can_be_chosen(app, ui, monkeypatch):
    ui.make_landmarks(3)
    ui.group_mode("Leuchttürme")
    ui.commit_landmarks()
    a, b, c = json.loads((cs(app) / SET / landmarks.MARKER).read_text(encoding="utf-8"))["groups"][0]["members"]
    two = [{"id": "g000000000001", "name": "West", "members": [a, b]}, {"id": "g000000000002", "name": "Ost", "members": [c]}]
    monkeypatch.setattr(landmark_pack, "groups", lambda *args, **kw: two)
    ui.tool_dive(cs(app) / SET)
    ui.click("#pt-split")
    assert ui.page.locator("#pt-split-list .pt-one").count() == 2
    ui.pick("#pt-split-group", "g000000000002")
    assert ui.page.locator("#pt-split-list .pt-one").count() == 1
    ui.answer("Abbrechen")


def test_the_map_buttons_do_not_cover_the_open_pack(app, ui):
    ui.tool_dive(listed(app, three(cs(app))))
    hit = """(sel) => { const b = document.querySelector(sel).getBoundingClientRect();
        return !!document.elementFromPoint(b.left + 12, b.top + b.height / 2)?.closest('#pt-view'); }"""
    for sel in ("#pt-view h2", "#pt-check"):
        assert ui.page.evaluate(hit, sel), sel


# ------------------------------------------------------------------ 0.15.1

def test_every_button_says_what_it_does(app, ui):             # F9
    ui.tool_dive(listed(app, three(cs(app))))
    ui.click(f"{ui.tool_leaf(A)} .lm-go")
    bare = ui.page.evaluate("""() => [...document.querySelectorAll('#tab-tools .step-body .btn, #area-tools .foot .btn, #pt-view .btn, .pt-pop .btn, #logbar .btn')]
        .filter((b) => !b.title).map((b) => b.id || b.textContent)""")
    assert bare == []


def test_folder_is_chosen_and_opened(app, ui, tmp_path):      # F6
    p = listed(app, three(cs(app)))
    app.state.pick_folder = lambda start: str(p)
    ui.open()
    ui.tools_step("pt-dive")
    ui.click('.browse[data-for="pt-dive-path"]')
    ui.page.locator("#pt-tree li[data-key]").first.wait_for()
    ui.idle()
    assert p.name in ui.text("#pt-title")
    ui.click("#pt-dive-close")
    ui.pick("#pt-dive-pick", str(p))
    ui.page.locator("#pt-tree li[data-key]").first.wait_for()
    ui.idle()


def test_folder_buttons_fill_the_other_steps(app, ui, tmp_path):      # F6
    p = listed(app, three(cs(app)))
    north = one_tower(tmp_path / "quelle", "Nord")
    fresh = three(tmp_path / "v2")
    (fresh / "neu.txt").write_text("Fassung 2")
    app.state.pick_folder = lambda start: str(north)
    ui.open()
    ui.tools_step("pt-merge")
    ui.click('.browse[data-for="pt-source"]')
    ui.idle()
    assert "Nord" in ui.text("#pt-sources")
    app.state.pick_folder = lambda start: str(fresh)
    ui.tool_dive(p)
    ui.click("#pt-update")
    ui.click('.browse[data-for="pt-newer"]')
    ui.tool_import()
    assert (p / "neu.txt").is_file()


def test_a_folder_with_several_packs_offers_a_choice(app, ui, tmp_path):
    one_tower(tmp_path / "viele", "Nord")
    west = one_tower(tmp_path / "viele", "West")
    ui.tools_step("pt-dive")
    ui.fill("#pt-dive-path", str(tmp_path / "viele"))
    ui.click("#pt-dive-open")
    assert "mehrere Pakete" in ui.dialog()
    ui.pick("#pt-which", str(west))
    ui.answer("Öffnen")
    ui.idle()
    assert "West" in ui.text("#pt-title")


def test_several_are_picked_switched_and_extracted(app, ui):  # F7
    p = listed(app, three(cs(app)))
    ui.tool_dive(p)
    b, c = A.replace(":0", ":1"), A.replace(":0", ":2")
    ui.page.locator(f"{ui.tool_leaf(A)} .lm-go").click(modifiers=["Control"])
    ui.page.locator(f"{ui.tool_leaf(c)} .lm-go").click(modifiers=["Shift"])
    assert "3 ausgewählt" in ui.text("#pt-marks")
    ui.click('#pt-marks [data-marks="off"]')
    assert ui.text("#pt-count") == "3 Änderungen vorgemerkt"
    ui.click('#pt-marks [data-marks="on"]')
    assert ui.text("#pt-count") == "0 Änderungen vorgemerkt"
    ui.page.locator(f"{ui.tool_leaf(b)} .lm-go").click(modifiers=["Control"])
    assert "2 ausgewählt" in ui.text("#pt-marks")
    ui.click('#pt-marks [data-marks="extract"]')
    ui.fill("#pt-extract-name", "Auszug")
    ui.answer("Extrahieren")
    ui.idle()
    ui.tool_import()
    assert (cs(app) / "Auszug" / REL).is_file() and line("Auszug") in app.ini()
    assert ui.page.locator(f"{ui.tool_leaf(A)} input").is_checked() is False and ui.page.locator(f"{ui.tool_leaf(b)} input").is_checked()
    ui.page.locator(f"{ui.tool_leaf(A)} .lm-go").click(modifiers=["Control"])
    ui.click('#pt-marks [data-marks="none"]')
    assert ui.page.locator("#pt-marks").is_hidden()


def test_marked_ones_leave_their_group(app, ui):
    ui.make_landmarks(3)
    ui.group_mode("Leuchttürme")
    ui.commit_landmarks()
    ui.tool_dive(cs(app) / SET)
    ui.page.locator("#pt-tree li[data-key] .lm-go").first.click(modifiers=["Control"])
    ui.click('#pt-marks [data-marks="single"]')
    ui.tool_apply()
    d = json.loads((cs(app) / SET / landmarks.MARKER).read_text(encoding="utf-8"))
    assert [len(g["members"]) for g in d["groups"]] == [2]


def test_split_explains_itself_and_opens_the_own_set(app, ui, tmp_path):      # F8
    ui.make_landmarks(2)
    ui.group_mode("Leuchttürme")
    ui.commit_landmarks()
    ui.tool_dive(zipped(tmp_path, cs(app) / SET))
    ui.click("#pt-split")
    assert "eigenen Landmarken-Set" in ui.dialog()
    ui.answer("Mein Set öffnen")
    ui.idle()
    ui.click("#pt-split")
    ui.answer("Alle einzeln")
    assert "Gruppe: Leuchttürme" not in ui.text("#pt-tree")


def test_import_tidies_the_list_by_itself(app, ui):           # F5
    f = cs(app) / "scenery_packs.ini"
    f.write_bytes(f.read_bytes() + f"{line('Gibt es nicht')}\n".encode())
    ui.make_landmarks(1)
    ui.commit_landmarks()
    ui.idle()
    assert line("Gibt es nicht") not in app.ini() and line(SET) in app.ini()
    assert any(c["title"].startswith("scenery_packs.ini aufgeräumt") for c in app.changes())
    assert "aufgeräumt" in ui.page.locator("#log").text_content()
