"""Funde: suchen, ansehen, Höhe ändern, selbst wählen und wieder entfernen, verwerfen, übernehmen."""
import json

from airportbuilder import landmarks, userlib

from .ui_landmarks import HOUSE, HOUSE_AT, TOWERS

PACK = "b_Airportbuilder_Landmarken"


def _guess_heights(app):
    """Der zweite Leuchtturm ohne Höhenangabe: seine Höhe ist geschätzt und lässt sich ändern."""
    plain = app.net._overpass

    def overpass(url, q, form):
        d = plain(url, q, form)
        for e in d.get("elements", []):
            if e.get("id") == 102:
                e["tags"] = {k: v for k, v in e["tags"].items() if k != "height"}
        return d

    app.net._overpass = overpass


def _check(ui, name):
    ui.page.get_by_role("checkbox", name=name, exact=True).check()


def test_category_buttons_decide_what_is_searched(app, ui):
    ui.fake_sites()
    ui.area("landmarks")
    ui.step("lm-area")
    assert not ui.page.locator("#lm-cats").is_visible()                 # der Filter ist eingeklappt
    assert ui.text("#lm-filter-n") == "8 von 8"
    ui.open_filter()
    for cat in ("lock", "sights", "stadium", "industry", "harbour", "attraction", "church", "heliport"):
        ui.click(f'#lm-cats [data-cat="{cat}"]')
    assert ui.page.locator("#lm-scan").is_disabled()                    # ohne Kategorie keine Suche
    assert ui.text("#lm-filter-n") == "0 von 8"
    ui.scan_frame("sights")
    assert set(ui.found()) == set(TOWERS)
    assert "Bereich auf der Karte: 3 Funde" in ui.text("#step-lm-area")
    ui.page.reload()
    ui.idle()
    ui.area("landmarks")
    on = [c.get_attribute("data-cat") for c in ui.page.locator('#lm-cats [aria-pressed="true"]').all()]
    assert on == ["sights"]                                             # die Auswahl ist gemerkt


def test_area_too_large_is_not_searched(ui):
    ui.area("landmarks")
    ui.step("lm-area")
    ui._view(39.5, 2.5, 4)
    assert ui.page.locator("#lm-scan").is_disabled()
    assert "höchstens 650 km" in ui.text("#lm-where")


def test_outage_is_told_and_nothing_is_listed(app, ui):
    app.net.fail("overpass", "500")
    app.net.fail("wikidata", "500")
    ui.expect_error("/api/landmarks_scan")
    ui.scan_frame("lock")
    assert "OpenStreetMap antwortet gerade nicht" in ui.dialog()
    assert ui.found() == []


def test_group_box_and_show_on_map(ui):
    ui.scan_frame("sights")
    ui.step("lm-pick")
    ui.check('#lm-groups [data-group="sights"]')
    assert ui.page.locator("#lm-groups .lm-on:checked").count() == 3 and ui.text("#lm-check") == "Auswahl prüfen (3)"
    ui.check('#lm-groups [data-group="sights"]', False)
    assert ui.page.locator("#lm-check").is_disabled()
    ui.click('#lm-groups .lm-go:has-text("Leuchtturm Ost")')
    ui.page.wait_for_function("() => Math.abs(map.getCenter().lat - 39.50) < .001 && Math.abs(map.getCenter().lng - 2.53) < .001 && map.getZoom() >= 16")
    ui.click("#lm-groups summary span.grow")                            # zuklappen bleibt beim Neuzeichnen
    ui.check('#lm-groups [data-group="sights"]')
    assert not ui.page.locator("#lm-groups li").first.is_visible()


def test_estimated_height_is_changed_and_built(app, ui):
    _guess_heights(app)
    ui.scan_frame("sights")
    ui.step("lm-pick")
    box = ui.page.locator('#lm-groups li:has-text("Leuchtturm Süd") input[type="number"]')
    box.fill("42")
    box.press("Tab")
    ui.idle()
    assert box.input_value() == "42"
    ui.build_found("Leuchtturm Süd")
    assert "42 m hoch" in ui.text("#lm-made")


