"""Gebäude aus Fotos: Maße, Fotos, erzeugen, verbessern und übernehmen."""
import re
import threading

import cv2
import pytest

from airportbuilder import auto_api, autofit, userlib, vision

from ..test_v08 import box
from ..test_v09 import scene, truth
from .conftest import GREY


pytestmark = pytest.mark.timeout(180)                  # Rechnen und 3D ohne Grafikkarte


@pytest.fixture(autouse=True)
def quick_computing(monkeypatch):
    """Ohne Prozesspool und mit Klassen aus den Farben des künstlichen Fotos statt aus dem Netz."""
    monkeypatch.setenv("AIRPORTBUILDER_SERIAL", "1")
    monkeypatch.setattr(vision, "classes", truth)
    full = autofit.cma                                  # ein Drittel der Schritte: Wie genau es trifft, prüft tests/test_v09.py
    monkeypatch.setattr(autofit, "cma", lambda fn, x0, sigma, n=600, **k: full(fn, x0, sigma, n // 3, **k))
    autofit._photo.cache_clear()


def photo(tmp_path, name="a.png", camera=(22, -27, 1.7, -.62, .06, 0, .9)):
    f = tmp_path / name
    cv2.imwrite(str(f), scene(list(camera), [box(h=6.0)]))
    return f


def rows(ui):
    return ui.page.locator("#ab-photos .ab-photo")


def open_from_library(ui):
    ui.open_airport("EDXX")
    ui.library_view()
    ui.click("#lib-photo")
    ui.auto_ready()


def test_from_photos_into_the_library_and_onto_the_map(ui, tmp_path):
    open_from_library(ui)
    assert ui.page.locator("#ab-run").is_disabled()
    ui.change('#ab-size [data-k="l"]', "20")
    ui.change('#ab-size [data-k="w"]', "10")
    ui.change('#ab-size [data-k="h"]', "5")
    ui.pick('#ab-size [data-k="roof"]', "gable")
    ui.pick('#ab-size [data-k="roof"]', "flat")
    ui.change('#ab-size [data-k="h"]', "9999")
    assert ui.page.locator('#ab-size [data-k="h"]').input_value() == "5"

    ui.files("#ab-add", photo(tmp_path), photo(tmp_path, "weg.png", (0, -30, 1.7, 0, .06, 0, .9)))
    assert rows(ui).count() == 2
    ui.click('#ab-photos .ab-photo:nth-child(2) [data-del]')
    assert rows(ui).count() == 1 and ui.page.locator("#ab-run").is_enabled()

    ui.click("#ab-run")
    ui.computed()
    assert "1 von 1 Fotos passen" in ui.text("#ab-note"), ui.text("#ab-note")
    assert ui.page.locator("#ab-photos svg path").get_attribute("d")
    assert ui.page.locator("#ab-3d canvas").count() == 1 and ui.colours("#ab-3d canvas") > 3
    assert "× " in ui.text("#ab-status")
    before = ui.picture("#ab-3d canvas")
    ui.turn_view("#ab-3d canvas")
    assert ui.picture("#ab-3d canvas") != before

    # Verbessern: jeder Wunsch hat seine Angabe
    assert ui.page.locator("#ab-again").is_disabled()
    ui.check('#ab-wants [data-want="height"]')
    ui.change("#ab-want-h", "8")
    ui.check('#ab-wants [data-want="roof"]')
    ui.pick("#ab-want-roof", "gable")
    for want in ("windows", "colors", "details", "outline"):
        ui.check(f'#ab-wants [data-want="{want}"]')
    ui.click("#ab-again")
    ui.idle()
    assert ui.page.locator("#ab-props .chip").count() == 2
    second = ui.page.evaluate("() => window.AB_auto.state.result.recipe.bodies[0]")
    assert abs(second["h"] + (second["roof"]["h"] if second["roof"]["type"] != "flat" else 0) - 8) < .6 and second["roof"]["type"] == "gable"
    ui.click('#ab-props [data-prop="0"]')
    ui.idle()
    assert ui.page.evaluate("() => window.AB_auto.state.result.recipe.bodies[0].roof.type") == "flat"
    ui.click('#ab-props [data-prop="1"]')
    ui.idle()

    # Foto abwählen geht nicht ganz, „Anderer Vorschlag“ rechnet neu
    use = rows(ui).locator("[data-use]")
    use.click()
    assert "Mindestens ein Foto" in ui.dialog() and use.is_checked()
    if rows(ui).locator("[data-next]").count():
        ui.click("#ab-photos [data-next]")
        ui.computed()
        assert ui.page.locator("#ab-props .chip").count() == 3

    ui.change("#ab-name", "Werfthalle")
    assert ui.page.locator("#ab-category").input_value() != "terminal"
    ui.pick("#ab-category", "terminal")
    before = len(ui.all_live())
    ui.click("#ab-place")
    ui.page.wait_for_function("() => !!S.ghost")
    assert ui.page.locator("#ab-root").is_hidden()
    ui.click_map(50.8690, 7.1500)
    assert len(ui.all_live()) == before + 1
    item = next(i for i in userlib.items() if i["name"] == "Werfthalle")
    assert item["category"] == "terminal" and (userlib.item_dir(item["id"]) / "modell.obj").is_file()
    ui.state.auto = None


def test_building_on_the_map_is_only_noted(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ident = ui.building("Terminal 1")
    ui.click("#be-photo")
    ui.auto_ready()
    assert "Der Grundriss kommt von der Karte" in ui.text("#ab-size")
    ui.files("#ab-add", photo(tmp_path))
    ui.click("#ab-run")
    ui.computed()
    ui.change("#ab-name", "Terminal neu")
    assert "erst nur gemerkt" in ui.text("#ab-keep") and ui.text("#ab-place") == "Vorschlag übernehmen"
    ui.click("#ab-place")
    ui.job_done()
    assert ui.page.locator("#ab-root").is_hidden() and ident not in [b["id"] for b in ui.all_live() if not b.get("excluded")]
    assert "gemerkt" in ui.text("#b-list") and ui.page.locator("#be-draft").count() == 1
    assert [i["name"] for i in userlib.items() if i.get("draft")] == ["Terminal neu"]

    ui.step("ap-import")
    box_ = ui.page.locator("#ap-set input")
    ui.check("#ap-set input", False)
    assert not box_.is_checked()
    ui.check("#ap-set input")
    ui.check("#ap-to-xp", False)
    ui.click("#ap-commit")
    ui.job_done()
    assert [(i["name"], bool(i.get("draft"))) for i in userlib.items()] == [("Terminal neu", False)]
    ui.state.auto = None


def test_cancel_the_computing(ui, tmp_path, monkeypatch):
    stopped = threading.Event()

    def wait_for_cancel(job, *a):
        job.stop.wait(30)
        stopped.set()
        raise auto_api.Cancelled

    monkeypatch.setattr(auto_api, "_fit", wait_for_cancel)
    open_from_library(ui)
    ui.files("#ab-add", photo(tmp_path))
    ui.click("#ab-run")
    ui.page.locator("#ab-progress").wait_for()
    assert ui.page.locator("#ab-add").is_disabled()
    ui.accept_next(False)
    ui.click("#ab-close")
    assert "abbrechen" in ui.dialog() and ui.page.locator("#ab-root").is_visible()
    ui.click("#ab-cancel")
    ui.computed()
    assert stopped.is_set() and ui.text("#ab-note") == "Abgebrochen."
    ui.click("#ab-close")
    assert ui.page.locator("#ab-root").is_hidden()
    ui.state.auto = None


def test_photos_from_the_web(ui, monkeypatch):
    shown = []
    # Die Vorschaubilder lädt der Browser selbst von der Bildquelle
    ui.page.route(re.compile(r"^https://(upload\.wikimedia\.org|live\.staticflickr\.com)/"), lambda r: (shown.append(r.request.url), r.fulfill(body=GREY, content_type="image/png")))
    open_from_library(ui)
    ui.change('#ab-size [data-k="l"]', "20")
    ui.click("#ab-web")
    pics = ui.page.locator(".pics-root")
    pics.wait_for()
    assert pics.locator('[data-x="ok"]').is_disabled()
    pics.locator('[data-x="q"]').fill("Halle Inselstadt")
    pics.locator('[data-x="go"]').click()
    ui.idle()
    assert pics.locator(".pic").count() >= 1 and shown
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url))
    pics.locator(".pic a").first.click()                # Urheber und Lizenz führen zur Seite des Bildes
    ui.idle()
    assert len(opened) == 1 and opened[0].startswith("https://")
    pics.locator(".pic-img").first.click()
    assert pics.locator(".pic.on").count() == 1
    pics.locator('[data-x="ok"]').click()
    ui.job_done()
    assert rows(ui).count() == 1 and ui.page.locator("#ab-run").is_enabled()
    ui.click("#ab-web")
    pics.locator('[data-x="back"]').click()
    assert pics.is_hidden() and rows(ui).count() == 1


@pytest.mark.parametrize("button", ["#ab-manual", "#ab-edit"])
def test_on_to_the_builder_and_back(ui, tmp_path, button):
    open_from_library(ui)
    ui.files("#ab-add", photo(tmp_path))
    if button == "#ab-edit":
        ui.click("#ab-run")
        ui.computed()
        ui.change("#ab-name", "Weiter bauen")
    ui.click(button)
    ui.builder_ready()
    assert ui.page.locator("#ab-root").is_hidden() and ui.bodies()
    if button == "#ab-edit":
        assert ui.page.locator("#pb-name").input_value() == "Weiter bauen"
    ui.accept_next()
    ui.click("#pb-close")
    ui.auto_ready()
    ui.state.auto = None


def test_attached_buildings_and_another_suggestion(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.look_at(50.868, 7.15, 19)
    ui.draw_polygon([(50.8680, 7.1500), (50.8680, 7.1503), (50.8682, 7.1503), (50.8682, 7.1500)])
    ui.page.keyboard.down("Alt")                                            # ohne Einrasten am ersten Grundriss
    ui.draw_polygon([(50.8680, 7.150312), (50.8680, 7.1506), (50.8682, 7.1506), (50.8682, 7.150312)])
    ui.page.keyboard.up("Alt")
    ui.click("#be-photo")
    ui.auto_ready()
    near = ui.page.locator("#ab-size [data-near]")
    assert near.count() == 1
    was = near.is_checked()
    ui.check("#ab-size [data-near]", not was)
    assert ui.page.evaluate("() => window.AB_auto.state.picked.size") == int(not was)
    ui.click("#ab-close")
    assert ui.page.locator("#ab-root").is_hidden()


def test_another_suggestion_for_a_photo(ui, tmp_path):
    open_from_library(ui)
    ui.change('#ab-size [data-k="l"]', "20")
    ui.change('#ab-size [data-k="w"]', "10")
    ui.change('#ab-size [data-k="h"]', "5")
    ui.files("#ab-add", photo(tmp_path), photo(tmp_path, "b.png", (-24, -25, 1.7, .75, .06, 0, .9)))
    ui.click("#ab-run")
    ui.computed()
    nxt = ui.page.locator("#ab-photos [data-next]")
    assert nxt.count(), ui.text("#ab-note")
    ident = nxt.first.evaluate("(b) => b.closest('.ab-photo').dataset.id")
    before = ui.page.evaluate("(i) => window.AB_auto.state.result.photos.find((p) => p.id === i).choice", ident)
    nxt.first.click()
    ui.computed()
    assert ui.page.evaluate("(i) => window.AB_auto.state.result.photos.find((p) => p.id === i).choice", ident) != before
    assert ui.page.locator("#ab-props .chip").count() == 2
    use = ui.page.locator(f'#ab-photos .ab-photo[data-id="{ident}"] [data-use]')
    was = use.is_checked()
    use.click()
    ui.computed()
    assert use.is_checked() is not was
    ui.state.auto = None


def test_change_the_suggestion_for_a_building_by_hand(ui, tmp_path):
    """„Selbst ändern“ von einem Gebäude der Karte aus: Auch das im Baukasten Gespeicherte wird nur gemerkt."""
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.click("#be-photo")
    ui.auto_ready()
    ui.files("#ab-add", photo(tmp_path))
    ui.click("#ab-run")
    ui.computed()
    ui.change("#ab-name", "Terminal von Hand")
    ui.click("#ab-edit")
    ui.builder_ready()
    ui.click("#pb-save")
    ui.job_done()
    assert ui.page.locator("#pb-root").is_hidden() and ui.page.locator("#be-draft").count() == 1
    assert "gemerkt" in ui.text("#b-list")
    assert [i["name"] for i in userlib.items() if i.get("draft")] == ["Terminal von Hand"]
    ui.state.auto = None
