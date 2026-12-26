"""Bedienung von Baukasten und „Gebäude aus Fotos“."""
from .ui_base import WAIT, BaseUi


class BuilderUi(BaseUi):
    def files(self, selector: str, *paths) -> None:
        with self.page.expect_file_chooser() as chooser:
            self.click(selector)
        chooser.value.set_files([str(p) for p in paths])
        self.idle()

    def computed(self) -> None:
        """Wartet, bis „Gebäude aus Fotos“ fertig gerechnet hat."""
        self.idle()                                         # erst jetzt steht „running“
        self.job_done(9 * WAIT)                             # Rechnen dauert weit länger als ein Klick
        self.page.wait_for_function("() => !window.AB_auto.state.running")
        self.idle()

    def auto_ready(self) -> None:
        self.page.wait_for_function("() => !document.querySelector('#ab-root').classList.contains('hidden')")
        self.idle()

    def bodies(self) -> list[dict]:
        return self.page.evaluate("() => window.AB_photo.state.recipe.bodies")

    def builder_ready(self) -> None:
        self.page.wait_for_function("() => !document.querySelector('#pb-root').classList.contains('hidden')")
        self.idle()

    def manual_builder(self) -> None:
        """Baukasten mit dem Vorschlagsquader (20 × 12 × 6 m), ohne Gebäude auf der Karte."""
        self.open_airport("EDXX")
        self.library_view()
        self.click("#lib-photo")
        self.auto_ready()
        self.click("#ab-manual")
        self.builder_ready()

    def pb(self, text: str, part: str = "#pb-body") -> None:
        """Knopf mit diesem Text anklicken."""
        self.page.locator(f"{part} button").filter(has_text=text).first.click()
        self.idle()

    def pb_label(self, label: str, part: str, nth: int = 0):
        """Beschriftetes Feld: das n-te label, dessen eigener Text so lautet."""
        return self.page.locator(f"xpath=//*[@id='{part[1:]}']//label[normalize-space(text())='{label}']").nth(nth)

    def pb_field(self, label: str, value: str, part: str = "#pb-body", nth: int = 0) -> None:
        """Zahl, Text oder Farbe in das Feld mit dieser Beschriftung schreiben."""
        box = self.pb_label(label, part, nth).locator("input")
        box.fill(value)
        if box.get_attribute("type") != "color":
            box.press("Tab")
        self.idle()

    def pb_choose(self, label: str, value: str, part: str = "#pb-body", nth: int = 0) -> None:
        """Mit den Pfeiltasten wählen. Die Seite baut das Feld nach jedem Schritt neu auf."""
        box = self.pb_label(label, part, nth).locator("select")
        values = box.evaluate("(s) => [...s.options].map((o) => o.value)")
        steps = values.index(value) - box.evaluate("(s) => s.selectedIndex")
        for _ in range(abs(steps)):
            box.press("ArrowDown" if steps > 0 else "ArrowUp")
            self.idle()
        assert box.input_value() == value

    def pb_tick(self, label: str, on: bool = True, part: str = "#pb-body") -> None:
        self.pb_label(label, part).locator("input").set_checked(on)
        self.idle()

    def body(self, index: int = -1) -> dict:
        return self.bodies()[index]

    def handle(self, kind: str, index: int = 0) -> tuple[float, float]:
        """Bildschirmlage eines Griffs in der 3D-Ansicht."""
        at = self.page.evaluate("""([kind, i]) => { const k = window.AB_photo.state.kit, h = k.handles.filter((x) => x.kind === kind)[i];
            k.update(); const p = k.screen(h), r = document.querySelector('#pb-3d canvas').getBoundingClientRect(); return [r.left + p[0], r.top + p[1]]; }""", [kind, index])
        return at[0], at[1]

    def click3d(self, fx: float = .5, fy: float = .5) -> None:
        box = self.page.locator("#pb-3d canvas").bounding_box()
        self.page.mouse.click(box["x"] + box["width"] * fx, box["y"] + box["height"] * fy)
        self.idle()

    def facepoint(self, x: float, y: float) -> tuple[float, float]:
        """Meter auf der gewählten Fläche (von links, von unten) in der 2D-Ansicht."""
        at = self.page.evaluate("""([x, y]) => { const P = window.AB_photo.state, f = P.scene.faces.find((q) => q.key === P.face), v = P.fview,
            r = document.querySelector('#pb-canvas').getBoundingClientRect(); return [r.left + v.x + x * v.s, r.top + v.y + (f.h - y) * v.s]; }""", [x, y])
        return at[0], at[1]

    def photopoint(self, x: float, y: float) -> tuple[float, float]:
        """Bildpunkte des gezeigten Fotos in der 2D-Ansicht."""
        at = self.page.evaluate("""([x, y]) => { const v = window.AB_photo.state.view, r = document.querySelector('#pb-canvas').getBoundingClientRect();
            return [r.left + v.x + x * v.s, r.top + v.y + y * v.s]; }""", [x, y])
        return at[0], at[1]
