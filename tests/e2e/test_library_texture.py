"""Textur-Editor: eine Kopie der Textur ändern und als eigenes Modell speichern."""
import io

import pytest
from PIL import Image

from airportbuilder import userlib

CANVAS = "#te-canvas canvas"


def pixels() -> list[tuple[str, bytes]]:
    out = []
    for f in sorted(userlib.base_dir().rglob("*")):
        if f.suffix.lower() in (".png", ".dds"):
            out.append((f.relative_to(userlib.base_dir()).as_posix(), f.read_bytes()))
    return out


def colour(ui) -> list[int]:
    """Farbe in der Mitte der Textur, wie sie gerade im Speicher liegt."""
    return ui.page.evaluate("() => [...TE.tex.canvas.getContext('2d').getImageData(32, 32, 1, 1).data].slice(0, 3)")


def at(ui, u: float, v: float) -> tuple[float, float]:
    """Stelle der Textur (0 bis 1) auf dem Bildschirm."""
    box = ui.page.locator(CANVAS).bounding_box()
    view = ui.page.evaluate("() => ({ ...TE.view, w: TE.tex.w, h: TE.tex.h })")
    return box["x"] + view["x"] + u * view["w"] * view["s"], box["y"] + view["y"] + v * view["h"] * view["s"]


