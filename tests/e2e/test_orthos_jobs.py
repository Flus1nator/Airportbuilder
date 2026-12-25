"""Erzeugen: abbrechen und fortsetzen, zu wenig Speicherplatz, Dienst fällt aus, Landmarken der Kachel."""
import time
from types import SimpleNamespace

from airportbuilder import changes, ortho_build, ortho_sources

TILE = "+39+003"
PACK = "zOrtho4XP_+39+003"


def _plan(ui, tile=TILE, zl="14"):
    ui.area("orthos")
    ui.type_tile(tile)
    ui.step("scope")
    ui.pick("#ot-zl", zl)
    ui.click("#or-plan")
    ui.idle()


def _textures(app):
    return sorted(p.name for p in (app.root / "Output" / "Airportbuilder").rglob("*.dds"))


def test_cancel_and_continue(app, ui):
    _plan(ui)
    app.net.hold_imagery()
    ui.click("#or-build")
    ui.page.locator("#rt-cancel").wait_for()
    ui.click("#rt-cancel")
    assert "Wird abgebrochen" in ui.text("#rt-step")
    app.net.release()
    ui.job_done()
    assert "Abgebrochen. Fertige Texturen bleiben erhalten" in ui.text("#or-note")
    assert app.packs() == []
    assert ui.page.locator("#or-import").is_disabled()
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    assert _textures(app)
    ui.click("#or-import")
    ui.job_done()
    assert PACK in app.packs()
    assert len([c for c in app.changes() if "orthos" in c["groups"]]) == 1          # fortgesetzt, nicht doppelt angelegt


def test_changed_detail_level_needs_a_new_check(ui):
    _plan(ui)
    assert "Geprüft:" in ui.text("#or-note")
    ui.step("scope")
    ui.pick("#ot-zl", "16")
    assert "„Prüfen“ zeigt Bildquelle und Datenmenge." in ui.text("#or-note")
    ui.click("#or-plan")
    ui.idle()
    ui.step("scope")
    ui.pick("#ot-area", "all")
    assert "„Prüfen“ zeigt Bildquelle und Datenmenge." in ui.text("#or-note")


def test_not_enough_space_disables_building(app, ui, monkeypatch):
    monkeypatch.setattr(ortho_build, "free_mb", lambda _: 0.001)
    _plan(ui)
    assert "Geprüft: Der Speicherplatz reicht nicht." in ui.text("#or-note")
    assert ui.page.locator("#or-build").is_disabled() and app.packs() == []


def test_space_gone_between_check_and_build_is_told(app, ui, monkeypatch):
    _plan(ui)
    monkeypatch.setattr(ortho_build, "free_mb", lambda _: 0.001)
    ui.expect_error("/api/route/build")
    ui.click("#or-build")
    assert "Zu wenig Speicherplatz" in ui.dialog()
    ui.idle()
    assert changes.all_changes() == [] or not _textures(app)


def test_imagery_service_fails_while_building(app, ui, monkeypatch):
    # Die Pausen zwischen den Wiederholungen (rund 15 Sekunden je Bildkachel) sind hier abgeschaltet
    monkeypatch.setattr(ortho_sources, "time", SimpleNamespace(sleep=lambda _: None, monotonic=time.monotonic))
    _plan(ui)
    app.net.fail("luftbilder", "500")
    ui.click("#or-build")
    ui.job_done()
    assert "Fehler: Luftbilddienst nicht erreichbar" in ui.text("#or-note")
    assert app.packs() == [] and ui.page.locator("#or-import").is_disabled()
    app.net.fail("luftbilder", None)                        # geht wieder: noch einmal prüfen und erzeugen
    ui.click("#or-plan")
    ui.idle()
    ui.click("#or-build")
    ui.job_done()
    ui.click("#or-import")
    ui.job_done()
    assert PACK in app.packs()


def test_existing_landmarks_are_checked_and_offered(ui):
    ui.area("orthos")
    ui.type_tile("+39+002")
    ui.idle()
    ui.step("scope")
    ui.click("#ot-lm")
    ui.idle()
    assert "Landmarken: 3 fehlen." in ui.text("#ot-lm-info")
    ui.click('#ot-lm-info [data-lm="+39+002"]')
    ui.idle()
    assert ui.page.locator("#lm-groups li").count() == 3
    assert "Kachel +39+002: 3 Funde" in ui.text("#step-lm-area")


def test_building_with_landmarks_offers_them_afterwards(app, ui):
    ui.build_with_landmarks("tile")
    assert app.packs() == ["b_Airportbuilder_Landmarken"]           # die Orthos warten noch auf ihren Import
    change = [c for c in app.changes() if "orthos" in c["groups"]]
    assert len(change) == 1 and "landmarks" in change[0]["groups"] and change[0]["groups"]["orthos"]["state"] == "erzeugt"
