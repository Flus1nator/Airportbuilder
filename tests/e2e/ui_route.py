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
