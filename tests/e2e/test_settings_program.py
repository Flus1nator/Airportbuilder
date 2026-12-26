"""Programmeinstellungen: Häkchen und Werte bleiben, Updates, Links, fehlende Werkzeuge."""
import webbrowser

import pytest

from airportbuilder import __version__, settings, tools


@pytest.fixture
def opened(monkeypatch):
    seen = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: seen.append(url) or True)
    return seen


def test_values_survive_a_reload(app, ui):
    ui.open_settings("buildings")
    ui.fill("#set-margin", "700")
    for box in ("#set-nrw", "#set-inside", "#set-excl"):
        ui.check(box, False)
    ui.open_settings("photos")
    ui.check("#set-photo-openverse", False)
    ui.check("#set-photo-commons", False)
    ui.check("#set-photo-commons")
    ui.open_settings("program")
    ui.check("#set-updates", False)
    ui.fill("#set-openaip", "uebung-schluessel")
    ui.save_settings()
    s = settings.load_settings()
    assert (s["margin_m"], s["use_nrw"], s["only_inside_aerodrome"], s["exclude_autogen"], s["check_updates"], s["openaip_key"]) == (700, False, False, False, False, "uebung-schluessel")
    assert s["photo_sources"] == {"commons": True, "openverse": False}
    ui.reload()
    ui.open_settings("buildings")
    assert ui.page.locator("#set-margin").input_value() == "700" and not ui.page.locator("#set-nrw").is_checked()
    assert ui.text("#setg-photos-sub") == "Wikimedia Commons, Panoramax"


def test_newest_version_is_said(ui):
    ui.open_settings("program")
    ui.click("#btn-update-check")
    ui.idle()
    assert ui.dialog() == f"Version {__version__} ist die neueste."


def test_update_is_offered_read_and_postponed(app, ui, opened):
    app.net.offer_update()
    ui.open_settings("program")
    ui.click("#btn-update-check")
    ui.idle()
    assert f"Airportbuilder 99.0.0 ist da (installiert: {__version__})." == ui.text("#update-text")
    ui.click("#update-notes")
    assert ui.dialog() == "Neu in 99.0.0\n\nNeu: Übung"
    assert ui.text("#update-install") == "Zum Download ↗"        # aus dem Quelltext heraus kein Selbst-Update
    ui.click("#update-install")
    ui.idle()
    assert opened and opened[0].endswith("/releases/tag/v99.0.0")
    ui.click("#update-later")
    assert ui.page.locator("#update-bar").is_hidden()


def test_failed_update_search_is_said(app, ui):
    ui.open_settings("program")
    app.net.fail("update", "500")
    ui.expect_error("/api/update_check")
    ui.click("#btn-update-check")
    ui.idle()
    assert "Die Suche nach Updates ist fehlgeschlagen" in ui.dialog()


def test_links_open_in_the_system_browser(ui, opened):
    ui.open_settings("program")
    ui.click('#setg-program [data-ext="https://www.openaip.net/"]')
    ui.idle()
    ui.open_settings("claude")
    ui.check('input[name="claude-way"][value="api"]')
    ui.click('#claude-key-box [data-ext]')
    ui.idle()
    assert opened == ["https://www.openaip.net/", "https://platform.claude.com/"]


def _without_tools():
    for t in tools.TOOLS:
        (tools._program_tools() / tools.file_name(t)).unlink()


def test_missing_tools_are_offered_and_can_be_put_off(app, ui):
    _without_tools()
    ui.reload()
    ui.page.locator("#tools-bar").wait_for()
    assert "DSFTool" in ui.text("#tools-text")
    ui.click("#tools-later")
    assert ui.page.locator("#tools-bar").is_hidden()


def test_broken_tool_download_is_said(app, ui, opened):
    _without_tools()
    ui.reload()
    ui.page.locator("#tools-bar").wait_for()
    ui.expect_error("/api/tools_download")
    ui.click("#tools-download")
    ui.idle()
    said = ui.dialog() if not opened else opened[0]
    assert said
