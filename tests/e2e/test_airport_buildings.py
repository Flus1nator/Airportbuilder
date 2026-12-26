"""Flughafen: Gebäude zeichnen, ändern, verschieben, kopieren, löschen und nach Gruppen filtern."""
from airportbuilder.project import load_project

from .conftest import GREY


def center(ring):
    return sum(p[1] for p in ring[:-1] or ring) / len(ring[:-1] or ring), sum(p[0] for p in ring[:-1] or ring) / len(ring[:-1] or ring)


def stored(icao="EDXX") -> dict:
    return {b.id: b for b in load_project(icao).buildings}


def save(ui):
    ui.click("#btn-save")
    ui.idle()


def test_draw_edit_and_save_a_building(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    before = len(ui.all_live())
    ui.look_at(50.868, 7.15)
    ui.pick("#draw-category", "hangar")
    ui.draw_polygon([(50.8680, 7.1500), (50.8680, 7.1504), (50.8683, 7.1504), (50.8683, 7.1500)])
    ident = ui.selected()
    assert len(ui.all_live()) == before + 1 and ident.startswith("manual:")
    assert ui.live()["category"] == "hangar" and ui.text("#be-source") == "eigenes"
    assert ui.page.locator("#btn-save").is_visible()

    ui.change("#be-name", "Meine Halle")
    ui.change("#be-height", "17")
    ui.pick("#be-category", "terminal")
    assert ui.live()["category"] == "terminal" and ui.live()["subtype"] == ""
    subtype = ui.page.locator("#be-subtype").evaluate("(s) => s.options[1].value")
    ui.pick("#be-subtype", subtype)
    ui.pick("#draw-category", "terminal")
    ui.pick("#draw-subtype", subtype)
    assert ui.page.locator("#draw-subtype").input_value() == subtype
    assert "Meine Halle" in ui.text("#b-list") and "17 m" in ui.text("#b-list")
    assert "eigene Angabe" in ui.text("#be-info")
    save(ui)
    b = stored()[ident]
    assert (b.name, b.category, b.subtype, b.height_m, b.height_source) == ("Meine Halle", "terminal", subtype, 17, "manual")
    assert ui.page.locator("#btn-save").is_hidden()


def test_turn_move_outline_and_exclude(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ident = ui.building("Terminal 1")
    ring = ui.live()["ring"]
    ui.change("#be-heading", "90")
    assert ui.live()["heading"] == 90 and ui.live()["ring"] != ring
    ui.click('#building-editor [data-turn="15"]')
    assert ui.live()["heading"] == 105 and ui.page.locator("#be-heading").input_value() == "105"
    ui.click('#building-editor [data-turn="-15"]')
    assert ui.live()["heading"] == 90

    # Form bearbeiten: ein Eckpunkt wird gezogen
    ui.click("#be-edit")
    lat, lon = center(ui.live()["ring"])
    ui.look_at(lat, lon, 19)
    old = ui.live()["ring"]
    x, y = ui.screen(old[0][1], old[0][0])
    ui.drag((x, y), (x - 60, y - 40))
    assert ui.live()["ring"] != old
    ui.click("#be-edit")
    assert ui.page.locator("#be-edit.active").count() == 0

    ui.check("#be-excluded")
    assert ui.page.locator("#b-list li.excluded").count() == 1
    ui.page.wait_for_function("() => document.querySelector('#be-xp').textContent === 'Wird nicht gebaut.'")
    save(ui)
    b = stored()[ident]
    assert b.excluded and b.heading == 90 and b.ring != ring


def test_picture_from_the_library_when_3d_is_not_possible(ui):
    ui.page.route("**/api/preview*", lambda r: r.fulfill(body=GREY, content_type="image/png"))
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.page.evaluate("() => { window.AB3D.thumb = () => Promise.resolve(null); }")
    ui.building("Terminal 1")
    ui.page.wait_for_function("() => document.querySelector('#be-preview').getAttribute('src')?.startsWith('/api/preview')")
    ui.page.locator("#be-preview").wait_for()


def test_choose_a_model(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.page.wait_for_function("() => document.querySelector('#be-facade').options.length > 1")
    options = ui.page.locator("#be-facade").evaluate("(s) => [...s.options].map((o) => o.value)")
    ui.pick("#be-facade", options[1])
    chosen = ui.live()
    assert (chosen["facade"] or chosen["obj"]) == options[1]
    ui.click("#be-next")
    ui.click("#be-prev")
    assert (ui.live()["facade"] or ui.live()["obj"]) == options[1]
    ui.click("#be-next")
    assert (ui.live()["facade"] or ui.live()["obj"]) == (options[2] if len(options) > 2 else None)
    ui.page.locator("#be-facade-search").fill("lib/airport/buildings/office_1.obj")
    ui.page.locator("#be-facade-search").press("Tab")
    ui.idle()
    assert ui.live()["obj"] == "lib/airport/buildings/office_1.obj" and ui.text("#be-edit") == "Verschieben"
    assert ui.page.locator("#be-facade").input_value() == "lib/airport/buildings/office_1.obj"
    ui.page.wait_for_function("() => (document.querySelector('#be-preview').getAttribute('src') || '').startsWith('data:image')")
    # ein fertiges Modell lässt sich nur als Ganzes verschieben
    lat, lon = center(ui.live()["ring"])
    ui.look_at(lat, lon, 19)
    old = ui.live()["ring"]
    ui.click("#be-edit")
    x, y = ui.screen(lat, lon)
    ui.drag((x, y), (x + 80, y + 50))
    assert ui.live()["ring"] != old
    ui.click("#be-edit")


def test_copy_paste_delete_and_place(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ids = {b["id"] for b in ui.all_live()}
    ui.look_at(50.869, 7.15, 17)
    ui.click("#be-copy")
    ui.page.wait_for_function("() => !!S.ghost")
    ui.click_map(50.8690, 7.1500)
    copy = ui.live()
    assert copy["id"] not in ids
    assert abs(center(copy["ring"])[0] - 50.869) < .0002 and abs(center(copy["ring"])[1] - 7.15) < .0002
    assert ui.page.locator("#btn-paste").is_visible()

    ui.click("#btn-paste")
    ui.page.keyboard.press("r")
    ui.click_map(50.8695, 7.1500)
    assert ui.live()["id"] != copy["id"] and len(ui.all_live()) == len(ids) + 2
    second = ui.selected()

    ui.accept_next()
    ui.click("#be-delete")
    ui.idle()
    assert second not in {b["id"] for b in ui.all_live()} and len(ui.all_live()) == len(ids) + 1
    assert "entfernen" in ui.dialog()

    ui.pick("#draw-category", "tower")
    ui.click("#btn-place")
    ui.page.wait_for_function("() => !!S.ghost")
    ui.click_map(50.8700, 7.1500)
    tower = ui.live()
    assert tower["category"] == "tower" and abs(center(tower["ring"])[0] - 50.87) < .0003
    save(ui)
    assert tower["id"] in stored() and copy["id"] in stored() and second not in stored()


def test_filter_by_text_and_group(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    total = len(ui.all_live())
    ui.page.locator("#b-filter").fill("Terminal")
    ui.idle()
    assert ui.page.locator("#b-list li").count() == 1
    ui.page.locator("#b-filter").fill("")
    category = next(b["category"] for b in ui.all_live() if b["name"] == "Terminal 1")
    same = sum(b["category"] == category for b in ui.all_live())
    ui.click(f'#b-stats [data-group="{category}"]')
    assert ui.page.locator("#b-list li").count() == same < total
    assert ui.page.evaluate("() => buildingGroup.getLayers().length") == same
    ui.click('#b-stats [data-group=""]')
    assert ui.page.locator("#b-list li").count() == total


def test_reload_building_data_drops_own_buildings(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    before = sorted(b["id"] for b in ui.all_live())
    ui.building("Terminal 1")
    ui.change("#be-name", "Umbenannt")
    save(ui)
    ui.accept_next()
    ui.click("#btn-reload")
    ui.job_done()
    assert "Gebäude neu laden" in ui.dialog()
    assert sorted(b["id"] for b in ui.all_live()) == before and "Umbenannt" not in ui.text("#b-list")
