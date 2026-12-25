"""Anbieterdatei aus einer vorhandenen Ortho4XP-Installation erzeugen.

Ortho4XP beschreibt jeden Anbieter in einer kleinen .lay-Datei. Der Airportbuilder bringt diese Anbieter nicht mit. Er
liest sie einmal aus dem Ordner auf diesem Rechner und schreibt daraus die private Anbieterdatei (provider_file.py),
danach geht es ohne Ortho4XP. Übernommen werden Kachel- und WMS-Dienste in Web Mercator. Anbieter, die nur mit fremden
Zugangsdaten oder einer vorgetäuschten Herkunft antworten (fake_headers, Sitzungsschlüssel in O4_Custom_URL.py), bleiben
außen vor."""

from __future__ import annotations

import re
from pathlib import Path

from . import scenery_ini
from .provider_file import check

NAMES = {"BI": ("BING", "Bing"), "GO2": ("GOOGLE", "Google"), "Arc": ("ESRI", "Esri World Imagery"), "Arc@": ("ESRIC", "Esri Clarity"),
         "PL": ("PLGEO", "Polen: Geoportal")}
SKIP = {"OSM", "SEA", "USA2", "SP"}         # Straßenkarte, Meeresfarben, Doppel von Arc und PNOA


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
    if code in SKIP or f.get("fake_headers", "").replace(" ", "") not in ("", "{}"):
        return None
    key, title = NAMES.get(code) or (_key(code), f"{code} ({p.parent.name.replace('_', ' ')})")
    out = {"key": key, "title": title, "credit": title}
    if f.get("url_template") and f.get("grid_type") == "webmercator":
        url = f["url_template"].replace("{zoom}", "{z}")
        if "/MapServer/tile/" in url and "?" not in url:
            url += "?blankTile=false"       # ArcGIS: „kein Bild“ statt einer grauen Hinweiskachel
        out["url"] = url
    elif f.get("request_type") == "wms" and f.get("epsg_code") == "3857" and f.get("layers") \
            and "ticket=" not in f.get("url_prefix", "").lower():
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


def detect(root: Path | None) -> str:
    """Ortho4XP-Ordner anhand der Kacheln, auf die die scenery_packs.ini mit vollem Pfad verweist."""
    if root is None:
        return ""
    seen = set()
    for line in scenery_ini.read(Path(root)):
        path = line.partition(" ")[2].strip()
        if not line.startswith("SCENERY_PACK") or "ortho4xp" not in path.lower() or not re.match(r"[A-Za-z]:[\\/]|/", path):
            continue
        for up in list(Path(path).parents)[:4]:
            if up in seen:
                break
            seen.add(up)
            d = providers_dir(up)
            if d:
                return str(d.parent)
    return ""
