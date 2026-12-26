"""Luftbildquellen und Kachel-Zwischenspeicher.

Mitgeliefert werden nur Dienste, die der Herausgeber ausdrücklich zur freien Nutzung bereitstellt. Weitere kann der
Nutzer mit einer Anbieterdatei ergänzen (provider_file.py). Alle liefern
Bilder im selben Raster (Web Mercator), so passen sie ohne Umrechnen zu vorhandenen Ortho4XP-Kacheln.
Wie bei den kombinierten Anbietern von Ortho4XP („EUR“) ergänzen sich mehrere Quellen an Landesgrenzen."""

from __future__ import annotations

import io
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image, ImageFilter

from . import __version__
from .net import Session, urlopen
from .ortho_grid import TILE_BYTES, tile_lat, tile_lon, tile_xy
from .safefile import keep

if TYPE_CHECKING:
    from .ortho_fetch import Pace

THREADS = 12                    # gleichzeitige Abrufe für Vorschau und Prüfung, damit die Dienste nicht überlastet werden
LOADERS = 24                    # beim Erzeugen; wie viele davon wirklich arbeiten, bestimmt ortho_fetch.Pace
BLOCK = 8                       # WMS-Dienste liefern so viele Kacheln je Richtung in einem Abruf
PAUSE_S = 120                   # so lange wird ein ausgefallener Dienst nicht erneut gefragt
MAX_WAIT_S = 3600.0             # längere Angaben eines Dienstes gelten als Stunde
SHORT_S = 10                    # länger wartet eine Vorschau nicht auf einen überlasteten Dienst
PLAIN, EXTERN, WMS = (30, 4), (20, 3), (90, 3)      # Wartezeit in Sekunden und Versuche je Art der Quelle
MERCATOR = 20037508.342789244
WORLD = (-85.0, -180.0, 85.0, 180.0)


class Cancelled(Exception):
    """Der Auftrag wurde angehalten."""


class Unreachable(RuntimeError):
    """Der Dienst antwortet nicht. wait: So viele Sekunden will er selbst in Ruhe gelassen werden, busy: 429 oder 503."""

    def __init__(self, text: str, wait: float = 0.0, busy: bool = False) -> None:
        super().__init__(text)
        self.wait, self.busy = wait, busy


def retry_after(value: str | None) -> float | None:
    """Kopfzeile Retry-After in Sekunden, dort steht eine Zahl oder ein Zeitpunkt."""
    if not value:
        return None
    try:
        return min(MAX_WAIT_S, max(0.0, float(value)))
    except ValueError:
        pass
    try:
        return min(MAX_WAIT_S, max(0.0, parsedate_to_datetime(value).timestamp() - time.time()))
    except (ValueError, OverflowError):
        return None


@dataclass(frozen=True)
class Source:
    key: str                    # nur Buchstaben: steht vor der Detailstufe im Dateinamen
    title: str
    url: str
    areas: tuple[tuple[float, float, float, float], ...]    # (süd, west, nord, ost)
    credit: str
    max_zl: int = 19
    min_zl: int = 14            # darunter liefert der Dienst andersfarbige Satellitenbilder
    info_url: str = ""          # WMS-Abfrage des Aufnahmedatums
    layer: str = ""             # gesetzt: url ist ein WMS-Dienst
    first_zl: int = 0           # darunter zeigt der WMS-Dienst nichts, gröbere Stufen entstehen aus dieser
    extern: bool = False        # aus der Anbieterdatei: nur nach Einschalten, füllt sonst höchstens Lücken
    parts: tuple["Source", ...] = ()    # gesetzt: zusammengesetzte Quelle, die Teile ergänzen sich

    def covers(self, s: float, w: float, n: float, e: float) -> bool:
        return any(a[0] < n and a[2] > s and a[1] < e and a[3] > w for a in self.areas)


def _land(key: str, title: str, url: str, layer: str, area: tuple[float, ...], credit: str, first_zl: int = 0,
          more: tuple = ()) -> Source:
    return Source(key, title, url, (area, *more), credit, layer=layer, first_zl=first_zl)


