"""Baukasten: Körper, Flächen, Fenster und Tore, Fotoausschnitte, Rückgängig und Übernehmen."""
import pytest
from PIL import Image

from airportbuilder import userlib

pytestmark = pytest.mark.timeout(300)                  # 3D ohne Grafikkarte ist langsam

CANVAS = "#pb-3d canvas"


def item(name: str) -> dict:
    return next(i for i in userlib.items() if i["name"] == name)


def test_bodies_add_edit_hide_and_delete(ui):
    ui.manual_builder()
    assert len(ui.bodies()) == 1 and ui.page.locator("#pb-undo").is_disabled()
    ui.click('#pb-root [data-pb-add="box"]')
    ui.idle()
    held = []
    ui.page.route("**/api/photo_scene", lambda r: held.append(r))        # eine langsame Berechnung wischt den Hinweis nicht weg
    with ui.page.expect_request("**/api/photo_scene"):
        ui.click('#pb-root [data-pb-add="tube"]')
    # Körper über den Hauptbau schieben und obenauf setzen
    ui.page.locator("#pb-bodies li").nth(2).click()
    ui.page.locator("#pb-body button", has_text="Obenauf setzen").click()
    held.pop().continue_()
    ui.page.unroute("**/api/photo_scene")
    ui.idle()
    assert "liegt kein anderer Körper" in ui.text("#pb-status")
    ui.page.locator("#pb-body details summary").first.click()
    ui.pb_field("Lage rechts (m)", "0")
    ui.pb_field("Lage hinten (m)", "0")
    ui.pb_field("Oben breiter (Faktor)", "1.2")
    ui.pb("Obenauf setzen")
    assert ui.body(2)["z"] == pytest.approx(6.2, abs=.01) and ui.body(2)["top"] == 1.2
    ui.click("#pb-undo")                                   # die Lage wieder wie vorher, sonst zählt das Stapeln mit
    ui.click('#pb-main summary')
    for kind in ("cab", "deck", "round", "mast"):
        ui.click(f'#pb-root [data-pb-add="{kind}"]')
    assert [b["name"] for b in ui.bodies()] == ["Hauptgebäude", "Quader", "Zylinder", "Kanzel", "Umlauf", "Rundbau", "Mast"]
    assert ui.page.locator("#pb-bodies li").count() == 7 and "21" not in ui.text("#pb-status")

    ui.page.locator("#pb-bodies li").nth(1).click()
    ui.pb_field("Name", "Anbau")
    ui.pb_field("Breite (m)", "11")
    ui.pb_field("Höhe (m)", "3")
    assert (ui.body(1)["name"], ui.body(1)["l"], ui.body(1)["h"]) == ("Anbau", 11, 3)
    ui.pb("Duplizieren")
    assert len(ui.bodies()) == 8 and ui.body()["name"] == "Anbau (Kopie)"
    ui.pb("Löschen")
    assert len(ui.bodies()) == 7
    ui.click("#pb-undo")
    assert len(ui.bodies()) == 8
    ui.click("#pb-redo")
    assert len(ui.bodies()) == 7
    ui.page.keyboard.press("Control+z")
    ui.page.keyboard.press("Control+y")
    assert len(ui.bodies()) == 7
    ui.page.locator("#pb-bodies li").nth(1).locator("button").click()
    ui.idle()
    assert ui.body(1)["hidden"] is True
    ui.page.locator("#pb-bodies li").nth(2).click()

    ui.page.keyboard.press("ArrowRight")
    ui.idle()
    assert (ui.body(2)["x"], ui.body(2)["y"]) != (0, 0)
    ui.page.keyboard.press("Control+d")
    ui.idle()
    assert len(ui.bodies()) == 8
    ui.page.keyboard.press("Delete")
    ui.idle()
    assert len(ui.bodies()) == 7