def test_impossible_height_is_refused_and_the_old_one_shown(app, ui):
    _guess_heights(app)
    ui.scan_frame("sights")
    ui.step("lm-pick")
    box = ui.page.locator('#lm-groups li:has-text("Leuchtturm Süd") input[type="number"]')
    old = box.input_value()
    ui.expect_error("/api/landmarks_height")
    box.fill("900")
    box.press("Tab")
    assert "zwischen 5 und 400" in ui.dialog()
    ui.idle()
    assert box.input_value() == old


def test_own_building_is_added_from_the_map_and_removed_again(app, ui):
    ui.fake_sites()
    ui.area("landmarks")
    ui.step("lm-area")
    ui._view(*HOUSE_AT, 16)
    ui.click("#lm-add")
    assert ui.text("#lm-add") == "Abbrechen"
    ui.click("#lm-add")                                                 # doch nicht
    ui.click_map(*HOUSE_AT)
    assert ui.page.locator("#lm-found").is_hidden()
    ui.click("#lm-add")
    ui.click_map(*HOUSE_AT)
    ui.page.locator("#lm-found li[data-osm]").wait_for()
    assert HOUSE in ui.text("#lm-found-list") and "24 m" in ui.text("#lm-found-list")
    ui.click("#lm-found-close")
    assert ui.page.locator("#lm-found").is_hidden()
    ui.click("#lm-add")
    ui.click_map(*HOUSE_AT)
    ui.accept_next("Mein Turm")
    ui.click("#lm-found-list li[data-osm] button")
    ui.idle()
    assert "Name der Landmarke:" in ui.dialog()
    assert ui.found() == ["Mein Turm"] and ui.page.locator("#lm-groups .lm-on").is_checked()
    assert [e["name"] for e in landmarks.load_state()["custom"]] == ["Mein Turm"]
    ui.click("#lm-groups .lm-del")
    ui.idle()
    assert ui.found() == [] and landmarks.load_state()["custom"] == []


def test_cancelled_name_adds_nothing(ui):
    ui.fake_sites()
    ui.area("landmarks")
    ui.step("lm-area")
    ui._view(*HOUSE_AT, 16)
    ui.click("#lm-add")
    ui.click_map(*HOUSE_AT)
    ui.click("#lm-found-list li[data-osm] button")                      # prompt wird abgelehnt
    ui.idle()
    ui.dialog()
    assert ui.found() == [] and landmarks.load_state()["custom"] == []


def test_place_without_a_building_says_so(ui):
    ui.fake_sites()
    ui.area("landmarks")
    ui.step("lm-area")
    ui._view(39.6, 2.6, 16)
    ui.click("#lm-add")
    ui.click_map(39.6, 2.6)
    assert "Hier kennt OpenStreetMap kein Gebäude." in ui.text("#lm-found-list")


def test_found_but_unticked_is_not_built(ui):
    ui.scan_frame("sights")
    ui.step("lm-pick")
    _check(ui, "Leuchtturm Nord")
    _check(ui, "Leuchtturm Ost")
    ui.click("#lm-check")
    ui.idle()
    ui.page.get_by_role("checkbox", name="Leuchtturm Ost", exact=True).last.uncheck()
    assert ui.text("#lm-build") == "Ausgewählte erzeugen lokal (1)"
    ui.click("#lm-build")
    ui.page.locator("#lm-made li[data-id]").first.wait_for()
    ui.idle()
    assert ui.made() == 1 and "Leuchtturm Nord" in ui.text("#lm-made")


def test_one_landmark_is_discarded_after_a_question(app, ui):
    ui.make_landmarks(2)
    ui.step("lm-view")
    ui.click('#lm-made [aria-label="Leuchtturm Nord verwerfen"]')        # abgelehnt
    ui.idle()
    assert "„Leuchtturm Nord“ verwerfen?" in ui.dialog() and ui.made() == 2
    ui.accept_next()
    ui.click('#lm-made [aria-label="Leuchtturm Nord verwerfen"]')
    ui.idle()
    ui.dialog()
    assert ui.made() == 1 and "Leuchtturm Süd" in ui.text("#lm-made")
    ui.page.reload()
    ui.idle()
    ui.area("landmarks")
    ui.step("lm-view")
    assert ui.made() == 1


