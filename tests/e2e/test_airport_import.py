"""Flughafen: fremde Szenerien importieren (X-Plane-Paket, ZIP, MSFS), bearbeiten und entfernen."""
import shutil

import pytest

from airportbuilder import userlib
from airportbuilder.project import load_project

from ..dsf_fixture import make_pack
from ..msfs_fixture import LIB_GUID, make_package

TRUCK = "lib/airport/vehicles/truck_1.obj"


def imports_view(ui):
    ui.open_airport("EDXX")
    ui.step("buildings")
    ui.click('#body-buildings [data-view="import"]')
    ui.idle()


def entry() -> dict:
    return load_project("EDXX").imports[0]


def save(ui):
    ui.click("#btn-save")
    ui.idle()


def test_take_over_an_xplane_pack(ui, tmp_path):
    source = make_pack(ui.app.root)
    shutil.move(source, tmp_path / "Fremd_EDXX")
    imports_view(ui)
    ui.change("#imp-path", str(tmp_path / "Fremd_EDXX"))
    ui.click("#btn-import")
    ui.job_done()
    assert ui.page.locator("#xi-card").is_visible() and "Fremd_EDXX" in ui.text("#xi-title")
    rows = ui.page.locator("#xi-list li").count()
    assert rows == 2
    ui.click("#xi-none")
    assert ui.page.locator("#xi-go").is_disabled() and ui.text("#xi-count").startswith("0 Modelle")
    ui.click("#xi-all")
    assert ui.text("#xi-count") == "2 Modelle, 3 Stellen"
    ui.page.locator("#xi-list input").first.click()
    assert ui.text("#xi-count").startswith("1 Modell,")
    ui.click("#xi-cancel")
    assert ui.page.locator("#xi-card").is_hidden() and ui.app.library() == []

    ui.click("#btn-import")
    ui.job_done()
    ui.check("#xi-place")
    before = len(ui.all_live())
    ui.click("#xi-go")
    ui.job_done()
    assert len(ui.all_live()) > before and any(n.endswith(".obj") for n in ui.app.library())
    assert ui.page.locator("#xi-card").is_hidden()


def test_upload_a_zip(ui, tmp_path):
    make_pack(ui.app.root, "Paket_Zip")
    zipped = shutil.make_archive(str(tmp_path / "halle"), "zip", ui.app.root / "Custom Scenery", "Paket_Zip")
    shutil.rmtree(ui.app.root / "Custom Scenery" / "Paket_Zip")
    imports_view(ui)
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#imp-zip")
    chooser.value.set_files(zipped)
    ui.job_done()
    assert ui.page.locator("#xi-card").is_visible() and ui.page.locator("#imp-path").input_value()
    ui.check("#xi-place", False)
    before = len(ui.all_live())
    ui.click("#xi-go")
    ui.job_done()
    assert len(ui.all_live()) == before and any(n.endswith(".obj") for n in ui.app.library())


def msfs(ui, tmp_path, lon=7.146, lat=50.864):
    imports_view(ui)
    ui.change("#imp-path", str(make_package(tmp_path, lat, lon)))
    ui.check("#imp-enhance", False)
    ui.click("#btn-import")
    ui.job_done()
    assert ui.page.locator("#imp-list li.card").count() == 1, ui.text("#log")


def test_edit_an_imported_model(ui, tmp_path):
    msfs(ui, tmp_path)
    ui.click('#imp-list li[data-obj="0"]')
    ui.idle()
    assert ui.page.locator("#io-editor").is_visible() and "Importiertes Modell aus „Testpaket“" in ui.text("#io-info")
    ui.change("#io-heading", "200")
    ui.click("#io-exclude")
    assert ui.text("#io-state") == "entfernt" and ui.page.locator("#imp-list li[data-obj].excluded").count() == 1
    save(ui)
    assert entry()["edits"]["o:0"]["state"] == "excluded" and entry()["edits"]["o:0"]["heading"] == 200
    ui.click("#io-exclude")
    assert ui.text("#io-state") == "aktiv"

    ui.check("#io-move")
    assert ui.page.locator("#map-hint").is_visible()
    centre = ui.page.evaluate("() => { const c = [...S.impLayers.values()][0].getBounds().getCenter(); return [c.lat, c.lng]; }")
    ui.look_at(*centre, 19)
    x, y = ui.screen(*centre)
    ui.drag((x, y), (x + 90, y + 40))
    ui.check("#io-move", False)
    save(ui)
    moved = entry()["edits"]["o:0"]
    assert moved["lon"] > centre[1] and moved["lat"] < centre[0]

    ui.click("#io-3d")
    ui.wait3d()
    assert ui.page.locator("#v-info").is_visible()
    ui.click("#v-close")


