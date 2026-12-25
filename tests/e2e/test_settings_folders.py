"""Ordner in den Einstellungen: richtig, falsch, und was danach wirklich verwendet wird."""
import pytest

from airportbuilder import settings, userlib

from ..dsf_fixture import make_xplane

SAVED = "✓ X-Plane-Ordner gefunden, gespeichert."


def _stored():
    return settings.load_settings()


def test_wrong_xplane_folder_is_refused(app, ui, tmp_path):
    ui.open_settings("xp")
    ui.fill("#set-root", str(tmp_path))
    ui.expect_error("/api/settings")
    ui.save_settings()
    assert "Das ist kein X-Plane-12-Ordner." in ui.dialog() and "✗" in ui.status()
    assert _stored()["xplane_root"] == str(app.root)


def test_other_xplane_folder_is_used_at_once(app, ui, tmp_path):
    other = tmp_path / "zweites"
    other.mkdir()
    second = make_xplane(other)
    ui.open_settings("xp")
    ui.fill("#set-root", f"  {second}  ")
    ui.save_settings()
    assert ui.status() == SAVED and _stored()["xplane_root"] == str(second)
    assert "Ordner eingetragen" in ui.text("#setg-xp-sub")
    ui.area("orthos")
    ui.click_map(39.5, 3.5)                                 # dort liegt kein Gelände
    assert "Hier ist kein Gelände von X-Plane installiert." in ui.text("#ot-list")


@pytest.mark.parametrize("field,what", [("#set-work", "Arbeitsordner"), ("#set-backup", "Backup-Ordner")])
def test_folder_inside_custom_scenery_is_refused(app, ui, field, what):
    ui.open_settings("program" if field == "#set-work" else "xp")
    before = _stored()
    ui.fill(field, str(app.root / "Custom Scenery" / "weg"))
    ui.expect_error("/api/settings")
    ui.save_settings()
    assert f"Der {what} darf nicht in „Custom Scenery“ liegen" in ui.dialog()
    assert _stored() == before


@pytest.mark.parametrize("field,what", [("#set-work", "Arbeitsordner"), ("#set-backup", "Backup-Ordner")])
def test_relative_folder_is_refused(ui, field, what):
    ui.open_settings("program" if field == "#set-work" else "xp")
    before = _stored()
    ui.fill(field, "irgendwo")
    ui.expect_error("/api/settings")
    ui.save_settings()
    assert f"{what}: bitte einen vollständigen Pfad angeben." in ui.dialog()
    assert _stored() == before


def test_backup_note_follows_the_fields(ui, tmp_path):
    ui.open_settings("xp")
    ui.check("#set-backup-on", False)
    assert "Das Backup ist aus" in ui.text("#set-backup-note")
    ui.check("#set-backup-on")
    ui.fill("#set-backup", str(tmp_path / "sicherung"))
    assert "Das Backup ist aus" not in ui.text("#set-backup-note")


def test_work_folder_receives_the_new_orthos(app, ui, tmp_path):
    work = tmp_path / "Arbeit Ü"
    ui.open_settings("program")
    ui.fill("#set-work", str(work))
    ui.save_settings()
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    assert list(work.rglob("*.dds")) and not list((app.root / "Output").rglob("*.dds"))


def test_external_ortho_folder_receives_the_import(app, ui, tmp_path):
    outside = tmp_path / "Orthos extern"
    ui.open_settings("xp")
    ui.fill("#set-ortho", str(outside))
    ui.save_settings()
    assert "Ortho-Verzeichnis" in ui.text("#setg-xp-sub")
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    ui.click("#or-import")
    ui.job_done()
    assert list(outside.rglob("*.dds"))


def test_library_folder_is_changed(app, ui, tmp_path):
    lib = tmp_path / "Meine Bibliothek"
    ui.open_settings("program")
    ui.fill("#set-library", str(lib))
    ui.save_settings()
    ui.page.locator("#set-status", has_text="gespeichert").wait_for()
    assert userlib.base_dir() == lib and _stored()["library_dir"] == str(lib)


@pytest.mark.parametrize("copy", [True, False])
def test_new_library_folder_asks_about_existing_entries(app, ui, tmp_path, copy):
    ui.make_landmarks(1)
    ui.commit_landmarks()
    lib = tmp_path / "Zweite"
    ui.open_settings("program")
    ui.fill("#set-library", str(lib))
    if copy:
        ui.accept_next()
    ui.click("#btn-settings")
    ui.idle()
    assert "vorhandene Einträge in den neuen Bibliotheksordner kopieren?" in ui.dialog()
    assert bool(list(lib.rglob("*.obj"))) == copy and userlib.base_dir() == lib
    assert list(userlib.default_dir().rglob("*.obj"))       # der bisherige Ordner bleibt


def test_tool_folder_without_tools_is_reported(app, ui, tmp_path):
    empty = tmp_path / "leer"
    empty.mkdir()
    ui.open_settings("xp")
    ui.fill("#set-dsftool", str(empty))
    ui.save_settings()
    assert _stored()["dsftool"] == str(empty)


def test_folder_dialog_fills_every_field(app, ui, tmp_path):
    ui.open_settings("xp")
    assert ui.page.locator("#setg-xp .browse").first.is_hidden()       # im Browser gibt es keinen Ordnerdialog
    asked = []
    app.state.pick_folder = lambda start: asked.append(start) or str(tmp_path / f"gewählt{len(asked)}")
    ui.reload()
    fields = {"xp": ["set-root", "set-ortho", "set-backup", "set-dsftool"], "program": ["set-library", "set-work"], "sources": ["set-ortho4xp"]}
    n = 0
    for group, names in fields.items():
        ui.open_settings(group)
        if group == "sources":
            ui.click("#set-extern-n")
            if ui.page.locator("#set-extern-new").get_attribute("open") is None:
                ui.click("#set-extern-new > summary")
        for name in names:
            ui.click(f'[data-for="{name}"]')
            ui.idle()
            n += 1
            assert ui.page.locator(f"#{name}").input_value() == str(tmp_path / f"gewählt{n}"), name
    assert asked[0] == str(app.root)


def test_cancelled_folder_dialog_keeps_the_field(app, ui):
    app.state.pick_folder = lambda start: ""
    ui.reload()
    ui.open_settings("xp")
    ui.click('[data-for="set-root"]')
    ui.idle()
    assert ui.page.locator("#set-root").input_value() == str(app.root)
