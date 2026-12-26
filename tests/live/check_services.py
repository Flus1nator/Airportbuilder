"""Echte Internetdienste, jeder mit einer kleinen Anfrage: Antworten sie noch so, wie die Nachbildung in den Tests?

    python -m pytest tests/live/check_services.py -rs

Läuft wöchentlich (live.yml) und nie mit den übrigen Tests, deshalb heißt die Datei nicht test_*. Ein überlasteter oder
nicht erreichbarer Dienst ist ein Hinweis (übersprungen), eine veränderte Antwort ist rot."""
import json
import os
import re
import urllib.error
import urllib.request

import pytest

from airportbuilder import landmark_scan, landmarks, net, nrw, ortho4xp_import, ortho_sources, osm, photo_search, route_api, scenery_search, tools, update
from airportbuilder.ortho_grid import tile_xy

from ..e2e.fakenet import FakeNet

LIGHTHOUSE = (39.95, 3.19, 39.97, 3.22)             # Cap de Formentor, Mallorca: Süd, West, Nord, Ost
BUSY = re.compile(r"überlastet|nicht erreichbar|antwortet gerade nicht|Zeitüberschreitung|Fehler 5\d\d|keine weiteren Abfragen")


def quiet(_: str) -> None:
    pass


class Line:
    """Zeichnet auf, was das Programm fragt und was der Dienst antwortet."""

    def __init__(self) -> None:
        self.seen: list[tuple[object, bytes]] = []

    def urlopen(self, req, *a, **k):
        answer = self.real(req, *a, **k)
        read, line = answer.read, self

        def keep(*n):
            data = read(*n)
            line.seen.append((req, data))
            return data
        answer.read = keep
        return answer


@pytest.fixture
def line(monkeypatch):
    out = Line()
    out.real = urllib.request.urlopen
    monkeypatch.setattr(urllib.request, "urlopen", out.urlopen)
    return out


def ask(call, *a, **k):
    """Aufruf des Programms. Ein Dienst, der gerade nicht kann, macht die Prüfung nicht rot."""
    try:
        return call(*a, **k)
    except urllib.error.HTTPError as ex:
        if ex.code == 429 or ex.code >= 500:
            pytest.skip(f"Dienst überlastet: {ex.code}")
        raise
    except (TimeoutError, urllib.error.URLError, ConnectionError) as ex:
        pytest.skip(f"Dienst nicht erreichbar: {ex}")
    except (ValueError, RuntimeError) as ex:
        if BUSY.search(str(ex)):
            pytest.skip(str(ex))
        raise


def missing(fake, real, where: str = "") -> list[str]:
    """Felder der Nachbildung, die der echte Dienst nicht oder mit anderem Typ liefert. Bei Listen genügt ein passender Eintrag."""
    if isinstance(fake, dict):
        if not isinstance(real, dict):
            return [f"{where}: kein Objekt, sondern {type(real).__name__}"]
        return [m for k, v in fake.items() for m in ([f"{where}.{k} fehlt"] if k not in real else missing(v, real[k], f"{where}.{k}"))]
    if isinstance(fake, list):
        if not isinstance(real, list):
            return [f"{where}: keine Liste, sondern {type(real).__name__}"]
        return [] if not fake or not real else min((missing(fake[0], r, f"{where}[]") for r in real), key=len)
    number = (int, float)
    same = isinstance(real, number) if isinstance(fake, number) else isinstance(real, type(fake)) or real is None
    return [] if same else [f"{where}: {type(real).__name__} statt {type(fake).__name__}"]


def compare(line: Line) -> None:
    """Jede aufgezeichnete Antwort gegen die Nachbildung derselben Anfrage halten."""
    assert line.seen, "Das Programm hat nichts gefragt"
    for req, data in line.seen:
        assert missing(json.loads(FakeNet().open(req).read()), json.loads(data)) == []


def test_overpass_landmarks(line, tmp_path):
    box = ",".join(map(str, LIGHTHOUSE))
    got = ask(landmark_scan._cached, tmp_path, f'[out:json][timeout:25];nwr["man_made"="lighthouse"]({box});out center tags;', quiet)
    assert any(x["tags"].get("man_made") == "lighthouse" for x in got["elements"])


