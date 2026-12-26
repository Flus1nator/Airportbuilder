"""Flugroute: Start und Ziel, Einzeichnen, Punkte ändern, Dateien, SimBrief, Export. Geprüft wird die Route und was entsteht."""
from __future__ import annotations

import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from airportbuilder import settings

from .ui_region import GPX
from .world import AIRPORT

LEXX = (39.52, 2.517)


def coords(ui) -> list[tuple[float, float]]:
    return [(round(p["lat"], 2), round(p["lon"], 2)) for p in ui.route()["points"]]


def find(ui, start: str, end: str) -> None:
    ui.route_step("plan")
    ui.page.locator("#rt-from").fill(start)
    ui.page.locator("#rt-to").fill(end)
    ui.click('#rt-find button[type="submit"]')
    ui.idle()


def open_file(ui, name: str, text: str) -> None:
    ui.route_step("plan")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#rt-open")
    chooser.value.set_files({"name": name, "mimeType": "text/plain", "buffer": text.encode()})
    ui.idle()


def navigation_data(app) -> None:
    """Luftstraße W1 zwischen EDXX und EDYY über zwei Punkte."""
    d = app.root / "Resources" / "default data"
    d.mkdir(parents=True)
    head = "I\n1100 Version - data cycle 2612, build 1\n\n"
    (d / "earth_fix.dat").write_text(head + " 50.900000   7.400000  AAAAA ENRT ED 1\n 50.960000   7.700000  BBBBB ENRT ED 1\n99\n")
    (d / "earth_nav.dat").write_text(head + "99\n")
    (d / "earth_awy.dat").write_text(head + "AAAAA ED 11 BBBBB ED 11 N 1 50 450 W1\n99\n")


def more_airfields(app) -> None:
    """Zwei weitere Plätze auf der Insel, damit drei zur Wahl stehen."""
    apt = app.root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    extra = "".join(AIRPORT.rpartition("99\n")[0].replace("LEXX", icao).replace("39.52", lat).replace("Inselplatz", name)
                    for icao, lat, name in (("LEXY", "39.60", "Nordwiese"), ("LEXZ", "39.70", "Ferngras")))
    head = apt.read_text(encoding="utf-8").rpartition("99\n")[0]
    apt.write_text(head + extra + "99\n", encoding="utf-8")


def test_start_and_destination(ui, app):
    find(ui, "edxx", "EDYY")
    assert ui.names() == ["EDXX", "EDYY"] and ui.text("#rt-title") == ui.route()["name"] != ""
    assert ui.text("#rt-length").endswith(" NM") and "Von EDXX nach EDYY" in ui.text("#rt-info")
    assert "Direkte Strecke" in ui.text("#rt-info")
    ui.page.locator("#rt-alt").fill("7500")
    ui.page.locator("#rt-alt").press("Tab")
    assert "7.500 ft" in ui.text("#step-route-plan .step-sub")

    for start, end, said in (("EDXX", "ZZZZ", "kennt deine X-Plane-Installation nicht"), ("EDXX", "EDXX", "derselbe Platz"),
                             ("", "EDYY", "als ICAO-Code eingeben")):
        ui.expect_error(said)
        find(ui, start, end)
        assert said in ui.dialog() and ui.names() == ["EDXX", "EDYY"]

    ui.click('#body-route-plan [data-rules="ifr"]')
    assert ui.page.locator('[data-rules="ifr"]').get_attribute("aria-pressed") == "true"
    ui.expect_error("earth_fix.dat")
    find(ui, "EDXX", "EDYY")
    assert "Ohne sie lassen sich keine Luftstraßen planen" in ui.dialog()
    navigation_data(app)
    find(ui, "EDXX", "EDYY")
    assert ui.names() == ["EDXX", "AAAAA", "BBBBB", "EDYY"] and "Zyklus 2612" in ui.text("#rt-info")
    ui.click('#body-route-plan [data-rules="vfr"]')
    assert "VFR" in ui.text("#step-route-plan .step-sub")


