"""Einstellungsfeld „Port“: was die Seite sendet und was sie ablehnt."""
import pytest


def _sent(ui) -> list[dict]:
    out = []
    ui.page.on("request", lambda r: out.append(r.post_data_json) if r.url.endswith("/api/settings") else None)
    return out


def test_field_stands_under_xplane_and_tools_with_a_hint(ui):
    ui.open_settings()
    assert ui.page.locator("#setg-xp #set-port").is_visible()
    assert ui.page.locator("#set-port").input_value() == ""
    assert "gilt nach dem Neustart" in ui.text("#setg-xp")


@pytest.mark.parametrize("typed,sent", [("", None), ("1024", 1024), ("28500", 28500), ("65535", 65535)])
def test_valid_port_is_sent(ui, typed, sent):
    out = _sent(ui)
    ui.open_settings()
    ui.page.locator("#set-port").fill(typed)
    ui.save_settings()
    assert len(out) == 1 and "port" in out[0] and out[0]["port"] == sent
    assert not ui.page.locator("#set-port-note").is_visible()


@pytest.mark.parametrize("typed", ["1023", "65536", "0", "-5", "2000.5", "1e"])
def test_invalid_port_saves_nothing(app, ui, typed):
    out = _sent(ui)
    ui.open_settings()
    ui.open_settings("buildings")
    ui.page.locator("#set-margin").fill("700")
    ui.page.locator("#set-port").press_sequentially(typed)
    ui.save_settings()
    assert "Bitte eine Zahl von 1024 bis 65535 eingeben" in ui.text("#set-port-note")
    assert ui.page.locator("#set-port-note").is_visible()
    assert not out and app.state.settings.get("margin_m") != 700
    ui.page.locator("#set-port").fill("")
    assert not ui.page.locator("#set-port-note").is_visible()


def test_stored_port_is_shown(app, ui):
    app.state.settings["port"] = 30000
    ui.open()
    ui.open_settings()
    assert ui.page.locator("#set-port").input_value() == "30000"
