"""Bildquellen: freie Dienste an und aus, Anbieterdatei erzeugen, einlesen und entfernen."""
import json

from airportbuilder import settings


def _open(ui, sub="free"):
    ui.open_settings("sources")
    mark = "#set-free-n" if sub == "free" else "#set-extern-n"
    if ui.page.locator(f"details.set-sub:has({mark})").get_attribute("open") is None:
        ui.click(mark)
    if sub == "extern" and ui.page.locator("#set-extern-new").get_attribute("open") is None:
        ui.click("#set-extern-new > summary")


def _extern(ui):
    return ui.page.locator("#set-extern input[data-source]")


def _look(ui):
    ui.area("orthos")
    ui.click_map(39.5, 3.5)
    return ui.text("#ot-list")


def test_free_services_off_means_no_imagery(app, ui):
    _open(ui)
    for box in ui.page.locator("#set-sources input[data-source]").all():
        box.set_checked(False)
    ui.save_settings()
    assert "0 an" == ui.text("#setg-sources-sub")
    assert not any(settings.load_settings()["ortho_sources"].values())
    assert "Hier gibt es keine freien Luftbilder." in _look(ui)


def test_preferred_source_is_switched_on_and_asked_first(app, ui):
    _open(ui)
    keys = [b.get_attribute("data-source") for b in ui.page.locator("#set-sources input[data-source]").all()]
    pnoa = next(k for k in keys if "PNOA" in k)
    ui.check(f'#set-sources input[data-source="{pnoa}"]', False)
    ui.pick("#set-source", pnoa)
    assert ui.page.locator(f'#set-sources input[data-source="{pnoa}"]').is_checked()
    ui.save_settings()
    assert settings.load_settings()["ortho_source"] == pnoa
    assert "Quelle: Spanien: PNOA" in _look(ui)


def test_providers_from_github(app, ui):
    _open(ui, "extern")
    ui.click("#set-extern-clear")                           # die beim Start geholten Anbieter erst entfernen
    ui.idle()
    assert _extern(ui).count() == 0
    _open(ui, "extern")
    ui.click("#set-ortho4xp-load")
    ui.idle()
    assert "1 Anbieter geladen" in ui.text("#set-extern-status")
    assert _extern(ui).count() == 1 and not _extern(ui).is_checked()      # neue Anbieter sind aus
    assert [p["key"] for p in settings.load_settings()["ortho_providers"]] == ["OXUEB"]


def test_provider_file_is_generated_from_ortho4xp_read_again_and_removed(app, ui, tmp_path):
    lay = tmp_path / "Ortho4XP" / "Providers" / "Eigen" / "MEIN.lay"
    lay.parent.mkdir(parents=True)
    lay.write_text("request_type=tms\ngrid_type=webmercator\nurl_template=https://luftbild.example/{zoom}/{x}/{y}.jpg\nmax_zl=19\n")
    _open(ui, "extern")
    ui.fill("#set-ortho4xp", str(tmp_path / "Ortho4XP"))
    ui.click("#set-ortho4xp-load")
    ui.idle()
    assert "1 Anbieter geladen" in ui.text("#set-extern-status")
    written = settings.load_settings()["ortho_provider_file"]
    data = json.loads(open(written, encoding="utf-8").read())
    assert data["airportbuilder_anbieter"] == 1 and [p["key"] for p in data["anbieter"]] == ["OXMEIN"]
    _open(ui, "extern")
    ui.click("#set-extern-clear")
    ui.idle()
    assert ui.text("#set-extern-status") == "Anbieter entfernt." and _extern(ui).count() == 0
    assert settings.load_settings()["ortho_providers"] == []
    _open(ui, "extern")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#set-extern-load")
    chooser.value.set_files(written)                        # die erzeugte Datei lässt sich wieder einlesen
    ui.idle()
    assert [p["key"] for p in settings.load_settings()["ortho_providers"]] == ["OXMEIN"] and _extern(ui).count() == 1
    _open(ui, "extern")
    ui.check('#set-extern input[data-source="OXMEIN"]')
    ui.save_settings()
    assert settings.load_settings()["ortho_sources"]["OXMEIN"] is True


def test_wrong_folder_and_wrong_file_change_nothing(app, ui, tmp_path):
    _open(ui, "extern")
    before = settings.load_settings().get("ortho_providers")
    ui.expect_error("/api/providers")
    ui.fill("#set-ortho4xp", str(tmp_path))
    ui.click("#set-ortho4xp-load")
    ui.idle()
    assert "fehlt der Unterordner „Providers“" in ui.text("#set-extern-status")
    with ui.page.expect_file_chooser() as chooser:
        ui.click("#set-extern-load")
    chooser.value.set_files({"name": "falsch.json", "mimeType": "application/json", "buffer": b"{}"})
    ui.idle()
    assert ui.text("#set-extern-status") == "✗ Das ist keine Anbieterdatei."
    assert settings.load_settings().get("ortho_providers") == before


def test_github_outage_is_told(app, ui):
    _open(ui, "extern")
    ui.idle()
    app.net.fail("anbieter", "429")
    ui.expect_error("/api/providers")
    ui.click("#set-ortho4xp-load")
    ui.idle()
    assert "GitHub lässt gerade keine weiteren Abfragen zu" in ui.text("#set-extern-status")


def test_keys_of_the_photo_sources_are_stored_and_removed(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a: opened.append(url) or True)
    ui.open_settings("photos")
    for name, key in (("mapillary", "MLY|1234567890|" + "a" * 30), ("geograph", "uebung1234")):
        field = f"#set-key-{name}"
        ui.fill(field, "zu kurz!")
        ui.expect_error("Antwort 400 von /api/photo_key")
        ui.page.locator(field).press("Tab")
        ui.wait_for_text(f"{field}-status", "Das sieht nicht wie ein Schlüssel")
        ui.fill(field, key)
        ui.page.locator(field).press("Tab")
        ui.page.locator(f"{field}-clear").wait_for()
        ui.idle()
        assert settings.load_settings()[f"{name}_key"] == key and ui.value(field) == "" and key not in ui.page.content()
        assert ui.page.locator(f"#set-photo-{name}").is_checked()
        ui.click(f"{field}-clear")
        ui.wait_for_text(f"{field}-status", "Schlüssel fehlt")
        assert not settings.load_settings().get(f"{name}_key")
    for name in ("panoramax", "geograph"):
        ui.check(f"#set-photo-{name}", False)
        ui.idle()
        assert settings.load_settings()["photo_sources"][name] is False
    ui.page.locator("#setg-photos [data-ext]").first.click()
    ui.idle()
    assert opened == ["https://www.mapillary.com/developer"]