# Digitale Orthophotos (20 cm) der Landesvermessungen, jeweils als offene Daten freigegeben
GERMANY = (
    _land("DENI", "Niedersachsen", "https://opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms", "ni_dop20",
          (51.28, 6.6, 53.95, 11.6), "LGLN (CC BY 4.0)"),
    _land("DENW", "Nordrhein-Westfalen", "https://www.wms.nrw.de/geobasis/wms_nw_dop", "nw_dop_rgb",
          (50.32, 5.86, 52.54, 9.47), "Geobasis NRW (dl-de/zero-2-0)"),
    _land("DESH", "Schleswig-Holstein", "https://dienste.gdi-sh.de/WMS_SH_DOP20col_OpenGBD", "sh_dop20_rgb",
          (53.35, 8.85, 55.06, 11.35), "GeoBasis-DE/LVermGeo SH (CC BY 4.0)", more=((53.97, 7.8, 55.06, 8.85),)),   # Westküste und Helgoland
    _land("DEHH", "Hamburg", "https://geodienste.hamburg.de/HH_WMS_DOP", "DOP20",
          (53.39, 9.72, 53.75, 10.33), "FHH, LGV (dl-de/by-2-0)"),
    _land("DEHB", "Bremen", "https://geodienste.bremen.de/wms_dop20_2023", "DOP20_2023_HB",
          (53.0, 8.48, 53.61, 9.0), "GeoInformation Bremen (CC BY 4.0)"),
    _land("DEMV", "Mecklenburg-Vorpommern", "https://www.geodaten-mv.de/dienste/adv_dop", "mv_dop",
          (53.1, 10.59, 54.69, 14.42), "GeoBasis-DE/M-V (CC BY 4.0)"),
    _land("DEBB", "Brandenburg und Berlin", "https://isk.geobasis-bb.de/mapproxy/dop20c/service/wms", "bebb_dop20c",
          (51.35, 11.26, 53.56, 14.77), "GeoBasis-DE/LGB (dl-de/by-2-0)"),
    _land("DEST", "Sachsen-Anhalt", "https://www.geodatenportal.sachsen-anhalt.de/wss/service/ST_LVermGeo_DOP_WMS_OpenData/guest",
          "lsa_lvermgeo_dop20_2", (50.93, 10.55, 53.05, 13.19), "GeoBasis-DE/LVermGeo ST (dl-de/by-2-0)"),
    _land("DESN", "Sachsen", "https://geodienste.sachsen.de/wms_geosn_dop-rgb/guest", "sn_dop_020",
          (50.17, 11.87, 51.69, 15.04), "GeoSN (dl-de/by-2-0)"),
    _land("DETH", "Thüringen", "https://www.geoproxy.geoportal-th.de/geoproxy/services/DOP", "th_dop",
          (50.2, 9.87, 51.65, 12.66), "GDI-Th (CC BY 4.0)"),
    _land("DEHE", "Hessen", "https://www.gds-srv.hessen.de/cgi-bin/lika-services/ogc-free-images.ows", "he_dop20_rgb",
          (49.39, 7.77, 51.66, 10.24), "HVBG", 16),
    _land("DERP", "Rheinland-Pfalz", "https://geo4.service24.rlp.de/wms/rp_dop20.fcgi", "rp_dop20",
          (48.96, 6.1, 50.95, 8.51), "GeoBasis-DE/LVermGeoRP (dl-de/by-2-0)"),
    _land("DESL", "Saarland", "https://geoportal.saarland.de/freewms/dop", "sl_dop",
          (49.11, 6.35, 49.64, 7.41), "LVGL Saarland"),
    _land("DEBW", "Baden-Württemberg", "https://owsproxy.lgl-bw.de/owsproxy/ows/WMS_LGL-BW_ATKIS_DOP_20_C", "IMAGES_DOP_20_RGB",
          (47.53, 7.5, 49.8, 10.5), "LGL BW (dl-de/by-2-0)"),
    _land("DEBY", "Bayern", "https://geoservices.bayern.de/od/wms/dop/v1/dop20", "by_dop20c",
          (47.26, 8.97, 50.57, 13.85), "Bayerische Vermessungsverwaltung (CC BY 4.0)"),
)


