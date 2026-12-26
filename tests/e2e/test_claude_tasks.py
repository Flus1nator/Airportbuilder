"""Fenster „Mit Claude“: auf allen drei Wegen, dazu Landmarken, Orthos und Route."""
import json
from types import SimpleNamespace as NS

import pytest

from airportbuilder import claude_api, settings

GREETING = "Niemand hat die Absicht eine Mauer zu errichten \U0001F609 ."
KEY = "sk-test-" + "x" * 30 + "WXYZ"
MIDDLE = {"name": "Mitte am See", "lat": 50.93, "lon": 7.55}
ROUTE = {"name": "Übungsflug", "start": "EDXX", "goal": "EDYY", "points": [MIDDLE], "rule": "VFR"}
TILES = {"name": "Insel", "tiles": ["+39+002"], "zl": 16, "source": "Automatisch"}


def answer(*objs, total=None) -> str:
    return "Gerne.\n```json\n" + json.dumps({"gesamt": total or len(objs), "objekte": list(objs)}, ensure_ascii=False) + "\n```"


class Stream:
    """Eine Antwort von Anthropic ohne Netz."""

    def __init__(self, reply) -> None:
        self.reply = reply

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter([NS(type="message_stop")])

    def close(self):
        pass

    def get_final_message(self):
        return self.reply


@pytest.fixture(autouse=True)
def anthropic(monkeypatch):
    def use(ident, name, **data):
        return NS(type="tool_use", id=ident, name=name, input=data)

    def stream(**kw):
        calls = [use("t1", "auftrag_objekt", gesamt=1, objekt=ROUTE), use("t2", "auftrag_fertig", text="Die Route steht.")]
        return Stream(NS(stop_reason="tool_use", content=calls, usage=None))

    monkeypatch.setattr(claude_api, "_client", lambda key: NS(beta=NS(messages=NS(stream=stream))))


@pytest.fixture(autouse=True)
def keyed(world):
    settings.save_settings({**settings.load_settings(), "claude_key": KEY})


def way(ui, name: str) -> None:
    ui.set_claude_way(name)


# ------------------------------------------------------------------ Fenster allgemein

def test_prompt_is_shown_before_it_is_copied(ui):
    ui.page.evaluate("() => { window.__clip = ''; navigator.clipboard.writeText = async (t) => { window.__clip = t; }; }")
    ui.task_open("route")
    assert GREETING in ui.text("#ct-log") and not ui.page.locator("#ct-prompt").is_visible()
    ui.task_start("Ein Rundflug")
    shown = ui.value("#ct-prompt")
    assert shown.startswith(GREETING) and "Ein Rundflug" in shown
    assert ui.page.evaluate("() => window.__clip") == ""
    ui.click("#ct-copy")
    ui.idle()
    assert ui.page.evaluate("() => window.__clip") == shown


def test_answer_arrives_in_two_parts(ui):
    ui.task_open("route")
    ui.task_start("Zwei Vorschläge")
    whole = answer(ROUTE, {**ROUTE, "name": "Zweiter Flug"})
    cut = whole.index("Zweiter Flug")
    ui.task_read(whole[:cut])
    assert ui.task_names() == ["Übungsflug"] and "abgeschnitten" in ui.text("#ct-problem")
    ui.task_read("```json\n" + whole[cut:])
    assert ui.task_names() == ["Übungsflug", "Zweiter Flug"] and not ui.page.locator("#ct-problem").is_visible()


def test_desktop_way_shows_what_the_extension_delivers(ui):
    way(ui, "desktop")
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    task = ui.bridge("task", {})
    assert "Ein Rundflug" in task["text"] and "karte_suchen" in task["text"]
    ui.bridge("object", {"id": task["id"], "gesamt": 1, "objekt": ROUTE})
    ui.bridge("done", {"id": task["id"], "text": "Fertig."})
    ui.task_wait(1)
    assert ui.task_names() == ["Übungsflug"]


def test_api_way_delivers_the_objects(ui):
    way(ui, "api")
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.task_wait(1)
    ui.wait_for_text("#ct-log", "Die Route steht.")


def test_cancel_closes_an_empty_task_and_asks_before_discarding(ui):
    ui.task_open("route")
    ui.click("#ct-stop")
    ui.idle()
    assert not ui.page.locator("#ct-root").is_visible()
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.task_read(answer(ROUTE))
    ui.accept_next()
    ui.click("#ct-stop")
    ui.idle()
    assert "verwerfen" in ui.dialog() and not ui.page.locator("#ct-root").is_visible()


