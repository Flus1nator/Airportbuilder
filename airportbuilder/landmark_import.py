"""Landmarken aus fremden Paketen als eigene Einträge aufnehmen: Modell in die Bibliothek, Lage und Kurs in den Zustand.

Danach sind es Landmarken wie alle anderen: ansehen, bearbeiten, gruppieren, erzeugen, importieren."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from . import landmarks, pack_items, userlib
from .base import Assets, BaseItem, _describe
from .dsfread import DsfItem
from .dsf import tile_of
from .imports import replacement_category
from .library_api import Model, _copy_into, _new_item
from .models import is_object, place_ring
from .pack_items import PackInfo, PackItem
from .xpimport import Group, _digest, _model, find_packs, open_source

if TYPE_CHECKING:
    from .server import AppState


AIRPORT_M = 2500.0                              # näher am Flughafen: nicht vorausgewählt


def ident(info: PackInfo, item: PackItem) -> str:
    """Kennung der Landmarke aus Szenerie, Modell und ursprünglicher Stelle: Ein zweiter Import ersetzt den ersten."""
    return _ident(info.title, item.path, item.lon, item.lat)


def _ident(title: str, path: str, lon: float, lat: float) -> str:
    return "x" + hashlib.sha1(f"{title}|{path}|{lon:.6f}|{lat:.6f}".encode()).hexdigest()[:12]


# ------------------------------------------------------------------ Quelle erkennen

def open_scenery(st: "AppState", source: str) -> tuple[str, PackInfo, list[str]]:
    """(Simulator, Inhalt, Hinweise). X-Plane an „Earth nav data“, MSFS und FSX an ihren BGL-Dateien."""
    source = source.strip().strip('"')
    if not source:
        raise ValueError("Bitte einen Ordner oder eine ZIP-Datei angeben.")
    folder = open_source(source, st.cache_dir)
    if find_packs(folder):
        return "X-Plane", pack_items.read(source, st), []
    if not _has_bgl(Path(source)):
        if any(n.lower().endswith(".fsarchive") for n in _names(Path(source))):
            raise ValueError("Das Paket ist verschlüsselt (Marketplace) und kann nicht gelesen werden.")
        if any(folder.rglob("*.obj")):
            raise ValueError("Darin stehen nur Modelle ohne „Earth nav data“, ihre Standorte sind unbekannt. Einzelne Modelle nimmt der Reiter „Flughafen“ in die Bibliothek auf.")
        raise ValueError("Darin steckt keine Szenerie für X-Plane, MSFS oder FSX.")
    out, data = _converted(st, Path(source))
    s = data["summary"]
    info = PackInfo(out, str(s.get("title") or Path(source).stem), False)
    for n, o in enumerate(data["objects"]):
        info.items.append(PackItem(f"sim:{n}", str(o["name"]), o["objs"][0], o["lat"], o["lon"], float(o.get("heading") or 0), tile_of(o["lon"], o["lat"])))
    notes = list(s.get("notes") or [])
    if s.get("encrypted_files"):
        notes.append(f"{s['encrypted_files']} verschlüsselte Dateien (Marketplace) lassen sich nicht lesen und fehlen hier.")
    return str(s.get("simulator") or "MSFS"), info, notes


def _names(source: Path) -> list[str]:
    """Dateinamen in einem Ordner oder ZIP."""
    if source.is_dir():
        return [p.name for p in source.rglob("*")]
    import zipfile
    with zipfile.ZipFile(source) as z:
        return z.namelist()


def _has_bgl(source: Path) -> bool:
    return any(n.lower().endswith(".bgl") for n in _names(source))


def _stamp(source: Path) -> str:
    """Ändert sich eine Datei des Pakets, wird es neu umgewandelt."""
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.is_file())
    h = hashlib.sha1(str(source).encode())
    for p in files[:20_000]:
        s = p.stat()
        h.update(f"{p.name}|{s.st_size}|{s.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


def _converted(st: "AppState", source: Path) -> tuple[Path, dict]:
    """MSFS- oder FSX-Paket einmal in OBJ-Modelle umwandeln und im Zwischenspeicher behalten."""
    from .msfs import import_msfs
    out = st.cache_dir / "szenerie" / f"sim_{_stamp(source)}"
    try:
        return out, json.loads((out / "import.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    tmp = out.with_name(out.name + ".neu")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    try:
        data = import_msfs(source, tmp, st.log)
        tmp.rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out, data


# ------------------------------------------------------------------ Aufnehmen

def _zones(ring: list) -> list[list[float]]:
    """Vorhandenes weicht nur auf der Grundfläche selbst."""
    if len(ring) < 3:
        return []
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return [[round(v, 7) for v in (min(ys), min(xs), max(ys), max(xs))]]


def _stored(st: "AppState", g: Group, origin: str, known: dict[str, dict]) -> dict:
    """Bibliothekseintrag zu einem Modell des Pakets; ein zweiter Import verwendet denselben."""
    source = _digest(g)
    if source in known:
        return known[source]
    m = _model(g, origin)
    it = _copy_into({**_new_item(m, None), "source": source}, m)
    known[source] = it
    return it


def _raw(it: DsfItem, path: str) -> dict:
    return {"kind": it.kind, "path": path, "lon": it.lon, "lat": it.lat, "heading": it.heading, "elevation": it.elevation, "agl": it.agl,
            "param": it.param, "windings": [[list(p) for p in w] for w in it.windings]}


def _unique(entries: list[dict]) -> list[dict]:
    """Steht dasselbe Modell zweimal an derselben Stelle, zählt es einmal. Mit anderem Kurs ist es eine eigene Landmarke."""
    seen: dict[str, float] = {}
    out = []
    for e in entries:
        turn = round(float(e["heading"]) % 360, 2)
        if e["id"] in seen and seen[e["id"]] != turn:
            e = {**e, "id": "x" + hashlib.sha1(f"{e['id']}|{turn}".encode()).hexdigest()[:12]}
        if e["id"] not in seen:
            seen[e["id"]] = turn
            out.append(e)
    return out


def take(st: "AppState", info: PackInfo, keys: list[str], group: str = "") -> list[dict]:
    """Gewählte Einträge (keys) aufnehmen. group: Name der Gruppe, zu der sie gehören sollen."""
    if info.own:
        raise ValueError("Das sind schon deine eigenen Landmarken.")
    want = [i for i in info.items if i.key in set(keys)]
    if not want:
        raise ValueError("Es ist nichts zum Übernehmen ausgewählt.")
    if want[0].key.startswith("sim:"):
        return _take_sim(st, info, want, group)
    assets = Assets(st.root, st.library(), info.folder)
    known = {i.get("source"): i for i in userlib.items() if i.get("source")}
    origin, out, missing = f"Szenerie {info.title}", [], []
    for p in want:
        it = pack_items.placement(info, p.key)
        if (it.lon, it.lat, it.heading) != (p.lon, p.lat, p.heading):       # im Reiter „Tools“ verschoben
            from .pack_edit import shifted
            it = shifted(it, (p.lon, p.lat, p.heading))
        b = _describe(BaseItem(p.key, it, p.tile), assets)
        real, own = assets.resolve(it.path), pack_items.local_file(info.folder, it.path)
        if real is None:
            missing.append(p.name)
            continue
        e = {"id": _ident(info.title, it.path, it.lon, it.lat), "name": p.name, "group": group or "Übernommen", "cat": "sights", "lat": it.lat, "lon": it.lon, "heading": it.heading,
             "height": round(max(1.0, b.height), 1), "source": origin, "from": info.title, "custom": True, "zones": _zones(b.ring)}
        lib = _stored(st, Group(info.folder, b, own, True), origin, known) if own else None
        if lib and is_object(it.path) and it.elevation is None:
            e.update(item=lib["id"], model="own")
        else:
            e["raw"] = [_raw(it, (lib.get("obj") or lib["facade"]) if lib else it.path)]
        out.append(e)
    if not out:
        raise ValueError("Die Modelldateien fehlen: " + ", ".join(missing[:5]))
    if missing:
        st.log(f"Ohne Modelldatei und deshalb ausgelassen: {', '.join(missing[:10])}")
    out = _unique(out)
    userlib.register(st.library())
    _remember(out)
    return out


def _take_sim(st: "AppState", info: PackInfo, want: list[PackItem], group: str) -> list[dict]:
    """Umgewandelte MSFS- und FSX-Modelle: Ein Modell besteht aus mehreren OBJ, je Material eines."""
    objects = json.loads((info.folder / "import.json").read_text(encoding="utf-8"))["objects"]
    known = {i.get("source"): i for i in userlib.items() if i.get("source")}
    origin, out = f"Szenerie {info.title}", []
    for p in want:
        o = objects[int(p.key[4:])]
        files = [info.folder / rel for rel in o["objs"]]
        source = hashlib.sha1(b"".join(f.read_bytes() for f in files) + f"|{info.title}".encode()).hexdigest()[:20]
        ring = [tuple(q) for q in o.get("ring") or []]
        if len(ring) < 3:
            from .base import _rect
            ring = _rect((o["lon"], o["lat"]), float(o.get("heading") or 0), -1, 1, -1, 1)
        it = known.get(source)
        if it is None:
            cat = replacement_category({"name": o["name"], "ring": ring, "height_m": o["height_m"]})[0]
            m = Model(p.name, cat, "", round(max(1.0, o["height_m"]), 1), files[0].name, [list(q) for q in ring], float(o.get("heading") or 0), [],
                      (o["lon"], o["lat"]), files, True, origin)
            it = known[source] = _copy_into({**_new_item(m, None), "source": source}, m)
        names = [it["obj"], *(it.get("parts") or [])]
        out.append({"id": ident(info, p), "name": p.name, "group": group or "Übernommen", "cat": "sights", "lat": o["lat"], "lon": o["lon"],
                    "heading": float(o.get("heading") or 0), "height": round(max(1.0, o["height_m"]), 1), "source": origin, "from": info.title, "custom": True,
                    "zones": _zones(ring) if o.get("building") else [],
                    "raw": [_raw(DsfItem("obj", n, lon=o["lon"], lat=o["lat"], heading=float(o.get("heading") or 0)), n) for n in names]})
    out = _unique(out)
    userlib.register(st.library())
    _remember(out)
    return out


def from_library(st: "AppState", item: dict, lat: float | None = None, lon: float | None = None) -> dict:
    """Eintrag der eigenen Bibliothek als Landmarke. Ohne Angabe steht er an seinem gespeicherten Standort."""
    site = item.get("site") or {}
    if lat is None or lon is None:
        if "lat" not in site or "lon" not in site:
            raise ValueError(f"„{item['name']}“ hat keinen Standort. Bitte auf der Karte zeigen, wo es stehen soll.")
        lat, lon = site["lat"], site["lon"]
    if not item.get("obj") or not userlib.ref_id(item["obj"]):
        raise ValueError(f"„{item['name']}“ ist kein eigenes 3D-Modell und lässt sich nicht als Landmarke verwenden.")
    lat, lon, heading = float(lat), float(lon), float(site.get("heading") or 0)
    names = [item["obj"], *(item.get("parts") or [])]
    zones = _zones(place_ring([tuple(p) for p in item["ring"]], (lon, lat), heading))
    if item.get("offset"):                      # der Nullpunkt des Modells liegt nicht in seiner Mitte
        (lon, lat), = place_ring([tuple(item["offset"])], (lon, lat), heading)
    e = {"id": _ident("Bibliothek", item["id"], lon, lat), "name": item["name"], "group": "Eigene", "cat": "sights", "lat": lat, "lon": lon, "heading": heading,
         "height": item["height_m"], "source": "Eigene Bibliothek", "custom": True, "zones": zones,
         "raw": [_raw(DsfItem("obj", n, lon=lon, lat=lat, heading=heading), n) for n in names]}
    if len(names) == 1:
        e.pop("raw")
        e.update(item=item["id"], model="own")
    _remember([e])
    return e


def adjust(ident: str, want: dict) -> dict:
    """Lage, Kurs und Maßstab eines übernommenen Objekts ändern."""
    state = landmarks.load_state()
    e = next((x for x in state["custom"] if x["id"] == ident), None)
    if e is None or not (e.get("raw") or e.get("model") == "own"):
        raise ValueError("Verschieben und Drehen geht hier nur bei übernommenen Objekten. Eigene Modelle änderst du im Baukasten.")
    if landmarks.own_model(ident, state):
        raise ValueError("Dieses Objekt hast du durch ein eigenes Modell ersetzt. Ändern lässt es sich im Baukasten.")
    move = {"lat": float(want.get("lat", e["lat"])), "lon": float(want.get("lon", e["lon"])), "heading": float(want.get("heading", e.get("heading") or 0)) % 360}
    if not all(math.isfinite(v) for v in move.values()) or not (-85 <= move["lat"] <= 85 and -180 <= move["lon"] < 180):
        raise ValueError("Diese Stelle ist ungültig.")
    new = landmarks.edited(e, {ident: move})
    factor = float(want.get("scale", e.get("scale") or 1))
    if not .1 <= factor <= 10:
        raise ValueError("Der Maßstab muss zwischen 10 und 1000 % liegen.")
    ratio = factor / (e.get("scale") or 1)
    if abs(ratio - 1) > 1e-6:
        if any(not r["path"].lower().endswith(".obj") or not userlib.ref_id(r["path"]) for r in e.get("raw") or []):
            raise ValueError(f"„{e['name']}“ lässt sich nicht skalieren, weil es kein eigenes 3D-Modell ist.")
        lat, lon = new["lat"], new["lon"]
        new = {**new, "scale": factor, "height": round(e["height"] * ratio, 1),
               "zones": [[lat + (z[0] - lat) * ratio, lon + (z[1] - lon) * ratio, lat + (z[2] - lat) * ratio, lon + (z[3] - lon) * ratio] for z in new.get("zones") or []]}
    state["custom"] = [new if x["id"] == ident else x for x in state["custom"]]
    state["made"][ident] = new
    landmarks.save_state(state)
    return new


def own_recipe(e: dict) -> dict:
    """Anfang für ein eigenes Modell an der Stelle eines übernommenen: ein Quader in dessen Größe und Lage."""
    lat, lon = e["lat"], e["lon"]
    z = (e.get("zones") or [[lat - 5e-5, lon - 8e-5, lat + 5e-5, lon + 8e-5]])[0]
    k = 111_320 * math.cos(math.radians(lat))
    ew, ns = max(1.0, (z[3] - z[1]) * k), max(1.0, (z[2] - z[0]) * 110_540)
    item = userlib.ref_id(e["raw"][0]["path"]) if e.get("raw") else e.get("item")
    heading = float(e.get("heading") or 0)
    try:                                        # Maße des Modells ohne Drehung stehen in der Bibliothek
        it = userlib.load_item(item) if item else {}
    except ValueError:
        it = {}
    ring, x, y = it.get("ring") or [], 0.0, 0.0
    if len(ring) >= 3 and not (e.get("raw") and e["raw"][0]["path"].lower().endswith(".fac")):
        f = e.get("scale") or 1
        xs, ys = [p[0] * f for p in ring], [p[1] * f for p in ring]
        ew, ns = max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys))
        ox, oy = it.get("offset") or (0.0, 0.0)
        x, y = (max(xs) + min(xs)) / 2 - ox * f, (max(ys) + min(ys)) / 2 - oy * f
    else:
        heading = 0.0
        x, y = ((z[1] + z[3]) / 2 - lon) * k, ((z[0] + z[2]) / 2 - lat) * 110_540
    body = {"id": "k1", "name": e["name"][:40], "shape": "box", "x": round(x, 2), "y": round(y, 2), "rot": 0, "z": 0, "l": round(ew, 2), "w": round(ns, 2),
            "h": max(1.0, float(e["height"])), "faces": {}, "roof": {"type": "flat", "h": 1.5, "dir": 0, "over": 0, "thick": .2}}
    return {"version": 1, "name": re.sub(r"\s+", " ", e["name"])[:80], "category": "generic", "photos": [], "bodies": [body],
            "site": {"icao": "", "lon": lon, "lat": lat, "heading": heading}, "replaces": [], "landmark": e["id"]}


def _remember(entries: list[dict]) -> None:
    """Bei den eigenen Landmarken und unter „Erzeugt“ merken."""
    state = landmarks.load_state()
    new = {e["id"]: e for e in entries}
    state["custom"] = [c for c in state["custom"] if c["id"] not in new] + entries
    for e in entries:
        state["models"].pop(e["id"], None)
        state["made"][e["id"]] = e
    landmarks.save_state(state)
