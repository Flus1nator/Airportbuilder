"""MSFS-Bibliotheksobjekte (Autos, Anhänger, Segelflugzeuge …) X-Plane-12-Objekten zuordnen.

Eine MSFS-Szenerie platziert viele Objekte nur über ihre GUID; die Modelle selbst liegen in
der MSFS-Installation. Für X-Plane wird daraus ein vorhandenes Library-Objekt:

1. Eigene Zuordnungen (einmal festgelegt, gelten für alle Importe):
   ``%APPDATA%/Airportbuilder/msfs_library_map.json``.
2. Ist MSFS installiert, liest der Builder die Modellnamen der GUIDs aus den Bibliotheks-BGLs
   (z. B. „ASO_Car_Sedan01“) und schlägt per Stichwort ein X-Plane-Objekt vor.
3. Alte oder veraltete X-Plane-Pfade (DEPRECATED in library.txt) werden auf aktuelle
   XP12-Objekte abgebildet.
"""

from __future__ import annotations

import json
import os
import re
import struct
import uuid
import zlib
from pathlib import Path
from typing import Callable, Iterator

Log = Callable[[str], None]

# Stichwort im MSFS-Modellnamen -> X-Plane-12-Library (Regex), erste passende Regel gewinnt.
# "" als Ziel = absichtlich nicht übertragen (in X-Plane kein passendes statisches Objekt).
KEYWORD_RULES: list[tuple[str, str, str]] = [
    (r"glider.?trailer|sailplane.?trailer|segelflug.?anh", r"Vehicles/sailplane_trailer/", "Segelflug-Anhänger"),
    (r"glider|sailplane|ask.?21|discus|ls.?8|segelflug", r"lib/airport/aircraft/gliders/", "Segelflugzeug"),
    (r"fuel.?truck|tanker|refuel", r"Vehicles/(Small_)?Fuel_Truck", "Tankwagen"),
    (r"follow.?me", r"airside_operations/followme_car", "Follow-me"),
    (r"pick.?up", r"airside_operations/pickup_0", "Pick-up"),
    (r"\bvan\b|_van|minibus|transporter", r"airside_operations/van_0", "Transporter"),
    (r"fire|ambulance|police|emergency", r"lib/vehicles/static/emergency/", "Einsatzfahrzeug"),
    (r"caravan|camper|motorhome|\brv\b|_rv", r"lib/vehicles/static/(caravans|RVs)/", "Wohnwagen"),
    (r"truck|lorry|lkw", r"lib/vehicles/static/trucks/", "Lkw"),
    (r"baggage|luggage|cart|dolly", r"Ramp_Equipment/baggage/", "Gepäckwagen"),
    (r"tug|pushback|tow", r"lib/airport/vehicles/pushback/", "Schlepper"),
    (r"\bgpu\b|_gpu|ground.?power", r"Ramp_Equipment/.*gpu", "Bodenstromgerät"),
    (r"car\b|car_|_car|sedan|hatch|suv|auto|vehicle|pkw", r"airside_operations/car_0", "Auto"),
    (r"trailer|anh(ae|ä)nger", r"lib/vehicles/static/caravans/", "Anhänger"),
    (r"windsock|wind_sock|windsack", r"lib/airport/landscape/windsock\.obj", "Windsack"),
    (r"flag", r"Miscellaneous/Flagpole\.obj", "Fahnenmast"),
    (r"cessna|c172|piper|aircraft|airplane|plane", r"lib/airport/aircraft/GA/", "Kleinflugzeug"),
    (r"human|people|person|pilot|crowd|pedestrian|worker|passenger", "", "Person"),
    (r"tree|bush|hedge|plant|vegetation|grass|flower", "", "Bewuchs"),
]


def map_path() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "Airportbuilder" / "msfs_library_map.json"


def load_map(path: Path | None = None) -> dict[str, dict]:
    p = path or map_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_map(data: dict[str, dict], path: Path | None = None) -> None:
    p = path or map_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def rule_for(name: str) -> tuple[str, str] | None:
    """(X-Plane-Regex, Bezeichnung) für einen MSFS-Modellnamen."""
    low = (name or "").lower()
    for kw, target, label in KEYWORD_RULES:
        if re.search(kw, low):
            return target, label
    return None


def suggest(name: str, objects: list[str]) -> tuple[str | None, str]:
    """Vorschlag (X-Plane-Pfad oder None, Bezeichnung) für einen MSFS-Modellnamen."""
    r = rule_for(name)
    if r is None:
        return None, ""
    target, label = r
    if not target:
        return None, label
    rx = re.compile(target, re.IGNORECASE)
    hits = sorted(o for o in objects if rx.search(o))
    return (hits[0] if hits else None), label


def variants(path: str, objects: list[str]) -> list[str]:
    """Geschwister eines Objekts für Abwechslung (car_01, car_02 … im selben Ordner)."""
    folder, _, fname = path.rpartition("/")
    stem = re.sub(r"[_-]?\d+(\.obj)$", "", fname, flags=re.I)
    stem = re.sub(r"\.obj$", "", stem, flags=re.I)
    rx = re.compile(re.escape(folder + "/" + stem) + r"[_-]?\d*\.obj$", re.IGNORECASE)
    out = sorted(o for o in objects if rx.match(o))
    return out or [path]


