"""Fixtures der Oberflächentests: Programm im Testordner, Browser, Fehlerwächter."""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

from airportbuilder import changes, landmarks, server, settings, userlib
from airportbuilder.server import start_server

from . import ledger as books
from .fakenet import FakeNet, shut_out
from .ui_base import WAIT, BaseUi
from .world import install_tools, make_root, quiet_catalog

HERE = Path(__file__).parent
BROWSER = os.environ.get("AB_BROWSER", "chromium")
TILE_HOSTS = re.compile(r"^https://(tile\.openstreetmap\.org|nwy-tiles-api\.prod\.newaydata\.com|api\.tiles\.openaip\.net)/")


def _parts() -> tuple[type, ...]:
    """Klassen aus ui_<bereich>.py. So ändert keine Aufgabe die Klasse einer anderen."""
    out = []
    for f in sorted(HERE.glob("ui_*.py")):
        m = importlib.import_module(f"{__package__}.{f.stem}")
        out += [c for n, c in vars(m).items() if n.endswith("Ui") and isinstance(c, type) and c is not BaseUi and c.__module__ == m.__name__]
    return tuple(out)


Ui = type("Ui", (*_parts(), BaseUi), {})


# ------------------------------------------------------------------ Bericht für gate.py

def pytest_configure(config):
    config.addinivalue_line("markers", "seconds(n): Test darf länger als 60 Sekunden dauern")


def pytest_collection_modifyitems(items):
    mine = [i for i in items if HERE in i.path.parents]
    books.RUN.collected = len(mine)
    for i in mine:
        if not i.get_closest_marker("timeout"):
            i.add_marker(pytest.mark.timeout(max(60, WAIT * 6)))
    if shard := os.environ.get("AB_SHARD"):              # „2/4“: dieser Rechner macht jeden vierten Test ab dem zweiten
        n, of = map(int, shard.split("/"))
        items[:] = [i for i in items if i not in mine] + mine[n - 1::of]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    rep = yield
    if HERE not in item.path.parents:
        return rep
    setattr(item, f"rep_{rep.when}", rep)
    run, name = books.RUN, f"{item.path.name}::{item.name}"
    if rep.skipped:
        run.skipped.append(name)
    elif rep.failed and name not in run.failed:
        run.failed.append(name)
    elif rep.when == "teardown" and name not in run.failed and name not in run.skipped:
        run.passed.append(name)
    return rep


def pytest_sessionfinish(session):
    if books.RUN.collected and not hasattr(session.config, "workerinput") and getattr(session.config.option, "dist", "no") != "no":
        return                                  # der Verteiler selbst führt keine Tests aus
    books.RUN.write()


# ------------------------------------------------------------------ Programm

@pytest.fixture(autouse=True)
def quiet_threads(monkeypatch):
    """Ein Fehler in einem Nebenthread lässt den Test scheitern."""
    seen = []
    monkeypatch.setattr(threading, "excepthook", lambda a: seen.append(f"{a.thread.name if a.thread else '?'}: {a.exc_type.__name__}: {a.exc_value}"))
    yield seen
    assert not seen, "Fehler in einem Nebenthread: " + "; ".join(seen)


@pytest.fixture(scope="session", autouse=True)
def barrier():
    """Auch zwischen zwei Tests, wenn FakeNet gerade nicht eingebaut ist, erreicht niemand das Internet."""
    with pytest.MonkeyPatch.context() as m:
        shut_out(m)
        yield


@pytest.fixture
def net(monkeypatch, barrier):
    n = FakeNet.install(monkeypatch)
    yield n
    n.release()
    assert not n.leaks, f"Nicht nachgebildete Adressen: {n.leaks}"


class App:
    """Laufendes Programm mit eigenem X-Plane-Ordner."""

    def __init__(self, root: Path, net: FakeNet) -> None:
        self.root, self.net = root, net
        self._given = {d.name for d in (root / "Custom Scenery").iterdir()}
        self.srv = None
        self.start()
        net.job_running = lambda: (j := self.state.orthos.job) is not None and not j.finished

    def start(self, port: int = 0) -> None:
        self.srv, self.state, self.url = start_server(port)
        self.state.browser_mode = True

    def stop(self) -> None:
        if self.srv is not None:
            self.srv.shutdown()
            self.srv.server_close()
            self.srv = None

    def restart(self) -> None:
        port = self.srv.server_address[1]
        self.stop()
        self.start(port)

    def packs(self) -> list[str]:
        """Ordner, die der Airportbuilder in Custom Scenery angelegt hat."""
        return sorted(d.name for d in (self.root / "Custom Scenery").iterdir() if d.is_dir() and d.name not in self._given)

    def ini(self) -> list[str]:
        text = (self.root / "Custom Scenery" / "scenery_packs.ini").read_bytes().decode("utf-8")
        return [x for x in text.splitlines() if x.startswith("SCENERY_PACK")]

    def changes(self) -> list[dict]:
        """Änderungen, neueste zuerst, ohne das Sammelprotokoll älterer Pakete. „landmarks“: Kennungen der erzeugten Landmarken."""
        out = []
        for c in changes.all_changes():
            if c["id"] == changes.LEGACY:
                continue
            items = c["groups"].get("landmarks", {}).get("items", [])
            ids = [i for it in items for i in landmarks.pack_ids(Path(it.get("where") or it.get("target") or ""))]
            out.append({**c, "landmarks": ids})
        return out

    def library(self) -> list[str]:
        d = userlib.default_dir()
        return sorted(str(p.relative_to(d)) for p in d.rglob("*") if p.is_file()) if d.is_dir() else []

    def xplane_tree(self) -> dict[str, str]:
        """Pfad und Prüfsumme jeder Datei, ohne den Arbeitsordner und die Sicherungskopien der scenery_packs.ini.

        Die Kopien legt das Programm absichtlich an und lässt sie liegen, X-Plane beachtet sie nicht."""
        work = self.root / "Output" / "Airportbuilder"
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.root.rglob("*")) if p.is_file() and work not in p.parents and not re.fullmatch(r"scenery_packs\.airportbuilder_.*\.bak", p.name)}


