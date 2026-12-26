"""Update in der Oberfläche: angeboten, verschoben, abgestellt, eingespielt. Heruntergeladen wird ein nachgebildetes Archiv."""
from __future__ import annotations

import hashlib
import io
import webbrowser

import pytest

from airportbuilder import settings, update

from ..test_update import NAME, URL, archive


def checks(app) -> int:
    return app.net.calls.count(update.API)


def offer(ui, app) -> None:
    app.net.offer_update()
    ui.open()
    ui.page.locator("#update-bar").wait_for()


def test_offer_notes_later_and_switched_off(ui, app, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url))
    offer(ui, app)
    assert "99.0.0 ist da" in ui.text("#update-text") and ui.text("#update-install") == "Zum Download ↗"
    ui.click("#update-notes")
    assert ui.dialog() == "Neu in 99.0.0\n\nNeu: Übung"
    ui.click("#update-install")                             # aus dem Quellcode: nur die Release-Seite
    ui.idle()
    assert opened == [f"https://github.com/{update.REPO}/releases/tag/v99.0.0"]
    ui.click("#update-later")
    assert not ui.page.locator("#update-bar").is_visible()

    ui.open_settings("program")
    ui.check("#set-updates", False)
    ui.save_settings()
    assert settings.load_settings()["check_updates"] is False
    before = checks(app)
    ui.open()
    assert checks(app) == before and not ui.page.locator("#update-bar").is_visible()


@pytest.fixture
def program(app, monkeypatch, tmp_path):
    """Tut so, als liefe das fertige Programm. data: das Archiv, das GitHub liefert; started: was gestartet würde."""
    folder = tmp_path / "programm-alt"
    folder.mkdir()
    state = {"data": archive(), "started": []}
    asset = {"name": NAME, "size": len(state["data"]), "digest": "sha256:" + hashlib.sha256(state["data"]).hexdigest(),
             "browser_download_url": URL + NAME}
    real = update._open
    monkeypatch.setattr(update, "_open", lambda url, *a: io.BytesIO(state["data"]) if url == URL + NAME else real(url, *a))
    monkeypatch.setattr(update, "_asset", lambda rel: asset)
    monkeypatch.setattr(update, "app_dir", lambda: folder)
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: state["started"].append(cmd))
    return state


def test_install(ui, app, program):
    offer(ui, app)
    assert ui.text("#update-install") == "Jetzt aktualisieren"
    ui.click("#update-install")
    assert "Version 99.0.0 laden und installieren?" in ui.dialog()
    ui.answer("Abbrechen")
    ui.idle()
    assert not program["started"] and not app.state.quit_event.is_set()
    ui.click("#update-install")
    ui.answer("Installieren")
    ui.page.get_by_text("Version 99.0.0 wird eingespielt").wait_for()
    assert app.state.quit_event.wait(10)
    (command,), = [program["started"]]
    assert command[1] == "--finish-update" and (update.work_dir() / "neu" / "Airportbuilder" / update.exe_name()).is_file()


def test_broken_download_is_explained(ui, app, program):
    offer(ui, app)
    program["data"] = b"abgeschnitten"
    ui.expect_error("Prüfsumme")
    ui.click("#update-install")
    ui.answer("Installieren")
    ui.idle()
    assert "Der Download ist beschädigt" in ui.dialog()
    assert not program["started"] and not app.state.quit_event.is_set() and ui.page.locator("#update-bar").is_visible()
