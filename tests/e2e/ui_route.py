"""Bedienung der Flugroute: Punkte, Prüfen, Erzeugen."""
from __future__ import annotations

from .ui_base import BaseUi


class RouteUi(BaseUi):
    def route_step(self, name: str) -> None:
        """Bereich „Route“ und darin den Schritt „plan“, „quality“ oder „result“."""
        self.area("route")
        self.step(f"route-{name}")

    def route(self) -> dict | None:
        """Die Route, wie die Seite sie gerade hat."""
        return self.page.evaluate("() => RT.route")

    def view(self, lat: float = 39.5, lon: float = 2.5, zoom: float = 12) -> None:
        self._view(lat, lon, zoom)

    def pixel(self, lat: float, lon: float) -> tuple[float, float]:
        return tuple(self.page.evaluate("""([a, b]) => { const p = map.latLngToContainerPoint([a, b]), r = map.getContainer().getBoundingClientRect();
            return [r.left + p.x, r.top + p.y]; }""", [lat, lon]))

    def drag_mark(self, selector, lat: float, lon: float) -> None:
        """Eine Marke mit der Maus an eine Stelle der Karte ziehen."""
        box = selector.bounding_box()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.mouse.down()
        self.page.mouse.move(*self.pixel(lat, lon), steps=8)
        self.page.mouse.up()
        self.idle()

    def points(self):
        """Die Punkte der Route auf der Karte (ohne die Griffe zum Einfügen)."""
        return self.page.locator(".leaflet-marker-icon.rt-dot:not(.mid)")

    def names(self) -> list[str]:
        return [p["name"] for p in self.route()["points"]]

    def build_route(self, overlays: bool = True) -> str:
        """Route aus der Datei in der niedrigsten Stufe erzeugen, ohne Landmarken. Liefert die Kennung der Änderung."""
        self.plan_route()
        self.check("#rt-overlays", overlays)
        self.check("#rt-landmarks", False)
        self.click("#rt-plan")
        self.idle()
        self.click("#rt-build")
        self.job_done()
        return self.app.changes()[0]["id"]

    def save_to_fms(self) -> str:
        """Route ins FMS laden, das ist sofort eine importierte Änderung. Liefert deren Kennung."""
        self.route_step("plan")
        self.click("#rt-fms")
        assert "liegt im FMS" in self.dialog()
        self.answer("Schließen")
        self.idle()
        return self.app.changes()[0]["id"]
