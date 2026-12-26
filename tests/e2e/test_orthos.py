"""Orthos: jede 1°-Kachel ist auf der Karte wählbar, und die Liste sagt sofort, was dort möglich ist."""
import threading

import pytest

from airportbuilder import ortho_api, ortho_build, ortho_rate, ortho_sources, server, settings
from airportbuilder.dsf import tile_relpath
from airportbuilder.ortho_grid import Cell

from .world import FOREIGN, _decode

NO_TERRAIN = "Hier ist kein Gelände von X-Plane installiert."
NO_IMAGES = "Hier gibt es keine freien Luftbilder."
NO_CHECK = "Die Luftbilder lassen sich gerade nicht prüfen."
BLOCKED = "Kacheln ohne Gelände oder Luftbilder zuerst abwählen."
ZOOM = "Näher heranzoomen, um Kacheln zu wählen"


def _zoom(ui, z, lat=39.5, lon=3.5):
    ui.page.evaluate("([a, b, z]) => map.setView([a, b], z, { animate: false })", [lat, lon, z])
    ui.idle()


def _says(ui, selector, text):
    ui.page.locator(selector).get_by_text(text).first.wait_for(state="attached")


def test_select_a_tile_without_orthos(ui):
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == ["+39+003"]
    assert "noch keine Orthos" in ui.text("#ot-list") and "Quelle: " in ui.text("#ot-list")
    assert ui.page.locator("#or-plan").is_enabled() and ui.page.locator("#ot-clear").is_enabled()
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == [] and ui.text("#ot-list") == ""
    assert ui.page.locator("#or-plan").is_disabled() and ui.page.locator("#ot-clear").is_disabled()


def test_click_works_inside_the_frame_and_after_a_region_scan(ui):
    ui.area("orthos")
    ui.show_tile("+39+002")
    ui.click("#rg-scan")
    ui.idle()
    ui.click_map(39.5, 2.5)
    assert ui.selected_tiles() == ["+39+002"]


def test_selection_survives_a_reload_of_the_tiles(ui):
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    ui.area("changes")
    ui.area("orthos")
    assert ui.selected_tiles() == ["+39+003"]
    assert "noch keine Orthos" in ui.text("#ot-list")


def test_existing_tile_is_selected_by_a_click_and_keeps_its_origin(ui):
    ui.area("orthos")
    _zoom(ui, 8, 50.5, 7.5)
    ui.click_map(50.5, 7.5)
    assert ui.selected_tiles() == ["+50+007"]
    assert FOREIGN in ui.text("#ot-list") and "nicht vom Airportbuilder" in ui.text("#ot-list")
    assert ui.page.locator("#ot-area").input_value() == "all"


@pytest.mark.parametrize("lat,lon,tile", [
    (39.5, 2.5, "+39+002"), (0.0, 0.0, "+00+000"), (-0.1, -0.1, "-01-001"), (-33.9, 151.2, "-34+151"),
    (51.0, 7.0, "+51+007"), (50.999999, 6.999999, "+50+006"), (39.5, 183.5, "+39-177"), (39.5, -180.5, "+39+179")])
def test_tile_at(ui, lat, lon, tile):                     # Leaflet zählt über den 180. Längengrad hinaus weiter
    assert ui.page.evaluate("([a, b]) => tileAt(L.latLng(a, b))", [lat, lon]) == tile


def test_click_beyond_the_date_line(ui):
    ui.area("orthos")
    _zoom(ui, 8, 39.5, 183.5)
    ui.click_map(39.5, 183.5)
    assert ui.selected_tiles() == ["+39-177"] and ui.page.locator(".ot-sel").count() == 1


def test_seventh_tile_is_refused(ui):
    ui.area("orthos")
    for lon in range(0, 7):
        ui.type_tile(f"+39{lon:+04d}")
    assert len(ui.selected_tiles()) == 6 and "Höchstens sechs Kacheln auf einmal." in ui.text("#ot-hint")
    ui.idle()


@pytest.mark.parametrize("text", ["", "39+002", "+95+002", "+39+200", "Mallorca", "+39+002 +39+003"])
def test_wrong_tile_name_changes_nothing(ui, text):
    ui.area("orthos")
    ui.type_tile(text)
    assert ui.selected_tiles() == []
    assert "+39+002" in ui.text("#ot-hint")                 # das Beispiel, wie ein Kachelname aussieht


def test_typed_tile_and_clear_button(ui):
    ui.area("orthos")
    ui.type_tile(" +39+003 ")
    ui.type_tile("+39+003")                                 # noch einmal hinzufügen hebt nichts auf
    ui.idle()
    assert ui.selected_tiles() == ["+39+003"] and ui.page.locator("#ot-tile").input_value() == ""
    ui.click("#ot-clear")
    assert ui.selected_tiles() == [] and ui.page.locator(".ot-sel").count() == 0
    assert "ausgewählt" not in ui.text("#step-tiles .step-sub")


