"""Flughafen: Linien, Lichter, Schilder und Bäume in der 3D-Vorschau, eigene Baumflächen, Übernahme aus einer anderen Szenerie."""
import pytest

from airportbuilder.project import load_project

from ..test_trees import BROAD, FOR, NEEDLE, poly
from .world import _encode

BUSH = "lib/g8/shrb_tmp_wet.for"
CANVAS = "#v-canvas > canvas"
ROWS = """120 Mittellinie A
111 39.521000 2.512000 1 101
111 39.521000 2.514000 1 101
115 39.521000 2.516000
20 39.521300 2.513000 180 0 2 {@L}A1
21 39.520500 2.513000 2 90.0 3.0 09 PAPI
19 39.521500 2.516000 1 Windsack
"""
OTHER = """120 Neue Linie
111 39.522000 2.512000 4
115 39.522000 2.516000
120 Zweite neue
111 39.523000 2.512000 1
115 39.523000 2.516000
20 39.522300 2.513000 0 0 2 {@R}09-27
"""
FIELD = [(39.5240, 2.5100), (39.5240, 2.5130), (39.5255, 2.5130), (39.5255, 2.5100)]


def insert(path, rows):
    text = path.read_text(encoding="utf-8")
    at = text.rindex("\n99")
    path.write_text(text[:at] + "\n" + rows + text[at:], encoding="utf-8")


def prepare(ui, woods=True):
    root = ui.app.root
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    cs = root / "Custom Scenery"
    other = cs / "Fremd LEXX" / "Earth nav data"
    other.mkdir(parents=True)
    (other / "apt.dat").write_bytes(apt.read_bytes())
    insert(other / "apt.dat", OTHER)
    empty = cs / "Anders LEXX" / "Earth nav data"
    empty.mkdir(parents=True)
    (empty / "apt.dat").write_bytes(apt.read_bytes())
    insert(apt, ROWS)
    lines = "SCENERY_PACK_DISABLED Custom Scenery/Fremd LEXX/\nSCENERY_PACK_DISABLED Custom Scenery/Anders LEXX/\n"
    if woods:
        lib = root / "Resources" / "default scenery" / "waelder"
        lib.mkdir()
        (lib / "library.txt").write_text(f"A\n800\nLIBRARY\n\nEXPORT {NEEDLE} nadel.for\nEXPORT {BROAD} laub.for\nEXPORT {BUSH} busch.for\n")
        (lib / "nadel.for").write_text(FOR.format(tex="nadel.png", low=20, high=30, note="pine"))
        (lib / "laub.for").write_text(FOR.format(tex="nadel.png", low=12, high=20, note="oak"))
        (lib / "busch.for").write_text(FOR.format(tex="nadel.png", low=2, high=4, note="shrub"))
        (lib / "nadel.png").write_bytes(b"PNG")
        d = cs / "Wald" / "Earth nav data" / "+30+000"
        d.mkdir(parents=True)
        # rings um den Platz, auch in beiden Anflügen
        rings = [[(2.48, 39.516), (2.506, 39.516), (2.506, 39.526), (2.48, 39.526)], [(2.528, 39.516), (2.55, 39.516), (2.55, 39.526), (2.528, 39.526)],
                 [(2.508, 39.5235), (2.526, 39.5235), (2.526, 39.528), (2.508, 39.528)]]
        (d / "+39+002.dsf").write_bytes(_encode("I\n800\nDSF2TEXT\nPROPERTY sim/planet earth\nPROPERTY sim/overlay 1\nPROPERTY sim/west 2\nPROPERTY sim/east 3\n"
                                               f"PROPERTY sim/south 39\nPROPERTY sim/north 40\nPOLYGON_DEF {NEEDLE}\n" + "".join(poly(0, r, 200) for r in rings)))
        lines += "SCENERY_PACK Custom Scenery/Wald/\n"
    ini = cs / "scenery_packs.ini"
    ini.write_bytes(ini.read_bytes() + lines.encode())
    ui.open_airport("LEXX")


def edits() -> dict:
    return load_project("LEXX").layout_edits


def open3d(ui):
    ui.click("#btn-3d")
    ui.wait3d()


