"""3D-Vorschau: angeklickte Gebäude ersetzen, drehen, verschieben, ändern und wieder zurücknehmen."""
import pytest

from airportbuilder.project import load_project

pytestmark = pytest.mark.timeout(180)


def at_terminal(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ident = ui.building("Terminal 1")
    ui.click("#be-3d")
    ui.wait3d()
    assert ui.page.locator("#v-info-replace").is_visible()
    return ident


def center(ring):
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def test_turn_and_move_in_3d(ui):
    ident = at_terminal(ui)
    old = ui.live(ident)
    ui.click('#v-info-place [data-v-turn="90"]')
    turned = ui.live(ident)
    assert turned["heading"] == 90 and turned["ring"] != old["ring"] and ui.text("#v-place-heading") == "90°"
    ui.click('#v-info-place [data-v-turn="-1"]')
    assert ui.live(ident)["heading"] == 89
    at = center(ui.live(ident)["ring"])
    ui.click('#v-info-place [data-v-move="0,1"]')
    ui.click('#v-info-place [data-v-move="1,0"]')
    ui.page.locator('#v-info-place [data-v-move="1,0"]').click(modifiers=["Shift"])
    moved = center(ui.live(ident)["ring"])
    assert moved[1] > at[1] and moved[0] - at[0] == pytest.approx(5.5 / 70200, rel=.05)
    ui.page.wait_for_function("() => !RP.timer3d")
    ui.wait3d()
    assert ui.page.locator("#v-undo").is_visible()
    ui.click("#v-undo")                                      # schnelle Klicks sind ein Schritt, sonst mehrere
    for _ in range(10):
        ui.wait3d()
        if ui.page.locator("#v-undo").is_hidden():
            break
        ui.click("#v-undo")
    assert ui.live(ident)["ring"] == old["ring"] and ui.page.locator("#v-undo").is_hidden()


def test_replace_with_an_xplane_model_and_one_of_the_library(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.accept_next("Lagerhaus")
    ui.click("#be-store")
    ui.idle()
    ui.dialog()
    ui.click("#be-3d")
    ui.wait3d()
    ui.click("#v-info-replace")
    ui.idle()
    assert "Terminal 1" in ui.text("#v-pick-target") and "Lagerhaus" in ui.text("#v-pick-list")
    ui.page.locator("#v-pick-filter").fill("gibt es nicht")
    ui.page.wait_for_function("() => document.querySelector('#v-pick-list').textContent.includes('Kein Treffer')")
    ui.page.locator("#v-pick-filter").fill("lager")
    ui.page.wait_for_function("() => document.querySelector('#v-pick-count').textContent === '1 Gebäude'")
    ui.page.locator("#v-pick-filter").fill("")
    ui.page.wait_for_function("() => document.querySelectorAll('#v-pick-list [data-use]').length === 1")
    ui.pick("#v-pick-source", "xplane")
    ui.idle()
    assert ui.page.locator("#v-pick-type").is_visible()
    ui.pick("#v-pick-category", "hangar")
    subtype = ui.page.locator("#v-pick-subtype").evaluate("(s) => s.options[1].value")
    ui.pick("#v-pick-subtype", subtype)
    ui.idle()
    ui.pick("#v-pick-subtype", "")
    ui.idle()
    ui.check("#v-pick-fit", False)
    ui.check("#v-pick-fit")
    model = ui.page.locator("#v-pick-list [data-use-path]").first.get_attribute("data-use-path")
    ui.click("#v-pick-list [data-use-path]")
    ui.idle()
    ui.wait3d()
    used = ui.page.evaluate("(m) => S.project.buildings.filter((b) => b.obj === m || b.facade === m)", model)
    assert used and ui.page.locator("#v-undo").is_visible()
    ui.pick("#v-pick-source", "own")
    ui.idle()
    ui.click("#v-pick-list [data-use]")
    ui.idle()
    ui.wait3d()
    assert any("Lagerhaus" in (b.get("name") or "") for b in ui.all_live())
    ui.click("#v-pick-close")
    assert ui.page.locator("#v-pick").is_hidden()
    ui.click("#v-undo")
    ui.click("#v-undo")
    ui.wait3d()
    assert [b["name"] for b in ui.all_live()].count("Terminal 1") == 1 and not ui.page.evaluate("(m) => S.project.buildings.some((b) => b.obj === m)", model)


def test_replace_an_import_and_bring_the_original_back(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.imported_hall(tmp_path)
    ui.click('#imp-list li[data-obj="0"]')
    ui.click("#io-3d")
    ui.wait3d()
    before = len(ui.all_live())
    ui.click("#v-info-replace")
    ui.idle()
    assert ui.page.locator("#v-pick-source").input_value() == "xplane"
    ui.click("#v-pick-list [data-use-path]")
    ui.idle()
    ui.wait3d()
    assert len(ui.all_live()) == before + 1 and ui.page.locator("#v-info-back").is_visible()
    ui.click("#v-info-back")
    ui.wait3d()
    assert len(ui.all_live()) == before
    assert ui.page.evaluate("() => S.project.imports[0].edits['o:0'].state ?? null") is None


def test_change_photos_and_texture_from_the_3d_view(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.imported_hall(tmp_path)
    ui.click('#imp-list li[data-obj="0"]')
    ui.click("#io-3d")
    ui.wait3d()
    ui.click("#v-info-texture")
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.tex")
    ui.click("#te-close")
    ui.click("#v-info-photo")
    ui.auto_ready()
    assert "Der Grundriss kommt von der Karte" in ui.text("#ab-size")
    ui.click("#ab-close")
    assert ui.page.locator("#viewer").is_visible()
    ui.click("#v-info-change")
    ui.job_done()
    ui.builder_ready()
    assert ui.bodies()
    ui.click("#pb-close")
    assert ui.page.locator("#pb-root").is_hidden() and ui.page.locator("#viewer").is_visible()


def test_imports_come_back_after_reopening(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.imported_hall(tmp_path)
    ui.click("#btn-save")
    ui.idle()
    assert load_project("EDXX").imports
    ui.open()
    ui.open_airport("EDXX")
    ui.step("buildings")
    ui.click('#body-buildings [data-view="import"]')
    ui.page.wait_for_function("() => document.querySelectorAll('#imp-list li[data-obj]').length === 1")
    ui.click("#imp-list summary")
    assert not ui.page.locator("#imp-list details").first.evaluate("(d) => d.open")
