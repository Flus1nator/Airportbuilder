"""„Mit Claude“ im Reiter Flughafen, bedient wie von Hand auf dem Weg „Prompt kopieren“."""
import json

from airportbuilder.models import place_ring

from .ui_base import WAIT

COUNT = "() => S.project.buildings.filter((b) => b.name === 'Claude Halle' && !b.excluded).length"


def take_a_building(ui) -> dict:
    ui.set_claude_way("prompt")
    ui.open_airport("EDXX")
    first = ui.page.evaluate("() => S.project.buildings.find((b) => !b.excluded)")
    lon, lat = (sum(p[i] for p in first["ring"]) / len(first["ring"]) for i in (0, 1))
    # ein kleiner Klotz mitten im vorhandenen Gebäude
    lon, lat = place_ring([(0, 0)], (lon, lat), 0)[0]
    body = {"id": "k1", "name": "Halle", "shape": "box", "l": 8, "w": 6, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0, "z": 0, "h": 8,
            "top": 1, "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "walls": None, "roof_paint": None}
    answer = json.dumps({"gesamt": 1, "objekte": [{"name": "Claude Halle", "category": "hangar", "lon": lon, "lat": lat, "heading": 0,
                                                   "bodies": [body], "replaces": [first["id"]]}]})
    ui.click('[data-task="airport"]')
    ui.page.locator("#ct-start:not([disabled])").wait_for(timeout=WAIT * 1000)
    ui.click("#ct-start")
    ui.page.locator("#ct-prompt-box:not(.hidden)").wait_for(timeout=WAIT * 1000)
    assert "Flughafen EDXX bauen" in ui.page.locator("#ct-prompt").input_value()
    ui.page.locator("#ct-answer").fill(answer)
    ui.click("#ct-read")
    ui.page.locator("#ct-take:not([disabled])").wait_for(timeout=WAIT * 1000)
    return first


def test_claude_builds_a_building_and_undo_takes_it_back(ui):
    first = take_a_building(ui)
    ui.click("#ct-take")
    ui.page.wait_for_function(f"{COUNT} === 1", timeout=WAIT * 1000)
    ui.page.locator("#viewer:not(.hidden)").wait_for(timeout=WAIT * 1000)
    assert ui.page.locator("#ct-root").is_hidden()
    assert ui.page.evaluate("(i) => findB(i).excluded", first["id"]) is True

    ui.page.evaluate("() => window.AB3D.close()")
    ui.click('[data-task="airport"]')
    ui.click("#ct-undo")
    ui.page.wait_for_function(f"{COUNT} === 0", timeout=WAIT * 1000)
    assert ui.page.evaluate("(i) => findB(i).excluded", first["id"]) is False


def test_closed_view_stops_loading(ui):
    """Eine geschlossene Vorschau fragte weiter nach Texturen, auch wenn das Modell inzwischen zurückgenommen war."""
    take_a_building(ui)
    held, stopped = [], []
    ui.page.on("requestfailed", lambda r: stopped.append(r.url) if "/api/tex?" in r.url else None)
    ui.page.route("**/api/tex?*", lambda r: held.append(r))                       # hängt, bis die Seite selbst abbricht
    with ui.page.expect_request("**/api/tex?*"):
        ui.click("#ct-take")
    assert ui.page.evaluate("() => AB3D.loading()")
    ui.page.keyboard.press("Escape")
    ui.page.wait_for_function("() => !AB3D.loading()")
    ui.idle()
    assert held and len(stopped) == len(held)
    ui.page.unroute("**/api/tex?*")
    with ui.page.expect_response("**/api/tex?*") as again:           # beim nächsten Öffnen geht es weiter
        ui.click("#btn-3d")
    assert again.value.ok
    ui.wait3d()
    assert not ui.page.evaluate("() => AB3D.loading()")


def test_missing_texture_does_not_hold_up_the_view(ui):
    """Lässt sich eine Textur nicht laden, bleibt das Gebäude ohne Bild, die Vorschau wird trotzdem fertig."""
    take_a_building(ui)
    ui.page.route("**/api/tex?*", lambda r: r.abort())
    with ui.page.expect_event("requestfailed", lambda r: "/api/tex?" in r.url):
        ui.click("#ct-take")
    ui.page.wait_for_function("() => !AB3D.loading()")
    assert not ui.wait3d().startswith("Fehler")
    ui.page.unroute("**/api/tex?*")
