"""Flughafen: Rollwege und Runways, Beleuchtung, Umgebung und die Schritt-Leiste."""
from airportbuilder.project import load_project

TAXI = """20 39.521000 2.512000 90 0 2 {@L}A1
21 39.520500 2.513000 2 90.0 3.0 09 PAPI
19 39.521500 2.516000 1 Windsack
18 39.521800 2.517000 1 Beacon
1200 Taxi-Netz
1201 39.521000 2.512000 both 0
1201 39.521000 2.516000 both 1
1201 39.520200 2.516000 both 2
1202 0 1 twoway taxiway_E A
1202 1 2 twoway runway 09/27
"""


def lexx(ui):
    """Inselplatz bekommt ein Rollwegnetz, ein Schild und drei Lichter."""
    apt = ui.app.root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    text = apt.read_text(encoding="utf-8")
    at = text.rindex("\n99")
    apt.write_text(text[:at] + "\n" + TAXI + text[at:], encoding="utf-8")
    ui.open_airport("LEXX")


def edits() -> dict:
    return load_project("LEXX").layout_edits


def save(ui, selector="#btn-save"):
    ui.click(selector)
    ui.idle()


def test_runways_and_taxiways(ui):
    lexx(ui)
    ui.step("layout")
    assert "09/27" in ui.text("#rwy-list") and ui.page.locator('#twy-list li[data-name="A"]').count() == 1
    ui.look_at(39.5, 2.4, 11)
    ui.click("#rwy-list li")
    ui.page.wait_for_function("() => map.getZoom() === 15")
    assert abs(ui.page.evaluate("() => map.getCenter().lng") - 2.517) < .001
    ui.click('#twy-list li[data-name="A"]')
    assert ui.page.evaluate("() => highlightGroup.getLayers().length") == 1
    assert "selected" in ui.page.locator('#twy-list li[data-name="A"]').get_attribute("class")
    ui.look_at(39.521, 2.514, 17)
    def labels(twy: str, signs: int):
        """Leaflet blendet entfernte Schilder erst aus."""
        ui.page.wait_for_function(f"() => document.querySelectorAll('.twy-label').length {twy} && document.querySelectorAll('.sign-label').length === {signs}")

    labels(">= 1", 1)
    ui.check("#opt-labels", False)
    labels("=== 0", 1)
    ui.check("#opt-signs", False)
    labels("=== 0", 0)
    ui.check("#opt-labels")
    ui.check("#opt-signs")
    labels(">= 1", 1)

def test_lighting_of_a_runway_and_save_from_the_step(ui):
    lexx(ui)
    ui.step("lighting")
    card = '#runway-cards [data-rwy="0"]'
    ui.pick(f'{card} select[data-k="edge_lights"]', "0")
    ui.check(f'{card} input[data-k="centre_lights"]', False)
    end = f'{card} [data-end="1"]'
    ui.check(f'{end}[data-k="tdz"]')
    values = ui.page.locator(f'{end}[data-k="approach_lights"]').evaluate("(s) => [...s.options].map((o) => o.value)")
    ui.pick(f'{end}[data-k="approach_lights"]', values[2])
    save(ui, '#body-lighting [data-proxy="btn-save"]')
    got = edits()["runways"]["0"]
    assert (got["edge_lights"], got["centre_lights"], got["end1_tdz"], got["end1_approach_lights"]) == (0, 0, 1, int(values[2]))
    assert not ui.page.evaluate("() => S.dirty")


def test_single_lights(ui):
    lexx(ui)
    ui.step("lighting")
    before = ui.page.locator("#point-list li").count()
    assert before == 3
    spots = {"21": (39.5212, 2.5142), "19": (39.5215, 2.5190), "18": (39.5218, 2.5200)}
    ui.look_at(39.521, 2.517, 17)
    for code, (lat, lon) in spots.items():
        ui.click(f'#body-lighting [data-add="{code}"]')
        ui.click_map(lat, lon)
    assert ui.page.locator("#point-list li").count() == 6 and "(neu)" in ui.text("#point-list")
    save(ui)
    added = {a["code"]: a for a in edits()["added"]}
    assert set(added) == {18, 19, 21} and added[21]["runway"] == "09" and added[21]["angle"] == 3.0
    for code, (lat, lon) in spots.items():
        assert abs(added[int(code)]["lat"] - lat) < .0001 and abs(added[int(code)]["lon"] - lon) < .0001

    # Zeigen, Entfernen, Wiederherstellen und Ziehen
    ui.look_at(39.5, 2.4, 11)
    ui.click('#point-list li:nth-child(1) [data-act="zoom"]')
    ui.page.wait_for_function("() => map.getZoom() >= 17")
    ui.click('#point-list li:nth-child(1) [data-act="del"]')
    assert ui.page.locator("#point-list li.excluded").count() == 1
    save(ui)
    assert edits()["points"][0]["deleted"] is True
    ui.click('#point-list li.excluded [data-act="del"]')
    assert ui.page.locator("#point-list li.excluded").count() == 0
    ui.click('#point-list li:has-text("(neu)") [data-act="del"]')
    assert ui.page.locator("#point-list li").count() == 5

    ui.look_at(39.5215, 2.516, 18)
    x, y = ui.screen(39.5215, 2.516)
    ui.drag((x, y), (x + 70, y + 40))
    save(ui)
    moved = [p for p in edits()["points"] if p.get("lat")]
    assert len(moved) == 1 and moved[0]["lat"] < 39.5215 and moved[0]["lon"] > 2.516


