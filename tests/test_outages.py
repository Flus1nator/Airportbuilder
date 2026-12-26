"""Antwortet ein Dienst nicht, sagt das Programm auf Deutsch, was los ist, und danach geht es weiter wie vorher."""
import hashlib
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from airportbuilder import nrw, settings, tools
from airportbuilder.net import reason
from airportbuilder.project import load_project
from airportbuilder.server import start_server

from .e2e.fakenet import Answer, FakeNet, settle
from .e2e.world import install_tools, make_root, quiet_catalog

HOW = ["timeout", "429", "500", "html", "leer"]
MALLORCA = [39.05, 2.05, 39.95, 2.95]
# Woran man einen durchgereichten Python-Text erkennt
PYTHON = re.compile(r"\w+(Error|Exception)\b|Errno|HTTP Error|urlopen|Traceback|\.py\b|timed out|Too Many Requests|Internal Server|Expecting value|"
                    r"Network is|no element|not well-formed|mismatched|zip file|None|Name or service")


class App:
    """Laufendes Programm ohne Browser. use() benutzt einen Dienst so, wie es die Oberfläche tut."""

    def __init__(self, root, net) -> None:
        self.root, self.net = root, net
        self.srv, self.state, self.url = start_server(0)

    def post(self, path: str, body: dict) -> tuple[int, dict]:
        base, _, query = self.url.partition("?")
        req = urllib.request.Request(f"{base.rstrip('/')}{path}?{query}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as ex:
            return ex.code, json.loads(ex.read())

    def use(self, service: str) -> tuple[int, dict]:
        return self.post(*USE[service])


USE = {
    "overpass": ("/api/landmarks_scan", {"bbox": MALLORCA}), "wikidata": ("/api/landmarks_scan", {"bbox": MALLORCA}),
    "osm": ("/api/landmarks_osm", {"lat": 39.5, "lon": 2.5}), "luftbilder": ("/api/tiles/plan", {"tiles": [{"tile": "+39+003", "zl": 14, "all": True}]}),
    "update": ("/api/update_check", {}), "anbieter": ("/api/providers", {}), "simbrief": ("/api/route/simbrief", {"user": "Uebung"}),
    "commons": ("/api/photo_search", {"query": "Tower"}), "openverse": ("/api/photo_search", {"query": "Tower"}),
    **{s: ("/api/photo_search", {"query": "Tower", "lat": 51.5, "lon": 7.5}) for s in ("panoramax", "mapillary")},
    "geograph": ("/api/photo_search", {"query": "Tower", "lat": 51.5, "lon": -0.1}),        # nur in Großbritannien
    "fotos": ("/api/photo_fetch", {"ids": []}), "gateway": ("/api/scenery_search", {"icao": "EDXX"}),
    "simmarket": ("/api/scenery_search", {"icao": "EDXX"}),
    "lod2": ("/api/open", {"icao": "EDXX", "reload_buildings": True}), "werkzeuge": ("/api/tools_download", {})}


@pytest.fixture
def app(tmp_path, monkeypatch):
    net = FakeNet.install(monkeypatch)
    home = tmp_path / "heim"
    for name, sub in (("HOME", ""), ("USERPROFILE", ""), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (home / sub).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(home / sub))
    install_tools(monkeypatch, tmp_path / "programm" / "tools")
    quiet_catalog(monkeypatch)
    root = make_root(tmp_path, net.marks)
    settings.save_settings({"xplane_root": str(root), "mapillary_key": "MLY|" + "0" * 30, "geograph_key": "uebung0000"})
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for t in tools.TOOLS:
            z.writestr(f"tools/{tools.file_name(t)}", tools.MAGIC.get(sys.platform, b"") + b" Nachbau")
    data = archive.getvalue()
    monkeypatch.setattr(tools, "DOWNLOADS", {sys.platform: (tools.DOWNLOADS["linux"][0], hashlib.sha256(data).hexdigest())})
    net._werkzeuge = lambda url, *a: Answer(url, data, "application/zip")
    monkeypatch.setattr(time, "sleep", lambda s: None)      # die Pausen zwischen zwei Versuchen
    a = App(root, net)
    yield a
    settle(a.state)
    a.srv.shutdown()
    a.srv.server_close()
    assert not net.leaks


# Was der Nutzer danach lesen kann: Dienst und was mit ihm ist
NAMES = {"overpass": "OpenStreetMap", "wikidata": "Wikidata", "osm": "OpenStreetMap", "luftbilder": "PNOA", "update": "GitHub", "anbieter": "GitHub",
         "simbrief": "SimBrief", "commons": "Wikimedia Commons", "openverse": "Openverse",
         "panoramax": "Panoramax", "mapillary": "Mapillary", "geograph": "Geograph", "fotos": "Bildserver", "gateway": "X-Plane Scenery Gateway",
         "simmarket": "simMarket", "lod2": "NRW-LoD2", "werkzeuge": "Werkzeuge"}
WHY = re.compile(r"antwortet (gerade )?(nicht|mit Fehler \d+)|nicht erreichbar|überlastet|unverständliche Antwort|HTTP-Status \d+|gerade keine weiteren|"
                 r"beschädigt oder wurde verändert|kein brauchbares Bild")
# Eine Wartungsseite dieser Läden sieht aus wie eine Suche ohne Treffer. Das lässt sich nicht unterscheiden.
SAME_AS_NOTHING = {("simmarket", "html")}


def told(service: str, answer: dict, log: list[str]) -> str:
    """Die Stelle, an der die Oberfläche die Erklärung zeigt."""
    if "error" in answer:
        return answer["error"]
    if service == "luftbilder":
        t, = answer["tiles"]
        assert t["state"] == "ohne_quelle"                  # die Karte schreibt dazu, dass der Dienst nicht antwortet, und nennt den Hinweis
        return f"{t['hint']} antwortet nicht" if t["hint"] else ""
    if service == "lod2":
        return " ".join(log)                                # der Flughafen lädt trotzdem, das Protokoll sagt, was fehlt
    return " ".join([answer.get("note") or "", *(e.values() if isinstance(e := answer.get("errors", []), dict) else e)])


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("service", FakeNet.SERVICES)
def test_outage_is_explained(app, service, how):
    if service == "fotos":
        USE["fotos"][1]["ids"] = [p["id"] for p in app.use("commons")[1]["photos"] if p["source"] == "commons"][:1]
    if service == "werkzeuge":                              # fehlen, damit sie geladen werden
        for f in (app.root.parent / "programm" / "tools").iterdir():
            f.unlink()
    app.net.fail(service, how)
    status, answer = app.use(service)
    assert app.net.calls and status in (200, 400)
    text = told(service, answer, app.state.log_lines)
    if (service, how) not in SAME_AS_NOTHING:
        assert NAMES[service] in text and WHY.search(text), text
    for line in (text, *app.state.log_lines):
        assert not PYTHON.search(line), line
    app.net.fail(service, None)                             # der Dienst geht wieder: nichts Kaputtes aufgehoben
    status, answer = app.use(service)
    assert status == 200, answer
    good(service, answer, app)


def good(service: str, answer: dict, app: App) -> None:
    assert not answer.get("errors") and not answer.get("note")
    if service in ("overpass", "wikidata"):
        assert {x["id"] for x in answer["items"]} == set(app.net.landmark_ids)
    elif service == "luftbilder":
        assert [t["state"] for t in answer["tiles"]] == ["neu"] and not answer["tiles"][0]["hint"]
    elif service in ("commons", "openverse"):
        assert {"commons", "openverse"} <= {p["source"] for p in answer["photos"]}
    elif service in ("panoramax", "mapillary", "geograph"):
        assert service in {p["source"] for p in answer["photos"]}
    elif service == "fotos":
        assert [p["name"] for p in answer["photos"]] == ["Halle 1"]
    elif service == "werkzeuge":
        assert answer["missing"] == [] and all((app.root.parent / "programm" / "tools" / tools.file_name(i["name"])).stat().st_size for i in answer["items"])
    elif service == "lod2":
        assert len(answer["project"]["buildings"]) == 3 and not any("nicht verfügbar" in x for x in app.state.log_lines)
    elif service == "simbrief":
        assert [p["name"] for p in answer["points"]] == ["EDXX", "MITTE", "EDYY"]


@pytest.mark.parametrize("how,why", [
    ("timeout", "ist nicht erreichbar."), ("429", "ist gerade überlastet. Bitte später noch einmal versuchen."), ("500", "antwortet mit Fehler 500."),
    ("html", "hat eine unverständliche Antwort geschickt."), ("halb", "hat eine unverständliche Antwort geschickt.")])
def test_airport_opens_without_openstreetmap(app, monkeypatch, how, why):
    """halb: Overpass bricht lange Abfragen ab und liefert dann mit Status 200 nur einen Teil."""
    whole = app.net._overpass
    if how == "halb":
        monkeypatch.setattr(app.net, "_overpass", lambda *a: {"elements": [], "remark": "runtime error: Query timed out"})
    else:
        app.net.fail("overpass", how)
    status, answer = app.use("lod2")
    assert status == 200 and answer["project"]["buildings"] == []
    assert f"  Die Gebäude ließen sich nicht laden: OpenStreetMap {why}" in app.state.log_lines
    app.net.fail("overpass", None)
    monkeypatch.setattr(app.net, "_overpass", whole)
    status, answer = app.use("lod2")
    assert status == 200 and len(answer["project"]["buildings"]) == 3


def test_failed_openstreetmap_is_not_saved(app):
    """Sonst bliebe der Flughafen für immer ohne Gebäude: Die gespeicherte Fassung wird nicht noch einmal geladen."""
    app.net.fail("overpass", "timeout")
    status, answer = app.post("/api/open", {"icao": "EDXX"})
    assert status == 200 and answer["project"]["buildings"] == [] and load_project("EDXX") is None
    app.net.fail("overpass", None)
    status, answer = app.post("/api/open", {"icao": "EDXX"})
    assert status == 200 and len(answer["project"]["buildings"]) == 3 and len(load_project("EDXX").buildings) == 3


def test_failed_reload_keeps_the_saved_buildings(app):
    assert len(app.post("/api/open", {"icao": "EDXX"})[1]["project"]["buildings"]) == 3
    app.net.fail("overpass", "500")
    for f in app.state.cache_dir.glob("overpass_*.json"):
        f.unlink()
    status, answer = app.post("/api/open", {"icao": "EDXX", "reload_buildings": True})
    assert status == 200 and len(answer["project"]["buildings"]) == 3 and len(load_project("EDXX").buildings) == 3


def test_broken_building_file_of_older_versions_is_fetched_again(tmp_path, monkeypatch):
    """Bis 0.13.0 blieb eine Wartungsseite 180 Tage lang als Gebäudedatei liegen."""
    net = FakeNet.install(monkeypatch)
    f = tmp_path / "nrw_lod2" / nrw.tile_filename(370, 5638)
    f.parent.mkdir()
    f.write_bytes(b"<!DOCTYPE html><html><body>Wartung</body></html>")
    whole = (Path(__file__).parent / "data" / "lod2_sample.gml").read_bytes()
    monkeypatch.setattr(net, "_lod2", lambda url, *a: Answer(url, whole, "application/xml"))
    assert nrw.fetch_tile(370, 5638, tmp_path).read_bytes() == whole and len(net.calls) == 1
    nrw.fetch_tile(370, 5638, tmp_path)
    assert len(net.calls) == 1                              # die gute Fassung bleibt liegen


@pytest.mark.parametrize("ex,text", [
    (urllib.error.HTTPError("https://x", 429, "Too Many", None, None), "ist gerade überlastet. Bitte später noch einmal versuchen."),
    (urllib.error.HTTPError("https://x", 503, "Unavailable", None, None), "ist gerade überlastet. Bitte später noch einmal versuchen."),
    (urllib.error.HTTPError("https://x", 404, "Not Found", None, None), "antwortet mit Fehler 404."),
    (TimeoutError("timed out"), "ist nicht erreichbar."), (urllib.error.URLError("x"), "ist nicht erreichbar."),
    (ValueError("Expecting value"), "hat eine unverständliche Antwort geschickt."), (KeyError("tree"), "hat eine unverständliche Antwort geschickt.")])
def test_reason_is_german(ex, text):
    assert reason(ex) == text
