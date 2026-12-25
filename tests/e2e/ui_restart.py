"""Bedienung rund um „Neu starten“ und „Beenden“: Zustände, die dabei eine Rückfrage auslösen."""
from .ui_base import BaseUi


class RestartUi(BaseUi):
    def start_ortho_build(self) -> None:
        """Kachel +39+002 über den Vorschlag von „Region untersuchen“ prüfen und erzeugen."""
        self.scan_region("+39+002")
        self.page.locator("#rg-tips button[data-tip]").first.click()
        self.idle()
        self.click("#or-build")
        self.page.locator("#or-actions").wait_for(state="hidden", timeout=40000)     # die Vorschaubilder kommen zuerst

    def rename_first_building(self, name: str) -> None:
        """Ungespeicherte Änderung am offenen Flughafen."""
        self.step("buildings")
        self.click("#b-list li")
        self.page.locator("#be-name").fill(name)
        self.page.locator("#be-name").press("Tab")
        self.page.locator("#btn-save").wait_for()

    def unsaved_builder(self) -> None:
        """Baukasten aus der Bibliothek öffnen und einen Quader dazusetzen."""
        self.area("airport")
        self.step("buildings")
        self.click('[data-view="library"]')
        self.click("#lib-photo")
        self.click("#ab-manual")
        self.idle()
        self.click('[data-pb-add="box"]')
