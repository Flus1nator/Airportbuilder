"""Bedient das eigene Fenster des fertigen Programms unter Windows (WebView2), aufgerufen von check_program.py.

Alle übrigen Oberflächentests laufen in einem normalen Browser. Das Fenster öffnet dafür nur hier eine Fernsteuerung
(Umgebungsvariable, siehe app.py; die von WebView2 selbst übergeht pywebview). Nicht prüfbar sind die Ordnerdialoge des Systems („Fotos speichern“, „Erweiterung speichern“)."""
import subprocess
import sys
import time
import urllib.request

from .check_dsftool import NEW, _ring

DEBUG_PORT = 9333
ENV = {"AIRPORTBUILDER_FENSTERTEST": str(DEBUG_PORT)}
AREAS = ("airport", "orthos", "landmarks", "route", "changes", "settings")
WAIT = 60_000


def project() -> dict:
    """Vorher gespeichert: So fragt das Öffnen des Flughafens nicht im Internet nach."""
    return {"icao": "EDXX", "base": {"kind": "default", "choices": {}}, "buildings": [
        {"id": n, "name": n, "ring": _ring(at), "category": "hangar", "height_m": 8, "source": "manual"} for n, at in NEW.items()]}


def clipboard() -> str:
    return subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                          capture_output=True, timeout=60).stdout.decode("utf-8", "replace")


def drive(page, copied=clipboard) -> None:
    """Alle Bereiche öffnen, dann ein Gebäude im Baukasten und den Prompt für Claude in die Zwischenablage."""
    errors: list[str] = []
    page.set_default_timeout(WAIT)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.locator("#busy").wait_for(state="hidden")
    for area in AREAS:
        page.locator(f'header [data-area="{area}"]').click()
        page.locator("#busy").wait_for(state="hidden")
        assert page.locator(f'header [data-area="{area}"]').is_visible()
    page.locator('header [data-area="airport"]').click()
    if "open" not in (page.locator("#step-airport").get_attribute("class") or "").split():
        page.locator("#step-airport .step-head").click()
    page.locator("#icao").fill("EDXX")
    page.locator("#icao").press("Enter")
    page.wait_for_function("() => S.project?.icao === 'EDXX'")
    page.locator("#busy").wait_for(state="hidden")
    if "open" not in (page.locator("#step-buildings").get_attribute("class") or "").split():
        page.locator("#step-buildings .step-head").click()
    page.locator("#b-list li").first.click()
    page.locator("#be-change").click()
    page.locator("#pb-root:not(.hidden) #pb-body label").first.wait_for()
    page.locator("#busy").wait_for(state="hidden")
    page.locator("#pb-claude").click()
    page.locator("#cl-wish").fill("Tor nach links – größer")
    page.locator("#cl-show").click()
    page.wait_for_function("() => document.querySelector('#cl-prompt')?.value.includes('Tor nach links')")
    text = page.locator("#cl-prompt").input_value()
    page.locator("#cl-copy").click()
    page.locator(".cl-log", has_text="Der Prompt ist kopiert.").wait_for()
    got = copied()
    assert got.replace("\r\n", "\n").strip() == text.strip(), f"In der Zwischenablage steht etwas anderes: {got[:300]!r}"
    assert not errors, errors


def check() -> None:
    from playwright.sync_api import sync_playwright
    address, end = f"http://127.0.0.1:{DEBUG_PORT}", time.monotonic() + 90
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        try:
            opener.open(address + "/json/version", timeout=2).close()
            break
        except OSError:
            assert time.monotonic() < end, "Das Fenster lässt sich nicht fernsteuern (WebView2 hat den Port nicht geöffnet)"
            time.sleep(.5)
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(address)
        page = next(x for c in browser.contexts for x in c.pages if x.url.startswith("http://127.0.0.1:"))
        try:
            drive(page)
        except BaseException:
            page.screenshot(path="fenster.png")
            raise
    print("Fenster: alle Bereiche, Baukasten und Zwischenablage unter", sys.platform)