def test_only_to_the_library(app, ui):
    ui.make_landmarks(2)
    ui.click('#body-lm-view [data-go="lm-import"]')
    ui.idle()
    ui.check("#lm-to-xp", False)
    ui.check('#lm-set li:has-text("Leuchtturm Süd") .lm-keep', False)
    ui.click("#lm-commit")
    ui.page.locator("#lm-note", has_text="In der Bibliothek gespeichert.").wait_for()
    ui.idle()
    assert app.packs() == [] and "In X-Plane" not in ui.text("#lm-note")
    entries = [json.loads((userlib.default_dir() / p).read_text("utf-8")) for p in app.library() if p.endswith(".json")]
    assert [e["name"] for e in entries if "name" in e] == ["Leuchtturm Nord"]


def test_only_to_xplane(app, ui):
    ui.make_landmarks(1)
    ui.step("lm-import")
    ui.check("#lm-to-lib", False)
    ui.check("#lm-to-xp", False)
    assert ui.page.locator("#lm-commit").is_disabled()                  # ohne Ziel nichts zu tun
    ui.check("#lm-to-xp")
    ui.click("#lm-commit")
    ui.page.locator("#lm-note", has_text="In X-Plane importiert").wait_for()
    ui.job_done()
    assert app.packs() == [PACK] and f"SCENERY_PACK Custom Scenery/{PACK}/" in app.ini()
    assert app.library() == []
    ui.scan_frame("sights")                                             # danach gilt der Turm als vorhanden
    assert "in X-Plane" in ui.text('#lm-groups li:has-text("Leuchtturm Nord")')


