"""Gebäude in der 3D-Vorschau durch ein Gebäude der eigenen Bibliothek oder ein X-Plane-Modell ersetzen.

Das neue Gebäude merkt sich in "instead", was vorher dort stand ("building:<id>", "base:<Schlüssel>",
"import:<Import>:<n>"). So lässt sich das Bisherige jederzeit zurückholen."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from .geo import centroid, clean_ring, oriented_box, oriented_dims, point_in_ring
from .library_api import _item, api_place, building_from_item, find_model
from .models import place_ring
from .project import ProjectBuilding

if TYPE_CHECKING:
    from .server import AppState

COVERED = 0.75          # so viele Ecken eines Gebäudes müssen im neuen liegen, damit es als mit ersetzt gilt


def aligned_heading(item_ring: list, target_ring: list, near: float) -> float:
    """Kurs, bei dem die Längsachse des neuen Gebäudes auf der des alten liegt (von zweien der nähere an near)."""
    at = (7.0, 51.0)
    own = oriented_dims(place_ring([tuple(p) for p in item_ring], at, 0.0))[2]
    h = (oriented_dims([tuple(p) for p in target_ring])[2] - own) % 360
    away = abs((h - near + 180) % 360 - 180)
    return round((h if away <= 90 else h + 180) % 360, 1)


def covered(project: dict, new: dict, skip: str = "") -> list[str]:
    """Gebäude der Karte, die ein Nachbau an seinem Standort mit abdeckt (z. B. Tower und Halle in einem Modell)."""
    ring = [tuple(p) for p in new["ring"]]
    cx, cy = centroid(ring)
    ring = [(cx + (x - cx) * 1.04, cy + (y - cy) * 1.04) for x, y in ring]
    out = []
    for b in project["buildings"]:
        pts = [tuple(p) for p in b["ring"]]
        if b["id"] in (new["id"], skip) or b.get("excluded") or b.get("source") in ("manual", "import") or len(pts) < 3:
            continue
        if sum(point_in_ring(p, ring) for p in pts) >= COVERED * len(pts) and point_in_ring(centroid(pts), ring):
            out.append(b["id"])
    return out


def _target(st: "AppState", body: dict) -> tuple[list, float, str]:
    """(Grundriss, Kurs, Name) des angeklickten Gebäudes, auch wenn sein Modell nicht lesbar ist."""
    t = body.get("target") or {}
    pb = None
    if t.get("building"):
        pb = next((b for b in body["project"]["buildings"] if b["id"] == t["building"]), None)
        if pb is None:
            raise ValueError("Gebäude nicht gefunden.")
    try:
        m = find_model(st, body)
        return m.ring, m.heading, m.name
    except ValueError:
        if pb is None:
            raise
    ring = clean_ring([tuple(p) for p in pb["ring"]])
    if len(ring) < 3:
        raise ValueError("Das Gebäude hat keinen gültigen Grundriss.")
    return ring, float(pb.get("heading") or oriented_dims(ring)[2]), pb.get("name") or ""


def api_replace(st: "AppState", body: dict) -> dict:
    """Angeklicktes Gebäude ersetzen. Neu ist {"library": id} oder {"model": Pfad, "category", "subtype"}.

    fit: anpassbare Modelle (Facades) übernehmen den Grundriss des Originals.
    Antwort: neues Gebäude und was die Oberfläche dafür am Projekt ändern muss."""
    t = body.get("target") or {}
    ring, heading, name = _target(st, body)
    if len(ring) < 3:
        raise ValueError("Das Gebäude hat keine Grundfläche.")
    center, at_site = oriented_box([tuple(p) for p in ring])[0], False
    if body.get("library"):
        it = _item(body["library"])
        site = it.get("site")
        new = building_from_item(it, site["lon"], site["lat"], site["heading"]) if site else None
        at_site = bool(new) and point_in_ring(center, [tuple(p) for p in new["ring"]])      # das nachgebaute Original
        if not at_site:
            new = building_from_item(it, *center, aligned_heading(it["ring"], ring, heading))
    else:
        args = {"category": body["category"], "subtype": body.get("subtype") or "", "model": body["model"]}
        new = api_place(st, {**args, "lon": center[0], "lat": center[1], "heading": 0})["building"]
        flat = [list(p) for p in _meters(new["ring"], center)]
        new = api_place(st, {**args, "lon": center[0], "lat": center[1],
                             "heading": aligned_heading(flat, ring, heading)})["building"]
        new["name"] = name
    if body.get("fit") and new.get("facade"):
        old = next((b for b in body["project"]["buildings"] if b["id"] == t.get("building")), None)
        new["ring"] = [list(p) for p in (old["ring"] if old else clean_ring([tuple(p) for p in ring]))]
        new["heading"] = None
        if old and not body.get("library"):
            new["height_m"] = old["height_m"]

    out = {"building": new, "remove": [], "exclude": [], "choices": {}, "import": None}
    if t.get("building"):
        old = next(b for b in body["project"]["buildings"] if b["id"] == t["building"])
        if old.get("instead"):                      # schon ein Ersatz: das ursprüngliche Gebäude merken
            out["remove"], new["instead"] = [old["id"]], list(old["instead"])
        else:
            out["exclude"], new["instead"] = [old["id"]], ["building:" + old["id"]]
    elif t.get("base"):
        out["choices"], new["instead"] = {t["base"]: "removed"}, ["base:" + t["base"]]
    else:
        k = int(t["index"])
        new.update(id=f"import:{t['import']}:{k}", source="import")
        out["import"], new["instead"] = {"id": t["import"], "index": k}, [f"import:{t['import']}:{k}"]
        out["exclude"] = [b["id"] for b in body["project"]["buildings"] if b.get("source") not in ("manual", "import")
                          and point_in_ring(centroid([tuple(p) for p in b["ring"]]), [tuple(p) for p in ring])]
        new["instead"] += ["building:" + i for i in out["exclude"]
                           if not next(b for b in body["project"]["buildings"] if b["id"] == i).get("excluded")]
    if at_site:
        more = [i for i in covered(body["project"], new, t.get("building") or "") if i not in out["exclude"]]
        out["exclude"] += more
        new["instead"] += [k for k in ("building:" + i for i in more) if k not in new["instead"]]
    if new["source"] == "manual":
        new["id"] = f"manual:{time.time_ns()}"
    return out


def _meters(ring: list, origin: tuple[float, float]) -> list[tuple[float, float]]:
    from .geo import to_local
    return to_local([tuple(p) for p in ring], origin)


ROUTES = {"/api/replace": api_replace}
