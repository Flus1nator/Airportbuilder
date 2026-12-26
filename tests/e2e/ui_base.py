"""Bedienung der Oberfläche in einem Test: Grundfunktionen für alle Bereiche.

Helfer eines Bereichs stehen in `ui_<bereich>.py`, in einer Klasse, deren Name auf „Ui“ endet. conftest.py setzt sie zusammen."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page

from .ledger import Ledger

# Sekunden bis zum Aufgeben. Großzügig: Die Rechner von GitHub sind langsam. AB_WAIT hilft, wenn nebenher anderes läuft
WAIT = float(os.environ.get("AB_WAIT") or 20)
QUIET = "window.__ab && window.__ab.pending === 0 && document.querySelector('#busy')?.classList.contains('hidden')"


class BaseUi:
    page: Page
    url: str

    def __init__(self, page: Page, url: str, net, state, ledger: Ledger) -> None:
        self.page, self.url, self.net, self.state, self.ledger = page, url, net, state, ledger
        self.problems: list[str] = []           # Fehler der Seite seit der letzten Prüfung
        self.console: list[str] = []            # alles, was die Konsole meldete, für die Ablage nach einem Fehlschlag
        self.downloads: list[str] = []
        self.foreign: list[str] = []
        self._expected: dict[str, bool] = {}    # Muster -> eingetreten?
        self._native: list[str] = []            # Browser-Dialoge, die noch kein Test angesehen hat
        self._accept: str | bool = False
        self._listen()

    # -------------------------------------------------------------- Fehlerwächter

    def _listen(self) -> None:
        p = self.page
        p.expose_binding("__abTell", lambda _, kind, keys: getattr(self.ledger, kind).update(keys))
        p.add_init_script(path=str(Path(__file__).with_name("ledger.js")))
        p.on("pageerror", lambda e: self._report(f"Fehler in der Seite: {e}"))
        p.on("console", self._heard)
        p.on("response", self._answered)
        p.on("request", lambda r: self.ledger.routes.add(urlsplit(r.url).path) if urlsplit(r.url).path.startswith("/api/") else None)
        p.on("dialog", self._dialog)
        p.on("download", lambda d: self.downloads.append(d.suggested_filename))

    def _report(self, text: str) -> None:
        for pat in self._expected:
            if re.search(pat, text):
                self._expected[pat] = True
                return
        self.problems.append(text)

    def _heard(self, m) -> None:
        self.console.append(f"{m.type}: {m.text}")
        # Zu Antworten mit Fehlercode sagt _answered mehr, fremde Adressen meldet die Weiche in conftest.py
        if m.type == "error" and not m.text.startswith("Failed to load resource"):
            self._report(f"Konsole: {m.text}")

    def _answered(self, r) -> None:
        path = urlsplit(r.url).path
        if r.status < 400 or (path == "/api/route/tile" and r.status == 404):
            return
        if self.net.is_offline and r.status == 400 and path in ("/api/update_check", "/api/providers"):
            return
        try:
            text = r.text()[:300]
        except Error:
            text = ""
        self._report(f"Antwort {r.status} von {path}: {text}")

    def _dialog(self, d) -> None:
        self._native.append(d.message)
        if d.type != "alert" and self._accept is not False:
            d.accept(self._accept) if isinstance(self._accept, str) else d.accept()
        elif d.type in ("alert", "beforeunload"):
            d.accept()
        else:
            d.dismiss()
        self._accept = False

    def expect_error(self, pattern: str) -> None:
        """Ein Fehler mit diesem Text ist gewollt. Bleibt er aus, scheitert der Test am Ende."""
        self._expected[pattern] = False

    def check_errors(self) -> None:
        self.page.evaluate("() => new Promise((ok) => setTimeout(() => requestAnimationFrame(ok), 0))")
        found, self.problems = self.problems, []
        assert not found, "\n".join(found)

    def finish(self) -> list[str]:
        """Prüfung nach dem Test."""
        out = []
        try:
            self.check_errors()
        except (AssertionError, Error) as ex:
            out.append(str(ex))
        out += [f"Browser-Dialog, den der Test nicht angesehen hat: {t}" for t in self._native]
        out += [f"Fremde Adresse im Browser: {u}" for u in self.foreign]
        out += [f"Erwarteter Fehler blieb aus: {p}" for p, seen in self._expected.items() if not seen]
        return out

    # -------------------------------------------------------------- Warten

    def _until(self, js: str, what: str, seconds: float = WAIT, arg=None) -> None:
        try:
            self.page.wait_for_function(js, arg=arg, timeout=seconds * 1000)
        except Error as ex:
            raise AssertionError(f"{what} nach {seconds:.0f} Sekunden: {self.text('#busy-text')!r}, Protokoll: {self.text('#log')[-400:]!r}") from ex

    def idle(self) -> None:
        """Keine Anfrage offen, keine Wartemeldung sichtbar und ein Bild neu gezeichnet."""
        self._until(QUIET, "Die Oberfläche arbeitet noch")
        self.page.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")
        self._until(QUIET, "Die Oberfläche arbeitet noch")

    def job_done(self, seconds: float = max(45, WAIT * 2)) -> None:
        """Wartet auf das Ende von Erzeugung, Import oder Rücknahme und auf die Anzeige danach."""
        end = time.monotonic() + seconds
        running = lambda: any(j is not None and not j.finished for j in (self.state.orthos.job, self.state.task, self.state.auto))    # noqa: E731
        self.idle()                             # der Klick davor ist jetzt beim Server angekommen
        while running() or self.page.evaluate("RT.running"):                    # die Anzeige fragt nur alle 1,2 Sekunden nach
            assert time.monotonic() < end, f"Der Auftrag läuft nach {seconds:.0f} Sekunden noch."
            self.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
        self.idle()

    # -------------------------------------------------------------- Bedienen

    def open(self) -> None:
        self.page.goto(self.url)
        self.idle()

    def area(self, name: str) -> None:
        self.click(f'header [data-area="{name}"]')
        self.idle()

    def step(self, name: str) -> None:
        """Schritt aufklappen, falls er zu ist. Der Bereich muss offen sein."""
        if "open" not in (self.page.locator(f"#step-{name}").get_attribute("class") or "").split():
            self.click(f"#step-{name} .step-head")
        self.idle()

    def click(self, selector: str, button: str = "left") -> None:
        self.page.locator(selector).first.click(button=button, timeout=WAIT * 1000)

    def fill(self, selector: str, text: str) -> None:
        self.page.locator(selector).fill(text)

    def check(self, selector: str, on: bool = True) -> None:
        self.page.locator(selector).set_checked(on, timeout=WAIT * 1000)

    def pick(self, selector: str, value: str) -> None:
        """Eintrag einer Auswahlliste mit den Pfeiltasten wählen: select_option() wäre keine echte Eingabe."""
        box = self.page.locator(selector)
        values = box.evaluate("(s) => [...s.options].map((o) => o.value)")
        steps = values.index(value) - box.evaluate("(s) => s.selectedIndex")
        box.focus()
        for _ in range(abs(steps)):
            box.press("ArrowDown" if steps > 0 else "ArrowUp")
        assert box.input_value() == value

    def text(self, selector: str) -> str:
        """Text auch aus zugeklappten Teilen."""
        found = self.page.locator(selector)
        return found.evaluate_all("(all) => (all[0]?.textContent || '').trim()")

    def resize(self, w: int, h: int) -> None:
        self.page.set_viewport_size({"width": w, "height": h})
        self.idle()

    # -------------------------------------------------------------- Dialoge

    def accept_next(self, text: str | bool = True) -> None:
        """Die nächste Rückfrage des Browsers (confirm, prompt) bestätigen. Sonst wird sie abgelehnt."""
        self._accept = text

    def dialog(self) -> str:
        """Text der offenen Rückfrage oder der letzten Meldung des Browsers."""
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            if self.page.locator("#ask[open]").count():
                return self.text("#ask-title") + "\n" + self.text("#ask-text")
            if self._native:
                return self._native.pop()
            self.page.evaluate("() => new Promise((ok) => requestAnimationFrame(ok))")
        raise AssertionError("Es ist kein Dialog erschienen.")

    def dialog_buttons(self) -> list[str]:
        self.page.locator("#ask[open]").wait_for(timeout=WAIT * 1000)
        return self.page.locator("#ask-buttons button").all_text_contents()

    def answer(self, button_text: str) -> None:
        self.page.locator("#ask[open]").wait_for(timeout=WAIT * 1000)
        self.page.locator("#ask-buttons").get_by_role("button", name=button_text, exact=True).click(timeout=WAIT * 1000)

    # -------------------------------------------------------------- Karte

    def _view(self, lat: float, lon: float, zoom: float) -> None:
        self.page.evaluate("([a, b, z]) => map.setView([a, b], z, { animate: false })", [lat, lon, zoom])
        self.idle()

    def show_tile(self, tile: str) -> None:
        """Karte so stellen, dass der Rahmen ganz in der Kachel liegt."""
        lat, lon = int(tile[:3]), int(tile[3:])
        self._view(lat + .5, lon + .5, 9)
        s, w, n, e = self.page.evaluate("() => frameBox().bbox")
        for zoom in (10, 11, 12):
            if s >= lat and w >= lon and n <= lat + 1 and e <= lon + 1:
                return
            self._view(lat + .5, lon + .5, zoom)
            s, w, n, e = self.page.evaluate("() => frameBox().bbox")
        assert s >= lat and w >= lon and n <= lat + 1 and e <= lon + 1, "Der Rahmen passt nicht in die Kachel."

    def click_map(self, lat: float, lon: float, button: str = "left") -> None:
        """Echter Klick auf die Karte. Liegt die Stelle außerhalb oder unter einem Bedienfeld, wird die Karte verschoben."""
        spot = """([a, b]) => { const p = map.latLngToContainerPoint([a, b]), r = map.getContainer().getBoundingClientRect();
            const x = r.left + p.x, y = r.top + p.y, e = document.elementFromPoint(x, y);
            return { x, y, free: p.x > 20 && p.y > 20 && p.x < r.width - 20 && p.y < r.height - 20 && !!e && map.getContainer().contains(e) && !e.closest('.leaflet-control, #map-legend') }; }"""
        at = self.page.evaluate(spot, [lat, lon])
        if not at["free"]:
            self._view(lat, lon, self.page.evaluate("() => map.getZoom()"))
            at = self.page.evaluate(spot, [lat, lon])
        assert at["free"], f"Die Stelle {lat}, {lon} ist auf der Karte verdeckt."
        self.page.mouse.click(at["x"], at["y"], button=button)
        self.idle()

    def selected_tiles(self) -> list[str]:
        return self.page.evaluate("() => [...OT.sel].sort()")

    # -------------------------------------------------------------- Lage der Knöpfe

    def buttons_outside_view(self) -> list[str]:
        """Knöpfe, die auch nach dem Scrollen nicht erreichbar sind: abgeschnitten oder von etwas anderem verdeckt."""
        return self.page.evaluate("""() => {
          const out = [];
          for (const b of document.querySelectorAll('button, summary, select, input:not([type=hidden])')) {
            if (!b.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || b.closest('.leaflet-control')) continue;
            b.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
            const r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
            if (!r.width || !r.height) continue;
            const hit = document.elementFromPoint(x, y);
            const inside = r.left >= -1 && r.top >= -1 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1;
            if (!inside || !hit || !(b.contains(hit) || hit.contains(b) || hit.closest('label')?.control === b)) out.push(b.id ? '#' + b.id : `${b.closest('[id]')?.id}: ${b.textContent.trim().slice(0, 40)}`);
          }
          return out; }""")
