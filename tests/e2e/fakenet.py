"""Nachgebildete Antworten für jeden Internetdienst. Eine unbekannte Adresse ist ein Fehler im Test."""
import email.message
import io
import json
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image

from airportbuilder import __version__, landmark_scan, nrw, ortho4xp_import, ortho_ahead, ortho_encode, ortho_sources, osm, photo_search, route_api, tools, update
from airportbuilder.landmarks import OSM_API
from airportbuilder.net import Reply, Session

from ..fixtures import OVERPASS

LOCAL = {"127.0.0.1", "localhost", "::1"}
PUBLIC = "93.184.216.34"                        # Antwort der Namensauflösung für nachgebildete Dienste, wird nie angesprochen
SPECIAL = 'Tür "Süd" <b>&</b>'                  # Sonderzeichen sind immer dabei
_host = lambda url: urllib.parse.urlsplit(url).hostname                                      # noqa: E731

# Leuchttürme, damit Vorlage und Höhe ohne weitere Abfrage feststehen. (Nummer, Name, Breite, Länge, Höhe)
MISSING = [(101, "Leuchtturm Nord", 39.53, 2.50, 22), (102, "Leuchtturm Süd", 39.47, 2.50, 18), (103, "Leuchtturm Ost", 39.50, 2.53, 31)]
BY_STATE = {"importiert": (201, "Leuchtturm Alt", 39.53, 3.50, 20), "vorhanden": (202, "Leuchtturm Fertig", 39.47, 3.50, 20),
            "einfach": (203, "Leuchtturm Klotz", 39.50, 3.47, 20), "fehlt": (204, SPECIAL, 39.50, 3.53, 20)}


def _mark(m) -> dict:
    return {"id": f"osm_node_{m[0]}", "name": m[1], "lat": m[2], "lon": m[3], "height": m[4]}


