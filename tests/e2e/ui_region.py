"""Bedienung von „Region untersuchen“."""
from .ui_base import BaseUi


class RegionUi(BaseUi):
    def scan_region(self, tile: str) -> None:
        """Reiter „Orthos“, Rahmen auf die Kachel, „Region untersuchen“."""
        self.area("orthos")
        self.step("tiles")
        self.show_tile(tile)
        self.click("#rg-scan")
        self.idle()