def test_overpass_buildings():
    buildings, _ = osm.parse_overpass(ask(osm.fetch_overpass, 51.685, 7.155, 51.690, 7.170))                 # EDLM
    assert buildings and all(len(b.outer) >= 4 for b in buildings)


def test_wikidata(line, tmp_path):
    ask(landmark_scan._wikidata, tmp_path, (39.2, 2.3, 40.0, 3.5), quiet)
    compare(line)
    row = json.loads(line.seen[0][1])["results"]["bindings"][0]
    assert {"i", "a", "o", "h", "c"} <= set(row) and all("value" in v for v in row.values())


def test_openstreetmap(line):
    data = ask(landmarks.fetch_osm, 51.4940079, 6.8702, 60)
    compare(line)
    assert data["elements"] and {"type", "id"} <= set(data["elements"][0])


# Panoramax, Mapillary und Geograph suchen nach dem Standort; Geograph nur in Großbritannien
PLACES = {"panoramax": (48.8584, 2.2945), "mapillary": (51.4940079, 6.8702), "geograph": (51.5007, -0.1246)}


@pytest.mark.parametrize("source", photo_search.SOURCES)
def test_photo_search(line, tmp_path, source):
    keys = {s: os.environ.get(f"AIRPORTBUILDER_{s.upper()}_KEY", "") for s in photo_search.KEYED}
    if source in keys and not keys[source]:
        pytest.skip(f"Ohne Schlüssel: AIRPORTBUILDER_{source.upper()}_KEY ist nicht gesetzt")
    lat, lon = PLACES.get(source, (None, None))
    got = ask(photo_search.search, "Gasometer Oberhausen", lat, lon, cache=tmp_path, sources=[source], keys=keys)
    if not line.seen:
        pytest.skip(str(got))
    compare(line)
    assert got["photos"], got


def test_simbrief_knows_no_such_user():
    req = urllib.request.Request(f"{route_api.SIMBRIEF}?username=airportbuilder-gibt-es-nicht&json=1", headers={"User-Agent": route_api.USER_AGENT})
    try:
        ask(net.urlopen, req, timeout=30)
    except urllib.error.HTTPError as ex:
        assert ex.code == 400                       # daraus macht das Programm „kennt diesen Benutzer nicht“
    else:
        pytest.fail("SimBrief meldet unbekannte Benutzer jetzt anders")


def test_scenery_gateway(line):
    ask(scenery_search.search_gateway, "EDDK", None)
    compare(line)


def test_scenery_shop():
    assert ask(scenery_search.search_simmarket, "EDDF", "Frankfurt am Main"), "Die Seite nennt keine Treffer mehr, die das Programm lesen kann"


def test_update_search(line):
    assert re.fullmatch(r"\d+(\.\d+)+", ask(update.check)["latest"])
    compare(line)
    names = [a["name"] for a in json.loads(line.seen[0][1])["assets"]]
    assert any("windows" in n for n in names) and any("linux" in n for n in names)


def test_image_providers():
    stamp, found = ask(ortho4xp_import.from_github)
    assert stamp and len(found) > 5


def test_official_buildings():
    e, n = nrw.tiles_for_bbox(51.687, 7.160, 51.688, 7.161)[0]
    req = urllib.request.Request(nrw.BASE_URL + nrw.tile_filename(e, n), headers={"User-Agent": f"Airportbuilder/{update.__version__}", "Range": "bytes=0-3000"})
    with ask(net.urlopen, req, timeout=60) as r:
        assert b"CityModel" in r.read(3000)


def test_xplane_tools():
    for url, _ in tools.DOWNLOADS.values():
        req = urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{update.__version__}"}, method="HEAD")
        with ask(net.urlopen, req, timeout=60) as r:
            assert int(r.headers["Content-Length"]) > 100_000


SOURCES = [s for s in ortho_sources.catalog({}) if not s.extern]


@pytest.mark.parametrize("src", SOURCES, ids=lambda s: s.key)
def test_aerial_pictures(src, tmp_path):
    store = ortho_sources.TileStore(tmp_path)
    s, w, n, e = src.areas[0]
    for a, b in ((.5, .5), (.35, .5), (.65, .5), (.5, .35), (.5, .65)):
        x, y = tile_xy(s + (n - s) * a, w + (e - w) * b, 15)
        if ask(store.get, src, 15, int(x), int(y)):
            return
    pytest.fail(f"{src.title}: an fünf Stellen kein Luftbild")