@pytest.mark.parametrize("lat,lon,text", [                # Review Focus 4
    (38.5, 3.5, NO_TERRAIN), (30.5, 3.5, NO_IMAGES)])
def test_reason_is_shown_at_once(ui, lat, lon, text):
    ui.area("orthos")
    ui.click_map(lat, lon)
    assert text in ui.text("#ot-list") and ui.page.locator("#or-plan").is_disabled()
    ui.step("scope")
    ui.page.locator("#or-source-note", has_text="Für die gewählten Kacheln fehlen Gelände oder Luftbilder.").wait_for()
    assert ui.text("#or-note").endswith(BLOCKED)
    ui.click_map(39.5, 3.5)                                 # eine gute Kachel dazu: die Sperre bleibt
    assert ui.page.locator("#or-plan").is_disabled()
    ui.click_map(lat, lon)
    assert ui.page.locator("#or-plan").is_enabled()


def test_service_outage_keeps_the_tile_selectable(ui, monkeypatch):
    def down(*_, **__):
        raise RuntimeError("Luftbilddienst nicht erreichbar")
    works = ortho_sources.TileStore._fetch
    monkeypatch.setattr(ortho_sources.TileStore, "_fetch", down)
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == ["+39+003"] and NO_CHECK in ui.text("#ot-list")
    assert NO_IMAGES not in ui.text("#ot-list") and ui.page.locator("#or-plan").is_enabled()
    monkeypatch.setattr(ortho_sources.TileStore, "_fetch", works)       # undo() nähme auch das nachgebildete Internet weg
    ui.click_map(39.5, 3.5)
    ui.click_map(39.5, 3.5)                                 # neu gewählt: es wird neu gefragt
    assert "Quelle: " in ui.text("#ot-list")


def test_failed_request_is_not_taken_for_no_imagery(ui, monkeypatch):
    def broken(*_):
        raise ValueError("Prüfung kaputt")
    monkeypatch.setitem(server.POST_ROUTES, "/api/tiles/look", broken)
    ui.expect_error("/api/tiles/look")
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    assert NO_CHECK in ui.text("#ot-list") and ui.page.locator("#or-plan").is_enabled()


def test_late_answer_does_not_overwrite_a_newer_choice(ui, monkeypatch):
    go, real = threading.Event(), ortho_api._look_source

    def slow(st, tile):
        if tile == (39, 2):
            assert go.wait(20)
        return real(st, tile)

    monkeypatch.setattr(ortho_api, "_look_source", slow)
    ui.area("orthos")
    try:
        ui.type_tile("+39+002")
        ui.click("#ot-clear")
        ui.type_tile("+30+003")
        _says(ui, "#ot-list", NO_IMAGES)
    finally:
        go.set()
    ui.idle()
    assert NO_IMAGES in ui.text("#ot-list") and "+39+002" not in ui.text("#ot-list") and ui.text("#or-note").endswith(BLOCKED)


def test_grid_from_zoom_five(ui):
    ui.area("orthos")
    _zoom(ui, 4)
    assert ui.page.locator("path.ot-grid").count() == 0 and ui.page.locator("#ot-map-hint").text_content() == ZOOM
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == []
    _zoom(ui, 5)
    assert ui.page.locator("path.ot-grid").count() > 20 and ui.page.locator("#ot-map-hint").is_hidden()
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == ["+39+003"]


def test_grid_only_in_orthos_and_only_when_shown(ui):
    ui.area("orthos")
    _zoom(ui, 8)
    assert ui.page.locator("path.ot-grid").count() > 0 and "+39+003" in ui.text(".leaflet-marker-pane")
    assert "Ausgewählte Kachel" in ui.text("#map-legend-rows")
    ui.check("#ot-show", False)
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == [] and ui.page.locator("path.ot-grid").count() == 0
    ui.check("#ot-show", True)
    ui.area("landmarks")
    assert ui.page.locator("path.ot-grid").count() == 0 and ui.page.locator("#ot-map-hint").is_hidden()


def test_build_and_import_exactly_one_tile(app, ui):
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    assert app.packs() == []                              # erst erzeugen …
    ui.click("#or-import")                                # der Knopf ist die Bestätigung, es folgt keine Rückfrage
    ui.job_done()
    # … dann importieren: genau eine Ortho-Kachel, dazu ihr Overlay mit Straßen und Wäldern
    assert app.packs() == ["yAirportbuilder_Overlays", "zOrtho4XP_+39+003"]
    pack = app.root / "Custom Scenery" / "zOrtho4XP_+39+003"
    text = _decode((pack / tile_relpath((39, 3))).read_bytes())
    assert "sim/south 39" in text and "sim/west 3" in text
    assert list((pack / "textures").glob("*.dds"))


