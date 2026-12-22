"""Verzeichnis aller Flughäfen aus X-Planes apt.dat für die Karte: Markierungen und Steckbrief.

Die apt.dat ist mehrere hundert MB groß. Sie wird deshalb einmal durchsucht und das Ergebnis neben
Größe und Änderungsdatum der Datei im Cache abgelegt. Der Index merkt sich auch, wo jeder Airport in
der Datei steht; das Öffnen geht dadurch ohne erneute Suche.

Ob ein Flughafen für Jets oder nur für Sportflugzeuge taugt, steht nirgends ausdrücklich. Es wird aus
Runway-Länge, Belag und Parkpositionen abgeleitet und in der Oberfläche auch so bezeichnet."""

from __future__ import annotations

import json
import mmap
import os
import re
import threading
from pathlib import Path
from typing import Callable

from .aptdat import Airport, global_apt_dat, parse_airport_lines
from .layout import bearing_deg, length_m, surface_name

Log = Callable[[str], None]

VERSION = 1
HARD = {1, 2, *range(20, 39), *range(50, 58)}           # Asphalt und Beton in allen XP12-Varianten

# Klassen, von groß nach klein
CLASSES = {
    "heavy": "Airlines, auch mit Großraumjets",
    "airline": "Airlines mit Jets",
    "jet": "Business-Jets, Regional- und Sportflugzeuge",
    "ga": "Sport- und Reiseflugzeuge",
    "light": "Nur leichte Sportflugzeuge, Ultraleicht oder Segelflug",
    "water": "Wasserflugzeuge",
    "heli": "Hubschrauber",
}

_WANTED = re.compile(rb"^[ \t]*(1|16|17|99|100|101|102|1300|1301|1302|54|1054|51|1051)[ \t]+([^\r\n]*)", re.M)
_LAST = re.compile(rb"^[ \t]*99[ \t]*\r?$", re.M)
_MIL = re.compile(r"\bair ?base\b|\bAFB\b|\bNAS\b|\bRAF\b|\bRNAS\b|\bARB\b|\bAAF\b|\bAHP\b|\bMCAS\b|\bLRRS\b|air force|"
                  r"fliegerhorst|heeresflug|army|naval|\bNAF\b|\bANGB\b|milit[aä]r|base a[ée]rienne|\bBA \d{3}\b|"
                  r"base a[ée]rea|\bMCALF\b|\bCFB\b", re.I)
_CLOSED = re.compile(r"^\[X\]|\bclosed\b|\(cl?sd?\)", re.I)
_PREFIX = re.compile(r"^(?:\[[A-Z]\]|\([A-Z]\))\s*")

_lock = threading.Lock()
_mem: dict[str, tuple[tuple, dict]] = {}


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def classify(kind: str, runways: list[dict], ops: set[tuple[str, str]], iata: str = "") -> str:
    """Größte Flugzeugklasse, für die der Platz nach den X-Plane-Daten taugt."""
    land = [r for r in runways if not r.get("water")]
    if not land:
        return "water" if runways or kind == "16" else "heli"
    hard = [r for r in land if r["surface"] in HARD]
    best = max((r["length"] for r in hard), default=0)
    lines = {size for size, op in ops if op in ("airline", "cargo")}
    if lines and best >= 1500 or iata and best >= 1800:
        big = any(r["length"] >= 2500 and r["width"] >= 44 for r in hard)
        return "heavy" if big and lines & {"E", "F"} else "airline"
    if best >= 1200:
        return "jet"
    return "ga" if best >= 500 else "light"


def usage(name: str, icao: str, ops: set[tuple[str, str]], fighters: bool = False) -> str:
    """"zivil", "militär" oder "gemischt" (abgeleitet aus Name, Kennung und Parkpositionen)."""
    mil_ramps = any(op == "military" for _, op in ops)
    civil = any(op in ("airline", "cargo", "general_aviation") for _, op in ops)
    lines = any(op in ("airline", "cargo") for _, op in ops)
    named = bool(_MIL.search(name)) or bool(re.fullmatch(r"ET[A-Z]{2}", icao))      # ET.. = Militärplätze in Deutschland
    if named:
        return "gemischt" if lines else "militär"
    if mil_ramps or fighters:
        return "gemischt" if civil else "militär"
    return "zivil"


