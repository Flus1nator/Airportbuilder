"""Flughafen: 3D-Vorschau mit Werkzeugleiste, angeklickten Gebäuden und der Ausgangsszenerie."""
import pytest

from airportbuilder import userlib
from airportbuilder.project import load_project

from ..dsf_fixture import make_pack

CANVAS = "#v-canvas > canvas"


@pytest.mark.timeout(150)
def test_3d_shows_the_chosen_building_and_the_toolbar_works(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ui.building("Terminal 1")
    ui.click("#be-3d")
    assert "Facade-Gebäude" in ui.wait3d()
    assert ui.page.locator("#v-info").is_visible() and "Terminal 1" in ui.text("#v-info-text")
    assert ui.colours(CANVAS) > 20
    before = ui.picture(CANVAS)
    ui.turn_view(CANVAS)
    assert ui.picture(CANVAS) != before
    ui.click("#v-all")
    far = ui.picture(CANVAS)
    assert far != before
    for box in ("#v-ortho", "#v-generated", "#v-imports", "#v-library", "#v-base"):
        ui.check(box, False)
    empty = ui.picture(CANVAS)
    assert empty != far
    for box in ("#v-ortho", "#v-generated", "#v-imports", "#v-library", "#v-base"):
        ui.check(box)
    assert ui.picture(CANVAS) != empty
    ui.click("#v-reload")
    ui.wait3d()
    ui.click("#v-close")
    assert ui.page.locator("#viewer").is_hidden()
    ui.click("#btn-3d")
    ui.wait3d()
    ui.page.keyboard.press("Escape")
    assert ui.page.locator("#viewer").is_hidden()


def test_3d_does_not_cover_the_next_area(ui):
    ui.open_airport("EDXX")
    ui.click("#btn-3d")
    ui.wait3d()
    ui.area("orthos")
    assert ui.page.locator("#viewer").is_hidden() and ui.page.locator("#area-orthos").is_visible()


def test_info_box_of_a_generated_building(ui):
    ui.open_airport("EDXX")
    ui.buildings_view()
    ident = ui.building("Terminal 1")
    ui.click("#btn-3d")
    ui.wait3d()
    ui.click("#v-info-edit")
    ui.idle()
    assert ui.page.locator("#viewer").is_hidden() and ui.selected() == ident and ui.page.locator("#building-editor").is_visible()

    before = len(ui.all_live())
    ui.click("#btn-3d")
    ui.wait3d()
    ui.click("#v-info-copy")
    ui.page.wait_for_function("() => !!S.ghost")
    assert ui.page.locator("#viewer").is_hidden()
    ui.click_map(50.8705, 7.1520)
    assert len(ui.all_live()) == before + 1

    ui.building("Terminal 1")
    ui.click("#btn-3d")
    ui.wait3d()
    ui.accept_next("Kopie des Terminals")
    ui.click("#v-info-store")
    ui.idle()
    assert "Bibliothek" in ui.dialog()
    assert any("Kopie des Terminals" in p.read_text(encoding="utf-8") for p in userlib.default_dir().rglob("*.json"))


def pack_base(ui):
    """Ein eigenes Paket am Flughafen wird zur Ausgangsszenerie."""
    make_pack(ui.app.root)
    ui.open_airport("EDXX")
    ui.step("airport")


def base() -> dict:
    return load_project("EDXX").base


@pytest.mark.timeout(150)
def test_exchange_against_the_base_scenery(ui):
    pack_base(ui)
    assert ui.page.locator("#base-source").input_value() == "custom|Fremd_EDXX"
    assert "Gegenstück" in ui.text("#base-info")
    ui.check("#base-fill")
    ui.click("#btn-save")
    ui.idle()
    assert base()["fill_gaps"] is True
    ui.check("#base-fill", False)
    other = next(v for v in ui.page.locator("#base-source").evaluate("(s) => [...s.options].map((o) => o.value)") if not v.startswith("custom"))
    ui.pick("#base-source", other)
    ui.click("#btn-save")
    ui.idle()
    assert f"{base()['kind']}|{base().get('pack') or ''}" == other
    ui.pick("#base-source", "custom|Fremd_EDXX")
    ui.idle()

    ui.click("#base-3d")
    ui.wait3d()
    assert ui.page.locator("#v-basebar").is_visible() and "Fremd_EDXX" in ui.text("#v-base-text")
    ui.click("#v-all-alt")
    ui.wait3d()
    chosen = ui.page.evaluate("() => Object.values(S.project.base.choices)")
    assert chosen and set(chosen) == {"alt"}
    assert not ui.text("#v-base-text").count(" 0 ausgetauscht")
    ui.click("#v-all-orig")
    ui.wait3d()
    assert ui.page.evaluate("() => Object.keys(S.project.base.choices).length") == 0
    ui.click("#v-close")


def clicked_base(ui):
    """3D mit Blick auf ein Gebäude der Ausgangsszenerie öffnen und es in der Bildmitte anklicken."""
    ident = ui.page.evaluate("async () => (await window.AB_api('/api/scene', { project: S.project })).base[0].id")
    ui.page.evaluate("(i) => open3D(i)", ident)
    ui.wait3d()
    ui.click("#v-all")
    ui.page.evaluate("(i) => open3D(i)", ident)
    ui.wait3d()
    box = ui.page.locator(CANVAS).bounding_box()
    ui.page.mouse.click(box["x"] + box["width"] * .1, box["y"] + box["height"] * .1)        # Himmel: Auswahl aufheben
    assert ui.page.locator("#v-info").is_hidden()
    ui.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    ui.page.locator("#v-info-remove").wait_for()

@pytest.mark.timeout(150)
def test_one_object_of_the_base_scenery(ui):
    pack_base(ui)
    ui.buildings_view()
    ui.step("airport")
    clicked_base(ui)
    assert "Original:" in ui.text("#v-info-alt") and ui.page.locator("#v-info-swap").is_visible()
    ui.click("#v-info-remove")
    ui.wait3d()
    assert ui.page.locator("#v-restore").is_visible() and "(1)" in ui.text("#v-restore")
    assert "removed" in ui.page.evaluate("() => Object.values(S.project.base.choices)")
    ui.click("#v-restore")
    ui.wait3d()
    assert ui.page.locator("#v-restore").is_hidden() and ui.page.evaluate("() => Object.keys(S.project.base.choices).length") == 0
    ui.click("#v-close")
    clicked_base(ui)
    ui.click("#v-info-swap")
    ui.wait3d()
    assert "alt" in ui.page.evaluate("() => Object.values(S.project.base.choices)")
    ui.click("#v-close")

    # Alternative und Original auch aus dem Gebäude-Editor
    ui.buildings_view()
    ident = ui.page.evaluate("() => S.project.buildings.find((b) => Object.keys(S.baseReplaces || {}).includes(b.id))?.id")
    ui.page.locator(f'#b-list li[data-id="{ident}"]').click()
    ui.idle()
    assert ui.text("#be-base") == "Original wieder verwenden"
    ui.click("#be-base")
    ui.page.wait_for_function("() => document.querySelector('#be-base').textContent === 'Als Alternative verwenden'")
    assert ui.page.evaluate("() => Object.values(S.project.base.choices).filter((v) => v === 'alt').length") == 0
    ui.click("#be-base")
    ui.page.wait_for_function("() => document.querySelector('#be-base').textContent === 'Original wieder verwenden'")
    assert ui.page.evaluate("() => Object.values(S.project.base.choices)") == ["alt"]


FRAMES = """async ([cost, idle]) => {
  const { showFrame } = await import("/static/frames.js?probe=" + cost);
  const real = performance.now.bind(performance);
  let t = 1e7, n = 0;
  performance.now = () => t;
  try {
    const view = { renderer: { domElement: { width: 9, height: 9 }, render: () => { n++; } } };
    for (const end = t + idle; t < end;) { const before = n; showFrame(view); t += n > before ? cost : 16; }
  } finally { performance.now = real; }
  return n;
}"""


def test_slow_pictures_leave_time_for_the_program(ui):
    """Ohne Grafikkarte dauert ein Bild lange. In Ruhe gezeichnet nahm es dem Programm fast die ganze Rechenzeit weg."""
    assert 35 <= ui.page.evaluate(FRAMES, [16, 10_000]) <= 41, "mit Grafikkarte weiter etwa viermal je Sekunde"
    drawn = ui.page.evaluate(FRAMES, [500, 30_000])
    assert 10 <= drawn <= 13, f"{drawn} Bilder zu 0,5 s in 30 s: höchstens ein Fünftel der Zeit"
    assert ui.page.evaluate(FRAMES, [5000, 80_000]) == 10, "spätestens nach 3 Sekunden Pause kommt das nächste Bild"