def test_replace_an_imported_model(ui, tmp_path):
    msfs(ui, tmp_path)
    before = len(ui.all_live())
    ui.click('#imp-list li[data-obj="0"]')
    ui.click("#io-replace")
    ui.idle()
    assert len(ui.all_live()) == before + 1 and ui.page.locator("#building-editor").is_visible()
    save(ui)
    assert entry()["edits"]["o:0"]["state"] == "replaced"
    ui.click('#body-buildings [data-view="import"]')
    ui.click('#imp-list li[data-obj="0"]')
    ui.accept_next()
    ui.click("#io-exclude")
    ui.idle()
    assert "wieder löschen" in ui.dialog()
    assert len(ui.all_live()) == before and ui.text("#io-state") == "aktiv"


def mapping() -> dict:
    from airportbuilder import objmap
    return objmap.load_map().get(str(LIB_GUID), {})


def test_map_library_objects_of_msfs(ui, tmp_path):
    msfs(ui, tmp_path)
    row = f'#imp-list li[data-guid="{LIB_GUID}"]'
    ui.change(f'{row} [data-act="xp"]', TRUCK)
    ui.idle()
    assert mapping()["xp"] == TRUCK
    ui.check(f'{row} [data-act="vary"]', False)
    ui.idle()
    assert mapping()["vary"] is False
    for turn in ("90", "180"):          # jede Stufe speichert und zeichnet die Liste neu
        ui.page.locator(f'{row} [data-act="hdg"]').focus()
        ui.pick(f'{row} [data-act="hdg"]', turn)
        ui.idle()
        assert ui.page.evaluate("() => document.activeElement.dataset.act") == "hdg"      # die Tastatur bleibt, wo sie war
    assert mapping()["heading_offset"] == 180
    ui.click(f'{row} [data-act="show"]')
    assert "selected" in ui.page.locator(row).get_attribute("class")
    ui.page.wait_for_function("() => map.getZoom() >= 17")

    # Klick auf den Punkt der Karte und Verschieben per Klick
    at = ui.page.evaluate("() => { const l = [...S.impLayers.entries()].find(([k]) => k.includes(':l:'))[1].getLatLng(); return [l.lat, l.lng]; }")
    ui.look_at(*at, 19)
    ui.click_map(*at)
    assert "MSFS-Bibliotheksobjekt" in ui.text("#io-info") and ui.page.locator("#io-replace").is_hidden()
    ui.check("#io-move")
    ui.click_map(at[0] + .0003, at[1])
    save(ui)
    assert entry()["edits"]["l:0"]["lat"] > at[0] + .0002
    ui.click(f'{row} [data-act="reset"]')
    ui.idle()
    assert "xp" not in mapping()

    for key in ("enabled", "replace_generated", "use_library"):
        box = ui.page.locator(f'#imp-list [data-k="{key}"]')
        now = box.is_checked()
        ui.check(f'#imp-list [data-k="{key}"]', not now)
        save(ui)
        assert entry()[key] is (not now)
        ui.check(f'#imp-list [data-k="{key}"]', now)
    ui.accept_next()
    ui.click("#imp-list [data-del]")
    ui.idle()
    assert "Import aus dem Projekt entfernen" in ui.dialog()
    save(ui)
    assert load_project("EDXX").imports == [] and "Noch nichts importiert" in ui.text("#imp-list")


def test_read_the_msfs_library(ui, tmp_path):
    imports_view(ui)
    folder = make_package(tmp_path, 50.864, 7.146)
    (tmp_path / "msfs" / "Community").mkdir(parents=True)
    shutil.move(folder, tmp_path / "msfs" / "Community" / "testpaket")
    ui.change("#msfs-root", str(tmp_path / "msfs"))
    ui.click("#btn-msfs-scan")
    ui.job_done()
    assert "1 MSFS-Modellnamen gelesen." in ui.text("#log")
