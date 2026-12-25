"""„Region untersuchen“: Funde einzeln auswählen, zusammen erzeugen, in einer gemeinsamen Änderung importieren."""
import pytest

from airportbuilder import landmarks, landmarks_api

from .ui_base import WAIT

TILE = '.rg-tile[value="+39+002"]'


def _mark(i):
    return f'.rg-mark[value="{i}"]'


def _checked(ui, selector):
    return ui.page.locator(f"{selector}:checked").count()


def _zl14(ui):
    ui.step("scope")
    ui.pick("#ot-zl", "14")


def test_one_tile_and_three_landmarks(app, ui):                         # W1, W3
    ui.scan_region("+39+002")
    ui.check(TILE)
    for i in app.net.landmark_ids:
        ui.check(_mark(i))
    assert ui.text("#or-note").startswith("1 Kachel, 3 Landmarken ausgewählt")
    assert ui.page.locator("#or-build").is_disabled()                   # erst prüfen
    _zl14(ui)
    assert ui.page.locator("#ot-with-lm").is_hidden()
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    c, = app.changes()
    assert len(c["groups"]["orthos"]["items"]) == 1 and sorted(c["landmarks"]) == sorted(app.net.landmark_ids)
    assert "Dazu 3 Landmarken." in ui.text("#or-note") and app.packs() == []


def test_nothing_is_chosen_for_you(ui):
    ui.scan_region("+39+002")
    assert ui.page.locator("#tab-region input:checked").count() == 0
    assert ui.text("#or-note").startswith("Noch nichts ausgewählt.")
    assert ui.page.locator("#or-build").is_disabled() and ui.page.locator("#or-plan").is_disabled()


def test_landmarks_without_orthos(app, ui):
    before = app.xplane_tree()
    ui.scan_region("+39+002")
    ui.check(_mark(app.net.landmark_ids[0]))
    assert ui.text("#or-note").startswith("1 Landmarke ausgewählt") and ui.page.locator("#or-plan").is_disabled()
    ui.click("#or-build")
    ui.idle()
    c, = app.changes()
    assert list(c["groups"]) == ["landmarks"] and c["landmarks"] == app.net.landmark_ids[:1]
    assert ui.page.locator("#or-build").is_disabled()                   # dieselbe Auswahl nicht zweimal
    assert app.xplane_tree() == before                                  # erst erzeugen, dann importieren
    ui.click("#or-import")
    ui.job_done()
    assert app.packs() == [landmarks.PACK] and app.changes()[0]["groups"]["landmarks"]["state"] == "importiert"
    ui.area("orthos")
    ui.step("tiles")
    assert "in X-Plane" in ui.page.locator("#rg-marks li", has_text="Leuchtturm Nord").text_content() and _checked(ui, ".rg-mark") == 0


def test_list_and_map_agree(app, ui):
    ui.scan_region("+39+002")
    ui.click_map(39.45, 2.45)
    assert ui.page.locator(TILE).is_checked()
    ui.check(TILE, False)
    assert ui.selected_tiles() == [] and ui.page.locator(".ot-sel").count() == 0
    ui.click_map(39.53, 2.50)                                           # Punkt einer Landmarke
    assert ui.page.locator(_mark(app.net.landmark_ids[0])).is_checked() and ui.selected_tiles() == []


def test_other_scan_in_between(app, ui):                                # Review Focus 3
    ui.scan_region("+39+002")
    ui.check(_mark(app.net.landmark_ids[0]))
    ui.area("landmarks")
    ui.show_tile("+39+003")
    ui.click("#lm-scan")
    ui.idle()
    ui.area("orthos")
    ui.click("#or-build")
    ui.idle()
    assert app.changes()[0]["landmarks"] == app.net.landmark_ids[:1]


def test_new_scan_forgets_what_is_gone(app, ui):
    ui.scan_region("+39+002")
    ui.check(_mark(app.net.landmark_ids[0]))
    ui.click("#rg-scan")
    ui.idle()
    assert _checked(ui, ".rg-mark") == 1                                # derselbe Fund bleibt gewählt
    ui.scan_region("+39+003")
    assert ui.text("#or-note").startswith("Noch nichts ausgewählt.")


def test_group_box_selects_all_and_none(ui):
    ui.scan_region("+39+002")
    ui.check('[data-rg-all="marks"]')
    assert _checked(ui, ".rg-mark") == 3
    ui.check('[data-rg-all="marks"]', False)
    assert _checked(ui, ".rg-mark") == 0
    ui.check('[data-rg-all="tiles"]')
    assert ui.selected_tiles() == ["+39+002"]
    ui.check('[data-rg-all="tiles"]', False)
    assert ui.selected_tiles() == []


