"""„Änderungen“: importieren, zurücknehmen, Backup, löschen, umbenennen, Archiv. Geprüft wird, was danach auf der Platte liegt."""
from __future__ import annotations

from pathlib import Path

import pytest

from airportbuilder import changes, settings

ORTHOS, OVERLAYS = "Orthos", "Overlays (Straßen, Wälder, Autogen)"
PLAN = "Flugplan"
FMS = "Output/FMS plans"


OLD = "Vor Version 0.11.0 erzeugt"                      # das Übungspaket „Insel Vorrat“ stammt von früher


def own(ui) -> list[str]:
    return [t for t in ui.cards() if t != OLD]


def plans(app) -> list[str]:
    return sorted(p.name for p in (app.root / FMS).glob("*.fms"))


def log(app, change: str) -> dict:
    return changes.load(change)


def use_backup(ui, app, tmp_path) -> Path:
    folder = tmp_path / "Sicherung"
    app.state.settings["backup_dir"] = str(folder)
    settings.save_settings(app.state.settings)
    return folder


def names(folder: Path) -> set[str]:
    return {p.name for p in folder.rglob("*")} if folder.is_dir() else set()


@pytest.mark.timeout(300)
def test_import_backup_and_delete_by_group(ui, app, tmp_path):
    backup = use_backup(ui, app, tmp_path)
    before = app.xplane_tree()
    cid = ui.build_route()
    ui.area("changes")
    assert ui.states(cid) == {ORTHOS: "erzeugt", OVERLAYS: "erzeugt", PLAN: "erzeugt"} and app.packs() == []
    assert ui.text("#ch-badge") == "1"

    ui.choose(cid, overlays=False, flightplan=False)        # nur die Orthos
    ui.do(cid, "import")
    ui.job_done()
    assert ui.states(cid) == {ORTHOS: "in X-Plane", OVERLAYS: "erzeugt", PLAN: "erzeugt"} and plans(app) == []
    orthos = app.packs()
    assert orthos and all(n.startswith("zOrtho4XP_") for n in orthos) and any(orthos[0] in x for x in app.ini())
    ui.choose(cid, overlays=True, flightplan=True, orthos=False)      # und den Rest nach
    ui.do(cid, "import")
    ui.job_done()
    overlay = sorted(set(app.packs()) - set(orthos))
    assert len(overlay) == 1 and ui.states(cid)[OVERLAYS] == "in X-Plane" and ui.text("#ch-badge") == "0" and len(plans(app)) == 1

    ui.choose(cid, orthos=False, overlays=True, flightplan=False)
    ui.do(cid, "backup")                                    # Overlays ins Backup, erst abgebrochen
    assert overlay[0] not in ui.dialog() and "Overlays (Straßen" in ui.dialog() and "Orthos," not in ui.dialog()
    ui.answer("Abbrechen")
    ui.do(cid, "backup")
    ui.page.keyboard.press("Escape")                        # auch Esc ändert nichts
    ui.idle()
    assert sorted(app.packs()) == sorted(orthos + overlay)
    ui.do(cid, "backup")
    ui.click("#ask-buttons .primary")
    ui.job_done()
    assert app.packs() == orthos and overlay[0] in names(backup)
    assert not any(overlay[0] in x for x in app.ini())
    assert ui.states(cid) == {ORTHOS: "in X-Plane", OVERLAYS: "im Backup", PLAN: "in X-Plane"}

    ui.choose(cid, orthos=False, overlays=True, flightplan=False)
    assert ui.text(f'{ui.card(cid)} [data-do="import"]') == "Wieder importieren"
    ui.do(cid, "import")
    ui.job_done()
    assert sorted(app.packs()) == sorted(orthos + overlay)           # die Overlays liegen im gemeinsamen Ordner, die Kopie im Backup bleibt bis zum Löschen

    ui.choose(cid, orthos=True, overlays=False, flightplan=False)             # Orthos endgültig löschen, erst abgebrochen
    ui.do(cid, "delete")
    assert "Lieber ins Backup" in ui.dialog_buttons()
    ui.answer("Abbrechen")
    assert sorted(app.packs()) == sorted(orthos + overlay)
    ui.do(cid, "delete")                                    # ohne Orthos stünden Straßen und Wälder doppelt
    ui.click("#ask-buttons .danger")
    assert "Bitte die Overlays mit auswählen" in ui.dialog()
    ui.answer("Schließen")
    ui.job_done()
    assert sorted(app.packs()) == sorted(orthos + overlay)

    ui.choose(cid, orthos=False, overlays=True, flightplan=False)             # „Lieber ins Backup“ aus der Löschfrage
    ui.do(cid, "delete")
    ui.answer("Lieber ins Backup")
    ui.job_done()
    assert app.packs() == orthos and overlay[0] in names(backup)
    ui.choose(cid, orthos=True, overlays=False, flightplan=False)
    ui.do(cid, "delete")
    ui.click("#ask-buttons .danger")
    ui.job_done()
    assert app.packs() == [] and not set(orthos) & names(backup)
    assert ui.states(cid) == {ORTHOS: "gelöscht", OVERLAYS: "im Backup", PLAN: "in X-Plane"}
    ui.choose(cid, overlays=True, flightplan=True)
    ui.do(cid, "delete")
    ui.click("#ask-buttons .danger")
    ui.job_done()
    assert overlay[0] not in names(backup) and app.xplane_tree() == before

    ui.do(cid, "forget")
    ui.idle()
    assert own(ui) == [] and not (changes.log_dir() / f"{cid}.json").exists()


