"""„Neu starten“ und der Schutz beim Beenden: eine Rückfrage, nichts geht still verloren."""
import json
import sys
import threading
import time
import types

import pytest

from airportbuilder import app as program
from airportbuilder import instance, ortho_api, ortho_build, server, update



@pytest.fixture
def spawned(monkeypatch):
    cmds: list[list[str]] = []
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: cmds.append(cmd))
    return cmds


def saved_names(app) -> list:
    from airportbuilder.project import load_project
    p = load_project("EDXX")
    return [b.name for b in p.buildings] if p else []


def test_restart_button_sits_left_of_changes(ui):
    x = lambda s: ui.page.locator(s).bounding_box()["x"]
    assert x("#btn-restart") < x('[data-area="changes"]')


def test_restart_without_anything_open_needs_no_question(app, ui, spawned):
    ui.click("#btn-restart")
    assert ui.quits() and spawned == [instance.restart_command()]
    assert ui.page.locator("#ask[open]").count() == 0
    ui.page.get_by_text("Airportbuilder startet neu").wait_for()


def test_page_reloads_itself_when_the_new_program_answers(app, ui, spawned):
    ui.page.evaluate("window.alt = true")
    ui.click("#btn-restart")
    assert ui.quits()
    app.restart()                                   # spielt den neuen Prozess: gleiche Adresse, neue Kennung
    ui.page.wait_for_function("window.alt === undefined && window.__ab && window.__ab.pending === 0")
    ui.page.locator("#btn-restart").wait_for()


def test_slow_preview_pictures_leave_room_for_the_buttons(app, ui, monkeypatch):
    """Der Browser hält sechs Verbindungen. Hängende Vorschaubilder belegten alle, dann tat „Beenden“ eine Minute lang nichts."""
    go, now, most, lock = threading.Event(), [], [0], threading.Lock()

    def hangs(o, z, x, y):
        with lock:
            now.append((z, x, y))
            most[0] = max(most[0], len(now))
        go.wait(60)
        with lock:
            now.remove((z, x, y))

    monkeypatch.setattr(ortho_api, "preview_tile", hangs)
    ui.scan_region("+39+002")
    ui.page.locator("#rg-tips button[data-tip]").first.click()
    try:
        ui.page.wait_for_function("() => window.RT && !!RT.img && map.hasLayer(RT.img)")
        while not now:
            ui.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
        busy = "() => fetch('/api/ping', { signal: AbortSignal.timeout(5000) }).then((r) => r.ok, () => false)"
        assert ui.page.evaluate(busy), "neben den Bildern kommt keine Anfrage mehr durch"
        assert 1 <= most[0] <= 4
    finally:
        go.set()
    ui.page.wait_for_function("() => !RT.img.isLoading()")            # danach kommen alle an die Reihe
    assert ui.page.evaluate("() => Object.keys(RT.img._tiles).length") > 4


def test_slow_log_requests_do_not_pile_up(app, ui):
    """Antwortet der Server langsam, kamen alle 0,7 Sekunden weitere Abfragen dazu: Zeilen doppelt, Wartemeldung ohne Ende."""
    held, slow = [], [True]
    ui.page.route("**/api/log?*", lambda r: held.append(r) if slow else r.continue_())
    app.state.log_lines[:] = ["Zeile eins", "Zeile zwei"]
    with ui.page.expect_request("**/api/log?*"):             # erst ab der ersten Abfrage zählen: Auf langsamen Rechnern kommt sie spät
        ui.page.evaluate("() => { window.__work = withBusy('Dauert …', () => new Promise((ok) => { window.__done = ok; })); }")
    ui.page.evaluate("() => { window.__from = performance.now(); }")
    ui.page.wait_for_function("() => performance.now() - window.__from > 3000")
    assert len(held) == 1
    slow.clear()
    held[0].continue_()
    app.state.log_lines.append("Zeile drei")
    ui.page.evaluate("() => { window.__done(); return window.__work; }")
    ui.idle()
    lines = ui.page.locator("#log").text_content().splitlines()
    assert [x for x in lines if x.startswith("Zeile")] == ["Zeile eins", "Zeile zwei", "Zeile drei"]


