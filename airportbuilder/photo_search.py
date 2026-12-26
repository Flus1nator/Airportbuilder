"""Fotos eines Bauwerks in freien Bildarchiven suchen: Wikimedia Commons, Openverse und Panoramax ohne Schlüssel,
Mapillary und Geograph mit eigenem kostenlosem Schlüssel.

Nur Lizenzen, die eine Bearbeitung zu Texturen erlauben (CC BY, CC BY-SA, CC0, gemeinfrei, Licence Ouverte). Der Browser
nennt zum Laden nur die Kennung eines Treffers; die Adresse dazu stammt immer aus dem Zwischenspeicher der Suche."""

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
from .settings import save_settings

if TYPE_CHECKING:
    from .phototex import PhotoStore
    from .server import AppState

Log = Callable[[str], None]
COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = "https://api.openverse.org/v1/images/"
PANORAMAX = "https://api.panoramax.xyz/api/search"
MAPILLARY = "https://graph.mapillary.com/images"
GEOGRAPH = "https://api.geograph.org.uk/syndicator.php"
GEOGRAPH_PHOTO = "https://api.geograph.org.uk/api/photo/"
SOURCES = ("commons", "openverse", "panoramax", "mapillary", "geograph")
TEXT_SOURCES = ("commons", "openverse")     # Vorgabe von search(): finden auch ohne Standort und Schlüssel
NAMES = {"commons": "Wikimedia Commons", "openverse": "Openverse", "panoramax": "Panoramax", "mapillary": "Mapillary",
         "geograph": "Geograph"}
KEYED = {"mapillary": "mapillary_key", "geograph": "geograph_key"}       # Name der Einstellung mit dem Schlüssel
_KEY_FORM = {"mapillary": r"[A-Za-z0-9|_-]{20,300}", "geograph": r"[A-Za-z0-9._-]{4,80}"}    # alles andere käme nicht in eine Adresse
_BRITAIN = (49.0, -11.0, 61.0, 2.2)          # Geograph deckt nur Großbritannien und Irland ab: Süd, West, Nord, Ost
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


def _json(source: str, base: str, params: dict, cache: Path, log: Log, headers: dict | None = None,
          keep: float = KEEP_S) -> dict:
    """JSON-Antwort, sieben Tage lang aus dem Zwischenspeicher. Ins Protokoll kommt nur der Rechnername, nie die
    Adresse: Sie kann einen Schlüssel enthalten."""
    url = f"{base}?{urllib.parse.urlencode(params)}"
    f = cache / "fotosuche" / f"suche_{hashlib.sha1(url.encode()).hexdigest()[:20]}.json"
    try:
        if time.time() - f.stat().st_mtime < keep:
            return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass

    def ask() -> bytes:
        with urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})}), timeout=TIMEOUT) as r:
            return r.read(MAX_JSON)

    try:
        d = json.loads(_retry(ask))
        if not isinstance(d, dict):
            raise ValueError("unerwartete Antwort")
    except (OSError, ValueError) as ex:
        why = _reason(ex)
        if source in KEYED and isinstance(ex, urllib.error.HTTPError) and ex.code in (401, 403):
            why = "lehnt den Schlüssel ab. Bitte in den Einstellungen unter „Fotosuche“ prüfen."
        log(f"  {urllib.parse.urlsplit(base).hostname} {why}")
        raise _Down(f"{NAMES[source]} {why}") from ex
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


# ------------------------------------------------------------------ Aufnahmen vom Boden (nur mit Standort)

# Nur diese Lizenzen: Panoramax verlangt, das Feld je Bild zu prüfen
_PANORAMAX_LICENSES = {"CC-BY-SA-4.0": ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
                       "CC-BY-4.0": ("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"),
                       "CC0-1.0": ("CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"),
                       "etalab-2.0": ("Licence Ouverte 2.0", "https://www.etalab.gouv.fr/licence-ouverte-open-licence/")}


def _panoramax(lat: float, lon: float, cache: Path, log: Log) -> list[dict]:
    """Bilder, die auf den Ort gerichtet sind. 360°-Bilder taugen nicht als Fassade und bleiben weg."""
    d = _json("panoramax", PANORAMAX, {"place_position": f"{lon:.5f},{lat:.5f}", "place_distance": "5-150",
                                       "place_fov_tolerance": "60", "filter": "field_of_view<360", "limit": "20"}, cache, log)
    out = []
    for f in d.get("features") or []:
        p, assets = f.get("properties") or {}, f.get("assets") or {}
        lic = _PANORAMAX_LICENSES.get(str(p.get("license") or ""))
        lens = p.get("pers:interior_orientation") or {}
        url = str((assets.get("sd") or assets.get("hd") or {}).get("href") or "")
        ident = str(f.get("id") or "")
        if not lic or not url.startswith("https://") or not ident or (lens.get("field_of_view") or 0) >= 360:
            continue
        size = lens.get("sensor_array_dimensions") or [0, 0]
        w, h = int(size[0] or 0), int(size[1] or 0)
        if w and h and max(w, h) < MIN_SIDE:
            continue
        if assets.get("sd") and w > 2048:           # die Standardgröße ist immer 2048 Punkte breit
            w, h = 2048, round(h * 2048 / w)
        author = ", ".join(_plain(x.get("name"), 80) for x in f.get("providers") or [] if x.get("name"))
        out.append(_photo("panoramax", f"Aufnahme vom {_plain(p.get('datetime'), 10)} ({ident[:8]})", author[:120], lic[0], lic[1],
                          "https://explore.panoramax.fr/#focus=pic&pic=" + urllib.parse.quote(ident), url,
                          str((assets.get("thumb") or {}).get("href") or ""), w, h))
    return out


