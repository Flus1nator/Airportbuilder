"""Schleuse, Stadion, Industrie und Hafen: finden, prüfen, erzeugen, im Baukasten öffnen, importieren."""
import pytest

from .conftest import GREY
from .ui_landmarks import HARBOUR, LOCK, STADIUM, WORKS


@pytest.mark.parametrize("cat,name,says", [
    ("lock", LOCK, "1 Kammer und 1 Betriebsgebäude nach OpenStreetMap"),
    ("stadium", STADIUM, "Bauteil"),
    ("industry", WORKS, "Nur auffällige Bauten: "),
    ("harbour", HARBOUR, "Nur auffällige Bauten: ")])
def test_site_is_found_built_and_shown(app, ui, cat, name, says):
    ui.fake_sites()
    ui.scan_frame(cat)
    assert ui.found() == [name]
    ui.step("lm-pick")
    ui.check("#lm-groups .lm-on")
    ui.click("#lm-check")
    ui.idle()
    assert says in ui.text("#lm-can")
    ui.click("#lm-build")
    ui.page.locator("#lm-made li[data-id]").first.wait_for(timeout=30000)
    ui.idle()
    assert name in ui.text("#lm-made") and "Eigenes Modell" in ui.text("#lm-made")
    ui.view_3d()
    assert ui.text("#lm-title") == name and "Dreiecke" in ui.text("#lm-info") and "Eigenes Modell" in ui.text("#lm-info")
    assert ui.picture()[0] > 20
    ui.click("#lm-close")
    ui.commit_landmarks()
    assert app.packs() == ["b_Airportbuilder_Landmarken"]
    assert list((app.root / "Custom Scenery" / "b_Airportbuilder_Landmarken" / "objects").rglob("*.obj"))


def test_site_without_outline_says_why_it_cannot_be_built(ui):
    ui.fake_sites()
    ui.scan_frame("stadium")
    ui.net._osm = lambda url, q, form: {"elements": []}
    ui.step("lm-pick")
    ui.check("#lm-groups .lm-on")
    ui.click("#lm-check")
    ui.idle()
    assert "Lässt sich nicht bauen" in ui.text("#lm-can") and "keine Tribünen" in ui.text("#lm-can")
    assert ui.page.locator("#lm-can .lm-make").is_disabled() and ui.page.locator("#lm-build").is_disabled()


def test_photos_are_chosen_for_a_site(app, ui):
    ui.page.route("https://upload.wikimedia.org/**", lambda r: r.fulfill(body=GREY, content_type="image/png"))
    ui.fake_sites()
    ui.scan_frame("lock")
    app.net._commons = lambda url, q, form, page=app.net._commons: _named(page(url, q, form), LOCK)
    ui.step("lm-pick")
    ui.check("#lm-groups .lm-on")
    ui.click("#lm-check")
    ui.idle()
    assert "Mit Fotos" in ui.text("#lm-can") and "2 Fotos ausgewählt, ansehen" in ui.text("#lm-can")
    ui.click("#lm-can .lm-pics")
    ui.page.locator(".pics-root .pic").first.wait_for()
    assert ui.page.locator(".pics-root .pic.on").count() == 2
    ui.click(".pics-root .pic.on .pic-img")
    ui.click('.pics-root [data-x="ok"]')
    ui.idle()
    assert "1 Foto ausgewählt, ansehen" in ui.text("#lm-can")
    ui.click("#lm-build")
    ui.page.locator("#lm-made li[data-id]").first.wait_for(timeout=30000)
    ui.idle()
    assert ui.made() == 1
    assert "Wandfarben aus 1 Foto" in ui.text("#lm-made")


def _named(answer, name):
    for i, p in enumerate(answer["query"]["pages"]):
        p["title"] = f"File:{name} {i + 1}.jpg"
    return answer