def test_changing_the_tab_loses_nothing(ui):
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.page.locator("#ct-answer").fill("halb eingefügt")
    ui.area("orthos")
    assert not ui.page.locator("#ct-root").is_visible()
    ui.area("route")
    assert ui.page.locator("#ct-root").is_visible()
    assert ui.value("#ct-wish") == "Ein Rundflug" and ui.value("#ct-answer") == "halb eingefügt" and GREETING in ui.value("#ct-prompt")


def test_without_claude_auto_nothing_is_taken(ui):
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.task_read(answer(ROUTE))
    assert ui.route() is None and ui.page.locator("#ct-take").is_enabled()


def test_claude_auto_takes_and_undo_stays_undone(ui):
    ui.page.evaluate("() => { S.settings.claude_auto = true; }")
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.task_read(answer(ROUTE))
    assert ui.names() == ["EDXX", "Mitte am See", "EDYY"]
    ui.task_undo()
    assert ui.route() is None
    ui.task_read(answer(ROUTE))
    assert ui.route() is None


# ------------------------------------------------------------------ Route und Orthos

def test_route_is_a_proposal_first_and_can_be_taken_back(app, ui):
    ui.task_open("route")
    ui.task_start("Ein Rundflug")
    ui.task_read(answer(ROUTE, {**ROUTE, "name": "Falsch", "goal": "XXXX"}))
    assert ui.task_names() == ["Übungsflug"] and "XXXX" in ui.text("#ct-bad")
    assert ui.route() is None
    ui.task_take()
    assert ui.names() == ["EDXX", "Mitte am See", "EDYY"] and app.state.orthos.job is None
    ui.task_undo()
    assert ui.route() is None


def test_orthos_are_preselected_and_nothing_starts(app, ui):
    ui.task_open("orthos")
    ui.task_start("Die Insel")
    ui.task_read(answer(TILES, {**TILES, "name": "Zu fein", "zl": 20}))
    assert ui.task_names() == ["Insel"] and "14 und 19" in ui.text("#ct-bad")
    ui.task_take()
    assert ui.page.evaluate("() => [...OT.sel]") == ["+39+002"] and ui.value("#ot-zl") == "16"
    assert app.state.orthos.job is None
    ui.task_undo()
    assert ui.page.evaluate("() => [...OT.sel]") == [] and ui.value("#ot-zl") == "18"


# ------------------------------------------------------------------ Landmarken

@pytest.fixture
def empty_spots(app):
    """Die Kartenprüfung findet an erfundenen Stellen nichts."""
    plain = app.net._overpass
    app.net._overpass = lambda url, q, form: {"elements": []} if "out ids 1" in form["data"][0] else plain(url, q, form)


def test_landmarks_are_built_and_the_invented_one_is_not_ticked(app, ui, empty_spots):
    ui.page.evaluate("() => { S.settings.claude_auto = true; }")
    ui.scan_frame("sights")
    real = next(e for e in app.state.scan.values() if e["name"] == "Leuchtturm Nord")
    base = {"cat": "sights", "osm": "", "height": 0, "group": "", "bodies": None}
    ui.task_open("landmarks")
    ui.task_start("Zwei Leuchttürme")
    ui.task_read(answer({**base, "name": "Echter Turm", "lat": real["lat"], "lon": real["lon"], "osm": real.get("osm") or ""},
                        {**base, "name": "Erfundener Turm", "lat": 39.9, "lon": 2.9}))
    assert "Lage nicht bestätigt" in ui.page.locator("#ct-list li", has_text="Erfundener Turm").inner_text()
    assert not ui.page.get_by_role("checkbox", name="Erfundener Turm übernehmen").is_checked()
    assert [e["name"] for e in ui.page.evaluate("() => LM.made")] == ["Echter Turm"]
    ui.task_undo()
    assert ui.page.evaluate("() => LM.made") == []


def test_chosen_finds_go_to_claude(app, ui):
    ui.scan_frame("sights")
    ui.step("lm-pick")
    ui.page.get_by_role("checkbox", name="Leuchtturm Nord", exact=True).check()
    ui.click("#lm-check")
    ui.idle()
    ui.click("#lm-claude")
    ui.page.locator("#ct-root:not(.hidden) #ct-start:not([disabled])").wait_for()
    ui.task_start(ui.value("#ct-wish"))
    sent = ui.value("#ct-prompt")
    assert "Leuchtturm Nord" in sent and "Lokale Vorlage" in sent and "Umrisse" in sent