def click3d(ui, x: float, z: float, y: float = 0) -> None:
    """Klick auf eine Stelle der Szene (Meter ab dem Bezugspunkt), Blick von schräg oben aus der Nähe."""
    ui.page.evaluate("([x, y, z]) => AB3D.look(x, y, z)", [x, y, z])
    ui.idle()
    box = ui.page.locator(CANVAS).bounding_box()
    ui.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.idle()


def spot(ui, kind: str, n: int = 0) -> dict:
    return ui.page.evaluate("([k, n]) => AB3D.field()[k][n]", [kind, n])


@pytest.mark.timeout(150)
def test_sign_is_clicked_changed_moved_and_removed(ui):
    prepare(ui, woods=False)
    open3d(ui)
    s = spot(ui, "signs")
    click3d(ui, s["x"], s["z"], .7)
    assert ui.text("#vf-title") == "Schild „A1“"
    ui.click("#vf-save")
    assert "nichts geändert" in ui.text("#v-status")
    ui.pick("#vf-preset", "{@R}06CAT{r2}")
    assert ui.page.locator('#vf-inputs [data-key="text"]').input_value() == "{@R}06CAT{r2}"
    ui.fill('#vf-inputs [data-key="text"]', "{@L}B{@R}09-27")
    ui.fill('#vf-inputs [data-key="heading"]', "90")
    ui.click("#vf-save")
    ui.idle()
    s = spot(ui, "signs")
    assert (s["text"], s["heading"]) == ("{@L}B{@R}09-27", 90)
    click3d(ui, s["x"], s["z"], .7)
    ui.click("#vf-move")
    ui.page.keyboard.press("Escape")
    assert ui.page.locator("#viewer").is_visible(), "Esc bricht nur das Verschieben ab"
    ui.click("#vf-move")
    click3d(ui, s["x"] + 20, s["z"] + 10)
    moved = spot(ui, "signs")
    assert abs(moved["x"] - s["x"] - 20) < 1 and abs(moved["z"] - s["z"] - 10) < 1
    click3d(ui, moved["x"], moved["z"], .7)
    ui.click("#vf-remove")
    ui.idle()
    assert not ui.page.evaluate("() => AB3D.field().signs.length") and ui.page.locator("#v-field").is_hidden()
    ui.click("#v-close")
    ui.click("#btn-save")
    ui.idle()
    assert edits()["points"][0]["deleted"]
    ui.step("layout")
    assert "entfernt" in ui.text("#field-list")
    ui.click('#field-list [data-act="undo"]')
    assert ui.page.locator("#field-list li").count() == 0 and ui.page.evaluate("() => signGroup.getLayers().length") == 1


@pytest.mark.timeout(150)
def test_line_and_lights_are_changed_in_3d(ui):
    prepare(ui, woods=False)
    open3d(ui)
    seg = spot(ui, "lines")["segs"][0]["p"]
    x, z = (seg[0] + seg[2]) / 2 + 5, seg[1]
    click3d(ui, x, z)
    assert "Linie" in ui.text("#vf-title") and "Rollweg-Mittellinie" in ui.text("#vf-sub")
    ui.pick('#vf-inputs [data-key="type"]', "4")
    ui.pick('#vf-inputs [data-key="light"]', "0")
    ui.click("#vf-save")
    ui.idle()
    line = spot(ui, "lines")
    assert (line["types"], line["lights"]) == ([4], [])
    click3d(ui, x, z)
    ui.click("#vf-move")
    click3d(ui, x, z + 15)
    assert abs(spot(ui, "lines")["segs"][0]["p"][1] - z - 15) < 1
    papi = next(p for p in ui.page.evaluate("() => AB3D.field().points") if p["kind"] == "light")
    click3d(ui, papi["x"] - 4.5, papi["z"], .4)                                  # eine der vier Lampen liegt neben der Mitte
    if ui.page.locator("#v-field").is_hidden():
        click3d(ui, papi["x"], papi["z"] - 4.5, .4)
    assert ui.page.locator('#vf-inputs [data-key="angle"]').count() == 1
    ui.fill('#vf-inputs [data-key="angle"]', "3.5")
    ui.click("#vf-save")
    ui.idle()
    assert next(p for p in ui.page.evaluate("() => AB3D.field().points") if p["kind"] == "light")["angle"] == 3.5
    edge = next(x for x in ui.page.evaluate("() => AB3D.field().lights") if x["kind"] == "runway")
    n = len(edge["c"]) // 2
    click3d(ui, edge["p"][n * 3], edge["p"][n * 3 + 1], .4)
    assert ui.page.locator('#vf-inputs [data-key="edge_lights"]').count() == 1 and ui.page.locator("#vf-remove").is_hidden()
    ui.pick('#vf-inputs [data-key="edge_lights"]', "0")
    ui.click("#vf-save")
    ui.idle()
    ui.click("#v-close")
    ui.click("#btn-save")
    ui.idle()
    e = edits()
    assert e["runways"]["0"]["edge_lights"] == 0 and next(iter(e["lines"].values()))["type"] == 4


