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
