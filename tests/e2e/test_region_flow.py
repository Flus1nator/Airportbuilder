"""„Region untersuchen“: Funde in Liste und Karte, jeder Status hat eine Beschriftung, Skriptfehler sind sichtbar."""
import pytest

from airportbuilder import changes, landmark_scan, ortho_api, ortho_tiles, region


def test_missing_landmarks_are_listed_and_on_the_map(app, ui):          # F1
    ui.scan_region("+39+002")                             # alle drei haben den Status „fehlt“
    assert ui.page.locator("#rg-marks li").count() == 3
    assert "fehlt" in ui.text("#rg-marks")
    assert ui.page.evaluate("RG.layer.getLayers().length") >= 4         # drei Landmarken, eine Kachel


def test_all_landmark_states_and_special_characters(app, ui):
    ui.scan_region("+39+003")
    assert ui.page.locator("#rg-marks li").count() == 4
    for label in ("in X-Plane", "schon vorhanden", "einfache Form", "fehlt"):
        assert label in ui.text("#rg-marks")
    assert 'Tür "Süd" <b>&</b>' in ui.text("#rg-marks") and ui.page.locator("#rg-marks li b").count() == 0


def test_missing_landmarks_get_no_badge_in_the_selection(app, ui):
    ui.scan_region("+39+002")
    ui.area("landmarks")
    ui.step("lm-pick")
    assert ui.page.locator("#lm-groups li").count() == 3 and ui.page.locator("#lm-groups li .pill").count() == 0


# F1 allgemein: Jeder Status, den der Server kennt, hat in der Oberfläche eine Beschriftung.
@pytest.mark.parametrize("table,states", [
    ("LM_STATE", landmark_scan.STATES), ("OT_STATE", ortho_tiles.STATES), ("RG_TILE", (*ortho_tiles.STATES, "fehlt")),
    ("RG_PORT", region.STATES), ("STATE", ortho_api.STATES), ("CH_STATE", changes.STATES)])
def test_every_state_has_a_label(ui, table, states):
    assert set(states) <= set(ui.page.evaluate(f"Object.keys({table})"))


@pytest.mark.parametrize("js", ["setTimeout(() => { throw new Error('kaputt') })", "Promise.reject(new Error('kaputt'))"])
def test_errors_in_the_page_are_shown(ui, js):                          # F2
    ui.expect_error("kaputt")
    ui.page.evaluate(f"void ({js})")
    ui.page.locator("#log").get_by_text("Fehler in der Oberfläche: kaputt").wait_for(timeout=5000)
    assert ui.page.locator("#log").is_visible()
