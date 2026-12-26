"""Drei Wege zu Claude, bedient wie von Hand: Prompt kopieren, Claude Desktop, API-Schlüssel."""
import copy
import json
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from airportbuilder import claude_api, settings

GREETING = "Niemand hat die Absicht eine Mauer zu errichten \U0001F609 ."
NAMES = {"prompt": "Prompt kopieren", "desktop": "Claude Desktop", "api": "API-Schlüssel"}
BODY = {"id": "k1", "name": "Halle", "shape": "box", "l": 30, "w": 20, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0,
        "z": 0, "h": 12, "top": 1, "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "walls": None, "roof_paint": None}
PROPOSAL = {"summary": "Halle höher", "set": [BODY], "remove": []}
ANSWER = json.dumps(PROPOSAL)
KEY = "sk-test-" + "x" * 30 + "WXYZ"


class Fake:
    """Anthropic ohne Netz: Auf jede Anfrage erst der Vorschlag, dann der Schlusssatz."""

    def __init__(self) -> None:
        self.beta = NS(messages=NS(create=self.create))
        self.messages = NS(create=self.create)
        self.calls = 0

    def create(self, **kw):
        self.calls += 1
        last = kw.get("messages", [{}])[-1].get("content")
        done = isinstance(last, list) and last and last[0].get("type") == "tool_result"
        content = [NS(type="text", text="Bitte sehr.")] if done else [NS(type="tool_use", id=f"t{self.calls}", name="modell_aendern", input=copy.deepcopy(PROPOSAL))]
        return NS(stop_reason="end_turn" if done else "tool_use", content=content, model=claude_api.MODEL, usage=None)


@pytest.fixture(autouse=True)
def anthropic(monkeypatch):
    monkeypatch.setattr(claude_api, "_client", lambda key: Fake())


@pytest.fixture(autouse=True)
def keyed(world):
    """Ein hinterlegter Schlüssel, damit der Weg „API-Schlüssel“ senden kann."""
    settings.save_settings({**settings.load_settings(), "claude_key": KEY})


@pytest.fixture
def clipboard(ui):
    """Eigene Zwischenablage je Test: Die des Rechners teilen sich parallele Läufe."""
    ui.page.evaluate("() => { window.__clip = ''; navigator.clipboard.writeText = async (t) => { window.__clip = t; }; }")
    return lambda: ui.page.evaluate("() => window.__clip")


@pytest.fixture
def photo(tmp_path):
    p = tmp_path / "halle.png"
    Image.new("RGB", (64, 48), "#a33").save(p)
    return p


@pytest.fixture
def picked_folder(app, tmp_path):
    """Wie im eigenen Fenster: Das Programm fragt selbst nach dem Ordner."""
    folder = tmp_path / "gewaehlt"
    folder.mkdir()
    app.state.pick_folder = lambda start: str(folder)
    return folder


def test_settings_show_one_way(ui):
    ui.set_claude_way("prompt")
    assert ui.text("#setg-claude-sub") == "Prompt kopieren" and not ui.page.locator("#claude-key-box").is_visible()
    ui.set_claude_way("api")
    assert ui.text("#setg-claude-sub") == "API-Schlüssel" and ui.page.locator("#claude-key-box").is_visible()
    ui.set_claude_way("desktop")
    assert ui.text("#setg-claude-sub") == "Claude Desktop" and not ui.page.locator("#claude-key-box").is_visible()
    assert "speicherst du im Baukasten" in ui.page.locator("#setg-claude").inner_text()
    assert settings.load_settings()["claude_way"] == "desktop"


@pytest.mark.parametrize("way", ["prompt", "desktop", "api"])
def test_greeting_comes_first_every_time(ui, way):
    ui.set_claude_way(way)
    ui.open_builder()
    for _ in range(2):
        ui.open_claude()
        assert ui.first_chat_line() == GREETING
        assert f"Weg: {NAMES[way]}" in ui.text(".cl-way")
        ui.click(".cl-back")
    ui.open_claude()
    ui.click("#cl-new")
    ui.idle()
    assert ui.first_chat_line() == GREETING


@pytest.mark.parametrize("way,used", [("prompt", "/api/claude_prompt"), ("desktop", "/api/bridge/open"), ("api", "/api/claude_send")])
def test_way_is_kept_and_only_this_way_is_used(app, ui, ledger, way, used):
    ui.set_claude_way(way)
    app.restart()
    ui.page.goto(app.url)
    ui.idle()
    ui.open_builder()
    ledger.routes.clear()
    ui.open_claude()
    if way == "desktop":
        ui.wait_for_text("#cl-state", "geöffnet")
    ui.send_wish("Tor nach links")
    ways = {"/api/claude_prompt", "/api/bridge/open", "/api/claude_send"}
    assert ledger.routes & ways == {used}


@pytest.mark.parametrize("way", ["prompt", "desktop", "api"])
def test_each_way_ends_in_the_same_card(ui, way):
    ui.set_claude_way(way)
    ui.open_builder()
    ui.receive_proposal(way, ANSWER)
    assert ui.page.locator(".cl-card").last.locator("button").all_text_contents() == ["Einsetzen", "Verwerfen"]
    ui.answer_card("Verwerfen")
    assert ui.building_height() == 8
    ui.receive_proposal(way, ANSWER)
    ui.answer_card("Einsetzen")
    assert ui.building_height() == 12
    assert "Eingesetzt" in ui.text(".cl-log")


def test_prompt_is_shown_before_it_is_copied(ui, clipboard):
    ui.set_claude_way("prompt")
    ui.open_builder()
    ui.open_claude()
    ui.fill("#cl-wish", "Tor nach links")
    ui.click("#cl-show")
    ui.idle()
    assert clipboard() == "" and "Tor nach links" in ui.value("#cl-prompt")
    assert ui.page.locator("#cl-prompt").evaluate("(t) => t.scrollTop") == 0      # der Anfang mit dem Wunsch ist zu sehen
    ui.fill("#cl-prompt", "eigener Text")
    ui.click("#cl-copy")
    ui.idle()
    assert clipboard() == "eigener Text" and "Der Prompt ist kopiert." in ui.text(".cl-log")
    ui.click("#cl-show")
    assert ui.value("#cl-prompt") == "eigener Text"
    ui.click("#cl-prompt-back")
    ui.fill("#cl-wish", "Dach rot")
    ui.click("#cl-show")
    ui.idle()
    assert "Dach rot" in ui.value("#cl-prompt")


def test_copy_works_without_the_clipboard_interface(ui):
    ui.set_claude_way("prompt")
    ui.open_builder()
    ui.open_claude()
    ui.click("#cl-show")
    ui.idle()
    ui.page.evaluate("""() => { window.__clip = ''; navigator.clipboard.writeText = () => Promise.reject(new Error('nein'));
        document.execCommand = () => { window.__clip = document.activeElement.value; return true; }; }""")
    ui.fill("#cl-prompt", "von Hand")
    ui.click("#cl-copy")
    ui.idle()
    assert ui.page.evaluate("() => window.__clip") == "von Hand"
    ui.click("#cl-show")
    ui.page.evaluate("() => { document.execCommand = () => false; }")
    ui.click("#cl-copy")
    ui.idle()
    assert "Kopieren ging nicht" in ui.text(".cl-log") and ui.value("#cl-prompt") == "von Hand"


def test_unusable_answer_is_explained(ui):
    ui.set_claude_way("prompt")
    ui.open_builder()
    ui.open_claude()
    ui.click("#cl-paste")
    ui.click("#cl-cancel")
    ui.click("#cl-paste")
    ui.fill("#cl-answer", "Das geht leider nicht.")
    ui.expect_error("kein Gebäudevorschlag")
    ui.click("#cl-read")
    ui.idle()
    assert "In diesem Text ist kein Gebäudevorschlag. Kopiere die ganze Antwort von Claude." in ui.text(".cl-log")
    assert ui.value("#cl-answer") == "Das geht leider nicht." and ui.building_height() == 8


def test_saving_works_without_browser_downloads(app, ui, picked_folder, photo):      # Review Focus 8
    ui.set_claude_way("prompt")
    ui.open_builder_with_photo(photo)
    ui.open_claude()
    ui.click("#cl-show")
    ui.idle()
    ui.click("#cl-photos")
    ui.idle()
    assert [f.suffix for f in picked_folder.iterdir()] == [".jpg"] and ui.downloads == []
    assert "1 Foto ist gespeichert." in ui.text(".cl-log")


def test_browser_mode_names_the_folder(app, ui, photo):
    ui.set_claude_way("prompt")
    ui.open_builder_with_photo(photo)
    ui.open_claude()
    ui.click("#cl-show")
    ui.idle()
    ui.click("#cl-photos")
    ui.idle()
    folder = app.root / "Output" / "Airportbuilder" / "Claude-Fotos"
    assert len(list(folder.glob("*.jpg"))) == 1 and str(folder) in ui.text(".cl-log")


def test_extension_is_saved_to_the_chosen_folder(ui, picked_folder):
    ui.set_claude_way("desktop")
    ui.open_builder()
    ui.open_claude()
    assert "Erweiterte Einstellungen" in ui.text(".cl-steps"), "ein Doppelklick auf die Datei reicht unter Windows nicht"
    ui.click("#cl-ext")
    ui.idle()
    assert [f.name for f in picked_folder.iterdir()] == ["Airportbuilder.mcpb"] and ui.downloads == []
    assert "Airportbuilder.mcpb ist gespeichert." in ui.text(".cl-log")


def test_desktop_sees_changes_and_a_closed_builder(ui):
    ui.set_claude_way("desktop")
    ui.open_builder()
    ui.open_claude()
    ui.wait_for_text("#cl-state", "geöffnet")
    field = ui.page.locator("#pb-body label", has_text="Höhe (m)").locator("input").first
    field.fill("9")
    field.press("Enter")
    ui.page.wait_for_function("() => window.AB_claude.sent().includes('\"h\":9')")
    assert '"h": 9' in ui.bridge("model", {})["text"]
    ident = ui.bridge("model", {})["id"]
    ui.bridge("propose", {"id": ident, "change": PROPOSAL})
    ui.wait_for_text("#cl-state", "Vorschlag ist angekommen.")
    assert "Aus Claude Desktop ist ein Vorschlag angekommen." in ui.text(".cl-log")
    ui.accept_next()
    ui.click("#pb-close")
    ui.dialog()
    ui.idle()
    assert not ui.state.bridge


def test_desktop_gets_place_photos_and_views(ui, photo):
    ui.set_claude_way("desktop")
    ui.open_builder()
    ui.open_claude()
    ui.wait_for_text("#cl-state", "geöffnet")
    before = ui.bridge("model", {"images": True})
    assert "Flughafen: EDXX " in before["text"] and "Ausrichtung: Die Rückseite" in before["text"]
    assert "Herkunft nicht bekannt" not in before["text"] and "Fotos: keine vorhanden" in before["text"]
    ui.page.locator("#pb-file").set_input_files(str(photo))          # ein neues Foto kommt ohne weiteres Zutun an
    ui.page.wait_for_function("() => JSON.parse(window.AB_claude.reported())[1].length === 1")
    got = ui.bridge("model", {"images": True})
    assert got["id"] == before["id"] and any(p["caption"].startswith("Foto 1:") for p in got["images"])
    ui.bridge("propose", {"id": got["id"], "change": PROPOSAL})
    assert "letzter Vorschlag" in ui.bridge("view", {"id": got["id"]})["images"][0]["caption"]


def test_settings_link_leads_back_to_the_builder(ui):
    ui.set_claude_way("prompt")
    ui.open_builder()
    ui.open_claude()
    ui.click("#cl-change")
    ui.idle()
    assert ui.page.locator("#area-settings").is_visible() and ui.page.locator("#setg-claude").get_attribute("open") is not None
    ui.click("#cl-return")
    ui.idle()
    assert ui.page.locator(".cl-root").is_visible() and ui.first_chat_line() == GREETING


def test_api_way_without_key_points_to_the_settings(app, ui):
    app.state.settings.pop("claude_key")
    ui.set_claude_way("api")
    ui.open_builder()
    ui.open_claude()
    assert ui.first_chat_line() == GREETING
    ui.click("#cl-setup-key")
    ui.idle()
    assert ui.page.locator("#claude-key-box").is_visible()


def test_api_way_sends_photos_only_when_asked(ui, photo, monkeypatch):
    sent = []
    fake = Fake()
    real = fake.create
    fake.beta.messages.create = lambda **kw: (sent.append(kw["messages"][-1]["content"]), real(**kw))[1]
    monkeypatch.setattr(claude_api, "_client", lambda key: fake)
    ui.set_claude_way("api")
    ui.open_builder_with_photo(photo)
    ui.open_claude()
    ui.check("#cl-with-photos")
    ui.send_wish("Fenster ergänzen")
    ui.page.locator(".cl-card").wait_for()
    assert [part["type"] for part in sent[0]] == ["image", "text", "text"]


def test_key_is_saved_once_when_test_follows_at_once(ui):
    """Verlassen des Felds und „Testen“ speicherten beide. Die spätere Antwort überschrieb das Ergebnis der Prüfung."""
    ui.set_claude_way("api")
    held, sent = [], []

    def hold(route):
        if "key" in route.request.post_data:
            sent.append(route.request.post_data)
            if len(sent) == 1:
                return held.append(route)
        route.continue_()

    ui.page.route("**/api/claude_key*", hold)
    ui.fill("#set-claude", KEY)
    ui.page.locator("#set-claude").dispatch_event("change")
    ui.click("#set-claude-test")
    held.pop().continue_()
    ui.wait_for_text("#set-claude-status", "Der Schlüssel funktioniert.")
    ui.idle()
    assert len(sent) == 1 and ui.text("#set-claude-status") == "Der Schlüssel funktioniert."


def test_api_key_is_saved_tested_and_removed(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    ui.set_claude_way("api")
    other = "sk-test-" + "y" * 30 + "ABCD"
    ui.fill("#set-claude", other)
    ui.click("#set-claude-test")
    ui.wait_for_text("#set-claude-status", "Der Schlüssel funktioniert.")
    assert settings.load_settings()["claude_key"] == other and ui.value("#set-claude") == ""
    ui.click('#claude-key-box a[data-ext]')
    ui.idle()
    assert opened == ["https://platform.claude.com/"]
    ui.click("#set-claude-clear")
    ui.wait_for_text("#set-claude-status", "Schlüssel entfernt.")
    assert "claude_key" not in settings.load_settings()