def test_draw(ui):
    ui.route_step("plan")
    ui.click("#rt-draw")
    assert ui.text("#rt-draw") == "Fertig"
    ui.view()
    ui.click_map(39.48, 2.46)
    ui.page.keyboard.press("Escape")                        # abgebrochen: keine Route
    assert ui.route() is None and ui.text("#rt-draw") == "Einzeichnen"

    ui.click("#rt-draw")
    ui.click_map(39.48, 2.46)
    ui.click_map(39.46, 2.50)
    ui.click("#rt-draw")                                    # „Fertig“
    ui.idle()
    assert coords(ui) == [(39.48, 2.46), (39.46, 2.5)] and ui.points().count() == 2

    ui.click("#rt-draw")
    ui.click_map(39.48, 2.46)
    ui.click_map(39.46, 2.50)
    ui.page.mouse.dblclick(*ui.pixel(*LEXX))                # nahe am Flugplatz: rastet ein
    ui.idle()
    assert ui.names() == ["", "", "LEXX"] and ui.route()["points"][-1]["airport"]

    ui.click("#rt-draw")
    for at in ((39.48, 2.46), (39.46, 2.50), (39.48, 2.54)):
        ui.click_map(*at)
    ui.page.locator(".rt-dot.first").click()                # erster Punkt schließt den Rundkurs
    ui.idle()
    assert coords(ui)[0] == coords(ui)[-1] and len(coords(ui)) == 4 and "Rundkurs" in ui.text("#rt-info")

    ui.click("#rt-draw")
    ui.click_map(39.48, 2.46)
    ui.click_map(39.46, 2.50)
    ui.page.keyboard.press("Enter")
    ui.idle()
    assert len(coords(ui)) == 2


def test_airfields_by_right_click(ui, app):
    more_airfields(app)
    ui.route_step("plan")
    ui.click("#rt-draw")
    ui.view()
    ui.click_map(39.48, 2.46)
    ui.click_map(39.46, 2.50)
    ui.points().nth(1).click(button="right")                # beim Zeichnen beendet die Wahl die Route
    ui.idle()
    offered = ui.page.locator(".rt-pop .rt-ap b").all_text_contents()
    assert offered == ["LEXX", "LEXY", "LEXZ"]
    ui.click('.rt-pop [data-k="0"]')
    ui.idle()
    assert ui.names() == ["", "", "LEXX"]

    ui.points().nth(0).click(button="right")                # danach: die Route endet dort
    ui.idle()
    ui.click('.rt-pop [data-k="1"]')
    ui.idle()
    assert ui.names() == ["", "LEXY"]


def test_change_points(ui):
    ui.route_step("plan")
    ui.click("#rt-draw")
    ui.view()
    for at in ((39.48, 2.44), (39.46, 2.50), (39.49, 2.56)):
        ui.click_map(*at)
    ui.page.keyboard.press("Enter")
    ui.idle()
    start = coords(ui)
    assert ui.page.locator("#rt-undo").is_disabled()

    ui.drag_mark(ui.points().nth(1), 39.50, 2.50)                # verschieben
    moved = coords(ui)
    assert moved == [start[0], (39.5, 2.5), start[2]]
    ui.page.locator(".rt-dot.mid").first.click()            # einfügen durch Klick
    ui.idle()
    assert len(coords(ui)) == 4
    ui.drag_mark(ui.page.locator(".rt-dot.mid").last, 39.47, 2.55)   # einfügen durch Ziehen
    assert len(coords(ui)) == 5 and (39.47, 2.55) in coords(ui)
    ui.click("#rt-undo")
    ui.click("#rt-undo")
    ui.idle()
    assert coords(ui) == moved

    popup = lambda what: ui.page.locator(f'.rt-pop [data-a="{what}"]').last      # noqa: E731  (das alte Fenster blendet noch aus)
    ui.points().nth(1).click()
    popup("del").click()
    ui.idle()
    assert coords(ui) == [start[0], start[2]]
    ui.points().nth(0).click()
    assert popup("del").is_disabled(), "zwei Punkte braucht die Route"
    popup("ap").click()                                     # „Zielflugplatz …“
    ui.idle()
    ui.click('.rt-pop [data-k="0"]')
    ui.idle()
    assert ui.names() == ["", "LEXX"]
    ui.click("#rt-clear")
    assert ui.route() is None and ui.points().count() == 0 and ui.text("#sub-route") == "Noch keine Route"
    assert not ui.page.locator("#rt-edit").is_visible()


def test_round_trip_keeps_its_ends(ui):
    ui.route_step("plan")
    ui.click("#rt-draw")
    ui.view()
    for at in ((39.48, 2.44), (39.46, 2.50), (39.49, 2.56)):
        ui.click_map(*at)
    ui.page.locator(".rt-dot.first").click()
    ui.idle()
    ui.drag_mark(ui.points().nth(0), 39.50, 2.46)
    assert coords(ui)[0] == coords(ui)[-1] == (39.5, 2.46)
    ui.points().nth(0).click()
    ui.click('.rt-pop [data-a="del"]')
    ui.idle()
    assert coords(ui)[0] == coords(ui)[-1] == (39.46, 2.5) and len(coords(ui)) == 3


