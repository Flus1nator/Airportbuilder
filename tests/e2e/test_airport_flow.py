"""Flughafen: öffnen, Steckbrief auf der Karte, fertige Szenerien, erzeugen, importieren, zurücknehmen und schließen."""
import json

from airportbuilder.project import load_project

from ..dsf_fixture import make_pack
from .fakenet import Answer

GATEWAY = {"airport": {"airportName": "Testflugplatz", "recommendedSceneryId": 7, "scenery": [
    {"sceneryId": 7, "Status": "Approved", "dateApproved": "2027-05-01T00:00:00Z", "type": "3D", "userName": "Erika", "artistComments": "neu"}]}}


def click_button(ui, name):
    ui.page.locator("#ask-buttons").get_by_role("button", name=name).click()


def test_an_unknown_airport(ui):
    ui.expect_error(r"Antwort 400 von /api/open")
    ui.area("airport")
    ui.step("airport")
    ui.page.locator("#icao").fill("ZZZZ")
    ui.page.locator("#icao").press("Enter")
    ui.job_done()
    assert "ZZZZ" in ui.dialog()
    assert ui.text("#sub-airport") == "Noch kein Flughafen geöffnet" and ui.page.evaluate("() => S.project") is None


def test_airport_card_on_the_map(ui):
    ui.look_at(39.52, 2.52, 11)
    ui.page.locator(".leaflet-marker-icon").filter(has=ui.page.locator(".ap")).first.click()
    ui.idle()
    card = ui.page.locator(".ap-pop")
    assert "Inselplatz" in card.inner_text() and "09/27" in card.inner_text()
    card.locator("[data-open-ap]").click()
    ui.job_done()
    assert ui.page.evaluate("() => S.project.icao") == "LEXX" and "Inselplatz" in ui.text("#sub-airport")


def test_scenery_search(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url))
    searches = []

    def gateway(url, q, form):
        searches.append(url)
        return Answer(url, json.dumps(GATEWAY).encode(), "application/json")

    monkeypatch.setattr(ui.app.net, "_gateway", gateway)
    ui.open_airport("EDXX")
    ui.step("airport")
    ui.click("#tab-sceneries > summary")
    ui.page.wait_for_function("() => document.querySelector('#scn-list li') !== null")
    assert "Gateway-Szenerie #7" in ui.text("#scn-list") and ui.text("#scn-badge") == "1"
    ui.click("#scn-list [data-open]")
    ui.idle()
    assert opened == ["https://gateway.x-plane.com/scenery/page/EDXX"]
    link = ui.page.locator("#scn-links [data-url]").first
    target = link.get_attribute("data-url")
    link.click()
    ui.idle()
    assert opened[-1] == target
    ui.click("#btn-scn-refresh")
    ui.idle()
    ui.page.wait_for_function("() => document.querySelector('#scn-list li') !== null")
    assert len(searches) == 2
    # Eine Szenerie, die nicht neuer ist, steht unter „Ausgeblendet“
    GATEWAY_OLD = {"airport": {**GATEWAY["airport"], "scenery": [{**GATEWAY["airport"]["scenery"][0], "dateApproved": "2020-01-01T00:00:00Z"}]}}
    monkeypatch.setattr(ui.app.net, "_gateway", lambda url, q, form: Answer(url, json.dumps(GATEWAY_OLD).encode(), "application/json"))
    ui.click("#btn-scn-refresh")
    ui.idle()
    ui.page.locator("#scn-hidden-sum").wait_for()
    assert ui.page.locator("#scn-hidden li").is_hidden()
    ui.click("#scn-hidden-sum")
    assert "Gateway-Szenerie #7" in ui.text("#scn-hidden") and ui.page.locator("#scn-hidden li").is_visible()


def installed(app) -> list[str]:
    return [p for p in app.packs() if "EDXX" in p and p != "Fremd_EDXX"]


def test_build_import_and_take_back(ui):
    ui.open_airport("EDXX")
    before = ui.app.xplane_tree()
    ui.click("#btn-build")
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        click_button(ui, "Schließen")
    ui.idle()
    assert [c.get("icao") for c in ui.app.changes() if c["id"] != "alt"] == ["EDXX"] and ui.app.xplane_tree() == before
    assert "noch nichts geändert" in ui.text("#ap-note")
    ui.step("ap-import")
    ui.click("#btn-ap-import")
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        click_button(ui, "Schließen")
    ui.idle()
    packs = installed(ui.app)
    assert packs and any(packs[0] in line for line in ui.app.ini())
    assert ui.text("#ap-note").startswith("Importiert")
    ui.area("changes")
    ui.click('#ch-list .ch-card:has-text("EDXX") [data-do="delete"]')
    ui.page.locator("#ask[open]").wait_for()
    ui.page.locator("#ask-buttons button").last.click()
    ui.job_done()
    assert not installed(ui.app) and ui.app.xplane_tree() == before


def test_commit_at_the_last_step(ui):
    ui.open_airport("EDXX")
    ui.step("ap-import")
    assert "Keine gemerkten Gebäude" in ui.text("#ap-set")
    ui.check("#ap-to-lib", False)
    ui.check("#ap-to-xp", False)
    assert ui.page.locator("#ap-commit").is_disabled()
    ui.check("#ap-to-xp")
    ui.click("#ap-commit")
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        click_button(ui, "Schließen")
    ui.job_done()
    assert installed(ui.app)
    assert ui.text("#step-ap-import .step-sub") == "Übernommen"


def test_the_base_pack_is_changed_and_restored(ui):
    make_pack(ui.app.root)
    pack = ui.app.root / "Custom Scenery" / "Fremd_EDXX"
    files = lambda: {p.relative_to(pack).as_posix(): p.read_bytes() for p in pack.rglob("*") if p.is_file() and "airportbuilder" not in p.name.lower()}
    original = files()
    ui.open_airport("EDXX")
    ui.step("airport")
    ui.click("#base-3d")
    ui.wait3d()
    ui.click("#v-all-alt")
    ui.wait3d()
    ui.click("#v-close")
    ui.click("#btn-build")
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        click_button(ui, "Schließen")
    ui.step("ap-import")
    ui.click("#btn-ap-import")
    ui.job_done()
    if ui.page.locator("#ask[open]").count():
        click_button(ui, "Schließen")
    ui.idle()
    assert files() != original
    ui.open_airport("EDXX")
    ui.step("airport")
    ui.page.locator("#base-restore").wait_for()
    ui.accept_next()
    ui.click("#base-restore")
    ui.job_done()
    assert "Originalzustand" in ui.dialog()
    assert files() == original


def test_leaving_the_area_asks_about_unsaved_changes(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.change("#be-name", "Neu benannt")
    ui.click('header [data-area="orthos"]')
    ui.page.locator("#ask[open]").wait_for()
    ui.answer("Abbrechen")
    ui.idle()
    assert ui.page.evaluate("() => S.project?.icao") == "EDXX" and ui.page.locator("#area-airport").is_visible()
    ui.click('header [data-area="orthos"]')
    ui.answer("Speichern und schließen")
    ui.idle()
    assert ui.page.evaluate("() => S.project") is None and ui.page.locator("#area-orthos").is_visible()
    assert "Neu benannt" in [b.name for b in load_project("EDXX").buildings]
    ui.area("airport")
    assert ui.page.locator("#b-list li").count() == 0 and ui.page.locator("#btn-build").is_disabled()