@pytest.mark.parametrize("button,title,go", [("#btn-restart", "Neu starten?", "Trotzdem neu starten"),     # F3
                                             ("#btn-quit", "Beenden?", "Trotzdem beenden"),
                                             ("#update-install", "Aktualisieren?", "Trotzdem aktualisieren")])
def test_no_way_out_cuts_off_a_job(app, ui, spawned, button, title, go, monkeypatch, tmp_path):
    monkeypatch.setattr(update, "app_dir", lambda: tmp_path)        # nur das fertige Programm spielt Updates selbst ein
    monkeypatch.setattr(update, "_asset", lambda rel: {"name": "Airportbuilder.zip", "size": 1})
    app.net.offer_update()
    ui.open_settings("program")
    ui.click("#btn-update-check")
    ui.idle()
    app.net.hold_imagery()
    ui.start_ortho_build()
    ui.click(button)
    text = ui.dialog()
    assert text.startswith(title) and "Orthos werden gerade erzeugt." in text and "bricht den Auftrag ab." in text
    assert "Fertige Texturen bleiben erhalten." in text
    assert ui.dialog_buttons() == ["Abbrechen", go]
    ui.answer("Abbrechen")
    assert not app.state.quit_event.wait(1) and not spawned and not app.state.orthos.job.finished


@pytest.mark.timeout(180)                           # zwei volle Erzeugungen
def test_finished_textures_survive_a_forced_restart(app, ui, spawned, monkeypatch):
    real, made = ortho_build.cell_image, []

    def two_then_wait(store, src, cell, tile, tones, stop=None, lost=None, **kw):
        if len(made) >= 2 and stop is not None:
            stop.wait(30)                           # hängt, bis der Neustart den Auftrag anhält
        made.append(cell)
        return real(store, src, cell, tile, tones, stop=stop, lost=lost, **kw)

    monkeypatch.setattr(ortho_build, "cell_image", two_then_wait)
    monkeypatch.setattr(ortho_build, "WORKERS", 1)
    ui.start_ortho_build()
    ui.page.locator("#rt-step", has_text="2 von").wait_for(state="attached")
    ui.click("#btn-restart")
    ui.answer("Trotzdem neu starten")
    assert ui.quits()
    assert app.state.orthos.job.finished            # erst angehalten, dann beendet
    folder = next((app.root / "Output" / "Airportbuilder").rglob(ortho_build.MANIFEST)).parent
    kept = json.loads((folder / ortho_build.MANIFEST).read_text(encoding="utf-8"))["textures"]
    assert len(kept) == 2
    before = {n: (folder / "textures" / f"{n}.dds").stat().st_mtime_ns for n in kept}
    monkeypatch.setattr(ortho_build, "cell_image", real)
    app.restart()
    # die Seite bemerkt den neuen Start und lädt sich selbst neu
    ui.page.wait_for_function("() => !document.querySelector('.farewell') && document.readyState === 'complete'")
    ui.idle()
    ui.start_ortho_build()
    ui.job_done()
    assert "fertige Texturen bleiben" in ui.text("#log")
    assert {n: (folder / "textures" / f"{n}.dds").stat().st_mtime_ns for n in kept} == before


def test_unsaved_airport_is_offered_for_saving(ui, spawned):
    ui.open_airport("EDXX")
    ui.rename_first_building("Neue Halle")
    ui.click("#btn-restart")
    assert ui.dialog() == "Neu starten?\nDer Flughafen EDXX hat ungespeicherte Änderungen."
    assert ui.dialog_buttons() == ["Abbrechen", "Verwerfen und neu starten", "Speichern und neu starten"]
    ui.answer("Abbrechen")
    assert not spawned and ui.page.locator("#btn-save").is_visible()


