"""Route prüfen und erzeugen: Qualitätsstufen, Vorschau, Abbrechen, Erzeugen mit Import, Ansicht in 3D."""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageChops, ImageStat

from airportbuilder import ortho_build

from .ui_region import GPX


def total(ui) -> int:
    return ui.page.evaluate("() => RT.plan.total.textures")


def plan(ui) -> None:
    ui.route_step("quality")
    ui.click("#body-route-quality [data-proxy]")            # „Prüfen“ im Schritt
    ui.idle()


def quality(ui, zl: int) -> None:
    ui.route_step("quality")
    ui.click(f'#rt-quality [data-zl="{zl}"]')
    ui.idle()


def shown(ui, layer: str) -> bool:
    return ui.page.evaluate(f"() => !!RT.{layer} && map.hasLayer(RT.{layer})")


def picture(ui) -> Image.Image:
    return Image.open(io.BytesIO(ui.page.locator("#rt-canvas canvas").screenshot())).convert("RGB")


def differ(a: Image.Image, b: Image.Image) -> bool:
    return max(ImageStat.Stat(ImageChops.difference(a, b)).mean) > 2


@pytest.mark.timeout(240)
def test_quality_and_preview(ui, app):
    ui.plan_route()
    assert "Größe nach der Prüfung" in ui.text("#rt-quality") and "Noch nicht geprüft" in ui.text("#rt-note")
    plan(ui)
    low = total(ui)
    assert low and f"{low} Texturen" in ui.text("#rt-size") and "Arbeitsordner" in ui.text("#rt-size")
    assert "+39+002" in ui.text("#rt-tiles") and "ZL14" in ui.text("#rt-legend")
    assert "Texturen" in ui.text('#rt-quality [data-zl="18"]') and ui.page.locator("#rt-profile polyline").count() == 1

    ui.view()
    ui.page.locator("img.leaflet-tile[src*='/api/route/tile']").first.wait_for(state="attached")
    assert shown(ui, "img") and shown(ui, "grid")
    ui.route_step("result")
    ui.check("#rt-show-img", False)
    assert not shown(ui, "img") and shown(ui, "grid")
    ui.check("#rt-show-grid", False)
    assert not shown(ui, "grid")
    ui.check("#rt-show-img")
    ui.check("#rt-show-grid")
    assert shown(ui, "img") and shown(ui, "grid")

    quality(ui, 16)                                         # ohne neu zu prüfen
    assert total(ui) > low and f"{total(ui)} Texturen" in ui.text("#rt-size") and "Detailstufe 16" in ui.text("#rt-rules-note")
    ui.check("#rt-overlays", False)
    assert "ohne Overlays" in ui.text("#step-route-quality .step-sub")
    ui.check("#rt-overlays")
    quality(ui, -1)
    assert "Mit steigender Flughöhe" in ui.text("#rt-rules-note")

    ui.route_step("plan")                                   # „Flugprofil optimiert“ bei IFR
    ui.page.locator("#rt-alt").fill("20000")
    ui.page.locator("#rt-alt").press("Tab")
    ui.click('#body-route-plan [data-rules="ifr"]')
    ui.route_step("quality")
    assert ui.page.locator('#rt-quality [data-zl="-1"]').get_attribute("aria-checked") == "true"
    assert "um Start und Ziel" in ui.text("#rt-landmarks-text")
    plan(ui)
    assert total(ui) > 0 and ui.page.evaluate("RT.plan.quality") == -1
    assert 0 < max(p[1] for p in ui.page.evaluate("RT.plan.profile")) < 20000, "nah an Start und Ziel fliegt man noch nicht auf Reiseflughöhe"
    ui.route_step("plan")
    ui.click('#body-route-plan [data-rules="vfr"]')

    quality(ui, 0)                                          # nur Landmarken: nichts zu erzeugen
    assert ui.page.evaluate("RT.plan") is None and ui.text("#rt-plan") == "Landmarken suchen"
    assert ui.page.locator("#rt-build").is_disabled() and ui.page.locator("#rt-both").is_disabled()
    ui.click("#rt-plan")
    ui.page.locator("#lm-groups li").first.wait_for()
    ui.idle()
    assert "Leuchtturm" in ui.text("#lm-groups")


@pytest.mark.timeout(240)
def test_width_of_the_corridor(ui):
    """Lange Route über die Insel: Dort zählt nur der Streifen links und rechts, nicht der Umkreis von Start und Ziel."""
    ui.route_step("plan")
    ui.page.locator("#rt-file").set_input_files({"name": "lang.gpx", "mimeType": "application/gpx+xml",
                                                 "buffer": GPX.replace("39.48", "39.30").replace("39.52", "39.70").replace("2.53", "2.47").encode()})
    ui.idle()
    quality(ui, 16)
    plan(ui)
    levels = "RT.plan.total.zl"
    assert ui.page.evaluate(levels) == {"16": 6}
    ui.route_step("quality")
    ui.page.locator("#rt-width").fill("0.5")                # schmaler: der Plan verfällt
    ui.page.locator("#rt-width").press("Tab")
    assert ui.page.evaluate("RT.plan") is None
    plan(ui)
    assert ui.page.evaluate(levels) == {"15": 2, "16": 4}, "außerhalb des Streifens gilt eine gröbere Stufe"
    assert "ZL15: 2 Texturen" in ui.text("#rt-legend")


