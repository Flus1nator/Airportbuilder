"""Bedienung von „Region untersuchen“."""
from .ui_base import WAIT, BaseUi

GPX = """<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><rte><name>Übung</name>
<rtept lat="39.48" lon="2.47"><name>WEST</name></rtept><rtept lat="39.52" lon="2.53"><name>OST</name></rtept></rte></gpx>"""


class RegionUi(BaseUi):
    def scan_region(self, tile: str) -> None:
        """Reiter „Orthos“, Rahmen auf die Kachel, „Region untersuchen“."""
        self.area("orthos")
        self.step("tiles")
        self.show_tile(tile)
        self.click("#rg-scan")
        self.idle()

    def build_tile_and_landmarks(self, tile: str, count: int, ids: list[str] | None = None) -> None:
        """Kachel und Landmarken ankreuzen, prüfen, erzeugen."""
        self.scan_region(tile)
        self.check(f'.rg-tile[value="{tile}"]')
        for i in ids or self.net.landmark_ids[:count]:
            self.check(f'.rg-mark[value="{i}"]')
        self.step("scope")
        self.pick("#ot-zl", "14")
        self.click("#or-plan")
        self.idle()
        self.click("#or-build")
        self.job_done()

    def prepare_tile_with_landmarks(self) -> None:
        """Kachel +39+002 mit „Landmarken mit erzeugen“, geprüft."""
        self.area("orthos")
        self.type_tile("+39+002")
        self.step("scope")
        self.pick("#ot-zl", "14")
        self.check("#ot-with-lm")
        self.click("#or-plan")
        self.idle()

    def build_with_landmarks(self, way: str) -> None:
        """Orthos erzeugen, danach die Vorschläge für Landmarken annehmen und das Set nach X-Plane übernehmen."""
        if way == "tile":
            self.prepare_tile_with_landmarks()
            self.click("#or-build")
        else:
            self.plan_route()
            self.check("#rt-landmarks")
            self.click("#rt-plan")
            self.idle()
            self.click("#rt-build")
        self.job_done()
        self.page.locator("#lm-groups li").first.wait_for(timeout=WAIT * 1000)
        self.idle()
        self.click("#lm-check")
        self.idle()
        self.click("#lm-build")
        self.page.locator("#lm-made li[data-id]").first.wait_for(timeout=WAIT * 1000)
        self.idle()
        self.commit_landmarks()

    def import_all(self) -> None:
        """Was noch auf den Import wartet, unter „Änderungen“ importieren."""
        self.area("changes")
        self.click(f'.ch-card[data-id="{self.app.changes()[0]["id"]}"] [data-do="import"]')
        self.job_done()

    def plan_route(self) -> None:
        """Kurze Route über die Insel aus einer Datei, niedrigste Stufe."""
        self.area("route")
        self.step("route-plan")
        self.page.locator("#rt-file").set_input_files({"name": "uebung.gpx", "mimeType": "application/gpx+xml", "buffer": GPX.encode()})
        self.idle()
        self.step("route-quality")
        self.click('#rt-quality [data-zl="14"]')

    def undo_last_change(self) -> None:
        self.area("changes")
        self.click(f'.ch-card[data-id="{self.app.changes()[0]["id"]}"] [data-do="delete"]')
        self.click("#ask-buttons .danger")
        self.job_done()
