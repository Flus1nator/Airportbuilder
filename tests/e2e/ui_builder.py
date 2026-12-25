"""Bedienung von Baukasten und „Gebäude aus Fotos“."""
from .ui_base import BaseUi


class BuilderUi(BaseUi):
    def files(self, selector: str, *paths) -> None:
        with self.page.expect_file_chooser() as chooser:
            self.click(selector)
        chooser.value.set_files([str(p) for p in paths])
        self.idle()

    def computed(self, seconds: float = 60) -> None:
        """Wartet, bis „Gebäude aus Fotos“ fertig gerechnet hat."""
        self.idle()                                         # erst jetzt steht „running“
        self.page.wait_for_function("() => !window.AB_auto.state.running", timeout=seconds * 1000)
        self.idle()

    def auto_ready(self) -> None:
        self.page.wait_for_function("() => !document.querySelector('#ab-root').classList.contains('hidden')")
        self.idle()

    def bodies(self) -> list[dict]:
        return self.page.evaluate("() => window.AB_photo.state.recipe.bodies")

    def builder_ready(self) -> None:
        self.page.wait_for_function("() => !document.querySelector('#pb-root').classList.contains('hidden')")
        self.idle()