def test_walls_roof_and_free_outline(ui):
    ui.manual_builder()
    ui.pb_choose("Material", "trapez")
    ui.pb_field("Farbe", "#aa0000")
    ui.pb_choose("Form", "gable")
    ui.pb_field("Dachhöhe (m)", "2.5")
    ui.pb_choose("Material", "ziegel", nth=1)
    walls = ui.body(0)["faces"]
    assert walls["w0"]["mat"] == "trapez" and walls["w2"]["color"] == "#aa0000"
    assert ui.body(0)["roof"]["type"] == "gable" and ui.body(0)["roof"]["h"] == 2.5
    ui.page.locator("#pb-body details summary").filter(has_text="Dach und Geländer").click()
    ui.pb_choose("Richtung", "90")
    ui.pb_field("Überstand (m)", "1")
    ui.pb_field("Dicke (m)", "0.4")
    ui.pb_tick("Geländer auf dem Dach")
    ui.pb_field("Geländerhöhe (m)", "1.4")
    ui.pb_field("Nach außen (m)", "0.5")
    b = ui.body(0)
    assert (b["roof"]["dir"], b["roof"]["over"], b["roof"]["thick"], b["rail"]) == (90, 1, .4, {"h": 1.4, "out": .5})
    ui.pb_field("Unterkante (m)", "1")
    ui.pb_field("Drehung (°)", "30")
    ui.pb_field("Tiefe (m)", "9")
    assert (ui.body(0)["z"], ui.body(0)["rot"], ui.body(0)["w"]) == (1, 30, 9)

    ui.pb("In freie Form umwandeln")
    assert ui.body(0)["shape"] == "poly" and len(ui.body(0)["pts"]) == 4
    ui.pb_field("Breite (m)", "25")
    pts = ui.body(0)["pts"]
    assert max(p[0] for p in pts) - min(p[0] for p in pts) == pytest.approx(25, abs=.01)

    # Ecke in 3D anklicken und löschen, dann aus einer Kante eine neue ziehen
    ui.click("#pb-top")
    x, y = ui.handle("corner", 0)
    ui.page.mouse.click(x, y)
    ui.idle()
    ui.pb("Ecke löschen")
    assert len(ui.body(0)["pts"]) == 3
    ui.pb_tick("Geländer auf dem Dach", False) if ui.page.locator("#pb-body details[open]").count() else None
    ui.pb("Löschen")
    assert "Mindestens ein Körper" in ui.dialog()
    x, y = ui.handle("edge", 0)
    ui.drag((x, y), (x + 40, y - 40))
    assert len(ui.body(0)["pts"]) == 4


def test_drag_bodies_and_handles_in_3d(ui):
    ui.manual_builder()
    assert ui.page.locator("#pb-hint").is_visible()
    ui.click("#pb-hint-x")
    assert ui.page.locator("#pb-hint").is_hidden()
    assert ui.colours(CANVAS) > 10
    start = ui.picture(CANVAS)
    ui.click("#pb-top")
    assert ui.picture(CANVAS) != start

    x, y = ui.handle("corner", 2)
    ui.drag((x, y), (x + 60, y - 30))
    assert (ui.body(0)["l"], ui.body(0)["w"]) != (20, 12)
    ui.click("#pb-undo")
    ui.click("#pb-frame")
    x, y = ui.handle("height")
    ui.drag((x, y), (x, y - 60))
    assert ui.body(0)["h"] > 6
    x, y = ui.handle("rotate")
    ui.drag((x, y), (x + 80, y - 20))
    assert ui.body(0)["rot"] != 0
    ui.click("#pb-top")
    box = ui.page.locator(CANVAS).bounding_box()
    middle = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.drag((middle[0] + 20, middle[1] + 20), (middle[0] + 90, middle[1] + 20))
    assert ui.body(0)["x"] > 1
    view = ui.picture(CANVAS)
    ui.drag((box["x"] + 20, box["y"] + box["height"] - 40), (box["x"] + 250, box["y"] + box["height"] - 90))
    assert ui.picture(CANVAS) != view


def wall(ui):
    """Vorderwand in 3D anklicken."""
    ui.click("#pb-frame")
    ui.click3d(.5, .55)
    ui.page.wait_for_function("() => !!window.AB_photo.state.face")
    assert "Hauptgebäude:" in ui.text("#pb-face")


