"""Was in jedem Bereich gleich ist: Schrittnummern, Knöpfe im Schritt, Legende, Protokoll. Dazu Dateien, die sich nicht lesen lassen."""
import pytest

STEPS = {"orthos": ("tiles", "scope", "make"), "landmarks": ("lm-area", "lm-pick", "lm-check", "lm-view", "lm-import"),
         "route": ("route-plan", "route-quality", "route-result")}


@pytest.mark.parametrize("area", STEPS)
def test_step_number_marks_as_done_and_open_again(ui, area):
    ui.area(area)
    for name in STEPS[area]:
        no, done = ui.page.locator(f"#step-{name} [data-done]"), lambda: "done" in ui.page.locator(f"#step-{name}").get_attribute("class").split()  # noqa: E731,B023
        was = done()
        no.click()
        assert done() != was and no.get_attribute("aria-pressed") == str(not was).lower(), name
        no.click()
        assert done() == was, name


def test_buttons_inside_the_steps_of_the_orthos(app, ui):
    """Die Knöpfe im Schritt tun dasselbe wie die in der festen Leiste."""
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    ui.click('#body-tiles [data-go="scope"]')
    ui.pick("#ot-zl", "14")
    ui.click('#body-scope [data-proxy="or-plan"]')
    ui.idle()
    ui.step("make")
    ui.click('#body-make [data-proxy="or-build"]')
    ui.job_done()
    assert app.packs() == []
    ui.click('#body-make [data-proxy="or-import"]')
    ui.job_done()
    assert "zOrtho4XP_+39+003" in app.packs()


def test_legend_and_log_fold(ui):
    boxes = {"#map-legend summary": "#map-legend-rows", "#map .ap-legend summary": "#map .ap-legend div >> nth=0", "#log-toggle": "#log"}
    for button, box in boxes.items():
        box = ui.page.locator(box)
        was = box.is_visible()
        ui.click(button)
        assert box.is_visible() != was, button
        ui.click(button)
        assert box.is_visible() == was, button


def test_unreadable_files_are_told(ui, tmp_path):
    """Datei auf einem Stick, der gerade abgezogen wurde."""
    file = tmp_path / "datei.zip"
    file.write_bytes(b"x")
    ui.open_airport("EDXX")
    ui.page.evaluate("() => { FileReader.prototype.readAsDataURL = function () { setTimeout(() => this.onerror(new Event('error'))); }; }")
    ui.page.locator("#lib-file").set_input_files(str(file))
    assert "Die Datei lässt sich nicht lesen." in ui.dialog()
    ui.page.locator("#imp-file").set_input_files(str(file))
    assert "Die Datei lässt sich nicht lesen." in ui.dialog()
    ui.library_view()
    ui.click("#lib-photo")
    ui.auto_ready()
    ui.files("#ab-add", file)
    assert "Datei nicht lesbar" in ui.dialog()
    ui.click("#ab-manual")
    ui.builder_ready()
    ui.page.locator("#pb-file").set_input_files(str(file))
    assert "datei.zip: nicht lesbar" in ui.dialog()