@pytest.mark.parametrize("answer,saved", [("Speichern und neu starten", True), ("Verwerfen und neu starten", False)])
def test_answer_is_carried_out(app, ui, spawned, answer, saved):
    ui.open_airport("EDXX")
    ui.rename_first_building("Neue Halle")
    ui.click("#btn-restart")
    ui.answer(answer)
    assert ui.quits()
    assert ("Neue Halle" in saved_names(app)) is saved
    assert spawned == [instance.restart_command()]


def test_unsaved_model_in_the_builder_is_named(app, ui):              # F3
    ui.unsaved_builder()
    ui.click("#btn-quit")
    assert "Das Gebäude im Baukasten ist nicht gespeichert." in ui.dialog()
    assert ui.dialog_buttons() == ["Abbrechen", "Verwerfen und beenden"]
    ui.answer("Verwerfen und beenden")
    assert ui.quits()


def test_quit_without_anything_open(app, ui):
    ui.click("#btn-quit")
    assert ui.quits()
    ui.page.get_by_text("Airportbuilder wurde beendet").wait_for()


def test_failed_restart_is_reported(app, ui, monkeypatch):
    def broken(cmd, cwd):
        raise OSError("Zugriff verweigert")

    monkeypatch.setattr(update, "_spawn", broken)
    ui.expect_error("Neustart")
    ui.click("#btn-restart")
    ui.page.locator("#log").get_by_text("Neustart nicht möglich").wait_for()
    assert not app.state.quit_event.wait(1)


@pytest.mark.parametrize("path", ["/api/restart", "/api/quit", "/api/update_install"])
def test_server_refuses_without_force(app, spawned, monkeypatch, path):
    monkeypatch.setattr(server, "busy_reason", lambda st: "Import läuft.")
    assert server.POST_ROUTES[path](app.state, {}) == {"busy": "Import läuft."}
    assert not app.state.quit_event.wait(1) and not spawned


# ------------------------------------------------------------------ Fenster schließen

class Events:
    def __init__(self) -> None:
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self


@pytest.fixture
def window(app, monkeypatch):
    """Nachbau von pywebview. closing() fragt wie das Fenster, scripts: was in der Seite ausgeführt würde."""
    win = types.SimpleNamespace(events=types.SimpleNamespace(closing=Events()), scripts=[], asked=threading.Event())
    win.evaluate_js = lambda js: (win.scripts.append(js), win.asked.set())
    fake = types.SimpleNamespace(create_window=lambda *a, **k: win, start=lambda **k: None, windows=[])
    monkeypatch.setitem(sys.modules, "webview", fake)
    assert program._window(app.url, app.state)
    win.closing = lambda: win.events.closing.handlers[0]()
    yield win
    app.state.quit_event.set()


def test_closing_the_window_asks_too(app, window, monkeypatch):        # F3
    assert window.closing() is not False
    monkeypatch.setattr(server, "busy_reason", lambda st: "Import läuft.")
    assert window.closing() is False                                   # Fenster bleibt offen
    assert window.asked.wait(5) and window.scripts == ["setTimeout(quitApp)"]
    app.state.quit_event.set()
    assert window.closing() is not False                               # nach dem Bestätigen darf es zu


def test_closing_the_window_asks_about_unsaved_work(app, ui, window):   # F3
    ui.open_airport("EDXX")
    ui.rename_first_building("Neue Halle")
    end = time.monotonic() + 10
    while not app.state.unsaved:                                       # die Seite meldet es von sich aus
        assert time.monotonic() < end, "Die Seite hat nichts Ungespeichertes gemeldet."
        ui.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
    assert window.closing() is False
    ui.page.evaluate("setTimeout(quitApp)")
    ui.answer("Verwerfen und beenden")
    assert ui.quits() and window.closing() is not False