def test_size_is_the_same_everywhere(ui, monkeypatch):
    """0.14.1 nannte einmal den Platz und einmal den Download, beide ohne Zusatz."""
    real = ortho_api.summary
    monkeypatch.setattr(ortho_api, "summary", lambda *_: real([Cell(16, 16 * i, 0) for i in range(690)]))
    monkeypatch.setattr(ortho_build, "free_mb", lambda _: 100_000)
    texts = ui.ortho_size_texts()
    assert len(texts) == 4 and set(texts) == {"7,7 GB auf der Festplatte, 2,2 GB Download"}


def test_textures_are_prepared_while_the_preview_is_shown(app, ui):
    ui.area("orthos")
    ui.type_tile("+39+003")
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.check("#or-ahead", True)                             # in den Tests sonst aus, damit kein Auftrag schon halb fertig ist
    ui.idle()
    ui.click("#or-plan")
    ui.idle()
    early, run = app.root / "Output" / "Airportbuilder" / "_vorab", app.state.orthos.ahead
    run.thread.join(30)
    assert run.done == run.total > 0 and len(list(early.rglob("*.dds"))) == run.total
    ui.click("#or-build")
    ui.job_done()
    assert not early.exists() and "schon während der Vorschau fertig" in ui.text("#log")


def test_other_choice_ends_the_preparation_and_the_switch_cleans_up(app, ui):
    ui.area("orthos")
    ui.type_tile("+39+003")
    ui.step("scope")
    ui.check("#or-ahead", True)
    ui.click("#or-plan")
    ui.idle()
    run = app.state.orthos.ahead
    ui.step("scope")
    ui.pick("#ot-zl", "15")                                 # der Plan verfällt
    ui.idle()
    assert not run.thread.is_alive()
    ui.check("#or-ahead", False)
    ui.idle()
    assert not (app.root / "Output" / "Airportbuilder" / "_vorab").exists()
    assert app.state.settings["ortho_ahead"] is False


def _two_sources(app, ui, monkeypatch):
    """PNOA und ein nachgebildeter eigener Anbieter, der nur bis ZL15 reicht."""
    monkeypatch.setattr(ortho_rate, "capture_date", lambda *_: "")      # sonst hinge die Farbe vom heutigen Datum ab
    ui.net._hosts["luftbild.example"] = "luftbilder"
    app.state.settings.update(ortho_providers=[{"key": "UEBUNG", "title": "Eigene Quelle", "max_zl": 15,
                                                "url": "https://luftbild.example/{z}/{x}/{y}.jpg"}],
                              ortho_provider_origin="eigene", ortho_sources={"UEBUNG": True})
    ui.open()
    ui.area("orthos")
    ui.type_tile("+39+003")
    ui.step("scope")
    ui.pick("#ot-zl", "16")
    ui.idle()


def _source(ui, key):
    return ui.page.locator(f'#or-sources [data-pick="{key}"]')


def test_new_source_reloads_preview_and_size(app, ui, monkeypatch):
    _two_sources(app, ui, monkeypatch)
    assert "gut" in _source(ui, "PNOA").text_content() and "mittel" in _source(ui, "UEBUNG").text_content()
    assert _source(ui, "").get_attribute("aria-checked") == "true"
    ui.click("#or-plan")
    ui.idle()
    first = ui.page.evaluate("RT.plan.version")
    assert "PNOA" in ui.text("#rt-tiles")
    ui.step("scope")
    _source(ui, "UEBUNG").focus()
    _source(ui, "UEBUNG").press("Enter")                    # mit der Tastatur
    ui.idle()
    assert ui.page.evaluate("RT.plan.version") != first and "Eigene Quelle" in ui.text("#rt-tiles")
    assert "auf der Festplatte" in ui.text("#or-note") and ui.page.locator("#body-scope").is_visible()


def test_star_survives_a_reload_and_is_the_setting(app, ui, monkeypatch):
    _two_sources(app, ui, monkeypatch)
    ui.click('#or-sources [data-star="UEBUNG"]')
    ui.idle()
    assert settings.load_settings()["ortho_source"] == "UEBUNG" and ui.page.locator("#set-source").input_value() == "UEBUNG"
    assert _source(ui, "").get_attribute("aria-checked") == "true"       # der Stern wählt nicht um
    ui.open()
    ui.area("orthos")
    ui.type_tile("+39+003")
    ui.step("scope")
    ui.idle()
    assert ui.page.locator('#or-sources [data-star="UEBUNG"]').get_attribute("aria-pressed") == "true"
    assert _source(ui, "UEBUNG").get_attribute("aria-checked") == "true"
    ui.click('#or-sources [data-star=""]')                  # auch „Automatisch“ lässt sich merken
    ui.idle()
    assert settings.load_settings()["ortho_source"] == ""
    assert ui.page.locator('#or-sources [data-star=""]').get_attribute("aria-pressed") == "true"
