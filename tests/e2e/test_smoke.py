"""Jeder Bereich öffnet sich fehlerfrei. Läuft zusätzlich in Firefox."""
import pytest


def test_every_area_opens_without_errors(ui):
    for area in ("airport", "orthos", "landmarks", "route", "changes", "settings"):
        ui.area(area)
        assert ui.page.locator(f"#area-{area}").is_visible()


def test_airport_opens_with_its_buildings(ui):
    ui.open_airport("EDXX")
    assert ui.page.locator("#b-list li").count() == 3
    assert "Terminal 1" in ui.text("#b-list")


def test_a_script_error_fails_the_test(ui, counts):
    ui.page.evaluate("setTimeout(() => { throw new Error('kaputt') })")
    with pytest.raises(AssertionError, match="kaputt"):
        ui.check_errors()