SOURCES = (
    Source("PNOA", "Spanien: PNOA (IGN)",
           "https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0"
           "&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg&tilematrixset=GoogleMapsCompatible"
           "&tilematrix={z}&tilerow={y}&tilecol={x}",
           ((35.1, -9.4, 43.9, 4.4), (27.5, -18.3, 29.5, -13.3)), "PNOA CC-BY 4.0 scne.es",
           info_url="https://www.ign.es/wms-inspire/pnoa-ma?service=WMS&request=GetFeatureInfo&version=1.1.1"
                    "&layers=OI.MosaicElement&query_layers=OI.MosaicElement&styles=&srs=EPSG:4326"
                    "&format=image/png&width=101&height=101&x=50&y=50&info_format=text/plain&bbox={bbox}"),
    Source("DEU", "Deutschland: Luftbilder der Bundesländer (DOP20)", "", tuple(a for p in GERMANY for a in p.areas),
           "Landesvermessungen der Bundesländer", parts=GERMANY),
    Source("BMAT", "Österreich: basemap.at",
           "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg",
           ((46.3, 9.5, 49.1, 17.2),), "Datenquelle: basemap.at (CC BY 4.0)"),
    Source("SWISS", "Schweiz: SWISSIMAGE (swisstopo)",
           "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg",
           ((45.8, 5.9, 47.9, 10.5),), "© swisstopo"),
    Source("PDOK", "Niederlande: Luchtfoto (Beeldmateriaal)",
           "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_orthoHR/EPSG:3857/{z}/{x}/{y}.jpeg",
           ((50.7, 3.2, 53.7, 7.3),), "Beeldmateriaal.nl, CC BY 4.0 (PDOK)"),
    Source("IGNF", "Frankreich: BD ORTHO (IGN)",
           "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=ORTHOIMAGERY.ORTHOPHOTOS"
           "&STYLE=normal&FORMAT=image/jpeg&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}",
           ((41.3, -5.2, 51.2, 9.7),), "© IGN, BD ORTHO, Licence Ouverte 2.0"),
    Source("VLAND", "Belgien: Flandern (Digitaal Vlaanderen)",
           "https://geo.api.vlaanderen.be/OMWRGBMRVL/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=omwrgbmrvl"
           "&STYLE=&FORMAT=image/png&TILEMATRIXSET=GoogleMapsVL&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}",
           ((50.67, 2.53, 51.51, 5.92),), "Digitaal Vlaanderen"),
    Source("CUZK", "Tschechien: Ortofoto (ČÚZK)",
           "https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO_WM/MapServer/tile/{z}/{y}/{x}",
           ((48.55, 12.09, 51.06, 18.87),), "ČÚZK (CC BY 4.0)"),
)
BY_KEY = {s.key: s for s in SOURCES}


def allowed(settings: dict) -> list[Source]:
    """In den Einstellungen eingeschaltete Quellen."""
    on = settings.get("ortho_sources") or {}
    return [s for s in catalog(settings) if on.get(s.key, not s.extern)]


def catalog(settings: dict) -> list[Source]:
    """Alle wählbaren Quellen: die mitgelieferten und die aus der Anbieterdatei."""
    from .provider_file import external
    return [*SOURCES, *external(settings)]


def tile_url(src: Source, z: int, x: int, y: int) -> str:
    """Adresse einer Kachel; {switch:...} verteilt die Abrufe auf mehrere Server."""
    quad = "".join(str((x >> i & 1) + 2 * (y >> i & 1)) for i in range(z - 1, -1, -1))
    url = re.sub(r"\{switch:([^{}]+)\}", lambda m: (o := m[1].split(","))[(x + y) % len(o)].strip(), src.url)
    for k, v in (("{z}", z), ("{x}", x), ("{y}", y), ("{quadkey}", quad)):
        url = url.replace(k, str(v))
    return url


def available(settings: dict, tile: tuple[int, int]) -> bool:
    lat, lon = tile
    return any(s.covers(lat, lon, lat + 1, lon + 1) for s in allowed(settings))


def blank(im: Image.Image) -> bool:
    """Fast einfarbig schwarz oder weiß: außerhalb des Bildgebiets."""
    lo, hi = im.convert("L").resize((32, 32)).getextrema()
    return hi < 12 or lo > 243


def _empty(im: Image.Image) -> np.ndarray:
    """Bildpunkte außerhalb des Bildgebiets (rein weiß oder schwarz), samt der ausgefransten JPEG-Kante."""
    a = np.asarray(im)
    void = (a.min(2) > 250) | (a.max(2) < 5)
    if void.mean() < .004:                      # helle Dächer und Schatten sind keine Lücken
        return np.zeros(void.shape, bool)
    solid = Image.fromarray(void.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(7))      # nur größere Flächen
    return np.asarray(solid.filter(ImageFilter.MaxFilter(13))) > 0