def test_without_backup_folder_the_button_says_why(ui, app):
    ui.plan_route()
    cid = ui.save_to_fms()
    ui.area("changes")
    button = ui.page.locator(f'{ui.card(cid)} [data-do="backup"]')
    assert button.is_disabled() and "Backup-Verzeichnis eintragen" in button.get_attribute("title")
    ui.do(cid, "delete")
    assert "Lieber ins Backup" not in ui.dialog_buttons()
    ui.answer("Abbrechen")
    assert len(plans(app)) == 1


def test_rename(ui, app):
    ui.plan_route()
    cid = ui.save_to_fms()
    ui.area("changes")
    title = own(ui)[0]
    ui.click(f"{ui.card(cid)} .ch-name")                    # abgebrochen
    ui.idle()
    assert ui.dialog() == "Name der Änderung:" and own(ui) == [title]
    ui.accept_next("Rundflug Sonntag")
    ui.click(f"{ui.card(cid)} .ch-name")
    ui.idle()
    ui.dialog()
    assert own(ui) == ["Rundflug Sonntag"] and log(app, cid)["title"] == "Rundflug Sonntag"
    ui.expect_error("Bitte einen Namen eingeben")
    ui.accept_next("   ")
    ui.click(f"{ui.card(cid)} .ch-name")
    ui.idle()
    assert "Bitte einen Namen eingeben" in ui.dialog() and ui.dialog() == "Name der Änderung:"
    assert log(app, cid)["title"] == "Rundflug Sonntag"


def mark_and_archive(ui, cid: str) -> None:
    ui.check(f"{ui.card(cid)} .ch-mark")
    ui.click("#ch-archive-go")
    ui.idle()


