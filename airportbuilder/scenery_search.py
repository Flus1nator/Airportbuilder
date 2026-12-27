"""Suche nach verfügbaren X-Plane-Szenerien für einen Airport (kostenlos und Payware).

Quellen, die sich automatisch abfragen lassen:
  * X-Plane Scenery Gateway (gateway.x-plane.com/apiv1) – kostenlos, offizielle API
  * simMarket (Shop, nur X-Plane-Produkte) – Payware
Seiten hinter einem Bot-Schutz (X-Plane.org-Forum und -Store, flightsim.to, Aerosoft) werden nicht
abgefragt, sondern als Suchlinks angeboten. Ebenso X-Plane.to: Die Seite baut ihre Treffer seit 2026 erst im
Browser auf, in der Antwort stehen sie nicht mehr.

Jeder Fund wird mit dem verglichen, was für den Airport schon installiert ist (Standard-Airport
aus Global Airports, Custom-Scenery-Pakete). Nur Funde, die eine Verbesserung wären, kommen in
die Liste; kostenlose stehen immer oben."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, safefile
from .net import reason, urlopen

UA = f"Airportbuilder/{__version__}"
CACHE_HOURS = 12
RETRY_S = 1.0

# Qualitätsstufen für den Vergleich
RANK = {
    "default_2d": 1.0,      # Standard-Airport ohne Gebäude
    "default_3d": 1.5,      # Standard-Airport mit Gateway-3D
    "airportbuilder": 2.0,  # eigene, erzeugte Szenerie
    "custom_xp10": 2.5,
    "custom_xp11": 3.0,     # eigenständige Szenerie (Format XP11)
    "custom_xp12": 3.5,     # eigenständige Szenerie für XP12
}

NOT_SCENERY = re.compile(r"\b(gsx|livery|liveries|profile|repaint|texture pack|sound|ai traffic|"
                         r"charts?|mesh only|plugin|aircraft)\b", re.I)


# ------------------------------------------------------------------ Hilfen

def _get(url: str, data: bytes | None = None, timeout: float = 15) -> str:
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA,
        "Accept-Language": "de,en;q=0.8"})
    with urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", errors="replace")
    if not text.strip():
        raise ValueError("leere Antwort")
    return text


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("ue", "u").replace("oe", "o").replace("ae", "a")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def name_words(airport_name: str) -> list[str]:
    """Kennzeichnende Wörter des Airport-Namens (ohne Allerweltswörter)."""
    stop = {"airport", "airfield", "flugplatz", "flughafen", "international", "intl", "regional",
            "segelfluggelande", "segelfluggelaende", "landeplatz", "verkehrslandeplatz", "sonderlandeplatz",
            "the", "and", "de", "of", "airbase", "air", "base", "field", "glider", "gliderfield"}
    return [w for w in _norm(airport_name).split() if len(w) >= 4 and w not in stop]


def mentions_airport(title: str, icao: str, airport_name: str) -> bool:
    t = _norm(title)
    if re.search(rf"\b{icao.lower()}\b", t):
        return True
    words = name_words(airport_name)
    return bool(words) and any(re.search(rf"\b{w}\b", t) for w in words)


def xp_version_of(title: str, sims: list[str] | None = None) -> int | None:
    """X-Plane-Version, für die ein Produkt gedacht ist (12, 11, 10) oder None, wenn kein X-Plane."""
    t = " ".join([title] + list(sims or [])).lower()
    m = re.findall(r"(?:x-?plane|xp)\s*-?\s*(\d{2})(?:\s*/\s*(\d{2}))?", t)
    vers = [int(v) for pair in m for v in pair if v]
    if not vers and re.search(r"x-?plane|\bxp\b", t):
        return 11      # ohne Versionsangabe: vorsichtig als älteres Produkt behandeln
    return max(vers) if vers else None


def _parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


# ------------------------------------------------------------------ Installierter Stand

def default_airports_date(apt_path: Path) -> datetime | None:
    """Stand der installierten Global-Airports-Daten (build-Datum aus dem Dateikopf, sonst
    Änderungsdatum der Datei)."""
    try:
        with open(apt_path, encoding="utf-8", errors="replace") as f:
            head = f.readline() + f.readline()
    except OSError:
        return None
    m = re.search(r"build\s+(\d{8})", head)
    if m:
        return datetime.strptime(m.group(1), "%Y%m%d").replace(tzinfo=timezone.utc)
    m = re.search(r"data cycle\s+(\d{4})\.(\d{2})", head)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), 1, tzinfo=timezone.utc)
    try:
        return datetime.fromtimestamp(apt_path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _apt_has(apt: Path, icao: str) -> int | None:
    """apt.dat enthält den Airport? Liefert die Formatversion (1100, 1200 …) oder None."""
    try:
        with open(apt, encoding="utf-8", errors="replace") as f:
            version = None
            for i, line in enumerate(f):
                if i == 1:
                    m = re.match(r"\s*(\d{3,4})", line)
                    version = int(m.group(1)) if m else None
                tok = line.split(maxsplit=5)
                if len(tok) >= 5 and tok[0] in ("1", "16", "17") and tok[4].upper() == icao:
                    return version or 1100
    except OSError:
        return None
    return None


def installed_sceneries(xplane_root: Path, icao: str) -> list[dict]:
    """Custom-Scenery-Pakete mit einer apt.dat für diesen Airport."""
    cs = Path(xplane_root) / "Custom Scenery"
    out = []
    if not cs.is_dir():
        return out
    for d in sorted(cs.iterdir()):
        if not d.is_dir() or d.name.lower() == "global airports":
            continue
        apt = d / "Earth nav data" / "apt.dat"
        if not apt.is_file():
            continue
        v = _apt_has(apt, icao.upper())
        if v is None:
            continue
        own = "airportbuilder" in d.name.lower()
        kind = "airportbuilder" if own else ("custom_xp12" if v >= 1200 else
                                             "custom_xp11" if v >= 1100 else "custom_xp10")
        has_dsf = any((d / "Earth nav data").glob("*/*.dsf"))
        out.append({"name": d.name, "kind": kind, "format": v, "has_3d": has_dsf})
    return out


# ------------------------------------------------------------------ Quellen

def search_gateway(icao: str, installed_date: datetime | None) -> list[dict]:
    url = f"https://gateway.x-plane.com/apiv1/airport/{urllib.parse.quote(icao)}"
    try:
        text = _get(url)
    except urllib.error.HTTPError as e:
        if e.code == 404:                       # das Gateway kennt den Platz nicht
            return []
        if e.code != 403:
            raise
        time.sleep(RETRY_S)                     # manchmal weist der Schutz des Dienstes eine einzelne Anfrage ab
        text = _get(url)
    d = json.loads(text)
    ap = d.get("airport") or {}
    sc = [s for s in ap.get("scenery") or [] if (s.get("Status") or s.get("status")) == "Approved"]
    rec_id = ap.get("recommendedSceneryId")
    rec = next((s for s in sc if s.get("sceneryId") == rec_id), None)
    if rec is None:
        return []
    rec_date = _parse_date(rec.get("dateApproved") or rec.get("DateApproved"))
    # Version, die in der installierten X-Plane-Version steckt: letzte vor dem Datenstand
    older = [s for s in sc if installed_date and (_parse_date(s.get("dateApproved")) or rec_date) <= installed_date]
    inst = max(older, key=lambda s: _parse_date(s.get("dateApproved"))) if older else None
    return [{
        "source": "X-Plane Scenery Gateway", "free": True,
        "title": f"{icao} {ap.get('airportName') or ''} – Gateway-Szenerie #{rec_id} ({rec.get('type')})".strip(),
        "author": rec.get("userName"), "date": (rec_date.date().isoformat() if rec_date else None),
        "url": f"https://gateway.x-plane.com/scenery/page/{urllib.parse.quote(icao)}",
        "xp": 12, "kind": "gateway", "type3d": rec.get("type") == "3D",
        "installed_scenery_id": inst.get("sceneryId") if inst else None,
        "installed_type3d": (inst.get("type") == "3D") if inst else None,
        "newer": bool(rec_date and installed_date and rec_date > installed_date
                      and (inst is None or inst.get("sceneryId") != rec_id)),
        "comment": (rec.get("artistComments") or "")[:200],
    }]


def search_simmarket(icao: str, airport_name: str) -> list[dict]:
    q = urllib.parse.quote(icao)
    s = _get(f"https://secure.simmarket.com/advanced_search_result.php?keywords={q}")
    out = []
    for li in re.split(r'data-product-grid-item="', s)[1:]:
        nm = re.search(r'data-product-card-name><a href="([^"]+)"[^>]*>([^<]+)', li)
        if not nm:
            continue
        title = html.unescape(nm.group(2)).strip()
        sims = [html.unescape(x).strip() for x in re.findall(r'data-product-simulator-chip>([^<]+)', li)]
        if not any("x-plane" in x.lower() or x.upper().startswith("XP") for x in sims) and \
                not re.search(r"x-?plane", title, re.I):
            continue
        if not mentions_airport(title, icao, airport_name) or NOT_SCENERY.search(title):
            continue
        price = re.search(r"(€\s*[\d.,]+|[\d.,]+\s*€|\$\s*[\d.,]+)", li)
        href = nm.group(1)
        out.append({"source": "simMarket", "free": False, "title": title,
                    "url": href if href.startswith("http") else "https://secure.simmarket.com" + href,
                    "price": price.group(1).replace(" ", "") if price else None,
                    "xp": xp_version_of(title, sims) or 11, "kind": "custom"})
    return out


def manual_links(icao: str, airport_name: str) -> list[dict]:
    q = urllib.parse.quote(icao)
    qn = urllib.parse.quote(f"{icao} {airport_name}".strip())
    return [
        {"title": "X-Plane.to (Freeware)", "free": True, "url": f"https://x-plane.to/search/{q}"},
        {"title": "X-Plane.org Downloads (Freeware)", "free": True,
         "url": f"https://forums.x-plane.org/search/?q={q}&type=downloads_file"},
        {"title": "flightsim.to (X-Plane 12, Freeware)", "free": True,
         "url": f"https://flightsim.to/search/{q}?simulator=x-plane-12"},
        {"title": "X-Plane.org Store (Payware)", "free": False,
         "url": f"https://store.x-plane.org/search.asp?keyword={q}"},
        {"title": "Aerosoft (Payware)", "free": False,
         "url": f"https://www.aerosoft.com/de/search?search={qn}"},
    ]


# ------------------------------------------------------------------ Fertige Szenerien zu einer Landmarke

# Wörter, die nur die Art des Bauwerks nennen (in der Schreibweise von _norm). Allein damit wird nicht gesucht.
_KINDS = {"schleuse", "leuchtturm", "windmuhle", "muhle", "wasserturm", "schornstein", "kuhlturm", "sendeturm", "aussichtsturm",
          "gebaude", "hafen", "kraftwerk", "anlage", "heliport", "hubschrauberlandeplatz", "kirche", "kapelle", "dom", "munster",
          "burg", "schloss", "stadion", "arena", "werk", "turm", "brucke", "rathaus", "denkmal", "industriepark", "gelande",
          "sankt", "saint", "lighthouse", "tower",
          "der", "die", "das", "des", "den", "dem", "von", "vom", "zum", "zur", "auf", "bei", "und", "the"}


_DIRECTIONS = {"nord", "sud", "ost", "west", "alt", "alte", "alter", "neu", "neue", "neuer", "gross", "klein"}


def _own_words(name: str) -> list[str]:
    """Die Wörter, die genau dieses Bauwerk bezeichnen. Bleibt nur eine Himmelsrichtung oder Ähnliches, zählt der
    ganze Name: „Nord“ allein träfe alles Mögliche."""
    words = [w for w in re.split(r"[^\w]+", name) if len(_norm(w)) >= 3]
    own = [w for w in words if _norm(w) not in _KINDS]
    return words if own and all(_norm(w) in _DIRECTIONS for w in own) else own


def landmark_links(query: str) -> list[dict]:
    """Seiten ohne offene Abfrage: nur als Suchlinks."""
    q = urllib.parse.quote(query)
    return [
        {"title": "X-Plane.to", "url": f"https://x-plane.to/search/{q}"},
        {"title": "flightsim.to", "url": f"https://flightsim.to/search/{q}?simulator=x-plane-12"},
        {"title": "X-Plane.org", "url": f"https://forums.x-plane.org/search/?q={q}&type=downloads_file"},
    ]


def _shop(words: list[str]) -> list[dict]:
    s = _get("https://secure.simmarket.com/advanced_search_result.php?keywords=" + urllib.parse.quote(" ".join(words)))
    out = []
    for li in re.split(r'data-product-grid-item="', s)[1:]:
        nm = re.search(r'data-product-card-name><a href="([^"]+)"[^>]*>([^<]+)', li)
        if not nm:
            continue
        title = html.unescape(nm.group(2)).strip()
        sims = [html.unescape(x).strip() for x in re.findall(r'data-product-simulator-chip>([^<]+)', li)]
        xplane = any("x-plane" in x.lower() or x.upper().startswith("XP") for x in sims) or re.search(r"x-?plane", title, re.I)
        if not xplane or NOT_SCENERY.search(title) or not all(re.search(rf"\b{_norm(w)}\b", _norm(title)) for w in words):
            continue
        href = nm.group(1)
        price = re.search(r"(€\s*[\d.,]+|[\d.,]+\s*€|\$\s*[\d.,]+)", li)
        out.append({"source": "simMarket", "title": title, "price": price.group(1).replace(" ", "") if price else None,
                    "url": href if href.startswith("https://") else "https://secure.simmarket.com/" + href.lstrip("/")})
    return out


def search_landmark(name: str, region: str, cache_dir: Path, log) -> dict:
    """Fertige Szenerien zu einem Bauwerk: {results, links}. Dazu error, wenn der Shop nicht antwortete, und
    skipped, wenn der Name nur die Art nennt („Schleuse“) und eine Suche nichts Passendes fände."""
    name = " ".join(str(name or "").split())[:80]
    words = _own_words(name)
    query = name if words else " ".join(f"{name} {region or ''}".split())
    out: dict = {"results": [], "links": landmark_links(query)}
    if not words:
        return {**out, "skipped": True}
    cp = Path(cache_dir) / "scenery_search" / f"lm_{hashlib.sha1(' '.join(words).casefold().encode()).hexdigest()[:16]}.json"
    try:
        if time.time() - cp.stat().st_mtime < CACHE_HOURS * 3600:
            return {**out, "results": json.loads(cp.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        pass
    try:
        out["results"] = _shop(words)
    except Exception as ex:  # noqa: BLE001 – der Shop darf ausfallen, die Links bleiben
        out["error"] = f"simMarket {reason(ex)}"
        log(f"Szenerie-Suche: {out['error']}")
        return out
    try:
        safefile.write_json(cp, out["results"])
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ Bewertung

def baseline(installed: list[dict], default_3d: bool | None) -> tuple[float, str]:
    """Beste installierte Qualitätsstufe."""
    best, label = (RANK["default_3d"], "Standard-Airport mit 3D") if default_3d else \
        (RANK["default_2d"], "Standard-Airport")
    for s in installed:
        r = RANK.get(s["kind"], 0)
        if r > best:
            best, label = r, s["name"]
    return best, label


def evaluate(item: dict, installed: list[dict], base_rank: float) -> tuple[bool, str]:
    """(Verbesserung?, Begründung)"""
    if item["kind"] == "gateway":
        if any(s["kind"].startswith("custom") for s in installed):
            return False, "eigenständige Szenerie ist schon installiert"
        if item.get("newer"):
            what = "3D" if item.get("type3d") and item.get("installed_type3d") is False else "neuere Version"
            return True, f"Gateway hat eine {what} als die installierte X-Plane-Version"
        if item.get("type3d") and item.get("installed_type3d") is False:
            return True, "Gateway hat 3D-Gebäude, installiert ist nur 2D"
        return False, "entspricht dem installierten Standard-Airport"
    xp = item.get("xp") or 11
    if xp < 11:
        return False, "nur für X-Plane 10"
    rank = RANK["custom_xp12"] if xp >= 12 else RANK["custom_xp11"]
    t = _norm(item["title"])
    for s in installed:
        words = [w for w in _norm(s["name"]).split() if len(w) >= 4]
        if s["kind"].startswith("custom") and words and sum(w in t for w in words) >= max(1, len(words) // 2):
            return False, f"ähnlich wie installiertes Paket „{s['name']}“"
    if rank <= base_rank:
        return False, "nicht besser als die installierte Szenerie"
    why = "eigenständige XP12-Szenerie" if xp >= 12 else "eigenständige Szenerie (XP11, läuft in XP12)"
    return True, why


def _core_title(title: str) -> str:
    t = _norm(title)
    t = re.sub(r"\b(x ?plane|xp)\s*\d{0,2}\b|\b\d{2}\b|\bfor\b|\bstudios?\b|\bversion\b|\bv\s*\d+(\s\d+)*\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def drop_older_editions(results: list[dict], hidden: list[dict]) -> list[dict]:
    """Gibt es dasselbe Produkt in mehreren Ausgaben (XP11/XP12, V1/V2), nur die neueste zeigen."""
    def edition(r: dict) -> tuple:
        m = re.search(r"\bv\.?\s*(\d+)", r["title"], re.I)
        return (r.get("xp") or 0, int(m.group(1)) if m else 1)
    best: dict[tuple, tuple] = {}
    for r in results:
        k = (r["source"], _core_title(r["title"]))
        best[k] = max(best.get(k, (0, 0)), edition(r))
    keep, taken = [], set()
    for r in results:
        k = (r["source"], _core_title(r["title"]))
        if edition(r) < best[k] or k in taken:
            hidden.append({**r, "reason": "es gibt eine neuere Ausgabe derselben Szenerie"})
        else:
            taken.add(k)
            keep.append(r)
    return keep


def cache_path(cache_dir: Path, icao: str) -> Path:
    return Path(cache_dir) / "scenery_search" / f"{icao.upper()}.json"


def search(xplane_root: Path | str | None, icao: str, airport_name: str, cache_dir: Path,
           apt_path: Path | None = None, refresh: bool = False, log=print, sources=None) -> dict:
    icao = icao.upper().strip()
    cp = cache_path(cache_dir, icao)
    raw = None
    if not refresh and cp.is_file() and time.time() - cp.stat().st_mtime < CACHE_HOURS * 3600:
        try:
            raw = json.loads(cp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
    installed = installed_sceneries(Path(xplane_root), icao) if xplane_root else []
    inst_date = default_airports_date(apt_path) if apt_path else None
    if raw is None:
        funcs = sources or {
            "X-Plane Scenery Gateway": lambda: search_gateway(icao, inst_date),
            "simMarket": lambda: search_simmarket(icao, airport_name),
        }
        found, errors = [], {}
        with ThreadPoolExecutor(max_workers=len(funcs)) as ex:
            futs = {name: ex.submit(f) for name, f in funcs.items()}
            for name, fu in futs.items():
                try:
                    found += fu.result()
                except Exception as e:  # noqa: BLE001 – eine Quelle darf ausfallen
                    errors[name] = f"{name} {reason(e)}"
                    log(f"Szenerie-Suche: {errors[name]}")
        raw = {"found": found, "errors": errors, "time": time.time()}
        if not errors:                          # einen Ausfall nicht einen Tag lang aufheben
            try:
                cp.parent.mkdir(parents=True, exist_ok=True)
                cp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
    gw = next((f for f in raw["found"] if f["kind"] == "gateway"), None)
    base_rank, base_label = baseline(installed, gw.get("installed_type3d") if gw else None)
    results, hidden = [], []
    for item in raw["found"]:
        ok, why = evaluate(item, installed, base_rank)
        (results if ok else hidden).append({**item, "reason": why})
    results = drop_older_editions(results, hidden)
    results.sort(key=lambda r: (not r["free"], -(r.get("xp") or 0), r["title"].lower()))
    return {"icao": icao, "results": results, "hidden": hidden, "installed": installed,
            "baseline": base_label, "errors": raw.get("errors", {}),
            "links": manual_links(icao, airport_name),
            "checked": datetime.fromtimestamp(raw.get("time", time.time())).strftime("%d.%m.%Y %H:%M")}
