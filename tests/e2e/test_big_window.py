"""Großes Fenster und wenig Grafikspeicher: Verdeckte Ansichten dürfen der sichtbaren nichts wegnehmen."""
import io

import pytest
from PIL import Image

from .conftest import BROWSER, launch

pytestmark = pytest.mark.skipif(BROWSER != "chromium", reason="Der Grafikspeicher lässt sich nur in Chromium begrenzen")
EMPTY = (11, 13, 16)                    # Hintergrund einer Ansicht: Hier hat der Browser nichts gezeichnet


@pytest.fixture(scope="module")           # vor den Fixtures, die für den Test HOME verlegen: Dort liegt der Browser
def browser(browser):
    small = launch(browser.browser_type, "--force-gpu-rasterization", "--force-gpu-mem-available-mb=100")
    yield small
    small.close()


@pytest.mark.timeout(150)
def test_side_panels_are_drawn_down_to_the_bottom(ui):
    """Rückmeldung zu 0.14.0: Im Fenster mit 3436 × 1370 Punkten war die Leiste „Claude Desktop“ unten schwarz."""
    ui.set_claude_way("desktop")
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.click("#be-3d")
    ui.wait3d()
    ui.resize(3436, 1370)                  # erst jetzt: Karte und 3D in dieser Größe zu laden dauert ohne Grafikkarte sehr lange
    ui.click("#v-info-change")
    ui.page.locator("#pb-body label").first.wait_for()
    ui.idle()
    ui.open_claude()
    im = Image.open(io.BytesIO(ui.page.screenshot())).convert("RGB")
    for x in (3, 286, 2884, 3432):
        for y in (130, 440, 800, 1150, 1330):
            assert im.getpixel((x, y)) != EMPTY, f"nichts gezeichnet bei {x}, {y}"

    sizes = "() => [...document.querySelectorAll('canvas')].map((c) => [c.closest('.viewer')?.id, c.width * c.height])"
    assert dict(ui.page.evaluate(sizes))["viewer"] <= 1, "die verdeckte 3D-Vorschau hält ihren Bildspeicher"
    ui.click("#pb-discard")
    ui.idle()
    assert ui.page.locator("#viewer").is_visible() and ui.colours("#v-canvas > canvas") > 20
    assert dict(ui.page.evaluate(sizes))["viewer"] > 1_000_000