@pytest.mark.timeout(150)
def test_toggles_radius_and_trees(ui):
    prepare(ui)
    open3d(ui)
    assert "Bäume" in ui.text("#v-tree-info") and "rote ragen in eine Anflugfläche" in ui.text("#v-tree-info")
    sign = spot(ui, "signs")
    for box, at in (("#v-signs", (sign["x"], .7, sign["z"], 25)), ("#v-lines", (0, 0, 0, 400)), ("#v-lights", (0, 0, 0, 400)), ("#v-trees", (900, 0, 0, 400)),
                    ("#v-surface", (900, 0, 0, 400))):
        ui.page.evaluate("(a) => AB3D.look(...a)", list(at))                    # Schilder sind aus der Ferne kleiner als ein Bildpunkt
        ui.idle()
        shown = ui.picture(CANVAS)
        ui.check(box, False)
        hidden = ui.picture(CANVAS)
        assert hidden != shown, box
        ui.check(box)
        assert ui.picture(CANVAS) != hidden, box
    many = ui.text("#v-tree-info")
    ui.pick("#v-radius", "1")
    ui.idle()
    assert ui.text("#v-tree-info") != many
    ui.click("#v-close")
    ui.step("surroundings")
    assert ui.page.locator("#tr-radius").input_value() == "1", "Karte und 3D-Vorschau teilen sich den Umkreis"


@pytest.mark.timeout(150)
def test_own_tree_area(ui):
    prepare(ui)
    ui.step("surroundings")
    assert ui.page.evaluate("() => treeGroup.getLayers().length") == 2, "beide Anflugschneisen"
    ui.look_at(39.5247, 2.5115, 16)
    ui.click("#tr-draw")
    for lat, lon in FIELD:
        ui.click_map(lat, lon)
    ui.click_map(*FIELD[0])
    ui.page.wait_for_function("() => TR.info.areas[TR.selected]")
    assert "ha, Laubwald, höchstens 15 m" in ui.text("#tr-list")
    ui.fill("#tr-height", "8")
    ui.fill("#tr-name", "Waldrand")
    ui.page.locator("#tr-name").press("Tab")
    ui.page.locator("#tr-density").focus()
    ui.page.keyboard.press("ArrowRight")
    ui.idle()
    assert ui.text("#tr-density-text") == "Dichte: 65 %" and "Waldrand" in ui.text("#tr-list") and "höchstens 8 m" in ui.text("#tr-list")
    looks = set()
    for kind in ("leaf", "bush"):                                               # jede Baumart hat ihre eigene Form
        ui.pick("#tr-kind", kind)
        open3d(ui)
        ui.page.evaluate("() => AB3D.look(-650, 0, -530, 150)")
        looks.add(ui.picture(CANVAS))
        ui.click("#v-close")
    assert len(looks) == 2
    ui.pick("#tr-kind", "library")
    ui.pick("#tr-lib", NEEDLE)
    assert "needle_tmp_wet.for" in ui.text("#tr-list")
    ui.pick("#tr-kind", "needle")
    ui.check("#tr-trim")
    ui.pick("#tr-radius", "2")
    ui.click("#btn-save")
    ui.idle()
    t = load_project("LEXX").trees
    assert (t["radius_km"], t["trim"], t["areas"][0]["max_h"], t["areas"][0]["kind"]) == (2, True, 8, "needle")
    open3d(ui)
    assert "Keiner ragt" in ui.text("#v-tree-info")
    ui.click("#v-close")
    ui.click("#btn-build")
    ui.idle()
    pack = next(ui.app.root.glob("Output/Airportbuilder/**/Airportbuilder_LEXX"))
    assert list((pack / "airportbuilder_trees").glob("nadel_*.for"))
    if ui.page.locator("#ask").is_visible():
        ui.click("#ask-buttons button")
    ui.click("#tr-list li")
    ui.click('#tr-list [data-act="del"]')
    assert ui.page.locator("#tr-list li").count() == 0 and ui.page.locator("#tr-edit").is_hidden()


