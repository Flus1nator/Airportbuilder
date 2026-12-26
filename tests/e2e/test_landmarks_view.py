"""3D-Vorschau einer Landmarke: Bild, Drehen, Blättern, Ändern, Fotos und zurück."""
from .ui_base import WAIT


def _shown(ui):
    return not ui.page.locator("#lm-viewer").is_hidden()


def test_preview_shows_the_model_and_turns(ui):
    ui.make_landmarks(1)
    ui.view_3d()
    assert ui.text("#lm-title") == "Leuchtturm Nord" and "22 m hoch" in ui.text("#lm-info") and "Dreiecke" in ui.text("#lm-info")
    colours, before = ui.landmark_picture()
    assert colours > 20
    box = ui.page.locator("#lm-canvas canvas").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.page.mouse.move(x, y)
    ui.page.mouse.down()
    ui.page.mouse.move(x + 220, y + 40, steps=8)
    ui.page.mouse.up()
    ui.page.wait_for_function("() => new Promise((ok) => setTimeout(() => ok(true), 0))")
    ui.page.set_viewport_size({"width": 1400, "height": 900})
    ui.page.set_viewport_size({"width": 1500, "height": 950})
    ui.idle()
    assert ui.landmark_picture()[1] != before
    ui.page.keyboard.press("Escape")
    assert not _shown(ui)


def test_next_and_previous(ui):
    ui.make_landmarks(2)
    ui.view_3d()
    first = ui.text("#lm-title")
    ui.click("#lm-next")
    ui.page.wait_for_function("(t) => document.querySelector('#lm-title').textContent !== t", arg=first, timeout=WAIT * 1000)
    second = ui.text("#lm-title")
    ui.click("#lm-next")                                                # nach der letzten kommt wieder die erste
    ui.page.wait_for_function("(t) => document.querySelector('#lm-title').textContent === t", arg=first, timeout=WAIT * 1000)
    ui.click("#lm-prev")
    ui.page.wait_for_function("(t) => document.querySelector('#lm-title').textContent === t", arg=second, timeout=WAIT * 1000)
    ui.idle()
    assert {first, second} == {"Leuchtturm Nord", "Leuchtturm Süd"}
    ui.click("#lm-close")
    assert not _shown(ui)


def test_pin_on_the_map_opens_the_preview(ui):
    ui.make_landmarks(1)
    ui.step("lm-view")
    ui.click("#lm-made .lm-sel")                                        # zeigt die Stelle auf der Karte
    ui.click_map(39.53, 2.50)
    ui.model_shown()
    assert ui.text("#lm-title") == "Leuchtturm Nord"


def test_change_from_the_preview_returns_to_it(app, ui):
    ui.make_landmarks(1)
    ui.view_3d()
    ui.click("#lm-v-change")
    ui.page.locator("#pb-root").wait_for()
    ui.idle()
    assert not _shown(ui)
    ui.click("#pb-close")
    ui.model_shown()                                                    # „Zurück“ führt wieder zur Vorschau
    ui.click("#lm-v-change")
    ui.page.locator("#pb-root").wait_for()
    ui.idle()
    ui.click('[data-pb-add="box"]')
    ui.click("#pb-save")
    ui.page.locator("#pb-root").wait_for(state="hidden")
    ui.model_shown()
    assert "Eigenes Modell" in ui.text("#lm-info")
    ui.click("#lm-close")
    assert "gemerkt" in ui.text("#lm-made")


def test_build_from_photos_and_back(ui):
    ui.make_landmarks(1)
    ui.view_3d()
    ui.click("#lm-v-photos")
    ui.page.locator("#ab-root").wait_for()
    ui.idle()
    assert ui.text("#ab-close") == "← Zurück zur 3D-Vorschau"
    ui.click("#ab-close")
    ui.model_shown()
    ui.click("#lm-close")
    ui.click("#lm-photos")
    ui.page.locator("#ab-root").wait_for()
    ui.idle()
    assert ui.text("#ab-close") == "← Zurück zu den Landmarken"
    ui.click("#ab-close")
    assert ui.page.locator("#ab-root").is_hidden() and ui.made() == 1


def test_failed_preview_says_why(ui, monkeypatch):
    from airportbuilder import server
    ui.make_landmarks(1)
    ui.step("lm-view")

    def broken(*_):
        raise ValueError("Netz kaputt")

    monkeypatch.setitem(server.POST_ROUTES, "/api/landmarks_mesh", broken)
    ui.expect_error("/api/landmarks_mesh")
    ui.click("#lm-3d")
    ui.page.locator("#lm-status", has_text="Fehler: Netz kaputt").wait_for()
    ui.idle()


def test_leaving_the_area_closes_the_preview(ui):
    ui.make_landmarks(1)
    ui.view_3d()
    ui.area("orthos")
    assert not _shown(ui) and ui.page.locator("#step-tiles").is_visible()


def test_failed_step_does_not_keep_the_previous_model(ui, monkeypatch):
    from airportbuilder import server
    ui.make_landmarks(2)
    ui.view_3d()
    first, shown = ui.text("#lm-title"), ui.landmark_picture()[1]

    def broken(*_):
        raise ValueError("Netz kaputt")

    monkeypatch.setitem(server.POST_ROUTES, "/api/landmarks_mesh", broken)
    ui.expect_error("/api/landmarks_mesh")
    ui.click("#lm-next")
    ui.page.locator("#lm-status", has_text="Fehler: Netz kaputt").wait_for()
    ui.idle()
    other = next(n for n in ("Leuchtturm Nord", "Leuchtturm Süd") if n != first)
    assert ui.text("#lm-title") == other and ui.text("#lm-info") == ""
    assert ui.landmark_picture()[1] != shown                      # das Modell der vorigen Landmarke ist weg