def face(ui) -> dict:
    key = ui.page.evaluate("() => window.AB_photo.state.face")
    ident, part = key.split("/")
    return next(b for b in ui.bodies() if b["id"] == ident)["faces"].get(part, {})


def items(ui) -> list[dict]:
    return face(ui).get("items", [])


def test_windows_gates_and_text_on_a_wall(ui):
    ui.manual_builder()
    wall(ui)
    part = "#pb-face"
    ui.pb_choose("Material", "holz", part)
    ui.pb_field("Farbe", "#336699", part)
    ui.pb_field("Verwitterung", "0.8", part)
    assert (face(ui)["mat"], face(ui)["color"], face(ui)["dirt"]) == ("holz", "#336699", .8)

    ui.pb("＋ Fenster", part)
    ui.pb_field("Flügel nebeneinander", "3", part)
    ui.pb_field("übereinander", "2", part)
    ui.pb_field("Rahmenbreite (m)", "0.1", part)
    ui.pb_field("Jalousie zu (0 bis 1)", "0.5", part)
    ui.pb_tick("Nachts beleuchtet", True, part)
    ui.pb_field("Anzahl", "2", part)
    ui.pb_field("Abstand (m)", "4", part)
    ui.pb_field("Von links (m)", "1", part)
    ui.pb_field("Von unten (m)", "2", part)
    w = items(ui)[0]
    assert (w["type"], w["cols"], w["rows"], w["blind"], w["lit"], w["n"], w["step"], w["rect"][:2]) == ("window", 3, 2, .5, True, 2, 4, [1, 2])

    ui.pb("＋ Tor", part)
    ui.pb_choose("Muster", "schach", part)
    ui.pb("＋ Tür", part)
    ui.pb_tick("Mit Glas", True, part)
    ui.pb("＋ Schrift", part)
    ui.pb_field("Text", "HANGAR 7", part)
    ui.pb_tick("Fett", True, part)
    ui.pb("＋ Farbfläche", part)
    ui.pb_choose("Material", "beton", "#pb-item")
    kinds = [i["type"] for i in items(ui)]
    assert kinds == ["window", "gate", "door", "text", "area"]
    assert items(ui)[1]["pattern"] == "schach" and items(ui)[2]["glass"] and items(ui)[3]["text"] == "HANGAR 7" and items(ui)[3]["bold"]
    assert items(ui)[4]["mat"] == "beton"

    ui.page.locator("#pb-face .pb-list li").nth(4).locator("button").first.click()
    ui.idle()
    assert [i["type"] for i in items(ui)][3] == "area"
    ui.page.locator("#pb-face .pb-list li").nth(3).locator("button").last.click()
    ui.idle()
    assert [i["type"] for i in items(ui)] == ["window", "gate", "door", "text"]

    # in der Flächenansicht verschieben und die Größe ändern
    ui.page.locator("#pb-face .pb-list li").nth(1).click()
    ui.click('#pb-root [data-pb-pane="face"]') if ui.page.locator('#pb-mid[data-split="both"]').count() else ui.click("#pb-fotos")
    ui.click('#pb-root [data-pb-pane="face"]')
    old = items(ui)[1]["rect"]
    x, y = ui.facepoint(old[0] + old[2] / 2, old[1] + old[3] / 2)
    ui.drag((x, y), (x + 30, y))
    moved = items(ui)[1]["rect"]
    assert moved[0] > old[0] and moved[2:] == old[2:]
    x, y = ui.facepoint(moved[0] + moved[2], moved[1] + moved[3])
    ui.drag((x, y), (x + 25, y - 10))
    assert items(ui)[1]["rect"][2] > moved[2]

    other = next(k for k in ui.page.evaluate("() => window.AB_photo.state.scene.faces.filter((f) => f.kind === 'wall').map((f) => f.key)")
                 if k != ui.page.evaluate("() => window.AB_photo.state.face"))
    ui.pb_choose("Aussehen", other, part)
    assert "Diese Fläche zeigt dasselbe Bild" in ui.text(part)
    ui.pb_choose("Aussehen", "", part)

    ui.pb("Aussehen auf alle Wände", part)
    others = [f for k, f in ui.body(0)["faces"].items() if f.get("same")]
    assert len(others) == 3
    ui.click('#pb-root [data-pb-pane="photo"]')
    ui.click("#pb-fotos")
    assert ui.page.locator('#pb-mid').get_attribute("data-split") == "3d"


