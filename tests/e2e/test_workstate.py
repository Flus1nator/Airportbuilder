"""Zwischenstand, Statusbanner und „Bearbeitung beenden“ in der Oberfläche."""

BANNER = '[data-banner="{}"]'


def banner(ui, area: str) -> str:
    """Text des Banners, leer wenn keines zu sehen ist."""
    b = ui.page.locator(BANNER.format(area))
    return b.text_content() if b.is_visible() else ""


def says(ui, area: str, text: str) -> None:
    ui.page.wait_for_function("([a, t]) => document.querySelector(`[data-banner=\"${a}\"]`).textContent === t", arg=[area, text])


def save(ui, area: str) -> None:
    ui.click(f'[data-save="{area}"]')
    ui.idle()


def one_tile(ui) -> None:
    """Eine Kachel wählen und prüfen, ohne anschließende Landmarkensuche."""
    ui.scan_region("+39+002")
    ui.page.locator("#rg-tips button[data-tip]").first.click()
    ui.idle()
    ui.step("scope")
    ui.check("#ot-with-lm", False)
    ui.idle()


def test_banner_follows_the_work(ui):
    ui.area("orthos")
    assert banner(ui, "orthos") == ""
    one_tile(ui)
    says(ui, "orthos", "nicht gespeichert")
    save(ui, "orthos")
    says(ui, "orthos", "gespeichert aber nicht erzeugt")
    ui.click("#or-build")
    ui.job_done()
    says(ui, "orthos", "erzeugt, noch nicht importiert")
    ui.click("#or-import")
    ui.job_done()
    says(ui, "orthos", "Import abgeschlossen")
    assert "g" in ui.page.locator(BANNER.format("orthos")).get_attribute("class").split()


def test_save_button_waits_for_the_needed_steps(ui):
    for area in ("airport", "orthos", "landmarks", "route", "tools"):
        ui.area(area)
        assert ui.page.locator(f'[data-save="{area}"]').is_disabled(), area
    ui.open_airport("EDXX")
    assert ui.page.locator('[data-save="airport"]').is_enabled()
    one_tile(ui)
    assert ui.page.locator('[data-save="orthos"]').is_enabled()
    ui.scan_frame("sights")
    ui.step("lm-pick")
    assert ui.page.locator('[data-save="landmarks"]').is_disabled()
    ui.page.locator("#lm-groups .lm-on").first.check()
    ui.page.wait_for_function("() => !document.querySelector('[data-save=\"landmarks\"]').disabled")


def test_saved_state_is_back_after_a_restart(app, ui):
    ui.make_landmarks(2)
    ui.group_mode("Türme")
    ui.click("#lm-set-3d")
    ui.answer("Abbrechen")                                  # für die 3D-Vorschau zu lang, die Gruppe selbst bleibt
    ui.idle()
    ui.step("lm-pick")
    ui.page.locator("#lm-groups .lm-on").first.check()
    chosen = ui.page.evaluate("() => [...LM.on]")
    made = ui.page.evaluate("() => LM.made.map((x) => x.id)")
    save(ui, "landmarks")
    app.restart()
    ui.open()
    ui.area("landmarks")
    assert banner(ui, "landmarks") == ""
    ui.click('[data-restore="landmarks"]')
    ui.idle()
    assert ui.page.evaluate("() => [...LM.on]") == chosen
    assert ui.page.evaluate("() => LM.made.map((x) => x.id)") == made
    assert ui.page.evaluate("() => LM.groups[0].name") == "Türme"
    assert not ui.page.locator('[data-restore="landmarks"]').is_visible()
    ui.step("lm-pick")
    ui.click("#lm-check")                                  # die Funde kennt auch das neu gestartete Programm
    ui.idle()
    assert ui.page.locator("#lm-can .lm-make").count() == len(chosen)


def test_finish_resets_every_tab(app, ui):
    ui.open_airport("EDXX")
    one_tile(ui)
    ui.route_step("plan")
    ui.page.locator("#rt-from").fill("LEXX")
    ui.page.locator("#rt-to").fill("EDXX")
    ui.click('#rt-find button[type="submit"]')
    ui.idle()
    save(ui, "route")
    xplane, changed = app.xplane_tree(), app.changes()
    ui.click("#btn-finish")
    ui.answer("Verwerfen und beenden")
    ui.idle()
    assert ui.page.evaluate("() => [S.project, RT.route, RT.plan, OT.sel.size, LM.items.length]") == [None, None, None, 0, 0]
    assert ui.page.locator(".step.done").count() == 0
    assert ui.page.evaluate("() => [buildingGroup.getLayers().length, RT.group.getLayers().length]") == [0, 0]
    for area in ("airport", "orthos", "landmarks", "route"):
        ui.area(area)
        assert banner(ui, area) == "", area
    assert app.xplane_tree() == xplane and app.changes() == changed
    ui.area("route")                                      # der gespeicherte Stand bleibt
    ui.click('[data-restore="route"]')
    ui.idle()
    assert ui.page.evaluate("() => RT.route.points.length") > 1


def test_finish_asks_while_a_job_runs(app, ui):
    app.net.hold_imagery()
    ui.start_ortho_build()
    ui.click("#btn-finish")
    assert "Orthos werden gerade erzeugt." in ui.dialog()
    ui.answer("Abbrechen")
    assert not app.state.orthos.job.finished
    ui.click("#btn-finish")
    ui.answer("Verwerfen und beenden")
    app.net.release()
    ui.page.wait_for_function("() => OT.sel.size === 0")
    ui.idle()
    assert app.state.orthos.job.finished and ui.page.locator("#or-actions").is_visible()


def test_broken_state_file_does_not_stop_the_page(app, ui):
    from airportbuilder import workstate
    path = workstate.state_path("orthos")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"{kaputt")
    ui.open()
    ui.area("orthos")
    assert not ui.page.locator('[data-restore="orthos"]').is_visible()
    assert path.with_name("orthos.json.defekt").is_file()
    path.write_bytes(b'{"data": {"tiles": 5}, "saved_at": "2026-01-01T00:00:00"}')       # lesbar, aber Unsinn
    ui.open()
    ui.area("orthos")
    ui.accept_next()
    ui.click('[data-restore="orthos"]')
    assert "ließ sich nicht öffnen" in ui.dialog()
    one_tile(ui)


def test_airport_state_is_offered_again(app, ui):
    ui.open_airport("EDXX")
    save(ui, "airport")
    app.restart()
    ui.open()
    ui.click('[data-restore="airport"]')
    ui.idle()
    assert ui.page.evaluate("() => S.project?.icao") == "EDXX"


def test_landmarks_and_tools_save_what_is_chosen(ui):
    ui.make_landmarks(1)
    save(ui, "landmarks")
    ui.tools_step("pt-list")
    ui.page.locator("#pt-list li input:enabled").first.click()
    save(ui, "tools")
    assert {"landmarks", "tools"} <= set(workstate_areas(ui))


def workstate_areas(ui) -> list[str]:
    return ui.page.evaluate("() => [...document.querySelectorAll('[data-restore]')].map((b) => b.dataset.restore)")