def test_suggest_lighting(ui):
    lexx(ui)
    ui.step("lighting")
    before = ui.page.locator("#point-list li").count()
    ui.click("#btn-suggest")
    ui.idle()
    note = ui.text("#suggest-notes")
    assert note.startswith("Übernommen:"), note
    save(ui)
    got = edits()
    assert got["runways"] or got["added"]
    assert ui.page.locator("#point-list li").count() == before + len(got["added"])


def test_step_numbers_and_surroundings(ui):
    lexx(ui)
    for name in ("airport", "buildings", "layout", "lighting", "surroundings", "ap-import"):
        no = ui.page.locator(f"#step-{name} [data-done]")
        was = no.get_attribute("aria-pressed")
        no.click()
        assert no.get_attribute("aria-pressed") != was
        assert ("done" in ui.page.locator(f"#step-{name}").get_attribute("class").split()) == (was == "false")
    for name in ("layout", "lighting", "surroundings", "ap-import", "airport", "buildings"):
        ui.click(f'#step-{name} [data-go="{name}"]')
        assert ui.page.locator(f"#body-{name}").is_visible(), name
    ui.step("surroundings")
    ui.check("#opt-overlays")
    assert ui.text("#step-surroundings .step-sub") == "Mit Overlays für die Kachel"
    ui.click("#btn-airport-ortho")
    ui.idle()
    assert ui.page.locator("#area-route").is_visible() and ui.page.evaluate("() => S.project.icao") == "LEXX"     # bleibt offen
    assert not ui.page.evaluate("() => map.hasLayer(buildingGroup)")
    assert ui.text("#rt-title") != "Flugroute" and "Umkreis" in ui.text("#rt-info")
    assert "LEXX" in ui.page.evaluate("() => JSON.stringify(RT.route)")


def test_legend_step_buttons_and_lists(ui):
    lexx(ui)
    assert ui.page.locator("#map-legend-rows").is_visible()
    ui.click("#map-legend > summary")
    assert ui.page.locator("#map-legend-rows").is_hidden()
    ui.click("#map-legend > summary")
    ui.step("layout")
    ui.check("#opt-labels", False)
    ui.check("#opt-labels")
    ui.check("#opt-signs", False)
    ui.check("#opt-signs")
    ui.step("lighting")
    ui.click('#body-lighting [data-add="21"]')
    ui.look_at(39.5212, 2.5142, 17)
    ui.click_map(39.5212, 2.5142)
    ui.step("layout")
    ui.click('#body-layout [data-proxy="btn-save"]')
    ui.idle()
    assert load_project("LEXX").layout_edits["added"]
    ui.step("surroundings")
    ui.click('#body-surroundings [data-proxy="btn-build"]')
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        ui.answer("Schließen")
    ui.step("ap-import")
    ui.click('#body-ap-import [data-proxy="btn-ap-import"]')
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        ui.answer("Schließen")
    assert any("LEXX" in p for p in ui.app.packs())
    ui.click('#body-ap-import [data-proxy="btn-build"]')
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        ui.answer("Schließen")
    assert [c for c in ui.app.changes() if c.get("icao") == "LEXX"]


def test_a_model_without_preview(ui):
    ui.expect_error(r"Antwort 404 von /api/(mesh|preview)")
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.page.locator("#be-facade-search").fill("lib/airport/gibt/es/nicht.obj")
    ui.page.locator("#be-facade-search").press("Tab")
    ui.idle()
    ui.page.wait_for_function("() => !document.querySelector('#be-preview-none').classList.contains('hidden')")
    assert ui.page.locator("#be-preview").is_hidden()
