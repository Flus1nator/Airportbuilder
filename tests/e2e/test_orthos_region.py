"""„Region untersuchen“: Listen zeigen auf der Karte, öffnen den Airport, und jeder Vorschlag führt zum Ziel."""

TILE = "+39+002"


def _centre(ui):
    return ui.page.evaluate("() => [map.getCenter().lat, map.getCenter().lng, map.getZoom()]")


def _tip(ui, title):
    ui.click(f'#rg-tips li:has-text("{title}") button')
    ui.idle()


def test_names_in_the_lists_show_the_place(app, ui):
    ui.scan_region(TILE)
    ui.click('#rg-marks [data-mark]:has-text("Leuchtturm Ost")')
    lat, lon, zoom = _centre(ui)
    assert abs(lat - 39.50) < .001 and abs(lon - 2.53) < .001 and zoom == 16
    ui.click('#rg-ports [data-port]:has-text("LEXX")')
    ui.page.wait_for_function("() => map.getZoom() === 14 && Math.abs(map.getCenter().lat - 39.52) < .002")
    lat, lon, zoom = _centre(ui)
    assert abs(lat - 39.52) < .002 and abs(lon - 2.517) < .02 and zoom == 14


def test_lists_fold_up(ui):
    ui.scan_region(TILE)
    for head in ("Orthos", "Landmarken", "Airports"):
        box = ui.page.locator(f'#rg-result details:has(summary:has-text("{head}"))').first
        ui.click(f'#rg-result summary:has-text("{head}")')
        assert box.get_attribute("open") is None, head


def test_airport_opens_from_the_list(ui):
    ui.scan_region(TILE)
    ui.click('#rg-ports [data-open="LEXX"]')
    ui.idle()
    assert ui.page.locator("#icao").input_value() == "LEXX" and ui.page.locator("#area-airport").is_visible()
    assert "Inselplatz" in ui.text("#area-airport")


def test_tip_for_landmarks_leads_to_the_selection(ui):
    ui.scan_region(TILE)
    _tip(ui, "Landmarken ergänzen")
    assert ui.page.locator("#area-landmarks").is_visible() and ui.page.locator("#lm-groups li").count() == 3


def test_tip_for_new_orthos_shows_the_amount(ui):
    ui.scan_region(TILE)
    _tip(ui, "erzeugen")
    assert ui.selected_tiles() == [TILE] and "Geprüft:" in ui.text("#or-note") and "Texturen" in ui.text("#or-note")
    chosen = ui.page.locator("#ot-zl").evaluate("(s) => s.selectedOptions[0].textContent")
    assert ui.text("#step-scope .step-sub").startswith(chosen + ",")            # die Zeile des Schritts nennt die übernommene Stufe