@pytest.mark.timeout(300)
def test_cancel_then_build_and_import_in_one_go(ui, app, monkeypatch):
    monkeypatch.setattr(ortho_build.Clock, "left", lambda self, done, total: 200.0)     # sonst hängt die Restzeit vom Rechner ab
    ui.plan_route()
    ui.check("#rt-landmarks", False)
    app.net.hold_imagery()
    ui.click("#rt-build")                                   # ungeprüft: erst die Datenmenge bestätigen
    assert "Texturen, rund" in ui.dialog()
    ui.answer("Erst ansehen")
    ui.idle()
    assert app.state.orthos.job is None and "Geprüft" in ui.text("#rt-note")
    ui.click("#rt-build")
    ui.page.locator("#rt-progress").wait_for()
    ui.page.locator("#rt-step", has_text="noch etwa 3 Minuten").wait_for()
    ui.click("#rt-cancel")
    app.net.release()
    ui.job_done()
    assert "Abgebrochen" in ui.text("#rt-note") and app.packs() == []
    assert app.changes()[0]["groups"]["orthos"]["state"] == "unfertig"

    ui.click("#body-route-result [data-proxy='rt-build']")
    ui.job_done()
    assert len(app.changes()) == 1 and "Weiter mit" in ui.text("#log") and app.packs() == []
    assert ui.page.locator("#rt-import").is_visible()
    ui.click("#rt-import")
    ui.job_done()
    assert app.packs() and "ist importiert" in ui.text("#rt-note") and not ui.page.locator("#rt-import").is_visible()

    plan(ui)                                                # jetzt ist die Kachel vorhanden
    ui.route_step("result")
    assert "schon vorhanden" in ui.text("#rt-tiles") and total(ui) == 0 and ui.page.locator("#rt-3d").is_disabled()
    ui.click("#rt-tiles [data-renew]")                      # „Trotzdem neu erzeugen“
    ui.idle()
    assert "wird erzeugt" in ui.text("#rt-tiles") and total(ui) > 0 and "Ersetzt in X-Plane" in ui.text("#rt-tiles")
    ui.click("#rt-tiles [data-renew]")                      # „Vorhandene behalten“
    ui.idle()
    assert "schon vorhanden" in ui.text("#rt-tiles") and total(ui) == 0


@pytest.mark.timeout(240)
def test_build_and_import_unchecked(ui, app):
    ui.plan_route()
    ui.check("#rt-landmarks", False)
    ui.click("#rt-both")
    assert "Erzeugen und importieren?" in ui.dialog()
    ui.answer("Erzeugen + importieren")
    ui.job_done()
    assert app.packs() and app.changes()[0]["groups"]["orthos"]["state"] == "importiert"
    file, = (app.root / "Output" / "FMS plans").glob("*.fms")
    assert file.name.startswith("APB_") and app.changes()[0]["groups"]["flightplan"]["state"] == "importiert"
    assert f"Im FMS heißt der Flugplan {file.stem}." in ui.text("#rt-note")
    assert all(any(p in x for x in app.ini()) for p in app.packs())


@pytest.mark.timeout(300)
def test_view_in_3d(ui, app):
    ui.plan_route()
    plan(ui)
    ui.route_step("result")
    ui.click("#rt-3d")
    ui.page.locator("#rt-root").wait_for()
    loaded = "() => window.AB_route3d.F.meshes.size > 0 && !window.AB_route3d.busy()"
    ui.page.wait_for_function(loaded)
    ui.idle()
    f = "window.AB_route3d.F"
    assert ui.page.evaluate(f"{f}.meshes.size") == total(ui), "jede geplante Textur liegt im Gelände"
    assert "Luftbilder: " in ui.text("#rt-credit") and "Detailstufe 14" in ui.text("#rt-where")
    first = picture(ui)
    assert max(ImageStat.Stat(first).stddev) > 5, "das Bild ist leer"

    box = ui.page.locator("#rt-canvas canvas").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.page.mouse.move(x, y)
    ui.page.mouse.down()
    ui.page.mouse.move(x + 300, y + 40, steps=6)
    ui.page.mouse.up()
    assert differ(first, picture(ui))

    calls = []                                              # ab dem Abflug: Auf langsamen Rechnern lädt schon der Flug das Gelände nach
    ui.page.on("request", lambda r: calls.append(r.url) if "/api/route/view" in r.url else None)
    ui.click("#rt-play")
    assert ui.text("#rt-play") == "Anhalten"
    ui.page.wait_for_function(f"() => {f}.dist > 0.3")
    ui.click("#rt-play")
    assert ui.text("#rt-play") == "Abfliegen"
    stopped = ui.page.evaluate(f"{f}.dist")
    assert int(ui.page.locator("#rt-pos").input_value()) > 0 and stopped > 0.3

    ui.page.locator("#rt-pos").focus()
    ui.page.keyboard.press("End")                           # ans Ziel: dort wird Gelände nachgeladen
    end = ui.page.evaluate("RT.plan.profile.at(-1)[0]")
    assert ui.page.evaluate(f"{f}.dist") == end and ui.text("#rt-where").startswith(f"{end:.1f}".replace(".", ","))
    ui.page.wait_for_function(loaded)
    ui.idle()
    assert calls

    width = ui.page.locator("#rt-canvas canvas").evaluate("(c) => c.width")
    ui.resize(1100, 700)
    assert ui.page.locator("#rt-canvas canvas").evaluate("(c) => c.width") < width
    ui.area("orthos")                                       # geparkt und wieder da
    assert not ui.page.locator("#rt-root").is_visible()
    ui.area("route")
    assert ui.page.locator("#rt-root").is_visible()
    ui.page.wait_for_function(f"() => !{f}.renderer.getContext().isContextLost()")
    ui.click("#rt-close")
    assert not ui.page.locator("#rt-root").is_visible()
    ui.click("#rt-3d")
    ui.page.locator("#rt-root").wait_for()
    ui.page.wait_for_function(loaded)
    ui.page.keyboard.press("Escape")
    ui.idle()
    assert not ui.page.locator("#rt-root").is_visible()

    quality(ui, 16)                                         # anderer Plan: das alte Gelände wird ersetzt
    ui.route_step("result")
    ui.click("#rt-3d")
    ui.page.wait_for_function(loaded)
    ui.idle()
    assert ui.page.evaluate(f"{f}.meshes.size") == total(ui) and "Detailstufe 16" in ui.text("#rt-where")
    ui.click("#rt-close")


