"""„Bearbeitung beenden“ und der Schutz beim Beenden: eine Rückfrage, nichts geht still verloren."""
import json
import sys
import threading
import time
import types

import pytest

from airportbuilder import app as program
from airportbuilder import ortho_api, ortho_build, ortho_fetch, server, update



@pytest.fixture
def spawned(monkeypatch):
    cmds: list[list[str]] = []
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: cmds.append(cmd))
    return cmds


def saved_names(app) -> list:
    from airportbuilder.project import load_project
    p = load_project("EDXX")
    return [b.name for b in p.buildings] if p else []


def test_finish_button_sits_left_of_changes(ui):
    x = lambda s: ui.page.locator(s).bounding_box()["x"]
    assert x("#btn-finish") < x('[data-area="changes"]')
    assert ui.page.locator("#btn-restart").count() == 0


def test_finish_without_anything_open_needs_no_question(app, ui):
    ui.click("#btn-finish")
    ui.idle()
    assert ui.page.locator("#ask[open]").count() == 0 and not app.state.quit_event.is_set()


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
    app.state.log_lines.extend(["Zeile eins", "Zeile zwei"])         # anhängen wie im Programm: Die Seite zählt weiter, was sie gelesen hat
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


@pytest.mark.parametrize("button,title,buttons", [
    ("#btn-finish", "Bearbeitung beenden?", ["Abbrechen", "Verwerfen und beenden", "Speichern und beenden"]),     # F3
    ("#btn-quit", "Beenden?", ["Abbrechen", "Trotzdem beenden"]),
    ("#update-install", "Aktualisieren?", ["Abbrechen", "Trotzdem aktualisieren"])])
def test_no_way_out_cuts_off_a_job(app, ui, spawned, button, title, buttons, monkeypatch, tmp_path):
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
    assert ui.dialog_buttons() == buttons
    ui.answer("Abbrechen")
    assert not app.state.quit_event.wait(1) and not spawned and not app.state.orthos.job.finished


@pytest.mark.timeout(180)                           # zwei volle Erzeugungen
def test_finished_textures_survive_a_cancelled_job(app, ui, monkeypatch):
    real, made = ortho_fetch.load, []

    def two_then_wait(store, src, cell, stop, *a):
        if len(made) >= 2:
            stop.wait(30)                           # hängt, bis „Bearbeitung beenden“ den Auftrag anhält
        made.append(cell)
        return real(store, src, cell, stop, *a)

    monkeypatch.setattr(ortho_fetch, "load", two_then_wait)
    monkeypatch.setattr(ortho_build, "WORKERS", 1)
    ui.start_ortho_build()
    ui.page.locator("#rt-step", has_text="2 von").wait_for(state="attached")
    ui.click("#btn-finish")
    ui.answer("Verwerfen und beenden")
    ui.page.wait_for_function("() => OT.sel.size === 0")
    ui.idle()
    assert app.state.orthos.job.finished and not app.state.quit_event.is_set()
    folder = next((app.root / "Output" / "Airportbuilder").rglob(ortho_build.MANIFEST)).parent
    kept = json.loads((folder / ortho_build.MANIFEST).read_text(encoding="utf-8"))["textures"]
    assert len(kept) == 2
    before = {n: (folder / "textures" / f"{n}.dds").stat().st_mtime_ns for n in kept}
    monkeypatch.setattr(ortho_fetch, "load", real)
    ui.start_ortho_build()
    ui.job_done()
    assert "fertige Texturen bleiben" in ui.text("#log")
    assert {n: (folder / "textures" / f"{n}.dds").stat().st_mtime_ns for n in kept} == before


def test_unsaved_airport_is_offered_for_saving(ui):
    ui.open_airport("EDXX")
    ui.rename_first_building("Neue Halle")
    ui.click("#btn-finish")
    assert ui.dialog() == "Bearbeitung beenden?\nDer Flughafen EDXX hat ungespeicherte Änderungen."
    assert ui.dialog_buttons() == ["Abbrechen", "Verwerfen und beenden", "Speichern und beenden"]
    ui.answer("Abbrechen")
    assert ui.page.evaluate("() => S.dirty && S.project.icao === 'EDXX'")


@pytest.mark.parametrize("answer,saved", [("Speichern und beenden", True), ("Verwerfen und beenden", False)])
def test_answer_is_carried_out(app, ui, answer, saved):
    ui.open_airport("EDXX")
    ui.rename_first_building("Neue Halle")
    ui.click("#btn-finish")
    ui.answer(answer)
    ui.page.wait_for_function("() => !S.project")
    ui.idle()
    assert ("Neue Halle" in saved_names(app)) is saved and not app.state.quit_event.is_set()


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


@pytest.mark.parametrize("path", ["/api/quit", "/api/update_install"])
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
    win.create_file_dialog = lambda kind, **k: win.scripts.append((kind, k)) or (str(k.get("save_filename") or "ordner"),)
    fake = types.SimpleNamespace(FileDialog=types.SimpleNamespace(FOLDER="ordner", SAVE="speichern"), create_window=lambda *a, **k: setattr(win, "options", k) or win, start=lambda **k: None, windows=[])
    monkeypatch.setitem(sys.modules, "webview", fake)
    assert program._window(app.url, app.state)
    win.closing = lambda: win.events.closing.handlers[0]()
    yield win
    app.state.quit_event.set()


def test_window_allows_copying_and_saving(app, window, tmp_path):      # 0.15.1 F1, F11
    assert window.options["text_select"] is True, "sonst lässt sich kein Text markieren"
    assert app.state.pick_save(str(tmp_path), "a.txt") == "a.txt" and app.state.pick_folder("") == "ordner"
    assert window.scripts == [("speichern", {"directory": str(tmp_path), "save_filename": "a.txt"}), ("ordner", {"directory": ""})]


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
