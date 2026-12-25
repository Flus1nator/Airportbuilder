"""Bildanbieter aus einer vorhandenen Ortho4XP-Installation.

Ortho4XP beschreibt jeden Anbieter in einer kleinen .lay-Datei. Der Airportbuilder bringt diese Anbieter nicht mit,
er liest sie aus dem Ordner auf diesem Rechner, und sie sind ausgeschaltet, bis der Nutzer sie einschaltet.
Übernommen werden Kachel- und WMS-Dienste in Web Mercator. Anbieter, die nur mit fremden Zugangsdaten oder einer
vorgetäuschten Herkunft antworten (fake_headers, Sitzungsschlüssel in O4_Custom_URL.py), bleiben außen vor."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from . import scenery_ini
from .ortho_sources import WORLD, Source

NAMES = {"BI": "Bing", "GO2": "Google", "Arc": "Esri World Imagery", "Arc@": "Esri Clarity"}
SKIP = {"OSM", "SEA", "USA2"}               # Straßenkarte, Meeresfarben, Doppel von Arc
KNOWN = re.compile(r"\{(zoom|x|y|quadkey|switch:[^{}]+)\}")


def _fields(p: Path) -> dict[str, str]:
    out = {}
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _key(code: str) -> str:
    """Schlüssel nur aus Buchstaben, denn im Dateinamen folgt die Detailstufe. Eigener Anfang gegen Verwechslung."""
    return "OX" + "".join(chr(65 + int(c)) if c in "0123456789" else c.upper() if c.isascii() and c.isalpha() else "X" for c in code)


def parse(p: Path) -> Source | None:
    f, code = _fields(p), p.stem
    headers = f.get("fake_headers", "").replace(" ", "")
    if code in SKIP or headers not in ("", "{}"):
        return None
    try:
        top = min(19, int(f.get("max_zl", 19)))
    except ValueError:
        top = 19
    if top < 15:                            # zu grob für Orthos
        return None
    title = NAMES.get(code) or f"{code} ({p.parent.name.replace('_', ' ')})"
    common = {"credit": NAMES.get(code, code), "max_zl": top, "extern": True}
    url = f.get("url_template", "")
    if url and f.get("grid_type") == "webmercator":
        if not url.startswith(("http://", "https://")) or "{" in KNOWN.sub("", url):
            return None
        if "/MapServer/tile/" in url and "?" not in url:
            url += "?blankTile=false"       # ArcGIS: „kein Bild“ statt einer grauen Hinweiskachel
        return Source(_key(code), title, url, (WORLD,), **common)
    url = f.get("url_prefix", "")
    if f.get("request_type") == "wms" and f.get("epsg_code") == "3857" and f.get("layers") and url.startswith(("http://", "https://")) \
            and "ticket=" not in url.lower():
        return Source(_key(code), title, url.rstrip("?&"), (WORLD,), layer=f["layers"], **common)
    return None


@lru_cache(maxsize=8)
def _load(folder: str, stamp: tuple[float, ...]) -> tuple[Source, ...]:
    found = {}
    for p in sorted(Path(folder).glob("*/*.lay")):
        try:
            s = parse(p)
        except OSError:
            continue
        if s is not None:
            found.setdefault(s.key, s)
    return tuple(sorted(found.values(), key=lambda s: (s.credit not in NAMES.values(), s.title.lower())))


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


def external(settings: dict) -> tuple[Source, ...]:
    d = providers_dir(settings.get("ortho4xp_dir") or "")
    if d is None:
        return ()
    try:
        stamp = tuple(p.stat().st_mtime for p in (*sorted(d.glob("*/")), *sorted(d.glob("*/*.lay"))))
    except OSError:                         # Laufwerk gerade abgezogen
        return ()
    return _load(str(d), stamp)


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