def test_area_in_the_approach_offers_the_possible_height(ui):
    prepare(ui)
    ui.step("surroundings")
    x, y = ui.page.evaluate("() => { const r = TR.info.approaches[0].ring; return [0, 1].map((i) => (r[0][i] + r[1][i] + r[2][i] + r[3][i]) / 4); }")
    d = .0006
    ui.look_at(y, x, 17)
    ui.click("#tr-draw")
    for lat, lon in ((y - d, x - d), (y - d, x + d), (y + d, x + d), (y + d, x - d), (y - d, x - d)):
        ui.click_map(lat, lon)
    ui.page.wait_for_function("() => TR.info.areas[TR.selected]")
    limit = ui.page.evaluate("() => TR.info.areas[TR.selected].limit")
    ui.fill("#tr-height", "60")
    assert "over" in ui.page.locator("#tr-hint").get_attribute("class") and "ohne in die Anflugfläche zu ragen" in ui.text("#tr-hint")
    ui.click("#tr-set")
    assert limit - .5 <= ui.page.evaluate("() => treeArea().max_h") <= limit


def test_new_sign_and_line_on_the_map(ui):
    prepare(ui, woods=False)
    ui.step("layout")
    ui.look_at(39.5225, 2.514, 17)
    ui.pick("#fl-sign-type", "{@R}06CAT{r1}")
    ui.click('#body-layout [data-add="20"]')
    ui.click_map(39.5228, 2.5135)
    assert "Schild 06CAT" in ui.text("#field-list")
    ui.click('#field-list [data-act="text"]')
    ui.pick("#fl-preset", "{@Y}{critical}")
    assert ui.page.locator("#fl-text").input_value() == "{@Y}{critical}"
    ui.fill("#fl-text", "{@Y}C2")
    ui.fill("#fl-heading", "45")
    ui.click('#ask-buttons button[value="ok"]')
    assert "Schild C2" in ui.text("#field-list")
    ui.click("#fl-line")
    ui.click_map(39.5222, 2.5130)
    ui.click_map(39.5222, 2.5145)
    ui.page.mouse.dblclick(*ui.screen(39.5226, 2.5150))
    ui.idle()
    assert ui.page.locator("#field-list li").count() == 2
    ui.click('#field-list li:last-child [data-act="zoom"]')
    ui.click("#btn-save")
    ui.idle()
    sign, line = edits()["added"]
    assert (sign["text"], sign["heading"]) == ("{@Y}C2", 45) and line["code"] == 120 and len(line["nodes"]) >= 3
    ui.click('#field-list li:last-child [data-act="undo"]')
    assert ui.page.locator("#field-list li").count() == 1


def test_take_lines_and_signs_from_another_scenery(ui):
    prepare(ui, woods=False)
    ui.step("layout")
    ui.pick("#fl-pack", "Anders LEXX")
    ui.pick("#fl-pack", "Fremd LEXX")
    assert ui.page.locator("#fl-own").is_hidden()
    ui.check("#fl-lights", False)
    ui.click("#fl-take")
    ui.idle()
    assert "Linien, Schilder" in ui.text("#fl-note") and ui.page.evaluate("() => signGroup.getLayers()[0].getContent()") == "09-27"
    open3d(ui)
    assert ui.page.evaluate("() => AB3D.field().lines.map((l) => l.name)") == ["Neue Linie", "Zweite neue"]
    ui.click("#v-close")
    ui.click("#btn-save")
    ui.idle()
    ui.open_airport("LEXX")
    ui.step("layout")
    assert "Fremd LEXX" in ui.text("#fl-note"), "bleibt nach dem Öffnen"
    ui.click("#fl-own")
    ui.idle()
    assert ui.text("#fl-note") == "" and ui.page.evaluate("() => signGroup.getLayers()[0].getContent()") == "A1"
    for box in ("#fl-lines", "#fl-signs"):
        ui.check(box, False)
    ui.check("#fl-lights")
    ui.click("#fl-take")
    ui.idle()
    assert "Befeuerung" in ui.text("#fl-note")
