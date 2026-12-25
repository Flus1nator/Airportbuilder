"""Bedienung des Bereichs „Landmarken“: erzeugen, ändern, übernehmen."""
from .ui_base import BaseUi

TOWERS = ["Leuchtturm Nord", "Leuchtturm Süd", "Leuchtturm Ost"]


class LandmarksUi(BaseUi):
    def make_landmarks(self, count: int, first: int = 0) -> None:
        """Die Leuchttürme der Kachel +39+002 untersuchen und `count` davon erzeugen. Endet bei „Ansehen und verbessern“."""
        self.scan_region("+39+002")
        self.area("landmarks")
        self.step("lm-pick")
        for name in TOWERS[first:first + count]:
            self.page.get_by_role("checkbox", name=name, exact=True).check()
        self.click("#lm-check")
        self.idle()
        self.click("#lm-build")
        self.page.locator("#lm-made li[data-id]").first.wait_for(timeout=30000)
        self.idle()

    def edit_landmark(self, index: int) -> None:
        """Eine erzeugte Landmarke im Baukasten ändern und merken."""
        self.step("lm-view")
        self.page.locator("#lm-made .lm-sel").nth(index).click()
        self.click("#lm-change")
        self.page.locator("#pb-root").wait_for()
        self.idle()
        self.click('[data-pb-add="box"]')
        self.click("#pb-save")
        self.page.locator("#pb-root").wait_for(state="hidden", timeout=30000)
        self.idle()

    def commit_landmarks(self) -> None:
        """Erzeugte Landmarken in die Bibliothek und nach X-Plane übernehmen."""
        self.step("lm-import")
        self.click("#lm-commit")
        self.page.locator("#lm-note", has_text="In X-Plane importiert").wait_for(timeout=30000)
        self.job_done()

    def made(self) -> int:
        return self.page.locator("#lm-made li[data-id]").count()
