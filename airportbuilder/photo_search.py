"""Fotos eines Bauwerks in freien Bildarchiven suchen (Wikimedia Commons, Openverse), ohne Schlüssel.

Nur Lizenzen, die eine Bearbeitung zu Texturen erlauben (CC BY, CC BY-SA, CC0, gemeinfrei). Der Browser nennt
zum Laden nur die Kennung eines Treffers; die Adresse dazu stammt immer aus dem Zwischenspeicher der Suche."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import math
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .net import reason, ssl_context, urlopen
from .osm import USER_AGENT

if TYPE_CHECKING:
    from .phototex import PhotoStore
    from .server import AppState

Log = Callable[[str], None]
COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = "https://api.openverse.org/v1/images/"
SOURCES = ("commons", "openverse")
NAMES = {"commons": "Wikimedia Commons", "openverse": "Openverse"}
HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org", "api.openverse.org", "live.staticflickr.com"}
TIMEOUT, MAX_WAIT, KEEP_S = 15, 5, 7 * 86400
MIN_SIDE, MAX_SIDE, MAX_BYTES, MAX_JSON = 800, 2400, 40_000_000, 10_000_000
NEAR_M = 400
MAX_FETCH = 12
THUMB_STEPS = (1920, 1280, 960)             # Wikimedia liefert verlässlich nur feste Vorschaubreiten
_ID = re.compile(r"^[0-9a-f]{16}$")
_BAD = re.compile(r"\b(karte|landkarte|stadtkarte|map|maps|plan|stadtplan|bauplan|\w*lageplan|\w*grundriss|skizze|"
                  r"zeichnung|drawing|diagram|diagramm|logo|logos|\w*wappen|coat of arms|locator|flag|flagge|siegel|"
                  r"svg|pdf)\b", re.IGNORECASE)


_SAVE = threading.Lock()                     # gleiche Bilder dürfen sich beim Speichern nicht stören


class _Down(Exception):
    """Eine Quelle antwortet nicht; der Text ist die Meldung für die Oberfläche."""


def _quiet(_: str) -> None:
    pass


# ------------------------------------------------------------------ Abrufen

def _retry(ask: Callable):
    """Bei 429/503 einmal warten (höchstens 5 s) und erneut fragen."""
    for again in (True, False):
        try:
            return ask()
        except urllib.error.HTTPError as ex:
            if ex.code not in (429, 503) or not again:
                raise
            try:
                wait = float((ex.headers or {}).get("Retry-After") or 2)
            except ValueError:                  # auch als Datum möglich: dann nicht warten
                raise ex from None
            if not wait <= MAX_WAIT:
                raise
            time.sleep(max(0.0, wait))


def _reason(ex: Exception) -> str:
    if isinstance(ex, urllib.error.HTTPError):
        if ex.code in (429, 503):
            return "ist gerade überlastet (zu viele Anfragen). Bitte später noch einmal versuchen."
        return f"antwortet mit Fehler {ex.code}."
    return reason(ex)


def _json(source: str, base: str, params: dict, cache: Path, log: Log) -> dict:
    """JSON-Antwort, sieben Tage lang aus dem Zwischenspeicher."""
    url = f"{base}?{urllib.parse.urlencode(params)}"
    f = cache / "fotosuche" / f"suche_{hashlib.sha1(url.encode()).hexdigest()[:20]}.json"
    try:
        if time.time() - f.stat().st_mtime < KEEP_S:
            return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass

    def ask() -> bytes:
        with urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=TIMEOUT) as r:
            return r.read(MAX_JSON)

    try:
        d = json.loads(_retry(ask))
        if not isinstance(d, dict):
            raise ValueError("unerwartete Antwort")
    except (OSError, ValueError) as ex:
        log(f"  {urllib.parse.urlsplit(base).hostname} {_reason(ex)}")
        raise _Down(f"{NAMES[source]} {_reason(ex)}") from ex
    if "error" not in d:                        # Fehlermeldungen der Schnittstelle nicht aufheben
        _store(f, d)
    return d


_STORE = threading.Lock()


def _store(f: Path, d: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    with _STORE:                                  # mehrere Suchen laufen gleichzeitig
        tmp = f.with_suffix(".neu")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(f)


# ------------------------------------------------------------------ Treffer aufbereiten

def _plain(text, limit: int = 160) -> str:
    text = re.sub(r"<(style|script)\b.*?</\1>", " ", str(text or ""), flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]*>", " ", text))
    return " ".join(text.split())[:limit]


def _web(url) -> str:
    url = str(url or "")
    return url if url.startswith(("https://", "http://")) else ""


def _free(license_name: str) -> bool:
    s = license_name.lower().replace("-", " ").strip()
    if re.search(r"\b(nc|nd)\b", s):
        return False
    return bool(re.match(r"(cc by( sa)?\b|cc ?0\b|cc zero\b|public domain\b|pdm?\b)", s))


def _unsuitable(title: str) -> bool:
    return bool(_BAD.search(title.replace("_", " ")))


def _key(url: str) -> str:
    """Gleiche Datei, gleicher Schlüssel: bei Wikimedia zählt der Dateiname, auch bei Vorschaugrößen."""
    u = urllib.parse.urlsplit(url)
    if u.hostname in ("upload.wikimedia.org", "thumb.wikimedia.org"):
        parts = u.path.split("/")
        name = parts[-2] if "thumb" in parts else parts[-1]
        return "wikimedia:" + urllib.parse.unquote(name).replace(" ", "_")
    return f"{u.hostname}{u.path}"


def _photo(source: str, title: str, author: str, license_name: str, license_url: str, page: str, url: str,
           thumb: str, w: int, h: int) -> dict:
    return {"id": hashlib.sha256(_key(url).encode()).hexdigest()[:16], "source": source, "title": title,
            "author": author or "unbekannt", "license": license_name, "license_url": _web(license_url),
            "page": _web(page), "url": url, "thumb": thumb if thumb.startswith("https://") else url, "w": w, "h": h}


def _commons_photo(page: dict) -> dict | None:
    info = (page.get("imageinfo") or [{}])[0]
    meta = {k: (v or {}).get("value") for k, v in (info.get("extmetadata") or {}).items()}
    title = re.sub(r"^(File|Datei):|\.(jpe?g|png)$", "", str(page.get("title") or ""), flags=re.I)
    name = _plain(meta.get("LicenseShortName"))
    url, thumb = str(info.get("url") or ""), str(info.get("thumburl") or "")
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    if (info.get("mime") not in ("image/jpeg", "image/png") or max(w, h) < MIN_SIDE or not url.startswith("https://")
            or not _free(name) or str(meta.get("NonFree") or "").lower() in ("true", "1") or _unsuitable(title)):
        return None
    key_url = url
    if max(w, h) > MAX_SIDE and re.search(r"/\d+px-", thumb):
        step = next((s for s in THUMB_STEPS if s < w and s * max(w, h) / w <= MAX_SIDE * 1.1), None)
        if step:
            url = re.sub(r"/\d+px-", f"/{step}px-", thumb)
            w, h = step, round(h * step / w)
    p = _photo("commons", _plain(title.replace("_", " ")), _plain(meta.get("Artist"), 120), name, meta.get("LicenseUrl"),
               info.get("descriptionurl"), url, thumb, w, h)
    p["id"] = hashlib.sha256(_key(key_url).encode()).hexdigest()[:16]
    return p


def _commons(params: dict, cache: Path, log: Log) -> list[dict]:
    d = _json("commons", COMMONS, {
        "action": "query", "format": "json", "formatversion": "2", "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "400",
        "iiextmetadatafilter": "Artist|LicenseShortName|LicenseUrl|NonFree", **params}, cache, log)
    if "error" in d:
        raise _Down("Wikimedia Commons hat die Anfrage abgelehnt.")
    pages = (d.get("query") or {}).get("pages") or []
    out = [_commons_photo(p) for p in sorted(pages, key=lambda p: p.get("index", 0))]
    return [p for p in out if p]


def _openverse(query: str, cache: Path, log: Log) -> list[dict]:
    d = _json("openverse", OPENVERSE, {"q": query, "license": "by,by-sa,cc0,pdm", "page_size": "20"}, cache, log)
    out = []
    for r in d.get("results") or []:
        code = str(r.get("license") or "").lower()
        if code not in ("by", "by-sa", "cc0", "pdm"):
            continue
        version = str(r.get("license_version") or "")
        name = "Public Domain" if code == "pdm" else "CC0 1.0" if code == "cc0" else f"CC {code.upper()} {version}".strip()
        url, title = str(r.get("url") or ""), _plain(r.get("title")) or "ohne Titel"
        w, h = int(r.get("width") or 0), int(r.get("height") or 0)     # fehlt manchmal: dann behalten
        kind = str(r.get("filetype") or "").lower() or Path(urllib.parse.urlsplit(url).path).suffix[1:].lower()
        if (not url.startswith("https://") or kind not in ("", "jpg", "jpeg", "png") or (w and h and max(w, h) < MIN_SIDE)
                or _unsuitable(title)):
            continue
        out.append(_photo("openverse", title, _plain(r.get("creator"), 120), name, r.get("license_url"),
                          r.get("foreign_landing_url"), url, str(r.get("thumbnail") or ""), w, h))
    return out


# ------------------------------------------------------------------ Suchen

def search(query: str, lat: float | None = None, lon: float | None = None, *, cache: Path, sources=SOURCES,
           commons_category: str = "", limit: int = 30, log: Log = _quiet) -> dict:
    """Treffer: erst Kategorie und nahe Umgebung, dann die Textsuche (beide Quellen im Wechsel)."""
    query = " ".join(str(query or "").split())[:200]
    category = re.sub(r"^(category|kategorie):", "", str(commons_category or "").strip(), flags=re.I).strip()
    near: list[dict] = []
    text: dict[str, list] = {}
    errors: list[str] = []
    failed = 0
    wanted = [s for s in SOURCES if s in sources]
    for source in wanted:
        try:
            if source == "openverse":
                if query:
                    text[source] = _openverse(query, cache, log)
                continue
            if category:
                near += _commons({"generator": "categorymembers", "gcmtitle": "Category:" + category,
                                  "gcmtype": "file", "gcmlimit": "50"}, cache, log)
            if lat is not None and lon is not None:
                near += _commons({"generator": "geosearch", "ggscoord": f"{lat:.5f}|{lon:.5f}",
                                  "ggsradius": str(NEAR_M), "ggsnamespace": "6", "ggslimit": "50"}, cache, log)
            if query:
                text[source] = _commons({"generator": "search", "gsrsearch": f"filetype:bitmap {query}",
                                         "gsrnamespace": "6", "gsrlimit": "40"}, cache, log)
        except _Down as ex:
            errors.append(str(ex))
            failed += 1
    mixed = [p for row in zip_longest(*text.values()) for p in row if p]
    photos, seen = [], set()
    for p in near + mixed:
        same = (p["title"].casefold(), p["author"].casefold(), p["w"], p["h"])
        if p["id"] in seen or (p["w"] and same in seen):
            continue
        seen |= {p["id"], same}
        photos.append(p)
    photos = photos[:max(0, limit)]
    if not photos and wanted and failed == len(wanted):
        raise ValueError("Die Fotosuche ist gerade nicht möglich. " + " ".join(errors))
    for p in photos:                            # nur diese Adressen darf fetch() später laden
        _store(cache / "fotosuche" / "treffer" / f"{p['id']}.json", p)
    return {"photos": photos, "errors": errors}


# ------------------------------------------------------------------ Laden

def _check_url(url: str, hosts: set[str]) -> None:
    """Nur https zu bekannten Rechnern mit öffentlicher Adresse."""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError as ex:
        raise ValueError("Ungültige Bildadresse.") from ex
    if u.scheme != "https" or u.hostname not in hosts or port not in (None, 443) or u.username or u.password:
        raise ValueError("Diese Bildadresse ist nicht erlaubt.")
    try:
        found = socket.getaddrinfo(u.hostname, 443, proto=socket.IPPROTO_TCP)
    except OSError as ex:
        raise ValueError(f"{u.hostname} ist nicht erreichbar.") from ex
    if not all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found):
        raise ValueError("Diese Bildadresse ist nicht erlaubt.")


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts: set[str]) -> None:
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_image(url: str, hosts: set[str]):
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl_context()), _Redirect(hosts))
    return opener.open(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=TIMEOUT)


def fetch(photo: str | dict, store: "PhotoStore", cache: Path) -> dict:
    """Treffer (Kennung) in voller Größe laden und im Fotospeicher ablegen."""
    pid = str(photo.get("id") if isinstance(photo, dict) else photo)
    try:
        if not _ID.match(pid):
            raise ValueError
        hit = json.loads((cache / "fotosuche" / "treffer" / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise ValueError("Dieses Foto ist nicht mehr bekannt. Bitte noch einmal suchen.") from ex
    url, title = hit["url"], hit["title"]
    hosts = set(HOSTS)
    if hit["source"] == "openverse":            # Openverse verweist auf viele Archive
        hosts.add(urllib.parse.urlsplit(url).hostname)
    _check_url(url, hosts)

    def ask() -> bytes:
        with _open_image(url, hosts) as r:
            return r.read(MAX_BYTES + 1)

    try:
        data = _retry(ask)
    except OSError as ex:
        raise ValueError(f"„{title}“: Der Bildserver {_reason(ex)}") from ex
    if len(data) > MAX_BYTES:
        raise ValueError(f"„{title}“ ist größer als 40 MB.")
    with _SAVE:
        try:
            added = store.add(data)
        except ValueError as ex:                # nicht der Fehler des Nutzers: kein Hinweis auf Dateiformate
            raise ValueError(f"„{title}“: Der Bildserver hat kein brauchbares Bild geschickt.") from ex
    return {**added, "name": title[:80], "author": hit["author"], "license": hit["license"],
            "page": hit["page"]}


def credits(photos: list[dict]) -> list[str]:
    """Quellenangaben: Titel, Urheber, Lizenz, Seite."""
    lines = (", ".join(str(v) for v in (p.get("title") or p.get("name"), p.get("author"), p.get("license"),
                                        p.get("page")) if v) for p in photos)
    return list(dict.fromkeys(line for line in lines if line))


# ------------------------------------------------------------------ API

def _coord(v, limit: float) -> float | None:
    if v is None or v == "":
        return None
    try:
        out = float(v)
    except (TypeError, ValueError) as ex:
        raise ValueError("Ungültige Koordinaten.") from ex
    if not math.isfinite(out) or abs(out) > limit:
        raise ValueError("Ungültige Koordinaten.")
    return out


def api_photo_search(st: "AppState", body: dict) -> dict:
    chosen = st.settings.get("photo_sources") or {}
    sources = [s for s in SOURCES if chosen.get(s, True)]
    if not sources:
        raise ValueError("Beide Fotoquellen sind abgeschaltet. Bitte in den Einstellungen mindestens eine einschalten.")
    query, category = str(body.get("query") or "").strip(), str(body.get("category") or "").strip()
    lat, lon = _coord(body.get("lat"), 90), _coord(body.get("lon"), 180)
    if not query and not category and (lat is None or lon is None):
        raise ValueError("Bitte einen Suchbegriff eingeben.")
    return search(query, lat, lon, cache=st.cache_dir, sources=sources, commons_category=category,
                  log=getattr(st, "log", _quiet))


def api_photo_fetch(st: "AppState", body: dict) -> dict:
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids:
        raise ValueError("Es ist kein Foto ausgewählt.")
    ids = list(dict.fromkeys(str(i) for i in ids))
    if len(ids) > MAX_FETCH:
        raise ValueError(f"Bitte höchstens {MAX_FETCH} Fotos auf einmal laden.")

    def one(pid: str) -> dict | str:
        try:
            return fetch(pid, st.photos, st.cache_dir)
        except (ValueError, OSError) as ex:
            return str(ex)

    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(one, ids))
    return {"photos": [d for d in done if isinstance(d, dict)], "errors": [d for d in done if isinstance(d, str)]}


ROUTES = {"/api/photo_search": api_photo_search, "/api/photo_fetch": api_photo_fetch}