def test_archive(ui, app, tmp_path):
    use_backup(ui, app, tmp_path)
    ui.plan_route()
    first = ui.save_to_fms()
    ui.area("changes")
    assert ui.page.locator("#ch-archive-go").is_disabled() and not ui.page.locator("#ch-archive").is_visible()
    ui.check(f"{ui.card(first)} .ch-mark")
    ui.check(f"{ui.card(first)} .ch-mark", False)
    assert ui.page.locator("#ch-archive-go").is_disabled()
    ui.do(first, "backup")                                  # auch was im Backup liegt, ist fertig
    ui.click("#ask-buttons .primary")
    ui.job_done()
    mark_and_archive(ui, first)
    assert log(app, first)["archived"] and own(ui) == [] and ui.page.locator("#ch-archive").is_visible()

    group = "#ch-archive-list details"
    titles = lambda: ui.page.locator(f"{group} summary").all_text_contents()                  # noqa: E731
    assert titles() == ["Ohne Region1 Eintrag"]
    ui.click(f"{group} summary")
    ui.accept_next("Alter Rundflug")                        # auch im Archiv lässt sich umbenennen
    ui.click("#ch-archive-list .ch-card .ch-name")
    ui.idle()
    ui.dialog()
    assert log(app, first)["title"] == "Alter Rundflug" and ui.cards("#ch-archive-list") == ["Alter Rundflug"]
    ui.pick("#ch-archive-by", "type")
    assert titles() == ["Flugplan1 Eintrag"]
    ui.pick("#ch-archive-by", "icao")
    assert titles() == ["Ohne ICAO1 Eintrag"]
    ui.click(f"{group} summary")
    ui.pick("#ch-archive-by", "region")
    assert ui.page.locator(group).get_attribute("open") is not None, "die Gruppe bleibt aufgeklappt"
    ui.pick("#ch-archive-by", "icao")
    assert ui.page.locator(group).get_attribute("open") is not None

    # Aufklappen und sofort neu zeichnen: Der Browser meldet das Aufklappen erst einen Augenblick später
    ui.pick("#ch-archive-by", "type")
    ui.page.evaluate("() => { document.querySelector('#ch-archive-list summary').click(); drawChanges(); }")
    assert ui.page.locator(group).get_attribute("open") is not None
    ui.pick("#ch-archive-by", "icao")

    ui.plan_route()                                         # derselbe Flug noch einmal: gleiches Ziel
    second = ui.save_to_fms()
    ui.area("changes")
    mark_and_archive(ui, second)
    assert "Zum selben Ziel steht schon im Archiv" in ui.dialog()
    ui.answer("Abbrechen")
    ui.idle()
    assert not log(app, second).get("archived")
    ui.click("#ch-archive-go")
    ui.answer("Neuen Eintrag anlegen")
    ui.idle()
    assert log(app, first)["archived"] and log(app, second)["archived"] and titles() == ["Ohne ICAO2 Einträge"]

    ui.do(second, "unarchive", "#ch-archive-list")
    ui.idle()
    assert not log(app, second).get("archived") and len(own(ui)) == 1 and titles() == ["Ohne ICAO1 Eintrag"]
    mark_and_archive(ui, second)
    ui.answer("Eintrag überschreiben")
    ui.idle()
    assert titles() == ["Ohne ICAO1 Eintrag"] and not (changes.log_dir() / f"{first}.json").exists()
    assert log(app, second)["archived"] and len(plans(app)) == 1

    flight = f'{ui.card(second, "#ch-archive-list")} [data-group]'
    ui.check(flight, False)
    assert ui.page.locator(f'{ui.card(second, "#ch-archive-list")} [data-do="delete"]').is_disabled()
    ui.check(flight)
    ui.do(second, "delete", "#ch-archive-list")             # auch aus dem Archiv lässt sich zurücknehmen
    ui.click("#ask-buttons .danger")
    ui.job_done()
    assert plans(app) == [] and ui.states(second, "#ch-archive-list") == {"Flugplan": "gelöscht"}
    ui.do(second, "forget", "#ch-archive-list")
    ui.idle()
    assert not ui.page.locator("#ch-archive").is_visible() and [c["id"] for c in changes.all_changes()] == [changes.LEGACY]


@pytest.mark.timeout(300)
def test_overlays_alone_are_offered_for_import(ui, app):
    cid = ui.build_route(overlays=False)
    ui.area("changes")
    ui.do(cid, "import")
    ui.job_done()
    orthos = app.packs()
    ui.scan_region("+39+002")
    ui.click('#rg-result button:has-text("Overlays erzeugen")')
    assert "Overlays sind erzeugt" in ui.dialog()
    ui.answer("Später")
    ui.idle()
    assert app.packs() == orthos
    ui.click('#rg-result button:has-text("Overlays erzeugen")')
    ui.answer("Jetzt importieren")
    ui.job_done()
    assert len(app.packs()) == len(orthos) + 1


