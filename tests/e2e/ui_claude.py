"""Bedienung von „Claude um Hilfe bitten“ und des Baukastens, soweit die Tests ihn dafür brauchen."""
import json
import urllib.request

from .ui_base import WAIT, BaseUi

WAY_NAMES = {"prompt": "Prompt kopieren", "desktop": "Claude Desktop", "api": "API-Schlüssel"}
RECIPE = "window.AB_photo.state.recipe"


class ClaudeUi(BaseUi):
    def set_claude_way(self, way: str) -> None:
        self.area("settings")
        if self.page.locator("#setg-claude").get_attribute("open") is None:
            self.click("#setg-claude > summary")
        self.click(f'label.radio:has(input[name="claude-way"][value="{way}"])')
        self.idle()

    def open_builder(self, height: float = 8) -> None:
        """Gebäude aus EDXX in den Baukasten holen und auf eine bekannte Höhe stellen."""
        self.open_airport("EDXX")
        self.step("buildings")
        self.click("#b-list li")
        self.idle()
        self.click("#be-change")
        self.page.locator("#pb-root:not(.hidden) #pb-body label").first.wait_for(timeout=WAIT * 1000)
        self.idle()
        field = self.page.locator("#pb-body label", has_text="Höhe (m)").locator("input").first
        field.fill(str(height))
        field.press("Enter")
        self.page.wait_for_function(f"(h) => {RECIPE}.bodies[0].h === h", arg=height)
        self.idle()

    def open_builder_with_photo(self, photo) -> None:
        self.open_builder()
        self.page.locator("#pb-file").set_input_files(str(photo))
        self.page.wait_for_function(f"() => {RECIPE}.photos.length === 1")
        self.idle()

    def building_height(self) -> float:
        return self.page.evaluate(f"() => {RECIPE}.bodies[0].h")

    def open_claude(self) -> None:
        if not self.page.locator(".cl-root:not(.hidden)").count():
            self.click("#pb-claude")
        self.page.locator(".cl-log .cl-msg").first.wait_for(timeout=WAIT * 1000)
        self.idle()

    def first_chat_line(self) -> str:
        return self.page.locator(".cl-log .cl-msg").first.text_content()

    def send_wish(self, wish: str) -> None:
        """Den Wunsch auf dem gewählten Weg abschicken. Bei Claude Desktop schreibt man ihn dort, hier ist nichts zu tun."""
        way = self.page.evaluate("() => S.settings.claude_way || 'prompt'")
        if way != "desktop":
            self.page.locator("#cl-wish").fill(wish)
            self.click("#cl-show" if way == "prompt" else "#cl-send")
        self.idle()

    def bridge(self, path: str, body: dict) -> dict:
        """Wie die Erweiterung in Claude Desktop beim Programm anfragen."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.app.srv.server_address[1]}/api/bridge/{path}", json.dumps(body).encode(),
                                     {"X-Token": self.state.token, "Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=WAIT) as r:
            return json.loads(r.read())

    def proposals(self) -> int:
        return self.page.locator(".cl-card").count()

    def receive_proposal(self, way: str, answer: str) -> None:
        self.open_claude()
        before = self.proposals()
        if way == "prompt":
            self.click("#cl-paste")
            self.page.locator("#cl-answer").fill(answer)
            self.click("#cl-read")
        elif way == "desktop":
            self.page.wait_for_function("() => window.AB_claude.sent() !== ''", timeout=WAIT * 1000)
            ident = self.bridge("model", {})["id"]
            self.bridge("propose", {"id": ident, "change": json.loads(answer)})
        else:
            self.page.locator("#cl-wish").fill("höher")
            self.page.locator("#cl-wish").press("Enter")
        self.page.locator(".cl-card").nth(before).wait_for(timeout=WAIT * 1000)
        self.idle()

    def answer_card(self, label: str) -> None:
        self.page.locator(".cl-card").last.get_by_role("button", name=label, exact=True).click(timeout=WAIT * 1000)
        self.idle()

    def wait_for_text(self, selector: str, part: str) -> None:
        self.page.wait_for_function("([s, t]) => document.querySelector(s)?.textContent.includes(t)", arg=[selector, part], timeout=WAIT * 1000)

    def value(self, selector: str) -> str:
        return self.page.locator(selector).input_value()

    # -------------------------------------------------------------- Auftragsfenster „Mit Claude“

    def task_open(self, area: str) -> None:
        self.area(area)
        self.click(f'[data-task="{area}"]')
        self.page.locator("#ct-root:not(.hidden) #ct-start:not([disabled])").wait_for(timeout=WAIT * 1000)
        self.idle()

    def task_start(self, wish: str) -> None:
        self.page.locator("#ct-wish").fill(wish)
        self.click("#ct-start")
        self.idle()

    def task_read(self, answer: str) -> None:
        self.page.locator("#ct-answer").fill(answer)
        self.click("#ct-read")
        self.idle()

    def task_names(self) -> list[str]:
        return self.page.locator("#ct-list .ct-name").all_text_contents()

    def task_wait(self, count: int) -> None:
        self.page.wait_for_function("(n) => document.querySelectorAll('#ct-list li').length === n", arg=count, timeout=WAIT * 1000)
        self.idle()

    def task_take(self) -> None:
        self.click("#ct-take")
        self.idle()

    def task_undo(self) -> None:
        self.click("#ct-undo")
        self.idle()