def pick(entry: dict, objects: list[str], seed: str) -> str | None:
    xp = entry.get("xp")
    if not xp:
        return None
    if entry.get("vary"):
        vs = variants(xp, objects)
        return vs[zlib.crc32(seed.encode()) % len(vs)]
    return xp


# ------------------------------------------------------------------ MSFS-Installation

def msfs_package_roots() -> list[Path]:
    """InstalledPackagesPath aus den UserCfg.opt von MSFS 2020/2024 (Store und Steam)."""
    cands = []
    local = os.environ.get("LOCALAPPDATA")
    roaming = os.environ.get("APPDATA")
    if local:
        for pkg in ("Microsoft.FlightSimulator_8wekyb3d8bbwe", "Microsoft.Limitless_8wekyb3d8bbwe"):
            cands.append(Path(local) / "Packages" / pkg / "LocalCache" / "UserCfg.opt")
    if roaming:
        for name in ("Microsoft Flight Simulator", "Microsoft Flight Simulator 2024"):
            cands.append(Path(roaming) / name / "UserCfg.opt")
    roots = []
    for c in cands:
        try:
            text = c.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r'InstalledPackagesPath\s+"([^"]+)"', text)
        if m and Path(m.group(1)).is_dir() and Path(m.group(1)) not in roots:
            roots.append(Path(m.group(1)))
    return roots


def _model_names(path: Path) -> Iterator[tuple[str, str]]:
    """(GUID, Name) aller Modelle in Abschnitt 0x2B einer BGL, ohne die Datei ganz zu lesen."""
    with open(path, "rb") as f:
        head = f.read(0x38)
        if len(head) < 0x38 or struct.unpack_from("<I", head, 0)[0] != 0x19920201:
            return
        n = struct.unpack_from("<I", head, 0x14)[0]
        if n > 1000:
            return
        table = f.read(20 * n)
        for i in range(n):
            if 20 * (i + 1) > len(table):
                return
            typ, _, cnt, off, tot = struct.unpack_from("<IIIII", table, 20 * i)
            if typ != 0x2B or cnt == 0 or tot // cnt not in (16, 20):
                continue
            esz = tot // cnt
            f.seek(off)
            subs = f.read(tot)
            for k in range(cnt):
                if esz * (k + 1) > len(subs):
                    break
                v = struct.unpack_from("<%dI" % (esz // 4), subs, esz * k)
                mcnt, doff = v[-3], v[-2]
                f.seek(doff)
                entries = f.read(24 * min(mcnt, 100000))
                for e in range(0, len(entries) - 23, 24):
                    guid = str(uuid.UUID(bytes_le=entries[e:e + 16]))
                    mo, ms = struct.unpack_from("<II", entries, e + 16)
                    if ms == 0:
                        continue
                    f.seek(doff + mo)
                    blob = f.read(min(ms, 8192))
                    gx = blob.find(b"GXML")
                    m = re.search(rb'name="([^"]+)"', blob[gx:gx + 4096]) if gx >= 0 else None
                    if m:
                        yield guid, m.group(1).decode("utf-8", "replace")


def build_name_index(roots: list[Path], cache_file: Path, log: Log = print) -> dict[str, str]:
    """GUID -> Modellname aus den offiziellen MSFS-Paketen (Ergebnis wird zwischengespeichert)."""
    index: dict[str, str] = {}
    files = 0
    for root in roots:
        for sub in ("Official", "Community"):
            base = root / sub
            if not base.is_dir():
                continue
            for p in base.rglob("*.bgl"):
                files += 1
                try:
                    for g, name in _model_names(p):
                        index.setdefault(g, name)
                except (OSError, struct.error, ValueError):
                    continue
                if files % 500 == 0:
                    log(f"  {files} BGL-Dateien durchsucht, {len(index)} Modellnamen …")
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(index), encoding="utf-8")
    log(f"MSFS-Bibliothek: {len(index)} Modellnamen aus {files} BGL-Dateien.")
    return index


def load_name_index(cache_file: Path) -> dict[str, str]:
    try:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def resolve(guid: str, user_map: dict[str, dict], names: dict[str, str], objects: list[str],
            xp12: Callable[[str | None], str | None] | None = None) -> dict:
    """Zuordnung einer GUID: {"xp", "vary", "heading_offset", "label", "source", "name"}.

    source: "eigene" (vom Nutzer), "name" (Vorschlag aus dem MSFS-Namen), "" (offen)."""
    name = names.get(guid, "")
    if guid in user_map:
        e = dict(user_map[guid])
        e.setdefault("vary", False)
        e.setdefault("heading_offset", 0)
        e["source"] = "eigene"
        e["name"] = e.get("name") or name
        if e.get("xp") and xp12:
            new = xp12(e["xp"])
            if new and new != e["xp"]:
                e["upgraded_from"] = e["xp"]
                e["xp"] = new
        return e
    xp, label = suggest(name, objects) if name else (None, "")
    return {"xp": xp, "vary": bool(xp), "heading_offset": 0, "label": label,
            "source": "name" if (xp or label) else "", "name": name}
