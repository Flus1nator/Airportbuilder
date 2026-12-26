"""Alle Knöpfe eines Bereichs sind bei jeder Fenstergröße erreichbar: weder abgeschnitten noch verdeckt."""
import pytest

AREAS = ("airport", "orthos", "landmarks", "route", "tools", "changes", "settings")


@pytest.mark.parametrize("size", [(1500, 950), (1000, 650)])
@pytest.mark.parametrize("area", AREAS)
def test_action_buttons_are_reachable(ui, size, area):
    ui.resize(*size)
    ui.area(area)
    steps = ui.page.locator(f"#area-{area} .step").evaluate_all("(all) => all.map((s) => s.id.slice(5))")
    assert ui.buttons_outside_view() == []
    for g in ui.page.locator(f"#area-{area} details:not([open]) > summary").all():
        if g.is_visible():
            g.click()
    ui.idle()
    assert ui.buttons_outside_view() == [], "nach dem Aufklappen"
    for s in steps:
        ui.step(s)
        assert ui.buttons_outside_view() == [], s


def test_every_area_is_covered(ui):
    found = ui.page.locator("header [data-area]").evaluate_all("(all) => all.map((b) => b.dataset.area)")
    assert sorted(set(found)) == sorted(AREAS)