def _off_target(item: dict, lat: float, lon: float) -> float:
    """Winkel zwischen Blickrichtung und Ziel in Grad; unbekannt zählt als quer."""
    try:
        x, y = item["computed_geometry"]["coordinates"][:2]
        to = math.degrees(math.atan2((lon - x) * math.cos(math.radians(lat)), lat - y))
        return abs((to - float(item["compass_angle"]) + 180) % 360 - 180)
    except (KeyError, TypeError, ValueError):
        return 90.0


def _mapillary(lat: float, lon: float, token: str, cache: Path, log: Log) -> list[dict]:
    """Aufnahmen rund 130 m um den Ort. Alle Bilder stehen unter CC BY-SA (Nutzungsbedingungen 3b)."""
    dlat = 0.0012
    dlon = dlat / max(0.1, math.cos(math.radians(lat)))
    d = _json("mapillary", MAPILLARY, {
        "bbox": f"{lon - dlon:.5f},{lat - dlat:.5f},{lon + dlon:.5f},{lat + dlat:.5f}", "limit": "100",
        "fields": "id,thumb_256_url,thumb_2048_url,creator,captured_at,is_pano,width,height,computed_geometry,compass_angle"},
        cache, log, headers={"Authorization": "OAuth " + token}, keep=86400)     # die Bildadressen verfallen
    out = []
    for r in sorted(d.get("data") or [], key=lambda r: _off_target(r, lat, lon)):
        url, ident = str(r.get("thumb_2048_url") or ""), str(r.get("id") or "")
        w, h = int(r.get("width") or 0), int(r.get("height") or 0)
        if r.get("is_pano") or not ident.isdigit() or not url.startswith("https://") or (w and h and max(w, h) < MIN_SIDE):
            continue
        if max(w, h) > 2048:
            w, h = round(w * 2048 / max(w, h)), round(h * 2048 / max(w, h))
        user = _plain((r.get("creator") or {}).get("username"), 60)
        author = f"{user} (mapillary.com/app/user/{urllib.parse.quote(user)})" if user else ""
        out.append(_photo("mapillary", f"Mapillary-Bild {ident}", author, "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/",
                          f"https://www.mapillary.com/app/?pKey={ident}&focus=photo", url, str(r.get("thumb_256_url") or ""), w, h))
    return out[:20]


def _geograph(query: str, lat: float | None, lon: float | None, key: str, cache: Path, log: Log) -> list[dict]:
    """Die Suche nennt nur Vorschaubilder; die Adresse des Bildes kommt aus der Einzelabfrage je Treffer."""
    if lat is not None and lon is not None:
        if not (_BRITAIN[0] <= lat <= _BRITAIN[2] and _BRITAIN[1] <= lon <= _BRITAIN[3]):
            return []
        where = {"location": f"{lat:.5f},{lon:.5f}", "distance": "1"}
    elif query:
        where = {"text": query}
    else:
        return []
    d = _json("geograph", GEOGRAPH, {"key": key, "format": "JSON", "perpage": "8", **where}, cache, log)
    if "error" in d:
        raise _Down("Geograph hat die Anfrage abgelehnt. Bitte den Schlüssel in den Einstellungen prüfen.")
    ids = [i for i in (str(x.get("guid") or "") for x in d.get("items") or []) if i.isdigit()][:8]
    lost: list[str] = []

    def one(ident: str) -> dict | None:
        try:
            x = _json("geograph", f"{GEOGRAPH_PHOTO}{ident}/{urllib.parse.quote(key)}", {"output": "json"}, cache, log)
        except _Down as ex:                 # ein einzelnes Bild darf die übrigen nicht mitreißen
            lost.append(str(ex))
            return None
        server, image, small = (str(x.get(k) or "") for k in ("imgserver", "image", "thumbnail"))
        url = server + image
        host = urllib.parse.urlsplit(url).hostname or ""
        if not image or not url.startswith("https://") or not host.endswith(".geograph.org.uk"):
            return None
        size = x.get("sizeinfo") or [0, 0]
        return _photo("geograph", _plain(x.get("title")) or f"Geograph-Bild {ident}", _plain(x.get("realname"), 120), "CC BY-SA 2.0",
                      "https://creativecommons.org/licenses/by-sa/2.0/", f"https://www.geograph.org.uk/photo/{ident}",
                      url, server + small, int(size[0] or 0), int(size[1] or 0))

    with ThreadPoolExecutor(4) as pool:
        out = [p for p in pool.map(one, ids) if p]
    if lost and not out:
        raise _Down(lost[0])
    return out


