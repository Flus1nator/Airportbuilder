"""Bedienung des Bereichs „Flughafen“."""
from .ui_base import BaseUi


class AirportUi(BaseUi):
    def open_airport(self, icao: str) -> None:
        self.area("airport")
        self.step("airport")
        self.page.locator("#icao").fill(icao)
        self.page.locator("#icao").press("Enter")
        self.idle()
        self.page.wait_for_function("(i) => S.project?.icao === i", arg=icao, timeout=20000)

    # -------------------------------------------------------------- Gebäude

    def buildings_view(self) -> None:
        self.step("buildings")
        self.click('#body-buildings [data-view="buildings"]')
        self.idle()

    def building(self, name: str) -> str:
        """Gebäude in der Liste anklicken, Ergebnis: seine Kennung."""
        li = self.page.locator("#b-list li").filter(has_text=name).first
        li.click()
        self.idle()
        return li.get_attribute("data-id")

    def selected(self) -> str | None:
        return self.page.evaluate("() => S.selected")

    def live(self, ident: str | None = None) -> dict:
        """Gebäude, wie es im geöffneten Projekt steht."""
        return self.page.evaluate("(i) => S.project.buildings.find((b) => b.id === (i ?? S.selected)) ?? null", ident)

    def all_live(self) -> list[dict]:
        return self.page.evaluate("() => S.project.buildings")

    def change(self, selector: str, value: str) -> None:
        self.page.locator(selector).fill(value)
        self.page.locator(selector).press("Tab")
        self.idle()

    def draw_polygon(self, corners: list[tuple[float, float]]) -> None:
        self.click("#btn-draw")
        for lat, lon in corners:
            self.click_map(lat, lon)
        self.click_map(*corners[0])

    def screen(self, lat: float, lon: float) -> tuple[float, float]:
        p = self.page.evaluate("([a, b]) => { const p = map.latLngToContainerPoint([a, b]), r = map.getContainer().getBoundingClientRect(); return [r.left + p.x, r.top + p.y]; }", [lat, lon])
        return p[0], p[1]

    def drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        self.page.mouse.move(*start)
        self.page.mouse.down()
        self.page.mouse.move(*end, steps=8)
        self.page.mouse.up()
        self.idle()

    def look_at(self, lat: float, lon: float, zoom: float = 18) -> None:
        self.page.wait_for_function("() => !map._animatingZoom")     # sonst überholt ein laufender Flug die Ansicht
        self._view(lat, lon, zoom)

    # -------------------------------------------------------------- 3D

    def wait3d(self) -> str:
        """Warten, bis die Szene samt Modellen geladen ist. Ergebnis: die Statuszeile (nach 6 Sekunden leert sie sich)."""
        self.idle()
        text = self.text("#v-status")
        assert not text.startswith("Fehler"), text
        return text

    def picture(self, selector: str) -> bytes:
        """Bild eines Elements nach dem nächsten gezeichneten Einzelbild."""
        self.page.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")
        return self.page.locator(selector).screenshot()

    def colours(self, selector: str) -> int:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(self.picture(selector))).convert("RGB").resize((200, 120))
        return len(img.getcolors(100000))

    def turn_view(self, selector: str) -> None:
        box = self.page.locator(selector).bounding_box()
        x, y = box["x"] + box["width"] * .3, box["y"] + box["height"] * .6
        self.drag((x, y), (x + 250, y - 40))

    # -------------------------------------------------------------- Bibliothek

    def library_view(self) -> None:
        self.step("buildings")
        self.click('#body-buildings [data-view="library"]')
        self.idle()

    def imported_hall(self, folder) -> None:
        """MSFS-Paket mit gemustertem Modell importieren, damit es eine Textur zum Bearbeiten gibt."""
        from PIL import Image

        from ..msfs_fixture import make_package
        package = make_package(folder, 50.864, 7.146)
        picture = Image.new("RGB", (64, 64), (200, 50, 50))
        for x in range(64):
            for y in range(64):
                if (x // 8 + y // 8) % 2:
                    picture.putpixel((x, y), (40, 60, 200))
        picture.save(package / "scenery" / "world" / "scenery" / "TEXTURE" / "HALLE.PNG.DDS", "PNG")
        self.step("buildings")
        self.click('#body-buildings [data-view="import"]')
        self.change("#imp-path", str(package))
        self.check("#imp-enhance", False)
        self.click("#btn-import")
        self.job_done()

    def store_hall(self, folder, name: str) -> None:
        """Importiertes Modell in 3D anklicken und unter diesem Namen in die Bibliothek legen."""
        self.imported_hall(folder)
        self.click('#imp-list li[data-obj="0"]')
        self.click("#io-3d")
        self.wait3d()
        self.accept_next(name)
        self.click("#v-info-store")
        self.idle()
        self.dialog()
        self.click("#v-close")
