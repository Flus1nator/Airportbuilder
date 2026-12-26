"""Landmarken aus fremden Paketen als eigene Einträge aufnehmen: Modell in die Bibliothek, Lage und Kurs in den Zustand.

Danach sind es Landmarken wie alle anderen: ansehen, bearbeiten, gruppieren, erzeugen, importieren."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from . import landmarks, pack_items, userlib
from .base import Assets, BaseItem, _describe
from .dsfread import DsfItem
from .library_api import _copy_into, _new_item
from .models import is_object
from .pack_items import PackInfo
from .xpimport import Group, _digest, _model

if TYPE_CHECKING:
    from .server import AppState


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


def take(st: "AppState", info: PackInfo, keys: list[str], group: str = "") -> list[dict]:
    """Gewählte Einträge (keys) aufnehmen. group: Name der Gruppe, zu der sie gehören sollen."""
    if info.own:
        raise ValueError("Das sind schon deine eigenen Landmarken.")
    want = [i for i in info.items if i.key in set(keys)]
    if not want:
        raise ValueError("Es ist nichts zum Übernehmen ausgewählt.")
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
        ident = "x" + hashlib.sha1(f"{info.title}|{it.path}|{it.lon:.6f}|{it.lat:.6f}".encode()).hexdigest()[:12]
        e = {"id": ident, "name": p.name, "group": group or "Übernommen", "cat": "own", "lat": it.lat, "lon": it.lon, "heading": it.heading,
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
    userlib.register(st.library())
    _remember(out)
    return out


def _remember(entries: list[dict]) -> None:
    """Bei den eigenen Landmarken und unter „Erzeugt“ merken."""
    state = landmarks.load_state()
    new = {e["id"]: e for e in entries}
    state["custom"] = [c for c in state["custom"] if c["id"] not in new] + entries
    for e in entries:
        state["models"].pop(e["id"], None)
        state["made"][e["id"]] = e
    landmarks.save_state(state)
