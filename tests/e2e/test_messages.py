"""Meldungen der Oberfläche: Protokoll beim Start, Server und Netz weg, lesbare Zahlen."""
import os
from pathlib import Path

import pytest

from airportbuilder import settings


class TestBrokenSettings:                                               # F4
    @pytest.fixture
    def world(self, world):
        # X-Plane findet das Programm dann selbst, ohne die verlorenen Einstellungen
        (Path(os.environ["LOCALAPPDATA"]) / "x-plane_install_12.txt").write_text(f"{world}\n", encoding="utf-8")
        settings.settings_path().write_bytes(b'{"xplane_root": "C')
        return world

    def test_broken_settings_are_reported(self, ui):
        assert "Die Einstellungen waren beschädigt" in ui.text("#log")
        assert ui.page.locator("#log").is_visible()


class TestBusyPort:                                                     # W4
    @pytest.fixture
    def app(self, app):
        app.state.log("Port 28407 ist von einem anderen Programm belegt. Für diesen Start gilt Port 28408.")
        return app

    def test_fallback_port_is_shown(self, ui):
        assert "Für diesen Start gilt Port 28408" in ui.text("#log")
        assert ui.page.locator("#log").is_visible()


def test_wrong_folder_is_refused_with_a_message(app, ui, tmp_path):     # F7
    ui.expect_error("Antwort 400 von /api/settings")
    ui.open_settings()
    ui.page.locator("#set-root").fill(str(tmp_path))
    ui.save_settings()
    assert "Das ist kein X-Plane-12-Ordner" in ui.dialog()
    assert "Das ist kein X-Plane-12-Ordner" in ui.text("#set-status")
    assert app.state.settings["xplane_root"] == str(app.root)


def test_messages_without_server_and_without_network(app, ui):          # F8
    app.net.offline()
    ui.open_settings("program")
    ui.click("#btn-update-check")
    text = ui.dialog()
    assert "Keine Internetverbindung" in text and "OSError" not in text
    app.stop()
    ui.click("#btn-update-check")
    assert "Der Airportbuilder läuft nicht mehr. Bitte neu starten." in ui.dialog()


def test_building_height_is_readable(app, ui):                          # F9
    ui.open_airport("EDXX")
    ui.page.evaluate("""async () => { S.project.buildings[0].height_m = 10.100000000000001;
        await api('/api/save', { project: S.project }); await openAirport(false); }""")
    ui.idle()
    assert "10,1 m" in ui.text("#b-list") and "10.1000" not in ui.text("#b-list")


def test_lock_length_is_readable(ui):                                   # F9
    assert ui.page.evaluate("lmFacts({ cat: 'lock', chambers: 1, size: 10.100000000000001 })") == "1 Kammer, 10,1 m lang"


def test_new_and_existing_orthos_name_zoom_levels_zl(app, ui):          # F9
    ui.area("route")
    ui.step("route-plan")
    ui.page.locator("#rt-from").fill("EDXX")
    ui.page.locator("#rt-to").fill("EDYY")
    ui.page.locator("#rt-to").press("Enter")
    ui.idle()
    ui.step("route-quality")
    ui.click("#rt-plan")
    ui.idle()
    assert "(ZL16)" in ui.text("#rt-result") and "DL" not in ui.text("#rt-result")     # vorhandene Kachel
    ui.scan_region("+39+002")
    ui.page.locator("#rg-tips button[data-tip]").first.click()           # Vorschlag: Orthos für die leere Kachel
    ui.idle()
    text = ui.text("#rt-result")
    assert "× ZL" in text and ": " in ui.text("#rt-legend") and "ZL" in ui.text("#rt-legend") and "DL" not in text


@pytest.mark.parametrize("width,height", [(1500, 950), (1100, 700)])
def test_tools_bar_leaves_the_3d_bar_free(app, ui, width, height):      # F9
    ui.resize(width, height)
    ui.open_airport("EDXX")
    ui.page.evaluate("$('#tools-bar').classList.remove('hidden'); $('#update-bar').classList.remove('hidden')")
    assert ui.page.locator("#tools-bar").is_visible()
    ui.click("#btn-3d")
    ui.page.locator("#viewer").wait_for()
    ui.idle()
    covered = ui.page.evaluate("""() => [...document.querySelectorAll('#viewer .viewer-bar button, #viewer .viewer-bar input, #viewer .viewer-bar select')]
        .filter((b) => b.checkVisibility()).filter((b) => { const r = b.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return !hit || !!hit.closest('.update-bar'); }).map((b) => b.id || b.textContent)""")
    bands = ui.page.evaluate("""() => { const bar = document.querySelector('#viewer .viewer-bar').getBoundingClientRect();
        return [...document.querySelectorAll('.update-bar')].filter((e) => e.checkVisibility()).filter((e) => { const r = e.getBoundingClientRect();
          return r.bottom > bar.top && r.top < bar.bottom; }).map((e) => e.id); }""")
    assert not covered and not bands


def test_scenery_search_says_why_a_source_is_missing(app, ui):
    app.net.fail("gateway", "500")
    app.net.fail("simmarket", "timeout")
    ui.open_airport("EDXX")
    said = ui.text("#scn-status")
    assert "X-Plane Scenery Gateway antwortet mit Fehler 500." in said and "simMarket ist nicht erreichbar." in said, said


def test_start_waits_for_all_scripts(ui):
    """Antwortet der Server, bevor alle Skripte geladen sind, fehlten dem Start deren Funktionen (auf langsamen Rechnern)."""
    held = []
    ui.page.route("**/static/library.js", lambda r: held.append(r))
    with ui.page.expect_request("**/static/library.js"), ui.page.expect_response(lambda r: "/api/state" in r.url):
        ui.page.goto(ui.url, wait_until="commit")
    ui.page.wait_for_function("() => window.__ab.pending === 0", polling=50)        # die Antwort ist verarbeitet
    ui.page.evaluate("() => new Promise((ok) => setTimeout(ok, 0))")
    assert ui.page.evaluate("document.readyState") == "loading", "library.js fehlt noch"
    held.pop().continue_()
    ui.page.wait_for_function("() => document.querySelector('#version').textContent.startsWith('v')")
    ui.idle()