def test_group_box_stops_at_six_tiles(ui):
    ui.scan_region("+39+002")
    ui.page.evaluate("RG.data.tiles = [0, 1, 2, 3, 4, 5, 6].map((n) => ({ ...RG.data.tiles[0], tile: `+39+00${n}` })); rgDraw()")
    ui.click('[data-rg-all="tiles"]')
    ui.idle()
    assert len(ui.selected_tiles()) == 6 and "Höchstens sechs Kacheln" in ui.text("#ot-map-hint")
    assert _checked(ui, ".rg-tile") == 6 and ui.page.locator('[data-rg-all="tiles"]').evaluate("(b) => b.indeterminate")


def test_tiles_that_cannot_be_built_say_why(ui):
    ui.area("orthos")
    ui.page.evaluate("map.setView([39.0, 3.0], 8, { animate: false })")
    ui.idle()
    ui.click("#rg-scan")
    ui.idle()
    row = ui.page.locator("#rg-tiles li", has_text="+38+003")
    assert "Hier ist kein Gelände von X-Plane installiert." in row.text_content() and row.locator("input").is_disabled()


def test_changed_choice_needs_a_new_check(ui):                          # Review Focus 9
    ui.scan_region("+39+002")
    ui.check(TILE)
    _zl14(ui)
    ui.click("#or-plan")
    ui.idle()
    assert ui.page.locator("#or-build").is_enabled()
    ui.click_map(39.5, 3.5)
    assert ui.page.locator("#or-build").is_disabled()


def test_shared_change_can_be_undone(app, ui):
    before = app.xplane_tree()
    ui.build_tile_and_landmarks("+39+002", 3)
    ui.click("#or-import")
    ui.job_done()
    assert {landmarks.PACK, "zOrtho4XP_+39+002"} <= set(app.packs())
    ui.undo_last_change()
    assert app.xplane_tree() == before


@pytest.fixture
def broken_landmark(app, monkeypatch):
    """Die zweite Landmarke lässt sich nicht bauen."""
    ident, real = app.net.landmark_ids[1], landmarks_api._find

    def find(st, i):
        if i == ident:
            raise ValueError("Leuchtturm Süd: Umriss fehlt.")
        return real(st, i)

    monkeypatch.setattr(landmarks_api, "_find", find)
    return ident


def test_one_failing_landmark_keeps_the_orthos(app, ui, broken_landmark):
    ui.build_tile_and_landmarks("+39+002", 3)
    c, = app.changes()
    assert len(c["groups"]["orthos"]["items"]) == 1 and len(c["landmarks"]) == 2
    assert "Leuchtturm Süd: Umriss fehlt." in ui.text("#log") and "Leuchtturm Süd: Umriss fehlt." in ui.text("#or-note")


def test_all_landmarks_failing_keeps_the_orthos(app, ui, broken_landmark):
    ui.expect_error("/api/landmarks_build")
    ui.build_tile_and_landmarks("+39+002", 0, [broken_landmark])
    c, = app.changes()
    assert list(c["groups"])[0] == "orthos" and "landmarks" not in c["groups"]
    assert "Die Orthos sind erzeugt, die Landmarken nicht" in ui.text("#or-note") and ui.page.locator("#or-import").is_enabled()


@pytest.mark.parametrize("way", ["tile", "route"])
def test_orthos_and_landmarks_share_one_change(app, ui, way):           # F5
    ui.build_with_landmarks(way)
    c, = app.changes()
    assert {"orthos", "landmarks"} <= set(c["groups"])
    ui.import_all()
    assert {g["state"] for g in app.changes()[0]["groups"].values()} == {"importiert"}


def test_landmark_question_survives_a_click_while_building(app, ui):
    """Ein Klick auf die Karte während der Arbeit verwarf den Plan, danach fehlte die Frage nach den Landmarken."""
    app.net.hold_imagery()
    ui.prepare_tile_with_landmarks()
    ui.click("#or-build")
    ui.page.locator("#rt-progress").wait_for()
    ui.click_map(39.4, 2.4)                                             # wählt die Kachel wieder ab
    assert ui.selected_tiles() == []
    app.net.release()
    ui.job_done()
    ui.page.locator("#lm-groups li").first.wait_for(timeout=WAIT * 1000)
    assert ui.page.evaluate("LM.change") == app.changes()[0]["id"]


def test_airport_opens_from_the_result(ui):
    ui.scan_region("+39+002")
    ui.page.locator("#rg-ports li", has_text="LEXX").get_by_role("button", name="Öffnen").click()
    ui.page.wait_for_function("() => S.project?.icao === 'LEXX'")
    ui.idle()
