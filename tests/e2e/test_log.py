"""Protokoll am unteren Rand: alte Zeilen, Kopieren, Speichern, Text markieren."""
from __future__ import annotations


def test_old_message_does_not_return_with_the_next_action(app, ui):          # 0.15.1 F10
    app.state.log("Szenerie-Suche: X-Plane Scenery Gateway antwortet mit Fehler 403.")
    ui.page.evaluate("() => withBusy('eins', async () => {})")
    ui.idle()
    app.state.log_lines.clear()
    app.state.log("Neue Zeile")
    ui.page.evaluate("() => withBusy('zwei', async () => {})")
    ui.idle()
    ui.page.evaluate("() => withBusy('drei', async () => {})")
    ui.idle()
    text = ui.page.locator("#log").text_content()
    assert text.count("Fehler 403") == 1 and text.count("Neue Zeile") == 1
    assert ui.page.locator("#log-last").text_content() == "Neue Zeile"


def test_copy_and_save(app, ui, tmp_path):                                   # 0.15.1 F11
    ui.page.evaluate("() => { logLine('Kachel +39+002 fertig'); navigator.clipboard.writeText = async (t) => { window.__clip = t; }; }")
    ui.click("#log-copy")
    ui.page.wait_for_function("() => document.querySelector('#log-copy').textContent === 'Kopiert'")
    assert "Kachel +39+002 fertig" in ui.page.evaluate("() => window.__clip")
    app.state.pick_save = lambda start, name: str(tmp_path / name)
    ui.click("#log-save")
    assert "Protokoll gespeichert" in ui.dialog()
    ui.answer("Schließen")
    assert "Kachel +39+002 fertig" in (tmp_path / "Airportbuilder-Protokoll.txt").read_text(encoding="utf-8")


def test_text_can_be_marked(ui):                                             # 0.15.1 F11
    ui.click("#log-toggle")
    ui.page.evaluate("() => { document.querySelector('#log').textContent = ''; logLine('Diese Zeile markieren'); }")
    ui.page.locator("#log").click(click_count=3, position={"x": 40, "y": 8})
    assert "Diese Zeile markieren" in ui.page.evaluate("() => getSelection().toString()")
    for sel in ("#log", "#rt-tiles", ".step-body p"):
        assert ui.page.evaluate("(s) => getComputedStyle(document.querySelector(s)).userSelect", sel) != "none", sel