def test_optimize(ui, app):
    gpx = GPX.replace("</rte>", '<rtept lat="39.49" lon="2.48"><name>MITTE</name></rtept><rtept lat="39.54" lon="2.56"><name>ENDE</name></rtept></rte>')
    open_file(ui, "zickzack.gpx", gpx)                      # WEST, OST, MITTE, ENDE
    ui.click("#rt-opt")
    ui.idle()
    assert ui.names() == ["WEST", "MITTE", "OST", "ENDE"]
    assert "NM kürzer" in ui.text("#rt-info") and "Vorher" in ui.text("#rt-info")
    ui.click("#rt-opt")
    ui.idle()
    assert "schon die kürzeste" in ui.text("#rt-info")
    ui.click("#rt-undo")
    assert ui.names() == ["WEST", "OST", "MITTE", "ENDE"]

    navigation_data(app)                                    # IFR: über Luftstraßen
    find(ui, "EDXX", "EDYY")
    ui.click('#body-route-plan [data-rules="ifr"]')
    ui.click("#rt-opt")
    ui.idle()
    assert ui.names() == ["EDXX", "AAAAA", "BBBBB", "EDYY"] and "Luftstraßen" in ui.text("#rt-info")


def test_open_file(ui):
    open_file(ui, "uebung.gpx", GPX)
    assert ui.names() == ["WEST", "OST"] and ui.text("#rt-length").endswith(" NM")
    ui.expect_error("uebung|Datei|Route|Wegpunkt|lesen")
    open_file(ui, "leer.gpx", "das ist keine Route")
    assert ui.dialog() and ui.names() == ["WEST", "OST"]


FORMATS = {"fms": "1100 Version", "lnmpln": "<LittleNavmap", "pln": "<SimBase.Document", "fpl": "<flight-plan", "gpx": "<gpx", "kml": "<kml"}


def test_export_in_every_format(ui):
    open_file(ui, "uebung.gpx", GPX)
    name = ui.route()["name"]
    for fmt, mark in FORMATS.items():
        ui.pick("#rt-format", fmt)
        with ui.page.expect_download() as got:
            ui.click("#rt-export")
        assert got.value.suggested_filename == f"{name}.{fmt}"
        text = Path(got.value.path()).read_text(encoding="utf-8")
        assert mark in text and ("39° 31'" if fmt == "pln" else "39.52") in text, fmt
        assert fmt not in ("lnmpln", "gpx", "kml") or "OST" in text, fmt           # die anderen kennen freie Punkte nur mit Koordinaten
    ui.idle()


def test_export_into_a_folder(ui, app, tmp_path):
    """Im eigenen Fenster fragt das Programm nach dem Ordner und überschreibt nie."""
    out = tmp_path / "Export"
    out.mkdir()
    open_file(ui, "uebung.gpx", GPX)
    name = ui.route()["name"]
    app.state.pick_folder = lambda start: ""                # abgebrochen
    ui.click("#rt-export")
    ui.idle()
    assert list(out.iterdir()) == [] and ui.downloads == []
    app.state.pick_folder = lambda start: str(out)
    ui.click("#rt-export")
    ui.idle()
    first = (out / f"{name}.fms").read_bytes()
    ui.click("#rt-export")
    ui.idle()
    assert sorted(p.name for p in out.iterdir()) == [f"{name}.fms", f"{name}_2.fms"] and (out / f"{name}.fms").read_bytes() == first
    assert "Route gespeichert" in ui.text("#log") and settings.load_settings()["export_dir"] == str(out)


def test_load_into_the_fms(ui, app):
    open_file(ui, "uebung.gpx", GPX)
    ui.save_to_fms()
    file, = (app.root / "Output" / "FMS plans").glob("*.fms")
    assert "39.480000 2.470000" in file.read_text() and app.changes()[0]["title"].startswith(f"Flugplan {file.stem}")
    assert ui.route()["name"] != file.stem, "der nächste Flugplan bekommt einen neuen Namen"


def test_simbrief(ui, app, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url))
    ui.route_step("plan")
    ui.click("#rt-sb")
    ui.page.locator("#rt-sb-user").fill("!")
    ui.expect_error("Benutzernamen oder die Pilot-ID")
    ui.click("#rt-sb-load")
    ui.idle()
    assert "Pilot-ID" in ui.dialog() and ui.route() is None
    ui.page.locator("#rt-sb-user").fill("Uebung")
    ui.click("#rt-sb-load")
    ui.idle()
    assert ui.names() == ["EDXX", "MITTE", "EDYY"] and ui.page.locator("#rt-alt").input_value() == "15000"
    assert ui.page.locator('[data-rules="ifr"]').get_attribute("aria-pressed") == "true"
    assert settings.load_settings()["simbrief_user"] == "Uebung"

    ui.click("#rt-sb-plan")
    ui.idle()
    query = parse_qs(urlsplit(opened[-1]).query)
    assert query == {"orig": ["EDXX"], "dest": ["EDYY"], "fl": ["15000"], "route": ["DCT MITTE"]}

    ui.click("#rt-sb")
    assert not ui.page.locator("#rt-sb-box").is_visible()


