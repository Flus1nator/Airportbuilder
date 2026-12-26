"""Reiterwechsel: Flughafen, Baukasten und 3D-Ansichten bleiben offen und werden nur geparkt."""
import io

import pytest
from PIL import Image

from airportbuilder.project import load_project

from .conftest import BROWSER

LOST = "() => [...document.querySelectorAll('#pb-3d canvas, #v-canvas canvas')].map((c) => c.getContext('webgl2').isContextLost())"


def sees(ui, selector: str) -> bool:
    return ui.page.locator(selector).is_visible()


def test_switching_tabs_parks_the_builder(ui):
    ui.open_airport("EDXX")
    ui.unsaved_builder()
    before = len(ui.bodies())
    ui.area("landmarks")
    assert not sees(ui, "#pb-root") and ui.page.locator("#ask[open]").count() == 0
    assert ui.page.evaluate("() => S.project.icao") == "EDXX"
    assert not ui.page.evaluate("() => map.hasLayer(buildingGroup)")
    ui.page.keyboard.press("Delete")                     # Kurzbefehle wirken nur in der sichtbaren Ansicht
    ui.area("airport")
    assert sees(ui, "#pb-root") and len(ui.bodies()) == before
    assert ui.page.evaluate("() => window.AB_photo.state.dirty")
    assert ui.page.evaluate("() => map.hasLayer(buildingGroup)")


@pytest.mark.skipif(BROWSER != "chromium", reason="Grafikspeicher und Kontextverlust nur in Chromium")
def test_parked_view_frees_graphics_memory(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.click("#be-3d")
    ui.wait3d()
    ui.resize(3436, 1370)
    for _ in range(5):
        ui.area("orthos")
        ui.page.wait_for_function(f"({LOST})().every((x) => x)")
        assert not sees(ui, "#viewer")
        ui.area("airport")
        ui.page.wait_for_function(f"({LOST})().every((x) => !x)")
    ui.wait3d()
    im = Image.open(io.BytesIO(ui.page.screenshot())).convert("RGB")
    for x in (3, 1700, 3000):
        for y in (200, 700, 1300):
            assert im.getpixel((x, y)) != (11, 13, 16), f"nichts gezeichnet bei {x}, {y}"


def test_airport_can_be_closed(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.change("#be-name", "Neu benannt")
    ui.area("orthos")                                     # der Wechsel fragt nichts
    assert ui.page.locator("#ask[open]").count() == 0
    ui.area("airport")
    ui.click("#btn-close-airport")
    ui.answer("Abbrechen")
    assert ui.page.evaluate("() => S.project.icao") == "EDXX"
    ui.click("#btn-close-airport")
    ui.answer("Speichern und schließen")
    ui.idle()
    assert ui.page.evaluate("() => S.project") is None and ui.page.locator("#icao").input_value() == ""
    assert "Neu benannt" in [b.name for b in load_project("EDXX").buildings]
    assert ui.page.locator("#b-list li").count() == 0 and ui.page.locator("#btn-build").is_disabled()
    assert sees(ui, "#body-airport") and not sees(ui, "#btn-close-airport")