def test_old_collection_is_last(ui, app):
    """Was vor Version 0.11.0 erzeugt wurde, ist das Älteste."""
    ui.plan_route()
    ui.save_to_fms()
    ui.area("changes")
    assert len(ui.cards()) == 2 and ui.cards()[-1] == OLD, ui.cards()
    ui.check("#ch-a-alt-landmarks", False)
    assert not ui.page.locator("#ch-a-alt-landmarks").is_checked()


def ini(app) -> Path:
    return app.root / "Custom Scenery" / "scenery_packs.ini"


def test_scenery_check(ui, app):
    top = b"SCENERY_PACK *GLOBAL_AIRPORTS*\n"
    low = ini(app).read_bytes().replace(top, b"").replace(b"SCENERY_PACK Custom Scenery/zOrtho", top + b"SCENERY_PACK Custom Scenery/zOrtho")
    ini(app).write_bytes(low)                                                   # Globale Airports stehen zu tief
    ui.area("tools")
    ui.step("pt-check")
    ui.click("#si-check")
    ui.idle()
    assert "1 Auffälligkeit." in ui.text("#si-info") and "*GLOBAL_AIRPORTS*" in ui.text("#si-list")
    ui.click("#si-fix")
    ui.idle()
    assert app.ini()[0] == "SCENERY_PACK *GLOBAL_AIRPORTS*"
    assert "alles in Ordnung" in ui.text("#si-info") and not ui.page.locator("#si-fix").is_visible()

    lines = ini(app).read_bytes().decode().splitlines()
    ground = next(x for x in lines if "zOrtho4XP" in x)
    lines.remove(ground)
    lines.insert(lines.index("SCENERY") + 2, ground)                                                     # Orthos ganz oben
    lines += ["SCENERY_PACK Custom Scenery/Verschwunden/", "SCENERY_PACK E_Laufwerk_fehlt/Orthos/Kachel/"]
    ini(app).write_bytes(("\n".join(lines) + "\n").encode())
    (app.root / "Custom Scenery" / "Neu dazu" / "Earth nav data").mkdir(parents=True)
    before = ini(app).read_bytes()
    ui.click("#si-check")
    ui.idle()
    rows = ui.page.locator("#si-list li")
    kinds = {rows.nth(i).locator("label b").text_content(): rows.nth(i).locator(".pill").text_content() for i in range(rows.count())}
    assert kinds == {"zOrtho4XP_+50+007": "Reihenfolge", "Verschwunden": "Ordner fehlt", "Kachel": "Ordner fehlt", "Neu dazu": "neu"}
    box = lambda pack: ui.page.locator("#si-list li").filter(has_text=pack).locator("input")          # noqa: E731
    assert not box("E_Laufwerk_fehlt").is_checked(), "vielleicht ist nur das Laufwerk nicht angeschlossen"
    assert box("Verschwunden").is_checked()
    assert ini(app).read_bytes() == before, "Prüfen allein ändert nichts"

    box("Neu dazu").uncheck()
    ui.click("#si-fix")
    ui.idle()
    after = app.ini()
    assert after[-1].endswith("zOrtho4XP_+50+007/") and not any("Verschwunden" in x or "Neu dazu" in x for x in after)
    assert any("E_Laufwerk_fehlt" in x for x in after)
    assert before in [p.read_bytes() for p in ini(app).parent.glob("scenery_packs.airportbuilder_*.bak")]
    assert "2 Auffälligkeiten" in ui.text("#si-info")                           # die beiden Abgewählten bleiben
    box("Neu dazu").check()
    box("E_Laufwerk_fehlt").check()
    ui.click("#si-fix")
    ui.idle()
    assert any("Neu dazu" in x for x in app.ini()) and not any("E_Laufwerk_fehlt" in x for x in app.ini())
    assert "alles in Ordnung" in ui.text("#si-info")
