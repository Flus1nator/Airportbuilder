"""Eigene Bibliothek: speichern, filtern, einsetzen, umbenennen, exportieren, aufnehmen, löschen und Ordner wechseln."""
import json
import zipfile
from pathlib import Path

import pytest

from airportbuilder import userlib
from airportbuilder.project import load_project


def entries() -> dict[str, str]:
    return {it["name"]: it["id"] for it in userlib.items()}


def card(name: str) -> str:
    return f'#lib-list li:has(.name:text-is("{name}"))'


def stored_building(ui, name="Mein Terminal"):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.accept_next(name)
    ui.click("#be-store")
    ui.idle()
    ui.dialog()
    ui.library_view()


def test_store_and_filter(ui):
    stored_building(ui)
    assert list(entries()) == ["Mein Terminal"]
    assert ui.text("#lib-count") == "1 Einträge" and str(userlib.default_dir()) == ui.text("#lib-dir")
    ui.page.locator("#lib-filter").fill("gibt es nicht")
    assert "Kein Treffer." in ui.text("#lib-list")
    ui.page.locator("#lib-filter").fill("terminal")
    assert ui.page.locator(card("Mein Terminal")).count() == 1
    ui.page.locator("#lib-filter").fill("")
    ui.click('#lib-kinds [data-kind="landmark"]')
    assert ui.page.locator("#lib-list li[data-id]").count() == 0
    ui.click('#lib-kinds [data-kind="building"]')
    assert ui.page.locator("#lib-list li[data-id]").count() == 1
    ui.click('#lib-kinds [data-kind=""]')
    assert ui.page.locator("#lib-list li[data-id]").count() == 1


def test_place_rename_export_delete_and_take_up_again(ui):
    stored_building(ui)
    ident = entries()["Mein Terminal"]
    before = len(ui.all_live())
    ui.click(f'{card("Mein Terminal")} [data-act="place"]')
    ui.page.wait_for_function("() => !!S.ghost")
    ui.click_map(50.8690, 7.1500)
    placed = ui.live()
    item = next(i for i in userlib.items() if i["id"] == ident)
    assert len(ui.all_live()) == before + 1 and (placed["obj"] or placed["facade"]) == (item["obj"] or item["facade"])
    assert placed["source"] == "manual" and abs(placed["ring"][0][1] - 50.869) < .001

    ui.library_view()
    ui.accept_next("Haus am See")
    ui.click(f'{card("Mein Terminal")} [data-act="rename"]')
    ui.idle()
    assert "Neuer Name" in ui.dialog() and entries() == {"Haus am See": ident}

    ui.click(f'{card("Haus am See")} [data-act="export"]')
    ui.idle()
    path = Path(ui.dialog().split("\n", 1)[1])
    assert path.parent.parent == Path.home() or path.is_file()
    assert "item.json" in zipfile.ZipFile(path).namelist()

    ui.accept_next()
    ui.click(f'{card("Haus am See")} [data-act="delete"]')
    ui.idle()
    message = ui.dialog()
    assert "aus der eigenen Bibliothek löschen" in message and entries() == {}

    with ui.page.expect_file_chooser() as chooser:
        ui.click("#lib-import")
    chooser.value.set_files(str(path))
    ui.job_done()
    assert list(entries()) == ["Haus am See"] and entries()["Haus am See"] != ident
    assert ui.page.locator(card("Haus am See")).count() == 1


def test_a_broken_zip_is_refused(ui, tmp_path):
    ui.expect_error(r"Antwort 400 von /api/library_import")
    ui.open_airport("EDXX")
    ui.library_view()
    bad = tmp_path / "kaputt.zip"
    bad.write_bytes(b"kein zip")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#lib-import")
    chooser.value.set_files(str(bad))
    ui.job_done()
    assert "keine ZIP-Datei" in ui.dialog() and entries() == {}


def test_change_the_library_folder(ui, tmp_path):
    stored_building(ui)
    target = tmp_path / "andere Bibliothek"
    ui.area("settings")
    ui.page.locator("#set-library").evaluate("(e) => e.closest('details')?.setAttribute('open', '')")
    ui.change("#set-library", str(target))
    ui.accept_next()
    ui.click("#btn-settings")
    ui.job_done()
    assert "vorhandene Einträge" in ui.dialog()
    assert userlib.base_dir() == target and list(entries()) == ["Mein Terminal"]
    assert list(target.rglob("item.json")) and list(userlib.default_dir().rglob("item.json"))
    ui.area("airport")
    ui.library_view()
    assert ui.text("#lib-dir") == str(target)


def test_folder_buttons_of_the_own_window(ui, tmp_path):
    chosen = str(tmp_path / "gewählt")
    asked = []
    ui.app.state.pick_folder = lambda start: (asked.append(start), chosen)[1]
    ui.open()
    ui.area("settings")
    for field in ("set-library", "set-work", "set-backup", "set-ortho", "set-dsftool", "set-ortho4xp", "set-root"):
        button = ui.page.locator(f'.browse[data-for="{field}"]')
        button.evaluate("(e) => { for (let d = e.closest('details'); d; d = d.parentElement.closest('details')) d.open = true; }")
        button.click()
        ui.idle()
        assert ui.page.locator(f"#{field}").input_value() == chosen, field
    ui.open_airport("EDXX")
    ui.step("buildings")
    ui.click('#body-buildings [data-view="import"]')
    ui.click('.browse[data-for="imp-path"]')
    ui.idle()
    assert ui.page.locator("#imp-path").input_value() == chosen and len(asked) == 8