def editor(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.store_hall(tmp_path, "Musterhalle")
    ui.library_view()
    ui.click('#lib-list li:has(.name:text-is("Musterhalle")) [data-act="texture"]')
    ui.job_done()
    assert ui.page.locator("#texedit").is_visible() and "Musterhalle" in ui.text("#te-title")
    ui.page.wait_for_function("() => !!TE.tex")


def select(ui):
    ui.drag(at(ui, .25, .25), at(ui, .75, .75))
    assert ui.page.locator("#te-remove").is_enabled()


@pytest.mark.timeout(120)
def test_fill_remove_undo_and_close(ui, tmp_path):
    editor(ui, tmp_path)
    before_files, before = pixels(), colour(ui)
    assert ui.page.locator("#te-save").is_disabled() and ui.page.locator("#te-fill").is_disabled()
    ui.pick("#te-texture", "0")
    select(ui)
    ui.page.locator("#te-color").fill("#00ff00")
    ui.click("#te-fill")
    assert colour(ui) == [0, 255, 0] and ui.page.locator("#te-save").is_enabled()
    ui.click("#te-undo")
    assert colour(ui) == before and ui.page.locator("#te-save").is_disabled()
    ui.click("#te-redo")
    assert colour(ui) == [0, 255, 0]
    ui.page.keyboard.press("Control+z")
    assert colour(ui) == before
    ui.page.keyboard.press("Control+y")
    ui.page.keyboard.press("Control+z")

    ui.click('#texedit [data-tool="lasso"]')
    x, y = at(ui, .2, .2)
    ui.page.mouse.move(x, y)
    ui.page.mouse.down()
    for p in ((.8, .2), (.8, .8), (.2, .8)):
        ui.page.mouse.move(*at(ui, *p), steps=4)
    ui.page.mouse.up()
    ui.click("#te-remove")
    ui.page.wait_for_function("() => TE.lastRemove === true")
    ui.idle()
    assert "Fläche" in ui.text("#te-status") or "Variante" in ui.text("#te-status")
    ui.click("#te-variant")
    ui.page.wait_for_function("() => TE.variant === 1 && TE.lastRemove === true")
    ui.idle()

    own = tmp_path / "bild.png"
    Image.new("RGB", (16, 16), (255, 255, 0)).save(own)
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#te-image")
    chooser.value.set_files(str(own))
    ui.page.wait_for_function("() => TE.tex.canvas.getContext('2d').getImageData(32, 32, 1, 1).data[1] > 240")
    ui.click("#te-close")
    assert "verwerfen" in ui.dialog() and ui.page.locator("#texedit").is_visible()
    ui.accept_next()
    ui.click("#te-close")
    assert ui.page.locator("#texedit").is_hidden() and ui.dialog() and pixels() == before_files


def shown(ui) -> str:
    """Das Bild im Editor, so wie es Robin sieht (Textur, Netz, Auswahl)."""
    return ui.page.evaluate("() => new Promise((ok) => requestAnimationFrame(() => ok(document.querySelector('#te-canvas canvas').toDataURL())))")


@pytest.mark.timeout(120)
def test_selection_is_outlined_and_the_wheel_zooms(ui, tmp_path):
    editor(ui, tmp_path)
    ui.click('#texedit [data-tool="rect"]')
    plain = shown(ui)
    select(ui)
    assert shown(ui) != plain, "Die Auswahl ist im Editor nicht zu sehen."
    scale = ui.page.evaluate("() => TE.view.s")
    ui.page.mouse.move(*at(ui, .5, .5))
    ui.page.mouse.wheel(0, -300)
    ui.page.wait_for_function("(s) => TE.view.s > s", arg=scale)
    x, y = at(ui, .5, .5)                                   # die Stelle unter dem Zeiger bleibt stehen
    ui.page.mouse.wheel(0, 300)
    ui.page.wait_for_function("(s) => Math.abs(TE.view.s - s) < 1e-6", arg=scale)
    assert abs(at(ui, .5, .5)[0] - x) < 2 and abs(at(ui, .5, .5)[1] - y) < 2


@pytest.mark.timeout(120)
def test_removing_a_small_spot_fills_it_from_its_surroundings(ui, tmp_path):
    editor(ui, tmp_path)
    ui.click('#texedit [data-tool="rect"]')
    ui.drag(at(ui, .45, .45), at(ui, .55, .55))
    ui.page.locator("#te-color").fill("#00ff00")
    ui.click("#te-fill")
    assert colour(ui) == [0, 255, 0]
    ui.drag(at(ui, .40, .40), at(ui, .60, .60))
    ui.click("#te-remove")
    ui.page.wait_for_function("() => TE.lastRemove === true")
    ui.idle()
    assert colour(ui) != [0, 255, 0]


@pytest.mark.timeout(240)
def test_texture_opens_at_the_spot_clicked_in_3d(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.store_hall(tmp_path, "Musterhalle")
    ui.library_view()
    ui.click('#lib-list li:has(.name:text-is("Musterhalle")) [data-act="place"]')
    ui.page.wait_for_function("() => !!S.ghost")
    ui.click_map(50.8690, 7.1500)
    ident = ui.page.evaluate("() => S.project.buildings.at(-1).id")
    ui.page.evaluate("(i) => open3D(i)", ident)
    ui.wait3d()
    box = ui.page.locator("#v-canvas canvas").bounding_box()
    ui.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.page.locator("#v-info-texture").wait_for()
    ui.click("#v-info-texture")
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.mark")
    mark = ui.page.evaluate("() => ({ x: TE.view.x + TE.mark[0] * TE.view.s, y: TE.view.y + TE.mark[1] * TE.view.s,"
                            " w: document.querySelector('#te-canvas canvas').clientWidth,"
                            " h: document.querySelector('#te-canvas canvas').clientHeight })")
    assert abs(mark["x"] - mark["w"] / 2) < 2 and abs(mark["y"] - mark["h"] / 2) < 2, "Die Stelle steht nicht in der Mitte."


@pytest.mark.timeout(120)
def test_stamp_and_save_as_a_new_model(ui, tmp_path):
    editor(ui, tmp_path)
    count = len(list(userlib.items()))
    ui.click('#texedit [data-tool="stamp"]')
    assert ui.page.locator("#te-stamp-box").is_visible() and ui.page.locator("#te-select-box").is_hidden()
    ui.page.locator("#te-size").fill("20")
    ui.check("#te-uv")
    before = ui.picture(CANVAS)
    ui.check("#te-uv", False)
    assert ui.picture(CANVAS) != before
    x, y = at(ui, .5, .5)
    ui.page.mouse.click(x, y)
    assert "Alt+Klick" in ui.text("#te-status")
    ui.page.keyboard.down("Alt")
    ui.page.mouse.click(*at(ui, .19, .06))
    ui.page.keyboard.up("Alt")
    first = colour(ui)
    ui.drag(at(ui, .5, .5), at(ui, .6, .5))
    assert colour(ui) != first
    for box in ("#te-flatten-row", "#te-unlit-row"):
        assert ui.page.locator(box).is_hidden()
    ui.change("#te-name", "Gestempelte Halle")
    ui.click("#te-save")
    ui.job_done()
    assert ui.page.locator("#texedit").is_hidden() and len(list(userlib.items())) == count + 1
    assert "Gestempelte Halle" in [i["name"] for i in userlib.items()]

    # das eigene Modell lässt sich überschreiben
    ui.click('#lib-list li:has(.name:text-is("Gestempelte Halle")) [data-act="texture"]')
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.tex")
    ui.click('#texedit [data-tool="rect"]')
    select(ui)
    ui.page.locator("#te-color").fill("#000000")
    ui.click("#te-fill")
    stored = pixels()
    ui.click("#te-overwrite")
    ui.job_done()
    assert pixels() != stored and len(list(userlib.items())) == count + 1


@pytest.mark.timeout(120)
def test_texture_of_a_building_for_all_equal_ones(ui, tmp_path):
    ui.open_airport("EDXX")
    ui.store_hall(tmp_path, "Musterhalle")
    ui.library_view()
    for lat in (50.8690, 50.8696):
        ui.click('#lib-list li:has(.name:text-is("Musterhalle")) [data-act="place"]')
        ui.page.wait_for_function("() => !!S.ghost")
        ui.click_map(lat, 7.1500)
        ui.library_view()
    ui.buildings_view()
    ident = ui.page.evaluate("() => S.project.buildings.at(-1).id")
    ui.page.locator(f'#b-list li[data-id="{ident}"]').click()
    ui.idle()
    ui.page.wait_for_function("(i) => !!S.xp?.[i]", arg=ident)
    old = ui.live()["obj"] or ui.live()["facade"]
    ui.click("#be-texture")
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.tex")
    ui.click('#texedit [data-tool="rect"]')
    select(ui)
    ui.click("#te-fill")
    ui.check("#te-all")
    ui.click("#te-save")
    ui.job_done()
    new = ui.live()["obj"] or ui.live()["facade"]
    assert new != old and sum((b["obj"] or b["facade"]) == new for b in ui.all_live()) == 2


@pytest.mark.timeout(240)
def test_relief_and_night_light_of_a_building_from_the_builder(ui):
    ui.manual_builder()
    ui.click("#pb-frame")
    ui.click3d(.5, .55)
    ui.page.wait_for_function("() => !!window.AB_photo.state.face")
    ui.pb("＋ Fenster", "#pb-face")
    ui.pb_tick("Nachts beleuchtet", True, "#pb-face")
    ui.change("#pb-name", "Nachthalle")
    ui.click("#pb-save")
    ui.job_done()
    ui.page.keyboard.press("Escape")
    ui.library_view()
    ui.click('#lib-list li:has(.name:text-is("Nachthalle")) [data-act="texture"]')
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.tex")
    ui.click("#te-texture")
    ui.page.keyboard.press("Escape")
    assert ui.page.locator("#te-texture").input_value() == "0"
    assert ui.page.locator("#te-flatten-row").is_visible() and ui.page.locator("#te-unlit-row").is_visible()
    ui.click('#texedit [data-tool="stamp"]')
    ui.click("#te-size")                                    # Klick setzt den Schieber, der Pfeil rückt ihn um eins
    value = int(ui.page.locator("#te-size").input_value())
    ui.page.keyboard.press("ArrowRight")
    assert value != 40 and int(ui.page.locator("#te-size").input_value()) == value + 1
    ui.click('#texedit [data-tool="rect"]')
    ui.click("#te-color")
    ui.page.keyboard.press("Escape")
    select(ui)
    ui.page.locator("#te-color").fill("#00ff00")
    ui.click("#te-fill")
    ui.check("#te-flatten", False)
    ui.check("#te-unlit", False)
    sent = []
    ui.page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/texture_save") else None)
    ui.click("#te-save")
    ui.job_done()
    assert (sent[0]["flatten"], sent[0]["unlit"]) == (False, False)
    assert len([i for i in userlib.items() if i["name"].startswith("Nachthalle")]) == 2
