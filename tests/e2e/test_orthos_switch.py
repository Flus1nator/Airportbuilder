"""Vorhandene Kacheln: ausschalten, einschalten, ins Backup verschieben, verknüpfen, zurückholen."""
import pytest

from airportbuilder import links

from .world import FOREIGN

PACK = "zOrtho4XP_+39+003"


def _entries(app, name):
    return [x for x in app.ini() if f"/{name}/" in x.replace("\\", "/")]


def _tile(ui, lat, lon, tile):
    ui.area("orthos")
    ui._view(lat, lon, 8)
    if ui.selected_tiles() != [tile]:
        ui.click_map(lat, lon)
    ui.idle()


def _foreign(ui):
    _tile(ui, 50.5, 7.5, "+50+007")


def _press(ui):
    ui.step("tiles")
    ui.click("#ot-list button[data-folder]")


def _button(ui):
    return ui.text("#ot-list button[data-folder]")


def _with_backup(app, ui, tmp_path):
    back = tmp_path / "Sicherung Ü"
    ui.open_settings("xp")
    ui.page.locator("#set-backup").fill(str(back))
    ui.save_settings()
    assert app.state.settings["backup_dir"] == str(back)
    ui.open()           # orthotiles.js liest den Backup-Stand sonst erst nach einem Besuch unter „Änderungen“ neu
    return back


def test_without_backup_a_tile_is_only_switched_off_and_on(app, ui):
    _foreign(ui)
    assert _button(ui) == "Deaktivieren"
    _press(ui)
    ui.idle()
    assert _entries(app, FOREIGN)[0].startswith("SCENERY_PACK_DISABLED ")
    assert "inaktiv" in ui.text("#ot-list") and _button(ui) == "Aktivieren"
    _press(ui)
    ui.idle()
    assert _entries(app, FOREIGN)[0].startswith("SCENERY_PACK ")
    assert (app.root / "Custom Scenery" / FOREIGN).is_dir()


def test_cancel_and_only_off_keep_the_folder(app, ui, tmp_path):
    back = _with_backup(app, ui, tmp_path)
    _foreign(ui)
    before = app.xplane_tree()
    _press(ui)
    assert ui.dialog_buttons() == ["Abbrechen", "Nur ausschalten", "Ins Backup verschieben"]
    ui.answer("Abbrechen")
    ui.idle()
    assert app.xplane_tree() == before
    _press(ui)
    ui.answer("Nur ausschalten")
    ui.idle()
    assert _entries(app, FOREIGN)[0].startswith("SCENERY_PACK_DISABLED ")
    assert (app.root / "Custom Scenery" / FOREIGN).is_dir() and not (back / FOREIGN).exists()


@pytest.mark.parametrize("way", ["Verschieben", "Verknüpfen"])
def test_foreign_tile_to_backup_and_back(app, ui, tmp_path, way):
    back = _with_backup(app, ui, tmp_path)
    _foreign(ui)
    cs = app.root / "Custom Scenery"
    _press(ui)
    ui.answer("Ins Backup verschieben")
    ui.job_done()
    assert (back / FOREIGN).is_dir() and not (cs / FOREIGN).exists() and not _entries(app, FOREIGN)
    assert "im Backup" in ui.text("#ot-list")
    _press(ui)
    ui.answer("Abbrechen")
    ui.idle()
    assert (back / FOREIGN).is_dir() and not (cs / FOREIGN).exists()
    _press(ui)
    ui.answer(way)
    ui.job_done()
    assert _entries(app, FOREIGN)[0].startswith("SCENERY_PACK ")
    if way == "Verschieben":
        assert (cs / FOREIGN).is_dir() and not (back / FOREIGN).exists() and not links.is_link(cs / FOREIGN)
    else:
        assert links.is_link(cs / FOREIGN) and (back / FOREIGN).is_dir()
        assert "verknüpft" in ui.text("#ot-list")
        _press(ui)                        # löst nur die Verknüpfung
        ui.idle()
        assert not (cs / FOREIGN).exists() and (back / FOREIGN).is_dir() and not _entries(app, FOREIGN)


def _build(ui, *tiles):
    ui.area("orthos")
    for tile in tiles:
        ui.type_tile(tile)
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()


@pytest.mark.parametrize("way", ["Verschieben", "Verknüpfen"])
def test_own_tile_to_backup_and_back(app, ui, tmp_path, way):
    back = _with_backup(app, ui, tmp_path)
    _build(ui, "+39+003")
    ui.click("#or-import")
    ui.job_done()
    cs = app.root / "Custom Scenery"
    assert (cs / PACK).is_dir()
    assert _button(ui) == "Deaktivieren"
    _press(ui)
    ui.answer("Ins Backup verschieben")
    ui.job_done()
    assert not (cs / PACK).exists() and list(back.rglob("*.dds")) and not _entries(app, PACK)
    _press(ui)
    ui.answer(way)
    ui.job_done()
    assert _entries(app, PACK)[0].startswith("SCENERY_PACK ") and list((cs / PACK / "textures").glob("*.dds"))
    assert links.is_link(cs / PACK) == (way == "Verknüpfen")


def test_generated_tile_is_activated_from_the_list(app, ui):
    _build(ui, "+39+003")
    assert app.packs() == [] and "noch nicht importiert" in ui.text("#ot-list")
    _press(ui)
    ui.job_done()
    assert PACK in app.packs()


def test_two_generated_tiles_are_activated_together_after_a_question(app, ui):
    _build(ui, "+39+002", "+39+003")
    _press(ui)
    assert "alle 2 Kacheln" in ui.dialog()
    ui.answer("Abbrechen")
    ui.idle()
    assert app.packs() == []
    _press(ui)
    ui.answer("Importieren")
    ui.job_done()
    assert {"zOrtho4XP_+39+002", PACK} <= set(app.packs())


def test_failed_switch_is_told(app, ui, monkeypatch):
    from airportbuilder import server

    def broken(*_):
        raise ValueError("Die scenery_packs.ini ist gesperrt.")

    monkeypatch.setitem(server.POST_ROUTES, "/api/tiles/switch", broken)
    ui.expect_error("/api/tiles/switch")
    _foreign(ui)
    _press(ui)
    assert "Die scenery_packs.ini ist gesperrt." in ui.dialog()
    ui.answer("Schließen")
    assert _entries(app, FOREIGN)[0].startswith("SCENERY_PACK ")