def _jpeg(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def enlarged(up: bytes, x: int, y: int) -> bytes:
    """Bildkachel aus dem passenden Viertel der nächstgröberen Stufe."""
    im = Image.open(io.BytesIO(up)).convert("RGB")
    w, h = im.width // 2, im.height // 2
    return _jpeg(im.crop((x % 2 * w, y % 2 * h, x % 2 * w + w, y % 2 * h + h)).resize((256, 256), Image.BICUBIC))


def block_url(src: Source, z: int, bx: int, by: int, n: int = BLOCK) -> str:
    """Abfrage eines WMS-Dienstes nach n x n Bildkacheln."""
    size = 2 * MERCATOR / 2 ** z
    w, top = bx * size - MERCATOR, MERCATOR - by * size
    query = urllib.parse.urlencode({
        "SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "LAYERS": src.layer, "STYLES": "",
        "SRS": "EPSG:3857", "BBOX": f"{w:.4f},{top - n * size:.4f},{w + n * size:.4f},{top:.4f}",
        "WIDTH": n * 256, "HEIGHT": n * 256, "FORMAT": "image/jpeg"})
    return f"{src.url}?{query}"


def _inside(src: Source, lat: float, lon: float) -> float:
    """Wie weit der Ort vom Rand des Gebiets entfernt ist: Die wahrscheinlichste Quelle wird zuerst gefragt."""
    return max(min((lat - s) / (n - s), (n - lat) / (n - s), (lon - w) / (e - w), (e - lon) / (e - w)) for s, w, n, e in src.areas)


def choose(store: "TileStore", tile: tuple[int, int], points: list[tuple[float, float]], settings: dict | None = None) -> Source | None:
    """Quelle mit den meisten echten Bildern an diesen Stellen; die bevorzugte gewinnt, sobald sie dort Bilder hat.

    Fehlen ihr Bilder, die eine andere Quelle hat (Landesgrenze), entsteht eine zusammengesetzte Quelle."""
    settings = settings or {}
    lat, lon = tile
    first = settings.get("ortho_source") or ""

    def shown(src: Source, la: float, lo: float) -> bool:
        x, y = tile_xy(la, lo, 14)
        try:
            data = store.get(src, 14, int(x), int(y))
        except RuntimeError:
            if not src.parts:
                store.outages.add(src)
            return False
        return bool(data) and not blank(Image.open(io.BytesIO(data)))

    found: list[tuple[Source, set[int]]] = []
    with ThreadPoolExecutor(8) as pool:
        for src in allowed(settings):
            if src.covers(lat, lon, lat + 1, lon + 1):
                hits = {i for i, ok in enumerate(pool.map(lambda p, s=src: shown(s, *p), points)) if ok}
                if hits:
                    found.append((src, hits))
    if not found:
        return None
    found.sort(key=lambda f: (f[0].key != first, f[0].extern, -len(f[1])))
    best, have = found[0][0], set(found[0][1])
    use = [best]
    for src, hits in found[1:]:
        if hits - have:
            use.append(src)
            have |= hits
    if len(use) == 1:
        return best
    return Source("EUR", " + ".join(s.title for s in use), "", tuple(a for s in use for a in s.areas), ", ".join(s.credit for s in use),
                  max_zl=min(s.max_zl for s in use), parts=tuple(p for s in use for p in (s.parts or (s,))))


class TileStore:
    """Einzelne Bildkacheln laden und auf der Platte behalten (Vorschau und Erzeugung teilen sie sich)."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.pool = ThreadPoolExecutor(THREADS, thread_name_prefix="kachel")
        self.loaders = ThreadPoolExecutor(LOADERS, thread_name_prefix="lader")
        self.raters = ThreadPoolExecutor(8, thread_name_prefix="messen")        # Einstufung der Quellen (ortho_rate)
        self.session = Session()
        self.paces: dict[str, "Pace"] = {}                  # Tempo je Quelle (ortho_fetch), gilt über Aufträge hinweg
        self.failed = 0
        self.outages: set[Source] = set()                   # ausgefallene Quellen, die keine Teile haben
        self._lock = threading.Lock()
        self._blocks: dict[tuple, threading.Lock] = {}
        self._down: dict[str, tuple[float, str]] = {}       # ausgefallener Dienst: bis wann, Meldung
        self._last: dict[tuple[int, int], str] = {}         # welcher Teil in dieser Gegend zuletzt Bilder hatte

    def try_again(self) -> None:
        """Der Nutzer startet selbst einen neuen Versuch: auch ausgefallene Dienste sofort wieder fragen."""
        self._down.clear()

    def paused(self, src: Source) -> str:
        """Meldung, solange ein ausgefallener Dienst nicht gefragt wird; sonst leer."""
        until, why = self._down.get(src.key, (0.0, ""))
        return why if time.monotonic() < until else ""

    def probe(self, src: Source, z: int, x: int, y: int, timeout: float) -> bytes | None:
        """Ein kleines Bild zum Messen: ein Versuch, am Zwischenspeicher vorbei. None, wenn der Dienst dort keines hat."""
        url = block_url(src, z, x, y, 1) if src.layer else tile_url(src, z, x, y)
        try:
            r = self.session.get(url, {"User-Agent": f"Airportbuilder/{__version__}"}, timeout)
        except OSError as ex:
            raise Unreachable("nicht erreichbar") from ex
        if r.status in (429, 503):
            raise Unreachable("Der Dienst ist überlastet", retry_after(r.headers.get("Retry-After")) or 0.0, busy=True)
        if r.status in (204, 400, 404) or (r.headers.get("X-VE-Tile-Info") or "") == "no-tile":
            return None
        if r.status != 200:
            raise Unreachable(f"antwortet mit Fehler {r.status}")
        try:
            Image.open(io.BytesIO(r.data)).verify()
        except (OSError, SyntaxError, ValueError) as ex:
            raise Unreachable("die Antwort ist kein Bild") from ex
        return r.data

    def failures(self, points: list[tuple[float, float]], src: Source | None) -> list[str]:
        """Gerade nicht erreichbare Dienste, deretwegen an diesen Stellen Bilder fehlen."""
        now, out = time.monotonic(), []
        for p in [p for p in (*(p for s in SOURCES for p in s.parts), *self.outages) if self._down.get(p.key, (0.0, ""))[0] > now]:
            for lat, lon in points:
                if not p.covers(lat, lon, lat, lon):
                    continue
                x, y = tile_xy(lat, lon, 14)
                try:
                    data = src and self.get(src, 14, int(x), int(y))
                except RuntimeError:
                    data = None
                if not data:
                    out.append(p.title)
                    break
        return out

    def tile_bytes(self, src: Source, zl: int) -> int:
        """Mittlere Größe einer Bildkachel aus höchstens 64 vorhandenen, sonst ein Erfahrungswert."""
        sizes: list[int] = []
        for p in src.parts or (src,):
            for f in islice((self.folder / p.key / str(zl)).glob("*/*.jpg"), 2000):
                try:
                    size = f.stat().st_size
                except OSError:                             # wird gerade aufgeräumt
                    continue
                if size:                                    # leer: Dienst hat dort kein Bild
                    sizes.append(size)
                if len(sizes) == 64:
                    return round(sum(sizes) / 64)
        return round(sum(sizes) / len(sizes)) if sizes else TILE_BYTES

    def path(self, src: Source, z: int, x: int, y: int) -> Path:
        return self.folder / src.key / str(z) / str(x) / f"{y}.jpg"

    def get(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        """Bilddaten; None, wenn der Dienst dort kein Bild hat."""
        if src.parts:
            return self._combined(src, z, x, y)
        p = self.path(src, z, x, y)
        try:
            return p.read_bytes() or None               # leere Datei: Dienst hat dort nichts
        except OSError:
            pass
        if src.layer:
            return self._from_wms(src, z, x, y)
        data = self._external(src, z, x, y) if src.extern else self._plain(src, z, x, y)
        self._keep(p, data)
        return data

    def _plain(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        return self.request(src, tile_url(src, z, x, y))

    def request(self, src: Source, url: str, *how) -> bytes | None:
        """Abruf bei diesem Dienst. Fällt er aus, wird er eine Weile nicht mehr gefragt. how: wie bei _fetch."""
        self._ask(src)
        try:
            return self._fetch(url, *how)
        except RuntimeError as ex:
            why = f"{src.title}: {ex}"
            self._down[src.key] = time.monotonic() + max(PAUSE_S, getattr(ex, "wait", 0.0)), why
            raise RuntimeError(why) from ex

    def _ask(self, src: Source) -> None:
        """Ein ausgefallener Dienst wird eine Weile nicht gefragt, sonst wartet jede Bildkachel die Wiederholungen ab."""
        until, why = self._down.get(src.key, (0.0, ""))
        if time.monotonic() < until:
            raise RuntimeError(why)

    def _external(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        """Kachel eines Anbieters aus der Anbieterdatei. Endet dort die Auflösung, wird die nächstgröbere Stufe vergrößert."""
        data = self.request(src, tile_url(src, z, x, y), *EXTERN)
        if data or z <= src.min_zl:
            return data
        up = self.get(src, z - 1, x // 2, y // 2)
        return enlarged(up, x, y) if up else None

    @staticmethod
    def _keep(p: Path, data: bytes | None) -> None:
        keep(p, data or b"")

    def _from_wms(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        """Kachel aus einem WMS-Dienst: gleich ein Block von 8 x 8 Kacheln in einem Abruf, das schont den Dienst."""
        p = self.path(src, z, x, y)
        if z < src.first_zl:
            out, found = Image.new("RGB", (512, 512)), False
            for i in range(4):
                data = self.get(src, z + 1, x * 2 + i % 2, y * 2 + i // 2)
                if data:
                    found = True
                    out.paste(Image.open(io.BytesIO(data)).convert("RGB"), (i % 2 * 256, i // 2 * 256))
            data = _jpeg(out.resize((256, 256), Image.BOX)) if found else None
            self._keep(p, data)
            return data
        bx, by = x // BLOCK * BLOCK, y // BLOCK * BLOCK
        with self._lock:
            lock = self._blocks.setdefault((src.key, z, bx, by), threading.Lock())
        with lock:
            try:
                return p.read_bytes() or None           # ein anderer Abruf war schneller
            except OSError:
                pass
            self.keep_block(src, z, bx, by, self.request(src, block_url(src, z, bx, by), *WMS))
            return p.read_bytes() or None

    def keep_block(self, src: Source, z: int, bx: int, by: int, data: bytes | None) -> None:
        """Einen Block in einzelne Bildkacheln zerlegen und ablegen."""
        block = Image.open(io.BytesIO(data)).convert("RGB") if data else None
        for i in range(BLOCK * BLOCK):
            dx, dy = i % BLOCK, i // BLOCK
            one = block.crop((dx * 256, dy * 256, dx * 256 + 256, dy * 256 + 256)) if block else None
            self._keep(self.path(src, z, bx + dx, by + dy), _jpeg(one) if one is not None and not blank(one) else None)

    def _combined(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        """Kachel aus mehreren Quellen: Was der ersten fehlt (jenseits der Landesgrenze), ergänzt die nächste."""
        n, w, s, e = tile_lat(y, z), tile_lon(x, z), tile_lat(y + 1, z), tile_lon(x + 1, z)
        lat, lon = (n + s) / 2, (w + e) / 2
        area = (math.floor(lat * 10), math.floor(lon * 10))
        last = self._last.get(area)
        lead = src.parts[0].extern                          # Quellen aus der Anbieterdatei füllen nur Lücken, außer sie sind bevorzugt
        # Schon Geladenes zuerst: Sonst wechselte nach einer gefüllten Lücke der ganze Rest zur anderen Quelle
        parts = sorted((p for p in src.parts if p.covers(s, w, n, e)),
                       key=lambda p: (p.extern != lead, not self.path(p, z, x, y).is_file(), p.key != last, -_inside(p, lat, lon)))
        owner = max(parts, key=lambda p: (p.extern == lead, _inside(p, lat, lon)), default=None)
        out, gaps, error = None, None, None
        for p in parts:
            try:
                data = self.get(p, z, x, y)
            except RuntimeError as ex:
                if p is owner:                          # fällt nur ein Randgebiet aus, geht es mit den anderen weiter
                    error = ex
                continue
            if not data:
                continue
            im = Image.open(io.BytesIO(data)).convert("RGB")
            if im.size != (256, 256):
                im = im.resize((256, 256))
            empty = _empty(im)
            if empty.all():
                continue
            if out is None:
                self._last[area] = p.key
                if not empty.any():
                    return data
                out, gaps = np.array(im), empty
            else:
                fill = gaps & ~empty
                out[fill] = np.asarray(im)[fill]
                gaps = gaps & empty
            if not gaps.any():
                break
        if error is not None and (gaps is None or gaps.mean() > .02):
            raise error                                 # nicht als „hier gibt es nichts“ ausgeben
        if out is None:
            return None
        out[gaps] = 0
        return _jpeg(Image.fromarray(out))

    def _fetch(self, url: str, timeout: float = 30, attempts: int = 4, pace: "Pace | None" = None,
               stop: threading.Event | None = None) -> bytes | None:
        """Ein Bild; None, wenn der Dienst dort keines hat. Mit pace richtet sich das Tempo nach den Antworten des Dienstes."""
        error, wait = "", 0.0
        for attempt in range(attempts):
            if attempt:
                rest = max(1.5 * attempt, min(wait, SHORT_S))
                if stop is None:
                    time.sleep(rest)
                else:
                    stop.wait(rest)
            wait = 0.0
            if pace is not None:
                pace.enter(stop)
            elif stop is not None and stop.is_set():
                raise Cancelled
            try:
                began = time.monotonic()
                try:
                    r = self.session.get(url, {"User-Agent": f"Airportbuilder/{__version__}"}, timeout)
                except OSError as ex:                       # Netz weg oder abgebrochen
                    error = str(ex)
                    if pace is not None and isinstance(ex, TimeoutError):
                        pace.busy(None)
                    continue
                if r.status in (429, 503):
                    error, wait = "Der Dienst ist überlastet", retry_after(r.headers.get("Retry-After")) or 0.0
                    if pace is not None:
                        pace.busy(wait or None)
                    if wait > (PAUSE_S if pace is not None else SHORT_S):       # so lange wartet niemand
                        break
                    continue
                none = r.status in (204, 400, 404) or (r.headers.get("X-VE-Tile-Info") or "") == "no-tile"    # Bing: Hinweisbild statt Luftbild
                if not none:
                    if r.status != 200:
                        error = f"Fehler {r.status}"
                        continue
                    try:
                        Image.open(io.BytesIO(r.data)).verify()
                    except (OSError, SyntaxError, ValueError):
                        error = "Die Antwort ist kein Bild"
                        continue
                if pace is not None:
                    pace.ok((time.monotonic() - began) * 1000)
                return None if none else r.data
            finally:
                if pace is not None:
                    pace.leave()
        with self._lock:
            self.failed += 1
        raise Unreachable(f"Luftbilddienst nicht erreichbar: {error}", wait)

    def mosaic(self, src: Source, z: int, x: int, y: int, n: int, stop: threading.Event | None = None,
               lost: list[str] | None = None) -> Image.Image:
        """n x n Kacheln als ein Bild; fehlende Kacheln bleiben schwarz.

        Mit `lost` landen Ausfälle des Dienstes dort, statt abzubrechen: Über offenem Meer sind sie belanglos."""
        out = Image.new("RGB", (n * 256, n * 256))

        def load(i: int):
            if stop is not None and stop.is_set():
                return None
            try:
                data = self.get(src, z, x + i % n, y + i // n)
            except RuntimeError as ex:
                if lost is None:
                    raise
                lost.append(str(ex))
                return None
            return Image.open(io.BytesIO(data)).convert("RGB") if data else None

        for i, im in enumerate(self.pool.map(load, range(n * n))):
            if im is not None:
                out.paste(im if im.size == (256, 256) else im.resize((256, 256)), (i % n * 256, i // n * 256))
        return out


def capture_date(src: Source, lat: float, lon: float, timeout: float = 20) -> str:
    """Aufnahmemonat laut Dienst, z. B. "2024-05"; leer, wenn er keinen nennt."""
    if not src.info_url:
        return ""
    d = 0.0005
    url = src.info_url.format(bbox=f"{lon - d:.6f},{lat - d:.6f},{lon + d:.6f},{lat + d:.6f}")
    try:
        with urlopen(urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{__version__}"}), timeout=timeout) as r:
            m = re.search(r"FECHA\s*=\s*'([\d-]+)'", r.read(20000).decode("utf-8", "replace"))
    except OSError:
        return ""
    return m[1] if m else ""