def test_every_ticked_find_is_checked_even_more_than_eighty(app, ui):
    plain = app.net._overpass
    spot = lambda i: (39.46 + (i // 10) * .01, 2.44 + (i % 10) * .012)                      # noqa: E731
    towers = [{"type": "node", "id": 5000 + i, "lat": spot(i)[0], "lon": spot(i)[1],
               "tags": {"man_made": "lighthouse", "name": f"Turm {i}", "height": "20"}} for i in range(60)]
    works = [{"type": "way", "id": 7000 + i, "tags": {"man_made": "works", "name": f"Werk {i}"},
              "bounds": {"minlat": spot(i)[0] + .004, "maxlat": spot(i)[0] + .006, "minlon": spot(i)[1], "maxlon": spot(i)[1] + .003}} for i in range(25)]

    def overpass(url, q, form):
        query = form["data"][0]
        if "out tags bb 3000" in query:
            return {"elements": works}
        return {"elements": towers} if "lighthouse" in query else plain(url, q, form)

    app.net._overpass = overpass
    ui.scan_frame("sights", "industry")
    ui.step("lm-pick")
    ui.check('#lm-groups [data-group="sights"]')
    ui.check('#lm-groups [data-group="industry"]')
    assert ui.text("#lm-check") == "Auswahl prüfen (85)"
    ui.click("#lm-check")
    ui.idle()
    assert ui.page.locator("#lm-can li").count() == 85


def test_own_building_is_built_and_opens_in_the_builder(app, ui):
    ui.fake_sites()
    ui.area("landmarks")
    ui.step("lm-area")
    ui._view(*HOUSE_AT, 16)
    ui.click("#lm-add")
    ui.click_map(*HOUSE_AT)
    ui.accept_next()                                                    # vorgeschlagenen Namen behalten
    ui.click("#lm-found-list li[data-osm] button")
    ui.idle()
    ui.dialog()
    assert ui.found() == [HOUSE]
    ui.click("#lm-check")
    ui.idle()
    ui.click("#lm-build")
    ui.page.locator("#lm-made li[data-id]").first.wait_for()
    ui.idle()
    assert "Vorlage" in ui.text("#lm-made") and "24 m hoch" in ui.text("#lm-made")
    ui.edit_landmark(0)
    ui.step("lm-view")
    assert "Eigenes Modell" in ui.text("#lm-made") and "gemerkt" in ui.text("#lm-made")


def test_selection_from_before_gets_the_new_categories_once(ui):
    ui.page.evaluate("(v) => { localStorage.setItem('ab-lm-cats', v); localStorage.removeItem('ab-lm-cats-neu'); }", json.dumps(["lock"]))
    ui.page.reload()
    ui.idle()
    ui.area("landmarks")
    ui.step("lm-area")
    ui.open_filter()
    on = lambda: {c.get_attribute("data-cat") for c in ui.page.locator('#lm-cats [aria-pressed="true"]').all()}       # noqa: E731
    assert on() == {"lock", "attraction", "church", "heliport"}
    ui.click('#lm-cats [data-cat="church"]')
    ui.page.reload()
    ui.idle()
    ui.area("landmarks")
    ui.step("lm-area")
    ui.open_filter()
    assert on() == {"lock", "attraction", "heliport"}                   # danach gilt die eigene Wahl


def test_check_shows_ready_made_sceneries_per_landmark(app, ui):
    page = ('<div data-product-grid-item="1"><h3 data-product-card-name><a href="https://secure.simmarket.com/nord.phtml">Leuchtturm Nord X-Plane 12</a></h3>'
            '<span data-product-simulator-chip>X-Plane 12</span></div>')
    plain = app.net._simmarket
    app.net._simmarket = lambda url, q, form: _answer(plain(url, q, form), url, page)
    ui.scan_frame("sights")
    ui.step("lm-pick")
    _check(ui, "Leuchtturm Nord")
    _check(ui, "Leuchtturm Ost")
    ui.click("#lm-check")
    ui.idle()
    ui.page.locator('#lm-can li:has-text("Leuchtturm Ost")', has_text="keine fertige Szenerie gefunden").wait_for()
    assert "1 gefunden" in ui.page.locator('#lm-can li:has-text("Leuchtturm Nord")').inner_text()
    assert "Weiter suchen nach" in ui.text("#lm-can") and "flightsim.to" in ui.text("#lm-can")
    assert ui.page.locator("#lm-claude").is_enabled() and ui.text("#lm-claude") == "Ausgewählte erzeugen Claude (2)"
    assert ui.text("#lm-build") == "Ausgewählte erzeugen lokal (2)"


def _answer(answer, url, html):
    return type(answer)(url, f"<html><body>{html}</body></html>".encode(), "text/html")


def test_photo_source_without_key_says_so_and_holds_nothing_up(app, ui):
    ui.area("settings")
    ui.click("#setg-photos > summary")
    ui.page.locator("#set-key-mapillary-status", has_text="Schlüssel fehlt").wait_for()
    ui.check("#set-photo-mapillary")
    ui.idle()
    d = ui.page.evaluate("() => api('/api/photo_search', {query: 'Tower', lat: 39.5, lon: 2.5})")
    assert d["photos"] and any("Mapillary: Schlüssel fehlt" in e for e in d["errors"])


def test_late_answer_keeps_a_photo_source_just_ticked(ui):
    """Das Aufklappen fragt den Stand ab. Kommt die Antwort erst nach dem Klick, darf sie ihn nicht zurücksetzen."""
    ui.area("settings")
    held = []
    ui.page.route("**/api/photo_key", lambda r: held.append(r))
    ui.click("#setg-photos > summary")
    ui.page.wait_for_function("() => document.getElementById('setg-photos').open")
    for _ in range(600):                        # höchstens 600 Bilder, damit ein Fehler nicht hängen bleibt
        if held:
            break
        ui.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
    answer = held[0].fetch()                    # Stand von vor dem Klick
    ui.check("#set-photo-mapillary")
    with ui.page.expect_response("**/api/photo_key"):
        held[0].fulfill(response=answer)
    ui.page.unroute("**/api/photo_key")
    ui.idle()
    assert ui.page.locator("#set-photo-mapillary").is_checked()


def test_links_to_sceneries_open_in_the_system_browser(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a: opened.append(url) or True)
    ui.scan_frame("sights")
    ui.step("lm-pick")
    _check(ui, "Leuchtturm Nord")
    ui.click("#lm-check")
    ui.idle()
    ui.page.locator("#lm-can .lm-more-links a").first.click()
    ui.idle()
    assert len(opened) == 1 and opened[0].startswith("https://")
