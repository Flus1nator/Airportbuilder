"""Luftbildquellen und Kachel-Zwischenspeicher.

Verwendet werden nur Dienste, die der Herausgeber ausdrücklich zur freien Nutzung bereitstellt. Alle liefern
Kacheln im selben Raster (Web Mercator), so passen sie ohne Umrechnen zu vorhandenen Ortho4XP-Kacheln."""

from __future__ import annotations

import io
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import __version__
from .net import urlopen
from .ortho_grid import tile_xy

THREADS = 12                    # gleichzeitige Abrufe, damit die Dienste nicht überlastet werden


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


SOURCES = (
    Source("PNOA", "Spanien: PNOA (IGN)",
           "https://www.ign.es/wmts/pnoa-ma?service=WMTS&request=GetTile&version=1.0.0"
           "&layer=OI.OrthoimageCoverage&style=default&format=image/jpeg&tilematrixset=GoogleMapsCompatible"
           "&tilematrix={z}&tilerow={y}&tilecol={x}",
           ((35.1, -9.4, 43.9, 4.4), (27.5, -18.3, 29.5, -13.3)), "PNOA CC-BY 4.0 scne.es",
           info_url="https://www.ign.es/wms-inspire/pnoa-ma?service=WMS&request=GetFeatureInfo&version=1.1.1"
                    "&layers=OI.MosaicElement&query_layers=OI.MosaicElement&styles=&srs=EPSG:4326"
                    "&format=image/png&width=101&height=101&x=50&y=50&info_format=text/plain&bbox={bbox}"),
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
)
BY_KEY = {s.key: s for s in SOURCES}


def blank(im: Image.Image) -> bool:
    """Fast einfarbig schwarz oder weiß: außerhalb des Bildgebiets."""
    lo, hi = im.convert("L").resize((32, 32)).getextrema()
    return hi < 12 or lo > 243


def choose(store: "TileStore", tile: tuple[int, int], points: list[tuple[float, float]]) -> Source | None:
    """Quelle mit den meisten echten Bildern an diesen Stellen (Landesgrenzen sind nur grob hinterlegt)."""
    lat, lon = tile
    best, most = None, 0
    for src in [s for s in SOURCES
                if any(a[0] < lat + 1 and a[2] > lat and a[1] < lon + 1 and a[3] > lon for a in s.areas)]:
        hits = 0
        for la, lo in points:
            x, y = tile_xy(la, lo, 14)
            try:
                data = store.get(src, 14, int(x), int(y))
            except RuntimeError:
                continue
            hits += bool(data) and not blank(Image.open(io.BytesIO(data)))
        if hits > most:
            best, most = src, hits
    return best


class TileStore:
    """Einzelne Bildkacheln laden und auf der Platte behalten (Vorschau und Erzeugung teilen sie sich)."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.pool = ThreadPoolExecutor(THREADS, thread_name_prefix="kachel")
        self.failed = 0
        self._lock = threading.Lock()

    def path(self, src: Source, z: int, x: int, y: int) -> Path:
        return self.folder / src.key / str(z) / str(x) / f"{y}.jpg"

    def get(self, src: Source, z: int, x: int, y: int) -> bytes | None:
        """JPEG-Daten; None, wenn der Dienst dort kein Bild hat."""
        p = self.path(src, z, x, y)
        try:
            return p.read_bytes() or None               # leere Datei: Dienst hat dort nichts
        except OSError:
            pass
        data = self._fetch(src.url.format(z=z, x=x, y=y))
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{threading.get_ident()}")
        tmp.write_bytes(data or b"")
        os.replace(tmp, p)
        return data

    def _fetch(self, url: str) -> bytes | None:
        req = urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{__version__}"})
        for attempt in range(4):
            try:
                with urlopen(req, timeout=30) as r:
                    data = r.read(4_000_000)
                Image.open(io.BytesIO(data)).verify()
                return data
            except urllib.error.HTTPError as ex:
                if ex.code in (204, 400, 404):
                    return None
                error: Exception = ex
            except (OSError, SyntaxError, ValueError) as ex:    # Netz weg, abgebrochen oder kein Bild
                error = ex
            time.sleep(1.5 * (attempt + 1))
        with self._lock:
            self.failed += 1
        raise RuntimeError(f"Luftbilddienst nicht erreichbar: {error}")

    def mosaic(self, src: Source, z: int, x: int, y: int, n: int, stop: threading.Event | None = None) -> Image.Image:
        """n x n Kacheln als ein Bild; fehlende Kacheln bleiben schwarz."""
        out = Image.new("RGB", (n * 256, n * 256))

        def load(i: int):
            if stop is not None and stop.is_set():
                return None
            data = self.get(src, z, x + i % n, y + i // n)
            return Image.open(io.BytesIO(data)).convert("RGB") if data else None

        for i, im in enumerate(self.pool.map(load, range(n * n))):
            if im is not None:
                out.paste(im if im.size == (256, 256) else im.resize((256, 256)), (i % n * 256, i // n * 256))
        return out


def capture_date(src: Source, lat: float, lon: float) -> str:
    """Aufnahmemonat laut Dienst, z. B. "2024-05"; leer, wenn er keinen nennt."""
    if not src.info_url:
        return ""
    d = 0.0005
    url = src.info_url.format(bbox=f"{lon - d:.6f},{lat - d:.6f},{lon + d:.6f},{lat + d:.6f}")
    try:
        with urlopen(urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{__version__}"}), timeout=20) as r:
            m = re.search(r"FECHA\s*=\s*'([\d-]+)'", r.read(20000).decode("utf-8", "replace"))
    except OSError:
        return ""
    return m[1] if m else ""
