"""Bedienung der Kachelauswahl im Bereich „Orthos“."""
import re

from .ui_base import BaseUi


class OrthosUi(BaseUi):
    def type_tile(self, text: str) -> None:
        self.page.locator("#ot-tile").fill(text)
        self.click("#ot-tile-add")

    def ortho_size_texts(self) -> list[str]:
        """Größenangaben in Rückfrage, Hinweisleiste, Überschrift und Ergebnis einer ungeprüft gestarteten Route."""
        self.plan_route()
        self.click("#rt-build")
        texts = [self.dialog()]
        self.answer("Erst ansehen")
        self.idle()
        texts += [self.text(s) for s in ("#rt-note", "#step-route-result .step-sub", "#rt-size")]
        return [found for t in texts for found in re.findall(r"[\d.,]+ [GM]B auf der Festplatte, [\d.,]+ [GM]B Download", t)]