def _finish(cur: dict) -> dict | None:
    meta, runways, pads = cur["meta"], cur["runways"], cur["pads"]
    lat, lon = _num(meta.get("datum_lat", "")), _num(meta.get("datum_lon", ""))
    if lat is None or lon is None or (lat == 0 and lon == 0):
        pts = cur["pts"]
        if not pts:
            return None
        lat, lon = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    name, code = cur["name"], (meta.get("icao_code") or "").upper()
    main = max(runways, key=lambda r: (r["surface"] in HARD, r["length"]), default=None)
    ops = cur["ops"]
    iata = (meta.get("iata_code") or "").upper()
    out = {
        "id": cur["id"], "icao": code or (cur["id"] if re.fullmatch(r"[A-Z]{4}", cur["id"]) else ""), "iata": iata,
        "name": _PREFIX.sub("", name).strip() or cur["id"], "lat": round(lat, 5), "lon": round(lon, 5),
        "elev": cur["elev"], "city": meta.get("city", ""),
        "country": re.sub(r"^[A-Z]{3} ", "", meta.get("country", "")),
        "closed": bool(_CLOSED.search(name)), "use": usage(name, code or cur["id"], ops, 2 * cur["fighters"] > cur["ramps"] > 0),
        "cls": classify(cur["kind"], runways, ops, iata), "rwy": runways, "pads": pads, "ramps": cur["ramps"],
        "hdg": round(main["heading"]) if main else 0, "has3d": meta.get("gui_label", "").upper() == "3D",
        "at": [cur["start"], cur["end"]],
    }
    if cur["tower"]:
        out["tower"] = cur["tower"]
    return out


def scan(path: Path, log: Log = lambda m: None) -> dict[str, dict]:
    """apt.dat durchsuchen: {Airport-ID: Steckbrief}."""
    out: dict[str, dict] = {}
    cur: dict | None = None
    size = path.stat().st_size
    if not size:
        return out
    step, nxt = size // 5 + 1, size // 5 + 1

    def close(pos: int) -> None:
        if cur is not None:
            cur["end"] = pos
            a = _finish(cur)
            if a:
                out.setdefault(a["id"], a)

    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for m in _WANTED.finditer(mm):
            code, rest = m.group(1).decode(), m.group(2).decode("utf-8", "replace")
            if code in ("1", "16", "17"):
                t = rest.split(None, 4)
                if len(t) < 4 or _num(t[0]) is None:
                    continue
                close(m.start())
                if m.start() > nxt:
                    log(f"Flughafen-Verzeichnis: {m.start() * 100 // size} % gelesen")
                    nxt += step
                cur = {"kind": code, "id": t[3].upper(), "name": t[4].strip() if len(t) > 4 else t[3],
                       "elev": round(float(t[0])), "start": m.start(), "meta": {}, "runways": [], "pads": 0,
                       "ramps": 0, "fighters": 0, "ops": set(), "tower": "", "pts": []}
                continue
            if cur is None:
                continue
            t = rest.split()
            try:
                if code == "1302":
                    if t:
                        cur["meta"][t[0]] = rest.split(None, 1)[1].strip() if len(t) > 1 else ""
                elif code in ("100", "101"):
                    if code == "100":
                        a, b = (float(t[8]), float(t[9])), (float(t[17]), float(t[18]))
                        surf, names = int(t[1]), f"{t[7]}/{t[16]}"
                    else:
                        a, b = (float(t[3]), float(t[4])), (float(t[6]), float(t[7]))
                        surf, names = 13, f"{t[2]}/{t[5]}"
                    cur["pts"] += [a, b]
                    cur["runways"].append({"name": names, "length": round(length_m(*a, *b)), "width": round(float(t[0])),
                                           "surface": surf, "heading": round(bearing_deg(*a, *b)), "water": code == "101"})
                elif code == "102":
                    cur["pads"] += 1
                    cur["pts"].append((float(t[1]), float(t[2])))
                elif code == "1300":
                    cur["ramps"] += 1
                    cur["fighters"] += len(t) > 4 and "fighters" in t[4]
                elif code == "1301" and len(t) >= 2:
                    cur["ops"].add((t[0].upper(), t[1].lower()))
                elif code in ("54", "1054") and not cur["tower"] and t:
                    cur["tower"] = f"{float(t[0]) / (100 if code == '54' else 1000):.3f}"
            except (ValueError, IndexError):
                continue                                    # eine kaputte Zeile darf den Index nicht verhindern
        tail = [m.start() for m in _LAST.finditer(mm, max(0, size - 4096))]
        close(tail[-1] if tail else size)
    return out


def _stamp(path: Path) -> tuple:
    st = path.stat()
    return VERSION, str(path), st.st_size, st.st_mtime_ns