@pytest.mark.timeout(300)
def test_landmarks_stand_in_the_3d_view(ui, app):
    ui.build_with_landmarks("route")
    ui.route_step("result")
    ui.click("#rt-3d")
    ui.page.wait_for_function("() => window.AB_route3d.F.marks.size > 0 && !window.AB_route3d.busy()")
    ui.idle()
    built = [i for c in app.changes() for i in c["landmarks"]]
    assert set(ui.page.evaluate("[...window.AB_route3d.F.marks.keys()]")) == set(built)
    ui.click("#rt-close")
    ui.click("#rt-3d")                                      # beim zweiten Mal werden die alten Modelle ersetzt
    ui.page.wait_for_function("() => window.AB_route3d.F.marks.size > 0 && !window.AB_route3d.busy()")
    ui.click("#rt-close")


def test_profile_shows_the_waypoints(ui, app):                # 0.15.1 F3
    ui.plan_route()
    ui.click("#rt-plan")
    ui.idle()
    points = ui.route()["points"]
    assert ui.page.locator("#rt-marks .rt-mark").count() == len(points)
    names = ui.page.locator("#rt-marks .rt-mark-name").all_text_contents()
    assert names[0] == points[0]["name"] and names[-1] == points[-1]["name"]
    assert "ft" in ui.text("#rt-scale") and "NM" in ui.text("#rt-scale")
    assert "ft" in ui.page.locator("#rt-marks .rt-mark").nth(1).get_attribute("title")


def test_quality_buttons_follow_the_width(ui):                # 0.15.1 F2
    ui.plan_route()
    for width in (390, 230, 160):
        cut = ui.page.evaluate("""(w) => { document.querySelector('#rt-options').style.width = w + 'px';
            const box = document.querySelector('#rt-quality');
            return [...box.children].filter((b) => b.scrollWidth > b.clientWidth + 1 || b.getBoundingClientRect().right > box.getBoundingClientRect().right + 1).length; }""", width)
        assert cut == 0, width


def test_source_can_be_chosen_for_a_route(app, ui, monkeypatch):      # 0.15.1 F4
    from .test_orthos import _two_sources
    _two_sources(app, ui, monkeypatch)
    ui.plan_route()
    pick = lambda key: ui.page.locator(f'#rt-sources [data-pick="{key}"]')      # noqa: E731
    assert "gut" in pick("PNOA").text_content() and pick("").get_attribute("aria-checked") == "true"
    ui.click('#rt-quality [data-zl="16"]')
    ui.idle()
    ui.click("#rt-plan")
    ui.idle()
    first = ui.page.evaluate("RT.plan.version")
    ui.route_step("quality")
    ui.click('#rt-sources [data-pick="UEBUNG"]')
    ui.idle()
    assert ui.page.evaluate("RT.plan.version") != first and "Eigene Quelle" in ui.page.locator("#rt-tiles").text_content()
    assert ui.page.locator("#body-route-quality").is_visible(), "die Wahl bleibt in diesem Schritt"
    assert pick("UEBUNG").get_attribute("aria-checked") == "true"
    assert ui.page.locator('#or-sources [data-pick=""]').get_attribute("aria-checked") == "true", "Orthos behalten ihre eigene Wahl"
    ui.click('#rt-sources [data-star="UEBUNG"]')
    ui.idle()
    assert ui.page.locator('#rt-sources [data-star="UEBUNG"]').get_attribute("aria-pressed") == "true"
