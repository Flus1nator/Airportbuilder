"""Anbieterdatei aus Ortho4XP erzeugen: aus einer Installation auf diesem Rechner oder aus dem Projekt auf GitHub.

Ortho4XP beschreibt jeden Anbieter in einer kleinen .lay-Datei. Der Airportbuilder bringt diese Anbieter nicht mit. Er
liest sie aus dem Ortho4XP-Ordner oder von GitHub und schreibt daraus die private Anbieterdatei (provider_file.py),
eine Ortho4XP-Installation ist dafür nicht nötig. Übernommen werden Kachel- und WMS-Dienste in Web Mercator. Anbieter, die nur mit fremden
Zugangsdaten oder einer vorgetäuschten Herkunft antworten (fake_headers, Schlüssel in der Adresse, Sitzungsschlüssel in
O4_Custom_URL.py), bleiben außen vor."""

from __future__ import annotations

import json
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__
from .net import reason, urlopen
from .provider_file import check

NAMES = {"BI": ("BING", "Bing"), "GO2": ("GOOGLE", "Google"), "Arc": ("ESRI", "Esri World Imagery"), "Arc@": ("ESRIC", "Esri Clarity"),
         "PL": ("PLGEO", "Polen: Geoportal")}
# Straßenkarte, Meeresfarben und Doppel oder ältere Stände der mitgelieferten Quellen
SKIP = {"OSM", "SEA", "USA2", "SP", "SP2012", "SP2015", "OST", "FRorth", "GeoPunt2012", "GeoPunt2015"}
SECRET = re.compile(r"[?&;/](access_token|token|ticket|api_?key|key|connectid|signature)=", re.I)       # fremde Zugangsdaten
REPO = "oscarpilote/Ortho4XP"
API = f"https://api.github.com/repos/{REPO}/git/trees/HEAD?recursive=1"
RAW = f"https://raw.githubusercontent.com/{REPO}/HEAD/"
LAY = re.compile(r"Providers/[\w-]+/[\w@.-]+\.lay")


def _fields(p: Path) -> dict[str, str]:
    out = {}
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _key(code: str) -> str:
    """Nur Großbuchstaben, denn im Dateinamen folgt die Detailstufe. Eigener Anfang gegen Verwechslung."""
    return ("OX" + "".join(chr(65 + int(c)) if c in "0123456789" else c.upper() if c.isascii() and c.isalpha() else "X" for c in code))[:12]


def parse(p: Path) -> dict | None:
    """Eintrag für die Anbieterdatei oder None, wenn der Anbieter nicht passt."""
    f, code = _fields(p), p.stem
    if code in SKIP or f.get("fake_headers", "").replace(" ", "") not in ("", "{}") \
            or SECRET.search(f.get("url_template", "") + " " + f.get("url_prefix", "")):
        return None
    key, title = NAMES.get(code) or (_key(code), f"{code} ({p.parent.name.replace('_', ' ')})")
    out = {"key": key, "title": title, "credit": title}
    if f.get("url_template") and f.get("grid_type") == "webmercator":
        url = f["url_template"].replace("{zoom}", "{z}")
        if "/MapServer/tile/" in url and "?" not in url:
            url += "?blankTile=false"       # ArcGIS: „kein Bild“ statt einer grauen Hinweiskachel
        out["url"] = url
    elif f.get("request_type") == "wms" and f.get("epsg_code") == "3857" and f.get("layers"):
        out |= {"url": f.get("url_prefix", "").rstrip("?&"), "layer": f["layers"]}
    else:
        return None
    try:
        out["max_zl"] = min(19, int(f.get("max_zl") or 19))
        check(out)                          # auch zu grobe Anbieter (unter 15) fallen hier weg
    except ValueError:
        return None
    return out


def providers_dir(folder: str | Path) -> Path | None:
    """Ordner „Providers“ zu einer Ortho4XP-Installation; der übergeordnete Ordner geht auch."""
    if not str(folder).strip():
        return None
    for p in (Path(folder), Path(folder) / "Ortho4XP"):
        if p.name.lower() == "providers" and p.is_dir():
            return p
        if (p / "Providers").is_dir():
            return p / "Providers"
    return None


def read_providers(folder: str | Path) -> list[dict]:
    d = providers_dir(folder)
    if d is None:
        raise ValueError("Im Ortho4XP-Ordner fehlt der Unterordner „Providers“.")
    found = {}
    for p in sorted(d.glob("*/*.lay")):
        try:
            e = parse(p)
        except OSError:
            continue
        if e is not None:
            found.setdefault(e["key"], e)
    if not found:
        raise ValueError("Im Ortho4XP-Ordner stehen keine passenden Anbieter.")
    known = [k for k, _ in NAMES.values()]
    return sorted(found.values(), key=lambda e: (e["key"] not in known, e["title"].lower()))


def _get(url: str, limit: int, accept: str = "*/*") -> bytes:
    with urlopen(urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{__version__}", "Accept": accept}), timeout=20) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Die Antwort von GitHub ist unerwartet groß.")
    return data


def from_github(known: str = "") -> tuple[str, list[dict]] | None:
    """Anbieter aus dem Ortho4XP-Projekt auf GitHub: (Stand, Einträge), oder None, wenn der Stand `known` noch gilt.

    Geladen werden nur die kleinen .lay-Dateien. Der Stand ist die Prüfsumme des Ordners „Providers“ im Projekt."""
    try:
        tree = json.loads(_get(API, 5_000_000, "application/vnd.github+json"))["tree"]
        stamp = next(str(t["sha"]) for t in tree if t["path"] == "Providers" and t["type"] == "tree")
        if stamp == known:
            return None
        paths = [t["path"] for t in tree if t["type"] == "blob" and LAY.fullmatch(t["path"])][:300]
        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(8) as pool:
            for path, data in zip(paths, pool.map(lambda q: _get(RAW + urllib.parse.quote(q), 100_000), paths)):
                f = Path(d) / path
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
            return stamp, read_providers(d)
    except urllib.error.HTTPError as ex:
        why = "GitHub lässt gerade keine weiteren Abfragen zu, bitte später noch einmal versuchen" if ex.code in (403, 429) else f"GitHub antwortet mit Fehler {ex.code}"
        raise ValueError(f"Die Anbieter ließen sich nicht von GitHub laden: {why}.") from ex
    except (OSError, KeyError, TypeError, StopIteration, json.JSONDecodeError) as ex:
        raise ValueError(f"Die Anbieter ließen sich nicht von GitHub laden: GitHub {reason(ex)}") from ex