def load_index(root: Path, cache_dir: Path, log: Log = lambda m: None) -> dict[str, dict]:
    path = global_apt_dat(root)
    stamp = _stamp(path)
    with _lock:
        hit = _mem.get(str(path))
        if hit and hit[0] == stamp:
            return hit[1]
        cache = Path(cache_dir) / "airports.json"
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            if tuple(d["stamp"]) == stamp:
                _mem[str(path)] = (stamp, d["airports"])
                return d["airports"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        log("Flughafen-Verzeichnis für die Karte wird einmalig aus X-Plane gelesen …")
        idx = scan(path, log)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(".neu")
            tmp.write_text(json.dumps({"stamp": stamp, "airports": idx}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, cache)
        except OSError:
            pass
        log(f"Flughafen-Verzeichnis: {len(idx)} Flughäfen")
        _mem[str(path)] = (stamp, idx)
        return idx


def cached_airport(root: Path, icao: str) -> Airport | None:
    """Airport ohne Suche direkt aus der Datei lesen, falls der Index schon im Speicher liegt."""
    path = global_apt_dat(root)
    hit = _mem.get(str(path))
    a = hit[1].get(icao.upper()) if hit and hit[0] == _stamp(path) else None
    if not a:
        return None
    with open(path, "rb") as f:
        head = f.read(300).decode("utf-8", "replace").splitlines()
        f.seek(a["at"][0])
        lines = f.read(a["at"][1] - a["at"][0]).decode("utf-8", "replace").splitlines()
    version = head[1] if len(head) > 1 and head[1][:4].isdigit() else None
    return parse_airport_lines(lines, icao, str(path), version)


# ------------------------------------------------------------------ Installierte Pakete

_packs: dict[Path, tuple[tuple, list[str]]] = {}
_HEAD = re.compile(rb"^[ \t]*(?:1|16|17)[ \t]+-?[\d.]+[ \t]+\S+[ \t]+\S+[ \t]+(\S+)", re.M)


def installed_packs(root: Path) -> dict[str, list[str]]:
    """{Airport-ID: Namen der Pakete in Custom Scenery, die diesen Airport mitbringen}"""
    out: dict[str, list[str]] = {}
    cs = Path(root) / "Custom Scenery"
    try:
        folders = sorted(d for d in cs.iterdir() if d.is_dir() and d.name.lower() != "global airports")
    except OSError:
        return out
    for d in folders:
        apt = d / "Earth nav data" / "apt.dat"
        try:
            st = apt.stat()
            stamp = (st.st_size, st.st_mtime_ns)
            if _packs.get(apt, (None,))[0] != stamp:
                _packs[apt] = (stamp, [x.decode("utf-8", "replace").upper() for x in _HEAD.findall(apt.read_bytes())])
        except OSError:
            continue
        for icao in dict.fromkeys(_packs[apt][1]):
            out.setdefault(icao, []).append(d.name)
    return out


# ------------------------------------------------------------------ Für die Oberfläche

def markers(root: Path, cache_dir: Path, log: Log) -> dict:
    """Kompakte Liste für die Karte: [ID, Kennung, Name, Breite, Länge, Klasse, Nutzung, Kurs, eigene Szenerie]"""
    packs = installed_packs(root)
    keys = list(CLASSES)
    uses = ["zivil", "militär", "gemischt"]
    rows = [[a["id"], a["icao"] or a["id"], a["name"], a["lat"], a["lon"], keys.index(a["cls"]), uses.index(a["use"]),
             a["hdg"], 1 if a["id"] in packs else 0]
            for a in load_index(root, cache_dir, log).values() if not a["closed"]]
    return {"classes": CLASSES, "keys": keys, "uses": uses, "airports": rows}


def profile(root: Path, cache_dir: Path, icao: str) -> dict:
    """Steckbrief für das Popup."""
    from .base import custom_packs
    a = load_index(root, cache_dir).get(icao.upper())
    if a is None:
        raise ValueError(f"{icao} steht nicht im Flughafen-Verzeichnis.")
    enabled = {p["name"]: p["enabled"] for p in custom_packs(root, icao)}
    packs = [{"name": n, "own": "airportbuilder" in n.lower(), "enabled": enabled.get(n, True)}
             for n in installed_packs(root).get(a["id"], [])]
    text = CLASSES[a["cls"]]
    if a["use"] == "militär" and a["cls"] not in ("heli", "water"):
        text = "Militärflugzeuge" + (" bis zu Jets und Transportern" if a["cls"] in ("heavy", "airline", "jet") else "")
    rwy = sorted(a["rwy"], key=lambda r: -r["length"])
    return {**{k: v for k, v in a.items() if k != "at"}, "class_text": text, "packs": packs,
            "rwy": [{**r, "surface_name": surface_name(r["surface"])} for r in rwy], "elev_m": round(a["elev"] * 0.3048)}