def test_simbrief_name_is_remembered(ui, app):
    app.state.settings["simbrief_user"] = "Uebung"
    ui.open()
    ui.route_step("plan")
    ui.click("#rt-sb")
    assert ui.page.locator("#rt-sb-user").input_value() == "Uebung"


def test_orthos_around_an_airport(ui):
    ui.open_airport("LEXX")
    ui.step("surroundings")
    ui.click("#btn-airport-ortho")
    ui.idle()
    assert ui.text("#rt-title") == "Umgebung LEXX" and "5 km" in ui.text("#rt-info")
    assert ui.page.evaluate("S.project.icao") == "LEXX" and not ui.page.locator("#rt-edit").is_visible()
    ui.step("route-quality")
    assert not ui.page.locator("#rt-width").is_visible()


def test_steps(ui):
    ui.route_step("plan")
    ui.click("#body-route-plan [data-go]")                  # „Weiter zu Qualität und Umfang“
    ui.idle()
    assert ui.page.locator("#body-route-quality").is_visible()
    for step in ("plan", "quality", "result"):
        ui.click(f"#step-route-{step} .step-head")
        ui.idle()
        assert ui.page.locator(f"#body-route-{step}").is_visible()
        done = ui.page.locator(f"#step-route-{step} .step-no")
        before = done.get_attribute("aria-pressed")
        ui.click(f"#step-route-{step} .step-no")
        assert done.get_attribute("aria-pressed") != before


def test_airfields_on_the_map_become_points(ui, app):
    more_airfields(app)
    ui.open()                                               # die Karte liest die Plätze neu
    ui.route_step("plan")
    ui.click("#rt-draw")
    ui.view(39.6, 2.515, 10)
    marks = ui.page.locator(".leaflet-marker-icon:has(.ap)")
    marks.first.wait_for()
    by_height = sorted(range(marks.count()), key=lambda i: -marks.nth(i).bounding_box()["y"])     # von Süden nach Norden
    assert len(by_height) == 3
    for i in (*by_height, by_height[0]):                    # noch einmal der erste: Rundkurs, fertig
        box = marks.nth(i).bounding_box()
        ui.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.idle()
    assert ui.names() == ["LEXX", "LEXY", "LEXZ", "LEXX"] and ui.text("#rt-draw") == "Einzeichnen"


def _popup(ui, mark, end: str) -> None:
    """Steckbrief eines Flughafens auf der Karte öffnen und „from“ oder „to“ wählen."""
    box = mark.bounding_box()
    ui.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.idle()
    ui.page.locator(f'.ap-pop [data-end="{end}"]').last.click()
    ui.page.locator(".leaflet-popup").wait_for(state="detached")     # beim Ausblenden läge er noch über den nächsten Marken
    ui.idle()


def _marks(ui):
    """Die Flugplätze auf der Karte, von Süden nach Norden."""
    ui.view(39.6, 2.515, 10)
    marks = ui.page.locator(".leaflet-marker-icon:has(.ap)")
    marks.first.wait_for()
    order = sorted(range(marks.count()), key=lambda i: -marks.nth(i).bounding_box()["y"])
    return [marks.nth(i) for i in order]


def test_popup_fills_start_and_destination(ui, app):
    more_airfields(app)
    ui.open()
    south, middle, _ = _marks(ui)
    _popup(ui, south, "from")
    assert ui.page.locator("#rt-from").input_value() == "LEXX" and ui.route() is None
    assert ui.page.evaluate("NAV.area") == "airport"       # erst beim zweiten Klick wird gewechselt
    _popup(ui, middle, "to")
    assert ui.page.evaluate("NAV.area") == "route" and ui.names() == ["LEXX", "LEXY"] and ui.points().count() == 2


def test_popup_passes_the_identifier_without_icao(ui, app):
    apt = app.root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    extra = AIRPORT.rpartition("99\n")[0].replace("1302 icao_code LEXX\n", "").replace("LEXX", "XAB1").replace("39.52", "39.60")
    apt.write_text(apt.read_text(encoding="utf-8").rpartition("99\n")[0] + extra + "99\n", encoding="utf-8")
    ui.open()
    _, north = _marks(ui)
    _popup(ui, north, "to")
    assert ui.page.locator("#rt-to").input_value() == "XAB1"
