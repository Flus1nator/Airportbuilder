"""„Szenerie importieren …“ in Landmarken: lesen, auswählen, übernehmen, verschieben, ersetzen."""
import io
import json
import shutil

from PIL import Image

from airportbuilder import landmarks

from ..pack_fixture import overlay, tower
from .test_workstate import save, says

PLACES = [(7.2, 50.2), (7.21, 50.2)]


def picture() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), "#a33").save(out, "PNG")
    return out.getvalue()


def source(base, png=False):
    placed = "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {lon} {lat} 90\n" for lon, lat in PLACES)
    return overlay(base / "fremd", "Region_West", placed, {"objects/turm.obj": tower(), "objects/turm.png": picture() if png else "bild"})


def state(ident):
    return next(e for e in landmarks.load_state()["custom"] if e["id"] == ident)


def take(ui, base, png=False) -> str:
    """Beide übernehmen; liefert die Kennung der markierten Landmarke."""
    ui.import_scenery(source(base, png))
    ui.click("#li-take")
    ui.idle()
    ui.page.locator("#lm-made li[data-id]").first.wait_for()
    return ui.page.locator("#lm-made li.active").get_attribute("data-id")


def test_kind_is_named_and_each_object_can_be_chosen(app, ui, tmp_path):
    before = app.xplane_tree()
    ui.import_scenery(source(tmp_path))
    assert ui.text("#li-title") == "X-Plane: Region_West"
    boxes = ui.page.locator("#li-list input")
    assert boxes.count() == 2 and all(boxes.nth(i).is_checked() for i in range(2))
    boxes.nth(1).uncheck()
    assert ui.text("#li-take") == "Übernehmen (1)"
    ui.click("#li-none")
    assert ui.page.locator("#li-take").is_disabled()
    ui.click("#li-all")
    ui.click("#li-take")
    ui.idle()
    assert ui.made() == 2 and app.xplane_tree() == before


def test_imported_objects_can_be_saved_and_opened_again(ui, tmp_path):
    take(ui, tmp_path)
    says(ui, "landmarks", "nicht gespeichert")
    save(ui, "landmarks")
    says(ui, "landmarks", "erzeugt, noch nicht importiert")
    ui.reload()
    ui.area("landmarks")
    assert ui.page.locator('[data-banner="landmarks"]').is_hidden()
    ui.click('[data-restore="landmarks"]')
    ui.idle()
    says(ui, "landmarks", "erzeugt, noch nicht importiert")


def test_banner_is_green_after_the_import_without_a_search(ui, tmp_path):
    take(ui, tmp_path)
    ui.commit_landmarks()
    says(ui, "landmarks", "Import abgeschlossen")


def test_empty_list_has_no_banner(ui, tmp_path):
    take(ui, tmp_path)
    ui.click("#lm-clear")
    ui.answer("Liste leeren")
    ui.idle()
    says(ui, "landmarks", "")


def test_move_turn_scale(ui, tmp_path):
    ident = take(ui, tmp_path)
    ui.step("lm-view")
    assert ui.page.locator("#lm-foreign").is_visible()
    for field, value in (("#lm-f-heading", "180"), ("#lm-f-scale", "200")):
        ui.fill(field, value)
        ui.page.locator(field).press("Tab")
        ui.idle()
    ui.click("#lm-f-move")
    assert ui.text("#lm-f-move") == "Abbrechen"
    ui.click_map(50.205, 7.205)
    e = state(ident)
    assert (e["heading"], e["scale"]) == (180, 2) and abs(e["lat"] - 50.205) < 1e-3 and abs(e["lon"] - 7.205) < 1e-3


def test_replaced_by_an_own_model(ui, tmp_path):
    ident = take(ui, tmp_path)
    ui.step("lm-view")
    assert ui.text("#lm-change") == "Durch eigenes Modell ersetzen"
    ui.click("#lm-change")
    ui.page.locator("#pb-root").wait_for()
    ui.idle()
    ui.click("#pb-save")
    ui.page.locator("#pb-root").wait_for(state="hidden")
    ui.idle()
    assert ident in landmarks.load_state()["models"] and ui.page.locator("#lm-foreign").is_hidden()


def test_left_out_and_the_rest_imported(app, ui, tmp_path):
    ident = take(ui, tmp_path)
    ui.step("lm-view")
    ui.accept_next()
    ui.click(f'#lm-made li[data-id="{ident}"] .lm-drop')
    assert "verwerfen?" in ui.dialog()
    ui.idle()
    assert ui.made() == 1
    ui.commit_landmarks()
    f = app.root / "Custom Scenery" / "b_Airportbuilder_Landmarken" / landmarks.MARKER
    ids = json.loads(f.read_text(encoding="utf-8"))["landmarks"]
    assert len(ids) == 1 and ident not in ids


def test_encrypted_package(ui, tmp_path):
    d = tmp_path / "kauf"
    d.mkdir()
    (d / "scenery.fsarchive").write_bytes(b"\x00" * 64)
    ui.expect_error("Antwort 400 von /api/landmarks_import_scan")
    ui.area("landmarks")
    ui.click("#lm-import-scn")
    ui.fill("#li-path", str(d))
    ui.click("#li-scan")
    ui.idle()
    assert "verschlüsselt" in ui.dialog() and ui.page.locator("#li-found").is_hidden()


def test_zip_from_the_browser_and_the_buttons_around_it(app, ui, tmp_path):
    folder = source(tmp_path)
    app.state.pick_folder = lambda start: str(folder)
    ui.reload()
    ui.area("landmarks")
    ui.click("#lm-import-scn")
    ui.click('[data-for="li-path"]')
    ui.idle()
    assert ui.value("#li-path") == str(folder)
    path = shutil.make_archive(str(tmp_path / "region"), "zip", folder.parent, folder.name)
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#li-zip")
    chooser.value.set_files(path)
    ui.page.locator("#li-found").wait_for()
    ui.click("#li-list .lm-go")
    assert abs(ui.page.evaluate("() => map.getCenter().lat") - 50.2) < 1e-3
    ui.click("#li-close")
    assert ui.page.locator("#li-card").is_hidden()


def test_texture_of_an_imported_model(ui, tmp_path):
    take(ui, tmp_path, png=True)
    ui.step("lm-view")
    ui.click("#lm-f-texture")
    ui.job_done()
    assert ui.page.locator("#texedit").is_visible()
    ui.click("#te-close")


def test_unreadable_zip_says_so(ui, tmp_path):
    folder = source(tmp_path)
    path = shutil.make_archive(str(tmp_path / "region"), "zip", folder.parent, folder.name)
    ui.area("landmarks")
    ui.click("#lm-import-scn")
    ui.page.evaluate("() => { FileReader.prototype.readAsDataURL = function () { this.onerror(); }; }")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#li-zip")
    chooser.value.set_files(path)
    assert "Die Datei lässt sich nicht lesen." in ui.dialog()
