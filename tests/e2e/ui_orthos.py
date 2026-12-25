"""Bedienung der Kachelauswahl im Bereich „Orthos“."""
from .ui_base import BaseUi


class OrthosUi(BaseUi):
    def type_tile(self, text: str) -> None:
        self.page.locator("#ot-tile").fill(text, timeout=5000)
        self.click("#ot-tile-add")
