"""Bedienung rund um „Bearbeitung beenden“ und „Beenden“: Zustände, die dabei eine Rückfrage auslösen."""
import time

from .ui_base import WAIT, BaseUi


class RestartUi(BaseUi):
    def quits(self) -> bool:
        """Endet das Programm? Fragt die Seite zwischendurch, sonst stünden deren Anfragen an die Testumgebung still."""
        end = time.monotonic() + WAIT
        while not (gone := self.state.quit_event.is_set()) and time.monotonic() < end:
            self.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
        return gone

    def start_ortho_build(self) -> None:
        """Kachel +39+002 über den Vorschlag von „Region untersuchen“ prüfen und erzeugen."""
        self.scan_region("+39+002")
        self.page.locator("#rg-tips button[data-tip]").first.click()
        self.idle()
        self.click("#or-build")
        self.page.locator("#or-actions").wait_for(state="hidden")     # die Vorschaubilder kommen zuerst

    def rename_first_building(self, name: str) -> None:
        """Ungespeicherte Änderung am offenen Flughafen."""
        self.step("buildings")
        self.click("#b-list li")
        self.page.locator("#be-name").fill(name)
        self.page.locator("#be-name").press("Tab")
        self.page.wait_for_function("() => S.dirty")

    def unsaved_builder(self) -> None:
        """Baukasten aus der Bibliothek öffnen und einen Quader dazusetzen."""
        self.area("airport")
        self.step("buildings")
        self.click('[data-view="library"]')
        self.click("#lib-photo")
        self.click("#ab-manual")
        self.idle()
        self.click('[data-pb-add="box"]')
