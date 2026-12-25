"""Bedienung der Einstellungen."""
from .ui_base import BaseUi


class SettingsUi(BaseUi):
    def open_settings(self, group: str = "xp") -> None:
        """Bereich „Einstellungen“ mit aufgeklappter Gruppe."""
        self.area("settings")
        if self.page.locator(f"#setg-{group}").get_attribute("open") is None:
            self.click(f"#setg-{group} > summary")

    def save_settings(self) -> None:
        self.click("#btn-settings")
        self.idle()

    def fill(self, selector: str, text: str) -> None:
        self.page.locator(selector).fill(text, timeout=5000)

    def status(self) -> str:
        return self.text("#set-status")

    def reload(self) -> None:
        self.page.reload()
        self.idle()