def photo_file(tmp_path, name, colour):
    f = tmp_path / name
    Image.new("RGB", (800, 600), colour).save(f)
    return f


def test_photo_cuts_on_a_wall(ui, tmp_path):
    ui.manual_builder()
    wall(ui)
    with ui.page.expect_file_chooser() as chooser:
        ui.pb("＋ Fotoausschnitt", "#pb-face")
    chooser.value.set_files(str(photo_file(tmp_path, "rot.jpg", (200, 40, 40))))
    ui.job_done()
    ui.page.wait_for_function("() => !!document.querySelector('#pb-ratio button, #pb-ratio')?.textContent")
    it = items(ui)[0]
    assert it["type"] == "photo" and it["quad"] == [[200, 450], [600, 450], [600, 150], [200, 150]]
    assert ui.page.locator("#pb-photos img").count() == 1 and ui.page.locator("#pb-mid").get_attribute("data-split") == "both"
    assert "Aus dem Foto geschätzt" in ui.text("#pb-ratio")

    # Ecke im Foto ziehen, mit den Pfeiltasten nachrücken
    canvas = ui.page.locator("#pb-canvas")
    x, y = ui.photopoint(*it["quad"][0])
    ui.drag((x, y), (x - 30, y + 10))
    dragged = items(ui)[0]["quad"][0]
    assert dragged[0] < 200 and dragged[1] > 450
    ui.page.keyboard.press("ArrowLeft")
    ui.idle()
    assert items(ui)[0]["quad"][0][0] == pytest.approx(dragged[0] - 1)
    view = canvas.screenshot()
    box = canvas.bounding_box()
    ui.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.page.mouse.wheel(0, -400)
    ui.idle()
    assert canvas.screenshot() != view

    wider = ui.page.locator("#pb-ratio button").filter(has_text="Breite auf")
    size = ui.body(0)
    wider.first.click()
    ui.idle()
    assert ui.body(0) != size and ui.body(0)["h"] == size["h"]
    ui.click("#pb-undo")
    ui.idle()
    assert ui.body(0) == size
    heights = ui.body(0)["h"]
    fix = ui.page.locator("#pb-ratio button").filter(has_text="Höhe auf")
    if fix.count():
        fix.first.click()
        ui.idle()
        assert ui.body(0)["h"] != heights
    ui.pb_choose("Bedeckt", "part", "#pb-item")
    assert items(ui)[0]["rect"]
    ui.pb_field("Helligkeit", "1.5", "#pb-item")
    ui.pb_field("Kontrast", "1.2", "#pb-item")
    ui.pb_field("Farbsättigung", "0.5", "#pb-item")
    ui.pb_tick("Weicher Rand", True, "#pb-item")
    got = items(ui)[0]
    assert (got["bright"], got["contrast"], got["sat"], got["soft"]) == (1.5, 1.2, .5, True)

    # zweites Foto über „＋ Fotos“ und damit tauschen
    with ui.page.expect_file_chooser() as chooser:
        ui.pb("＋ Fotos", "#pb-photos")
    chooser.value.set_files(str(photo_file(tmp_path, "blau.jpg", (40, 40, 200))))
    ui.job_done()
    assert ui.page.locator("#pb-photos img").count() == 2
    second = ui.page.evaluate("() => window.AB_photo.state.recipe.photos[1].id")
    ui.pb_choose("Foto", second, "#pb-item")
    assert items(ui)[0]["photo"] == second
    ui.page.locator("#pb-photos .pb-thumb").first.click()
    assert ui.page.locator("#pb-photos .pb-thumb.selected").count() == 1

    # Retusche im Textur-Editor und wieder verwerfen
    ui.pb("Stellen retuschieren", "#pb-item")
    ui.job_done()
    ui.page.wait_for_function("() => !!TE.tex")
    assert ui.text("#te-save") == "Übernehmen" and ui.page.locator("#te-overwrite").is_hidden()
    view = ui.page.evaluate("() => { const v = TE.view, r = document.querySelector('#te-canvas canvas').getBoundingClientRect(); return [r.left + v.x, r.top + v.y, TE.tex.w * v.s, TE.tex.h * v.s]; }")
    ui.drag((view[0] + view[2] * .3, view[1] + view[3] * .3), (view[0] + view[2] * .6, view[1] + view[3] * .6))
    ui.click("#te-fill")
    ui.click("#te-save")
    ui.job_done()
    assert items(ui)[0]["raw"]["photo"] == second and items(ui)[0]["photo"] != second
    ui.pb("Retusche verwerfen", "#pb-item")
    assert items(ui)[0]["photo"] == second and "raw" not in items(ui)[0]