@pytest.fixture
def world(tmp_path, monkeypatch, net) -> Path:
    """X-Plane-Ordner und Einstellungen, bevor das Programm startet."""
    home = tmp_path / "heim"
    for name, sub in (("HOME", ""), ("USERPROFILE", ""), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (home / sub).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(home / sub))
    install_tools(monkeypatch, tmp_path / "programm" / "tools")
    if hasattr(settings, "broken_file"):
        monkeypatch.setattr(settings, "broken_file", None)
    quiet_catalog(monkeypatch)
    root = make_root(tmp_path, net.marks)
    settings.save_settings({"xplane_root": str(root)})
    return root


@pytest.fixture
def app(world, net):
    before = set(threading.enumerate())
    a = App(world, net)
    yield a
    net.release()
    for j in (a.state.orthos.job, a.state.auto):
        if j is not None and not j.finished and hasattr(j, "stop") and hasattr(j.stop, "set"):
            j.stop.set()
    a.stop()
    # Was hier noch läuft, würde in den nächsten Test hineinwirken
    end = time.monotonic() + 20
    left = [t for t in threading.enumerate() if t not in before and not re.search(r"_\d+$", t.name)]     # Pools („kachel_0“) warten nur auf Arbeit
    for t in left:
        t.join(max(0, end - time.monotonic()))
    assert not [t.name for t in left if t.is_alive()], "Nebenthreads laufen nach dem Test weiter"


# ------------------------------------------------------------------ Browser

@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        opt: dict = {}
        if BROWSER == "chromium":
            opt["args"] = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]        # 3D ohne Grafikkarte
            path = os.environ.get("AB_CHROMIUM") or ("/opt/pw-browsers/chromium" if Path("/opt/pw-browsers/chromium").exists() else "")
            if path:
                opt["executable_path"] = path
        b = getattr(p, BROWSER).launch(**opt)
        yield b
        b.close()


@pytest.fixture
def ledger(request):
    """Buch dieses Tests. Nach einem bestandenen Test kommt es in das Buch des ganzen Laufs."""
    book = books.Ledger()
    yield book
    rep = getattr(request.node, "rep_call", None)
    if "counts" not in request.fixturenames:    # Tests der Testumgebung selbst zählen nicht als Bedienung
        books.RUN.ledger.add(book, bool(rep and rep.passed))


@pytest.fixture
def counts():
    """Wer diese Fixture anfordert, prüft die Testumgebung: Seine Klicks zählen nicht für gate.py."""


def _grey() -> bytes:
    import io
    out = io.BytesIO()
    Image.new("RGB", (256, 256), "#777").save(out, "PNG")
    return out.getvalue()


GREY = _grey()


@pytest.fixture
def ui(app, browser, ledger, request):
    ctx = browser.new_context(viewport={"width": 1500, "height": 950}, accept_downloads=True, locale="de-DE")
    ctx.set_default_timeout(WAIT * 1000)
    page = ctx.new_page()
    u = Ui(page, app.url, app.net, app.state, ledger)
    u.app = app

    def outside(route):
        url = route.request.url
        if TILE_HOSTS.match(url):
            return route.fulfill(body=GREY, content_type="image/png")
        u.foreign.append(url)
        return route.abort()

    ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), outside)
    cdp = ctx.new_cdp_session(page) if BROWSER == "chromium" else None
    if cdp:
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
    u.open()
    yield u
    found = []
    rep = getattr(request.node, "rep_call", None)
    try:
        if cdp:
            ledger.functions.update(_functions(cdp))
        found = u.finish()
        if found or not (rep and rep.passed):
            _keep_evidence(request.node.name, u, app, found)
    finally:
        with contextlib.suppress(Exception):
            ctx.close()
    assert not found, "\n".join(found)


def _functions(cdp) -> dict[str, bool]:
    """Benannte Funktionen der eigenen Skripte: gelaufen oder nicht."""
    out: dict[str, bool] = {}
    for s in cdp.send("Profiler.takePreciseCoverage")["result"]:
        name = s["url"].rpartition("/static/")[2]
        if s["url"].startswith("http://127.0.0.1") and name and not name.startswith("vendor/"):
            for f in s["functions"]:
                if f["functionName"]:
                    key = f"{name}:{f['functionName']}"
                    out[key] = out.get(key, False) or any(r["count"] for r in f["ranges"])
    return out


def _keep_evidence(name: str, u: BaseUi, app: App, found: list[str]) -> None:
    folder = Path(os.environ.get("AB_E2E_OUT") or HERE.parents[1] / "build" / "e2e")
    folder.mkdir(parents=True, exist_ok=True)
    base = folder / re.sub(r"[^\w.-]+", "_", name)[:100]
    with contextlib.suppress(Exception):
        u.page.screenshot(path=f"{base}.png", timeout=5000)
    lines = ["Funde:", *found, "", "Protokoll:", *app.state.log_lines, "", "Konsole:", *u.console, "", "Abrufe:", *app.net.calls]
    Path(f"{base}.txt").write_text("\n".join(lines), encoding="utf-8")
