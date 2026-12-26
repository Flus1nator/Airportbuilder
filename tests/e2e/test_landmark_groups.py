"""Landmarken-Gruppen in der Oberfläche: einzeln oder als Gruppe, Aufteilen vor der 3D-Vorschau, gemeinsam bearbeiten."""
import json
import shutil
import zipfile

from airportbuilder import landmarks

from ..dsf_fixture import box_obj
from ..pack_fixture import one_tower
from .ui_landmarks import HOUSE_AT, LOCK

SET = "b_Airportbuilder_Landmarken"
TOO_LONG = "Die Gruppe ist 6,7 km lang. Für die Vorschau wird sie in einzelne Landmarken aufgeteilt."     # Nord und Süd


def marker(app) -> dict:
    return json.loads((app.root / "Custom Scenery" / SET / landmarks.MARKER).read_text(encoding="utf-8"))


def rows(ui):
    return ui.page.locator("#lm-made li[data-id]")


def test_single_gives_one_row_per_landmark(app, ui):
    ui.make_landmarks(2)
    assert rows(ui).count() == 2
    ui.step("lm-import")
    assert ui.page.locator('#lm-mode input[value="single"]').is_checked()
    ui.commit_landmarks()
    d = marker(app)
    assert len(d["landmarks"]) == 2 and d["groups"] == []


def test_group_gives_one_row_and_one_marker(app, ui):
    ui.make_landmarks(2)
    ids = sorted(x["id"] for x in ui.page.evaluate("() => LM.made"))
    ui.group_mode("Leuchttürme")
    ui.click("#lm-set-3d")
    ui.idle()
    assert ui.dialog() == "Gruppe aufteilen?\n" + TOO_LONG
    assert ui.dialog_buttons() == ["Abbrechen", "Aufteilen"]
    ui.answer("Abbrechen")
    ui.idle()
    assert ui.page.locator("#lm-viewer").is_hidden()
    ui.step("lm-view")
    assert rows(ui).count() == 1
    group = rows(ui).first.get_attribute("data-id")
    assert "Leuchttürme" in ui.text("#lm-made") and "Gruppe, 2 Landmarken" in ui.text("#lm-made")
    assert group in ui.pins() and not set(ids) & set(ui.pins())
    ui.commit_landmarks()
    g, = marker(app)["groups"]
    assert g["name"] == "Leuchttürme" and sorted(g["members"]) == ids and sorted(marker(app)["landmarks"]) == ids


def test_split_before_the_preview(ui):
    ui.make_landmarks(2)
    ui.group_mode("Leuchttürme")
    ui.click("#lm-set-3d")
    ui.idle()
    ui.answer("Aufteilen")
    ui.model_shown()
    ui.click("#lm-close")
    ui.step("lm-view")
    assert rows(ui).count() == 2 and "Gruppe," not in ui.text("#lm-made")


def add_house(ui) -> None:
    ui.step("lm-area")
    ui._view(*HOUSE_AT, 16)
    ui.click("#lm-add")
    ui.click_map(*HOUSE_AT)
    ui.page.locator("#lm-found li[data-osm]").wait_for()
    ui.accept_next("Mein Turm")
    ui.click("#lm-found-list li[data-osm] button")
    ui.idle()
    ui.dialog()


def test_a_short_group_is_edited_as_one_model(ui):
    ui.fake_sites()
    ui.scan_frame("lock")
    add_house(ui)
    ui.build_found(LOCK, "Mein Turm")
    ui.group_mode("Paar")
    ui.click("#lm-set-3d")                                              # 2,8 km: keine Rückfrage
    ui.model_shown()
    assert ui.text("#lm-title") == "Paar" and ui.text("#lm-v-change") == "Gruppe ändern"
    ui.click("#lm-v-change")
    ui.page.locator("#pb-root").wait_for()
    ui.idle()
    ui.click('[data-pb-add="box"]')
    ui.click("#pb-save")
    ui.page.locator("#pb-root").wait_for(state="hidden")
    ui.model_shown()
    assert "Gruppe „Paar“ gemerkt, 1 Landmarke geändert." in ui.text("#log")


def test_zip_from_another_session_joins_the_group(app, ui, tmp_path):
    item = {"id": "malt", "name": "Kran aus Sitzung 2", "category": "generic", "height_m": 30, "parts": [], "facade": None, "offset": None,
            "obj": "airportbuilder_library/malt/kran.obj", "ring": [[-5, -5], [5, -5], [5, 5], [-5, 5]],
            "site": {"icao": "", "lon": 2.51, "lat": 39.52, "heading": 0}}
    path = tmp_path / "kran.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("item.json", json.dumps(item))
        z.writestr("kran.obj", box_obj(10, 10, 30))
    ui.make_landmarks(2)
    ui.group_mode("Hafen")
    ui.click("#lm-more")
    ui.fill("#lm-more-path", str(path))
    ui.click("#lm-more-add")
    ui.idle()
    assert ui.made() == 3 and "1 Objekt dazugenommen" in ui.text("#log")
    ui.commit_landmarks()
    d = marker(app)
    g, = d["groups"]
    assert len(d["landmarks"]) == 3 and sorted(g["members"]) == sorted(d["landmarks"]) and g["name"] == "Hafen"


def test_groups_are_kept_and_a_zip_of_the_browser_joins(app, ui, tmp_path):
    folder = one_tower(tmp_path / "quelle", "Nord", lon=2.51, lat=39.52)
    app.state.pick_folder = lambda start: str(folder)
    ui.make_landmarks(2)
    ui.group_mode("Leuchttürme")
    ui.click("#lm-set-3d")
    ui.answer("Abbrechen")                                 # zu lang für ein Modell, die Gruppe bleibt
    ui.idle()
    ui.reload()
    ui.area("landmarks")
    ui.step("lm-import")
    ui.click("#lm-more")
    ui.click('[data-for="lm-more-path"]')
    ui.idle()
    assert ui.value("#lm-more-path") == str(folder)
    ui.check('#lm-mode input[value="single"]')
    path = shutil.make_archive(str(tmp_path / "nord"), "zip", folder.parent, folder.name)
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#lm-more-zip")
    chooser.value.set_files(path)
    ui.page.wait_for_function("() => LM.made.length === 3")
    ui.idle()
    group = ui.page.evaluate("() => LM.groups[0]")
    ui.step("lm-view")
    ui.click(f'#lm-made li[data-id="{group["id"]}"] .lm-sel')               # die Karte zeigt die ganze Gruppe
    assert ui.page.evaluate("(m) => LM.made.filter((x) => m.includes(x.id)).every((x) => map.getBounds().contains([x.lat, x.lon]))", group["members"])
    ui.step("lm-import")
    ui.check('#lm-mode-keep input')
    ui.commit_landmarks()
    d = marker(app)
    g, = d["groups"]
    assert len(g["members"]) == 2 and len(d["landmarks"]) == 3