def _picture() -> bytes:
    """Kein einfarbiges Bild: das gälte als „hier gibt es keine Luftbilder“."""
    y, x = np.mgrid[0:256, 0:256]
    noise = np.random.default_rng(1).integers(0, 40, (256, 256))
    im = np.stack([70 + x // 4 + noise, 95 + y // 5 + noise, 60 + noise], -1).astype(np.uint8)
    out = io.BytesIO()
    Image.fromarray(im).save(out, "JPEG", quality=80)
    return out.getvalue()


PICTURE = _picture()


class Answer(io.BytesIO):
    """Antwort, wie urlopen sie liefert."""

    def __init__(self, url: str, body: bytes, kind: str = "application/json", status: int = 200) -> None:
        super().__init__(body)
        self.url, self.status, self.code = url, status, status
        self.headers = email.message.Message()
        self.headers["Content-Type"], self.headers["Content-Length"] = kind, str(len(body))

    def geturl(self) -> str:
        return self.url

    def info(self):
        return self.headers


def _image_hosts() -> set[str]:
    out = set()
    for s in ortho_sources.SOURCES:
        for p in (s, *s.parts):
            out |= {_host(u) for u in (p.url, p.info_url) if u}
    return out


def shut_out(monkeypatch) -> None:
    """Sperre ohne Nachbildung: jede Verbindung nach außen scheitert."""
    real_connect, real_find = socket.socket.connect, socket.getaddrinfo

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOCAL:
            raise OSError(f"Außerhalb eines Tests ist {address[0]} gesperrt.")
        return real_connect(sock, address)

    def getaddrinfo(host, port, *a, **k):
        name = host.decode() if isinstance(host, bytes) else host
        if name and name not in LOCAL:
            raise OSError(f"Außerhalb eines Tests ist {name} gesperrt.")
        return real_find(host, port, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    no_proxy_env(monkeypatch)


def no_proxy_env(monkeypatch) -> None:
    """Ein Proxy auf 127.0.0.1 umginge die Sperre."""
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)


def settle(state) -> None:
    """Am Ende eines Tests: Vorarbeiten anhalten und laufende Abrufe abwarten. Sonst fragen sie im nächsten Test das echte Netz."""
    ortho_ahead.stop(state)
    for pool in (state.orthos.store.pool, state.orthos.store.loaders, state.orthos.store.raters):
        pool.shutdown(wait=True, cancel_futures=True)


class FakeNet:
    SERVICES = ["overpass", "wikidata", "osm", "luftbilder", "update", "anbieter", "simbrief", "commons", "openverse", "fotos",
                "gateway", "simmarket", "lod2", "werkzeuge", "panoramax", "mapillary", "geograph"]

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.leaks: list[str] = []
        self.landmark_ids = [_mark(m)["id"] for m in MISSING]
        self.landmark_by_state = {k: _mark(m)["id"] for k, m in BY_STATE.items()}
        self.marks = {k: _mark(m) for k, m in BY_STATE.items()}
        self.job_running = lambda: False        # setzt die Fixture: läuft gerade eine Erzeugung?
        self.is_offline = False
        self._fail: dict[str, str] = {}
        self._free = threading.Event()
        self._free.set()
        self._newer = False
        self._hosts = {
            **{_host(u): "overpass" for u in (*landmark_scan.MIRRORS, *osm.OVERPASS_ENDPOINTS)},
            _host(landmark_scan.WIKIDATA): "wikidata", _host(OSM_API): "osm", _host(route_api.SIMBRIEF): "simbrief",
            _host(photo_search.COMMONS): "commons", _host(photo_search.OPENVERSE): "openverse",
            _host(photo_search.PANORAMAX): "panoramax", _host(photo_search.MAPILLARY): "mapillary", _host(photo_search.GEOGRAPH): "geograph",
            **{h: "fotos" for h in ("upload.wikimedia.org", "thumb.wikimedia.org", "live.staticflickr.com")},
            "gateway.x-plane.com": "gateway", "secure.simmarket.com": "simmarket",
            _host(nrw.BASE_URL): "lod2", **{_host(u): "werkzeuge" for u, _ in tools.DOWNLOADS.values()},
            _host(ortho4xp_import.RAW): "anbieter", **{h: "luftbilder" for h in _image_hosts()}}

    # -------------------------------------------------------------- Einbau

    @classmethod
    def install(cls, monkeypatch) -> "FakeNet":
        net = cls()
        no_proxy_env(monkeypatch)
        real_open, real_connect, real_find = urllib.request.urlopen, socket.socket.connect, socket.getaddrinfo

        def urlopen(req, *a, **k):              # net.urlopen ruft genau diese Funktion auf
            url = req if isinstance(req, str) else req.full_url
            return real_open(req, *a, **k) if _host(url) in LOCAL else net.open(req)

        def connect(sock, address):
            host = address[0] if isinstance(address, tuple) else ""
            if sock.family in (socket.AF_INET, socket.AF_INET6) and host not in LOCAL:
                raise net._leak(host)
            return real_connect(sock, address)

        def getaddrinfo(host, port, *a, **k):
            host = host.decode() if isinstance(host, bytes) else host
            if host in net._hosts:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, port or 0))]
            if host not in LOCAL and host:
                raise net._leak(host)
            return real_find(host, port, *a, **k)

        real_get = Session.get

        def get(session, url, headers, timeout=60):         # offene Verbindungen: Fehlercodes sind dort gewöhnliche Antworten
            if _host(url) in LOCAL:
                return real_get(session, url, headers, timeout)
            try:
                a = net.open(urllib.request.Request(url, headers=headers))
            except urllib.error.HTTPError as ex:
                return Reply(ex.code, ex.headers, b"")
            return Reply(a.status, a.headers, a.read())

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(Session, "get", get)
        monkeypatch.setattr(ortho_encode, "workers", lambda: 0)     # Rechenprozesse kosten je Test Sekunden, test_ortho_speed.py prüft sie
        monkeypatch.setattr(photo_search, "_open_image", lambda url, hosts: net.open(url))
        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        return net

    def _leak(self, host: str) -> OSError:
        self.leaks.append(host)
        return OSError(f"Im Test ist {host} nicht nachgebildet.")

    # -------------------------------------------------------------- Lage der Dienste

    def offline(self, on: bool = True) -> None:
        self.is_offline = on

    def hold_imagery(self) -> None:
        """Während einer Erzeugung kommen keine Luftbilder an, der Auftrag läuft weiter. release() gibt sie frei."""
        self._free.clear()

    def release(self) -> None:
        self._free.set()

    def offer_update(self) -> None:
        self._newer = True

    def fail(self, service: str, how: str | None) -> None:
        """how: timeout, 429, 500, html, leer oder None (geht wieder)."""
        assert service in self.SERVICES and how in ("timeout", "429", "500", "html", "leer", None)
        if how is None:
            self._fail.pop(service, None)
        else:
            self._fail[service] = how

    # -------------------------------------------------------------- Antworten

    def service(self, url: str) -> str | None:
        host = _host(url)
        if host == "api.github.com":
            return "update" if url.startswith(update.API) else "anbieter" if url == ortho4xp_import.API else None
        return self._hosts.get(host)

    def open(self, req, *_, **__) -> Answer:
        url = req if isinstance(req, str) else req.full_url
        data = None if isinstance(req, str) else req.data
        name = self.service(url)
        if name is None:
            raise self._leak(_host(url))
        self.calls.append(url)
        if self.is_offline:
            raise urllib.error.URLError(OSError(101, "Network is unreachable"))
        how = self._fail.get(name)
        if how == "timeout":
            raise TimeoutError("timed out")
        if how in ("429", "500"):
            raise urllib.error.HTTPError(url, int(how), "Too Many Requests" if how == "429" else "Internal Server Error", email.message.Message(), io.BytesIO(b""))
        if how:
            return Answer(url, b"<!DOCTYPE html><html><body>Wartung</body></html>" if how == "html" else b"", "text/html")
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        body = getattr(self, f"_{name}")(url, q, urllib.parse.parse_qs((data or b"").decode("utf-8", "replace")))
        if isinstance(body, Answer):
            return body
        return Answer(url, json.dumps(body).encode())

    def _overpass(self, url, q, form):
        query = form["data"][0]
        if "aeroway" in query:
            return OVERPASS
        if "building:part" in query or "out tags bb" in query:
            return {"elements": []}
        if "lighthouse" not in query:
            raise self._leak(f"{_host(url)}: unbekannte Abfrage {query[:80]}")
        box = re.search(r"\((-?[\d.]+),(-?[\d.]+),(-?[\d.]+),(-?[\d.]+)\)", query)
        s, w, n, e = map(float, box.groups()) if box else (-90, -180, 90, 180)       # Suche entlang der Route: das Programm filtert selbst
        return {"elements": [{"type": "node", "id": m[0], "lat": m[2], "lon": m[3], "tags": {"man_made": "lighthouse", "name": m[1], "height": str(m[4])}}
                             for m in (*MISSING, *BY_STATE.values()) if s <= m[2] <= n and w <= m[3] <= e]}

    def _wikidata(self, url, q, form):
        return {"results": {"bindings": []}}

    def _osm(self, url, q, form):
        return {"elements": []}

    def _luftbilder(self, url, q, form):
        if self.job_running():
            self._free.wait(60)
        if "GetFeatureInfo" in url:
            return Answer(url, b"FECHA = '2024-05-01'", "text/plain")
        size = tuple(int((q.get(k) or q.get(k.upper()) or ["256"])[0]) for k in ("width", "height"))
        if size == (256, 256):
            return Answer(url, PICTURE, "image/jpeg")
        out = io.BytesIO()
        Image.open(io.BytesIO(PICTURE)).resize(size).save(out, "JPEG")
        return Answer(url, out.getvalue(), "image/jpeg")

    def _update(self, url, q, form):
        v = "99.0.0" if self._newer else __version__
        return {"tag_name": f"v{v}", "body": "Neu: Übung", "html_url": f"https://github.com/{update.REPO}/releases/tag/v{v}",
                "published_at": "2026-12-25T00:00:00Z", "assets": []}

    def _anbieter(self, url, q, form):
        if url == ortho4xp_import.API:
            return {"tree": [{"path": "Providers", "type": "tree", "sha": "uebung1"}, {"path": "Providers/Uebung/UEB.lay", "type": "blob", "sha": "x"}]}
        return Answer(url, b"request_type=tms\ngrid_type=webmercator\nurl_template=https://luftbild.example/{zoom}/{x}/{y}.jpg\nmax_zl=18\n", "text/plain")

    def _simbrief(self, url, q, form):
        ap = lambda i, la, lo: {"icao_code": i, "name": i, "pos_lat": str(la), "pos_long": str(lo), "elevation": "300"}      # noqa: E731
        return {"origin": ap("EDXX", 50.865, 7.142), "destination": ap("EDYY", 51.0, 8.0), "general": {"initial_altitude": "15000"},
                "navlog": {"fix": [{"ident": "MITTE", "type": "wpt", "pos_lat": "50.93", "pos_long": "7.55", "altitude_feet": "15000", "via_airway": "DCT"}]}}

    def _commons(self, url, q, form):
        page = lambda n: {"index": n, "title": f"File:Halle {n}.jpg", "imageinfo": [{                                       # noqa: E731
            "mime": "image/jpeg", "width": 1600, "height": 1200, "url": f"https://upload.wikimedia.org/w/a/ab/Halle_{n}.jpg",
            "thumburl": f"https://upload.wikimedia.org/w/thumb/a/ab/Halle_{n}.jpg/400px-Halle_{n}.jpg", "descriptionurl": f"https://commons.wikimedia.org/wiki/File:Halle_{n}.jpg",
            "extmetadata": {"Artist": {"value": "Übung"}, "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]}
        return {"query": {"pages": [page(1), page(2)]}}

    def _openverse(self, url, q, form):
        return {"results": [{"title": "Tower", "creator": "Übung", "license": "by", "license_version": "4.0", "url": "https://live.staticflickr.com/1/tower.jpg",
                             "width": 1600, "height": 1200, "foreign_landing_url": "https://example.org/tower"}]}

    def _panoramax(self, url, q, form):
        return {"features": [{"id": "4bca8527-ffef", "providers": [{"name": "Übung"}],
                              "assets": {"sd": {"href": "https://live.staticflickr.com/1/panoramax.jpg"}, "thumb": {"href": "https://live.staticflickr.com/1/thumb.jpg"}},
                              "properties": {"license": "CC-BY-SA-4.0", "datetime": "2024-12-05T17:04:20+00:00",
                                             "pers:interior_orientation": {"sensor_array_dimensions": [3168, 1584]}}}]}

    def _mapillary(self, url, q, form):
        return {"data": [{"id": "123", "thumb_256_url": "https://live.staticflickr.com/1/thumb.jpg", "thumb_2048_url": "https://live.staticflickr.com/1/mapillary.jpg",
                          "creator": {"username": "uebung"}, "is_pano": False, "width": 4000, "height": 3000}]}

    def _geograph(self, url, q, form):
        if "/api/photo/" in url:
            return {"title": "Tower", "realname": "Übung", "imgserver": "https://s0.geograph.org.uk", "thumbnail": "/geophotos/1_120x120.jpg",
                    "image": "/geophotos/1.jpg", "sizeinfo": ["640", "480"]}
        return {"items": [{"guid": "8471272"}]}

    def _fotos(self, url, q, form):
        out = io.BytesIO()
        Image.open(io.BytesIO(PICTURE)).resize((1600, 1200)).save(out, "JPEG")
        return Answer(url, out.getvalue(), "image/jpeg")

    def _gateway(self, url, q, form):
        return {"airport": {"icao": url.rsplit("/", 1)[1], "scenery": []}}

    def _simmarket(self, url, q, form):
        return Answer(url, b"<html><body>Keine Treffer</body></html>", "text/html")

    def _lod2(self, url, q, form):              # Kachel ohne amtliche Gebäude, das Programm nimmt OpenStreetMap
        raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), io.BytesIO(b""))

    def _werkzeuge(self, url, q, form):
        return Answer(url, b"PK", "application/zip")
