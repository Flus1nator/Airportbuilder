"""Bedienung des Reiters „Tools“: Pakete schalten, zusammenführen, Deepdive."""
from __future__ import annotations

from .ui_base import BaseUi


class ToolsUi(BaseUi):
    def tools_step(self, name: str) -> None:
        """Reiter „Tools“, Schritt aufklappen (pt-check, pt-list, pt-merge, pt-dive)."""
        self.area("tools")
        self.step(name)

    def tool_row(self, name: str) -> str:
        return f'#pt-list li:has-text("{name}")'

    def tool_apply(self) -> None:
        """„Übernehmen“, im Dialog „Jetzt importieren“ und auf das Ende warten."""
        self.click("#pt-apply")
        self.idle()
        self.tool_import()

    def tool_import(self) -> None:
        self.answer("Jetzt importieren")
        self.job_done()

    def tool_dive(self, path) -> None:
        self.tools_step("pt-dive")
        self.fill("#pt-dive-path", str(path))
        self.click("#pt-dive-open")
        self.page.locator("#pt-tree li[data-key]").first.wait_for()
        self.idle()

    def tool_leaf(self, key: str) -> str:
        return f'#pt-tree li[data-key="{key}"]'

    def tool_undo(self, change: str) -> None:
        """Eine Änderung unter „Änderungen“ endgültig zurücknehmen."""
        self.area("changes")
        self.click(f'#ch-list .ch-card[data-id="{change}"] [data-do="delete"]')
        self.click("#ask-buttons .danger")
        self.job_done()
