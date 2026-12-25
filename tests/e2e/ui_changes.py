"""Bedienung von „Änderungen“."""
from __future__ import annotations

from .ui_base import BaseUi


class ChangesUi(BaseUi):
    def card(self, change: str, where: str = "#ch-list") -> str:
        return f'{where} .ch-card[data-id="{change}"]'

    def cards(self, where: str = "#ch-list") -> list[str]:
        """Überschriften der Karten in der angezeigten Reihenfolge."""
        return self.page.locator(f"{where} .ch-card .ch-name").all_text_contents()

    def states(self, change: str, where: str = "#ch-list") -> dict[str, str]:
        """Zustand je Gruppe, wie er auf der Karte steht."""
        return self.page.locator(self.card(change, where)).first.evaluate(
            """(c) => Object.fromEntries([...c.querySelectorAll('.ch-groups li')].map((li) =>
                 [li.querySelector('label b').textContent, li.querySelector('.pill').textContent]))""")

    def choose(self, change: str, where: str = "#ch-list", **groups: bool) -> None:
        """Gruppen an- oder abwählen, z. B. choose(id, overlays=False)."""
        for key, on in groups.items():
            self.check(f'{self.card(change, where)} [data-group="{key}"]', on)

    def do(self, change: str, what: str, where: str = "#ch-list") -> None:
        self.click(f'{self.card(change, where)} [data-do="{what}"]')