def test_name_quality_save_to_the_library_and_place(ui):
    ui.manual_builder()
    ui.change("#pb-name", "Baukastenhalle")
    ui.pick("#pb-category", "terminal")
    ui.pick("#pb-quality", "2048")
    before = len(ui.all_live())
    ui.click("#pb-save")
    ui.job_done()
    saved = item("Baukastenhalle")
    assert saved["category"] == "terminal" and (userlib.item_dir(saved["id"]) / "modell.obj").is_file()
    ui.page.wait_for_function("() => !!S.ghost")
    ui.click_map(50.8690, 7.1500)
    assert len(ui.all_live()) == before + 1 and ui.page.locator("#pb-root").is_hidden()

    # wieder öffnen, ändern und verwerfen
    ui.library_view()
    ui.click('#lib-list li:has(.name:text-is("Baukastenhalle")) [data-act="photo"]')
    ui.builder_ready()
    assert ui.page.locator("#pb-name").input_value() == "Baukastenhalle" and ui.page.locator("#pb-quality").input_value() == "2048"
    ui.click('#pb-root [data-pb-add="box"]')
    ui.click("#pb-discard")
    assert "verwerfen" in ui.dialog() and ui.page.locator("#pb-root").is_visible()
    ui.accept_next()
    ui.click("#pb-discard")
    assert ui.page.locator("#pb-root").is_hidden() and ui.dialog()


def test_change_a_building_of_the_map(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ident = ui.building("Terminal 1")
    ui.click("#be-change")
    ui.builder_ready()
    assert ui.page.locator("#pb-name").input_value() == "Terminal 1" and len(ui.bodies()) == 1
    ui.change("#pb-name", "Terminal 1 neu")
    ui.click("#pb-save")
    ui.job_done()
    assert "gemerkt" in ui.text("#b-list") and ident not in [b["id"] for b in ui.all_live() if not b.get("excluded")]
    assert item("Terminal 1 neu")["draft"]

    # noch einmal ändern: das eigene Modell behält seinen Platz
    ring = ui.live()["ring"]
    ui.click("#be-change")
    ui.builder_ready()
    ui.pb_field("Höhe (m)", "15")
    ui.click("#pb-save")
    ui.job_done()
    assert ui.live()["height_m"] >= 15 and ui.live()["ring"][0] == pytest.approx(ring[0], abs=1e-5)


def test_take_a_neighbour_into_the_model(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.look_at(50.868, 7.15, 19)
    ui.draw_polygon([(50.8680, 7.1500), (50.8680, 7.1503), (50.8682, 7.1503), (50.8682, 7.1500)])
    ui.page.keyboard.down("Alt")                                            # ohne Einrasten am ersten Grundriss
    ui.draw_polygon([(50.8680, 7.150312), (50.8680, 7.1506), (50.8682, 7.1506), (50.8682, 7.150312)])
    ui.page.keyboard.up("Alt")
    ui.click("#be-change")
    ui.builder_ready()
    assert ui.page.locator("#pb-near").is_visible()
    ui.click("#pb-near-list button")
    assert len(ui.bodies()) == 2 and ui.page.locator("#pb-near").is_hidden()
    ui.accept_next()
    ui.click("#pb-close")
    assert ui.page.locator("#pb-root").is_hidden() and ui.dialog()