# ------------------------------------------------------------------ Suchen

def enabled(settings: dict) -> list[str]:
    """Eingeschaltete Quellen. Ohne eigene Wahl sind alle an, die mit Schlüssel erst, wenn einer eingetragen ist."""
    chosen = settings.get("photo_sources") or {}
    return [s for s in SOURCES if chosen.get(s, s not in KEYED or bool(settings.get(KEYED[s])))]


def search(query: str, lat: float | None = None, lon: float | None = None, *, cache: Path, sources=TEXT_SOURCES,
           commons_category: str = "", limit: int = 30, log: Log = _quiet, keys: dict | None = None) -> dict:
    """Treffer: erst Kategorie und nahe Umgebung, dann die Textsuche (beide Quellen im Wechsel). Aufnahmen vom Boden
    stehen im Wechsel dazwischen, damit die vielen Treffer von Commons sie nicht verdrängen."""
    query = " ".join(str(query or "").split())[:200]
    category = re.sub(r"^(category|kategorie):", "", str(commons_category or "").strip(), flags=re.I).strip()
    near: list[dict] = []
    text: dict[str, list] = {}
    errors: list[str] = []
    street: list[list[dict]] = []
    failed = asked = 0
    here = lat is not None and lon is not None
    wanted = [s for s in SOURCES if s in sources]
    for source in wanted:
        key = str((keys or {}).get(source) or "")
        if source in KEYED and not key:
            errors.append(f"{NAMES[source]}: Schlüssel fehlt. In den Einstellungen unter „Fotosuche“ eintragen.")
            continue
        if source in ("panoramax", "mapillary") and not here:
            if all(s in ("panoramax", "mapillary") for s in wanted):
                errors.append(f"{NAMES[source]} sucht nur mit einem Standort.")
            continue
        asked += 1
        try:
            if source in ("panoramax", "mapillary", "geograph"):
                street.append(_panoramax(lat, lon, cache, log) if source == "panoramax"
                              else _mapillary(lat, lon, key, cache, log) if source == "mapillary"
                              else _geograph(query, lat, lon, key, cache, log))
                continue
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
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):     # eine Quelle darf die anderen nicht mitreißen
            errors.append(f"{NAMES[source]} hat eine unverständliche Antwort geschickt.")
            failed += 1
    mixed = [p for row in zip_longest(*text.values()) for p in row if p]
    photos, seen = [], set()
    for p in (p for row in zip_longest(near + mixed, *street) for p in row if p):
        same = (p["title"].casefold(), p["author"].casefold(), p["w"], p["h"])
        if p["id"] in seen or (p["w"] and same in seen):
            continue
        seen |= {p["id"], same}
        photos.append(p)
    photos = photos[:max(0, limit)]
    if not photos and asked and failed == asked:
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
    if hit["source"] != "commons":              # Openverse verweist auf viele Archive, Panoramax auf viele Server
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


def keys_state(settings: dict) -> dict:
    """Was die Oberfläche über die Schlüssel erfährt: ob einer da ist und bei langen die letzten vier Zeichen."""
    out = {}
    for source, name in KEYED.items():
        key = str(settings.get(name) or "")
        out[source] = {"set": bool(key), "hint": "…" + key[-4:] if len(key) >= 12 else ""}
    return out


def api_photo_key(st: "AppState", body: dict) -> dict:
    """Schlüssel speichern (key) oder entfernen (clear); ohne beides nur der Stand. Der Schlüssel geht nie zurück."""
    name = KEYED.get(str(body.get("source") or ""))
    if name and body.get("clear"):
        st.settings.pop(name, None)
        save_settings(st.settings)
    elif name and body.get("key") is not None:
        source, key = str(body["source"]), str(body["key"]).strip()
        if not re.fullmatch(_KEY_FORM[source], key):
            raise ValueError(f"Das sieht nicht wie ein Schlüssel für {NAMES[source]} aus. Bitte den ganzen Schlüssel ohne Leerzeichen einfügen.")
        st.settings[name] = key
        st.settings["photo_sources"] = {**(st.settings.get("photo_sources") or {}), source: True}
        save_settings(st.settings)
    return {"keys": keys_state(st.settings), "sources": {s: s in enabled(st.settings) for s in SOURCES}}


def api_photo_search(st: "AppState", body: dict) -> dict:
    sources = enabled(st.settings)
    if not sources:
        raise ValueError("Alle Fotoquellen sind abgeschaltet. Bitte in den Einstellungen mindestens eine einschalten.")
    query, category = str(body.get("query") or "").strip(), str(body.get("category") or "").strip()
    lat, lon = _coord(body.get("lat"), 90), _coord(body.get("lon"), 180)
    if not query and not category and (lat is None or lon is None):
        raise ValueError("Bitte einen Suchbegriff eingeben.")
    return search(query, lat, lon, cache=st.cache_dir, sources=sources, commons_category=category,
                  log=getattr(st, "log", _quiet), keys={s: st.settings.get(n) for s, n in KEYED.items()})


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


ROUTES = {"/api/photo_search": api_photo_search, "/api/photo_fetch": api_photo_fetch, "/api/photo_key": api_photo_key}
