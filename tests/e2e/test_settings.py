"""Einstellungen und was sich die Oberfläche über einen Neustart merkt."""
import pytest


@pytest.mark.parametrize("cats", ["kaputt", "{}", "null", '["gibt-es-nicht"]'])
def test_old_browser_memory_does_not_stop_the_page(ui, cats):
    ui.page.evaluate("(v) => localStorage.setItem('ab-lm-cats', v)", cats)
    ui.page.reload()
    ui.area("landmarks")
    assert ui.page.locator("#area-landmarks").is_visible()


def test_view_is_remembered_after_a_restart(app, ui):
    before = app.url
    assert ui.page.locator("#map-legend").get_attribute("open") is not None
    ui.click("#map-legend summary")
    app.restart()
    assert app.url == before
    ui.page.goto(app.url)
    assert ui.page.locator("#map-legend").get_attribute("open") is None
