"""Landmarken-Gruppen: mehrere Landmarken unter einem Namen, mit einem Marker und gemeinsam im Baukasten.

Gruppe = {"id", "name", "members": [Kennungen]}. Jede Landmarke bleibt ein eigenes Modell im selben Paket, die Gruppe
steht daneben: vor dem Import im Zustand (landmarken.json), danach in der Änderung und in der Kennzeichnung des Pakets."""

from __future__ import annotations

import copy
import math
import uuid
from typing import TYPE_CHECKING, Any, Iterable

from . import landmarks, photomodel
from .geo import distance_m, offset_point, to_local

if TYPE_CHECKING:
    from pathlib import Path

Group = dict[str, Any]
MAX_SPAN_M = 4000.0                             # so weit reicht die 3D-Vorschau einer Gruppe


def span_m(entries: Iterable[dict]) -> float:
    """Größter Abstand zweier Landmarken."""
    pts = [(e["lon"], e["lat"]) for e in entries]
    return max((distance_m(a, b) for n, a in enumerate(pts) for b in pts[:n]), default=0.0)


def fits_view(entries: Iterable[dict]) -> bool:
    return round(span_m(entries)) <= MAX_SPAN_M


def make(name: str, entries: list[dict], ident: str = "") -> Group:
    ids = list(dict.fromkeys(e["id"] for e in entries))
    if len(ids) < 2:
        raise ValueError("Eine Gruppe braucht mindestens zwei Landmarken.")
    return {"id": ident or "g" + uuid.uuid4().hex[:11], "name": str(name or "").strip()[:80] or "Gruppe", "members": ids}


def split(group: Group, take: list[str] | None) -> tuple[Group | None, list[str]]:
    """(Rest der Gruppe, einzelne Landmarken). take=None löst die Gruppe ganz auf, eine Gruppe aus einer Landmarke gibt es nicht."""
    members = list(group["members"])
    if take is None:
        return None, members
    out = [i for i in members if i in set(take)]
    if not out:
        raise ValueError("Bitte mindestens eine Landmarke der Gruppe auswählen.")
    rest = [i for i in members if i not in out]
    if len(rest) < 2:
        return None, members
    return {**group, "members": rest}, out


# ------------------------------------------------------------------ Zustand vor dem Import

def store(state: dict, group: Group) -> None:
    """Gruppe eintragen oder ersetzen. Eine Landmarke steht nur in einer Gruppe."""
    for i in group["members"]:                  # früher einmal herausgelöst: gehört jetzt wieder dazu
        if (state["edits"].get(i) or {}).get("alone"):
            state["edits"][i] = {k: v for k, v in state["edits"][i].items() if k != "alone"}
    release(state, group["members"])
    state["groups"] = [g for g in state["groups"] if g["id"] != group["id"]] + [group]


def release(state: dict, ids: Iterable[str]) -> None:
    """Landmarken aus allen Gruppen nehmen."""
    gone, left = set(ids), []
    for g in state["groups"]:
        members = [i for i in g["members"] if i not in gone]
        if len(members) > 1 or (members and len(members) == len(g["members"])):
            left.append({**g, "members": members})
    state["groups"] = left


def restrict(groups: Iterable[Group], ids: Iterable[str]) -> list[Group]:
    """Nur die Teile, die zu diesen Landmarken gehören. Auch einzelne: Der Rest kann schon importiert sein."""
    have = set(ids)
    out = [{**g, "members": [i for i in g["members"] if i in have]} for g in groups]
    return [g for g in out if g["members"]]


def known(root: "Path") -> list[Group]:
    """Alle Gruppen: aus dem Zustand und aus den Änderungen dieser X-Plane-Installation, die neueste Fassung gilt."""
    from . import changes
    out: dict[str, Group] = {}
    placed: set[str] = set()                    # die neueste Fassung entscheidet, wohin eine Landmarke gehört
    state = landmarks.load_state()
    alone = {i for i, x in state["edits"].items() if x.get("alone")}
    sources = [(state["groups"], {i for g in state["groups"] for i in g["members"]})]
    for c in changes.all_changes():             # neueste zuerst
        g = c["groups"].get("landmarks")
        if g and g["state"] in (changes.READY, changes.SAVED, changes.ACTIVE) and c.get("root") == str(root):
            sources.append((c.get("landmark_groups") or [], {e["id"] for e in c.get("landmarks") or []}))
    for groups, mine in sources:
        for g in groups:
            have = out.setdefault(g["id"], {**g, "members": []})
            have["members"] += [i for i in g["members"] if i not in placed and i not in alone]
        placed |= mine
    return [g for g in out.values() if len(g["members"]) > 1]


def find(root: "Path", ident: str) -> Group:
    g = next((g for g in known(root) if g["id"] == ident), None)
    if g is None:
        raise ValueError("Die Gruppe gibt es nicht (mehr).")
    return g


# ------------------------------------------------------------------ Als ein Modell im Baukasten

def _turn(x: float, y: float, heading: float) -> tuple[float, float]:
    """Modellkoordinaten nach (Ost, Nord), Kurs im Uhrzeigersinn."""
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)
    return x * c + y * s, y * c - x * s


def _origin(recipes: list[dict]) -> tuple[float, float]:
    sites = [r["site"] for r in recipes]
    return sum(float(s["lon"]) for s in sites) / len(sites), sum(float(s["lat"]) for s in sites) / len(sites)


def join(name: str, recipes: list[dict]) -> dict:
    """Vorlagen mehrerer Landmarken als eine Vorlage, nach Norden ausgerichtet um ihre gemeinsame Mitte.

    Die Kennung g<n>_<m> eines Baukörpers nennt die Landmarke n, zu der er beim Speichern zurückgeht."""
    for r in recipes:
        if not r.get("site"):
            raise ValueError(f"„{r.get('name')}“ hat keinen Standort und lässt sich nicht in der Gruppe bearbeiten.")
    total = sum(len(r["bodies"]) for r in recipes)
    if total > photomodel.MAX_BODIES:
        raise ValueError(f"Die Gruppe hat zusammen {total} Baukörper, im Baukasten sind höchstens {photomodel.MAX_BODIES} möglich. "
                         "Bitte die Landmarken einzeln bearbeiten.")
    at, bodies, photos = _origin(recipes), [], {}
    for n, r in enumerate(recipes):
        s = r["site"]
        heading = float(s.get("heading") or 0)
        (dx, dy), = to_local([(float(s["lon"]), float(s["lat"]))], at)
        for m, b in enumerate(r["bodies"]):
            x, y = _turn(float(b.get("x") or 0), float(b.get("y") or 0), heading)
            bodies.append({**copy.deepcopy(b), "id": f"g{n}_{m}", "x": round(dx + x, 3), "y": round(dy + y, 3),
                           "rot": round((float(b.get("rot") or 0) + heading) % 360, 4)})
        photos.update({p["id"]: p for p in r.get("photos") or []})
    return photomodel.check({"version": 1, "name": name, "category": recipes[0].get("category") or "generic", "photos": list(photos.values()),
                             "bodies": bodies, "site": {"icao": "", "lon": at[0], "lat": at[1], "heading": 0.0}, "replaces": []})


def part(name: str, recipes: list[dict], edited: dict) -> list[dict | None]:
    """Bearbeitete Gruppe wieder auf ihre Landmarken verteilen. None = an dieser Landmarke hat sich nichts geändert.

    Neue Baukörper gehen an die Landmarke mit dem nächsten vorhandenen Baukörper."""
    whole = join(name, recipes)
    before: list[dict[str, dict]] = [{} for _ in recipes]
    for b in whole["bodies"]:
        before[_owner(b["id"], len(recipes))][b["id"]] = b      # type: ignore[index]
    now: list[list[dict]] = [[] for _ in recipes]
    for b in photomodel.check(edited)["bodies"]:
        n = _owner(b["id"], len(recipes))
        if n is None or b["id"] not in before[n]:
            x, y = float(b.get("x") or 0), float(b.get("y") or 0)
            near = min(whole["bodies"], key=lambda o: math.hypot(o["x"] - x, o["y"] - y))
            n = _owner(near["id"], len(recipes))
        now[n].append(b)                                        # type: ignore[index]
    (lon, lat), out = _origin(recipes), []
    photos = {p["id"]: p for p in edited.get("photos") or []}
    for n, (r, bodies) in enumerate(zip(recipes, now)):
        if {b["id"]: b for b in bodies} == before[n]:
            out.append(None)
            continue
        if not bodies:
            raise ValueError(f"„{r['name']}“ hätte keinen Baukörper mehr. Zum Entfernen bitte die Landmarke in der Liste verwerfen.")
        s = r["site"]
        heading = float(s.get("heading") or 0)
        (dx, dy), = to_local([(float(s["lon"]), float(s["lat"]))], (lon, lat))
        mine = []
        for m, b in enumerate(bodies):
            x, y = _turn(float(b.get("x") or 0) - dx, float(b.get("y") or 0) - dy, -heading)
            mine.append({**copy.deepcopy(b), "id": f"k{m}", "x": round(x, 3), "y": round(y, 3), "rot": round((float(b.get("rot") or 0) - heading) % 360, 4)})
        out.append({**r, "bodies": mine, "photos": list({**{p["id"]: p for p in r.get("photos") or []}, **photos}.values())})
    return out


def _owner(ident: str, count: int) -> int | None:
    head, _, tail = str(ident).partition("_")
    if head[:1] == "g" and head[1:].isdigit() and tail.isdigit() and int(head[1:]) < count:
        return int(head[1:])
    return None


def centre(entries: list[dict]) -> tuple[float, float]:
    """(Breite, Länge) für den Marker der Gruppe."""
    lon0, lat0 = entries[0]["lon"], entries[0]["lat"]
    pts = to_local([(e["lon"], e["lat"]) for e in entries], (lon0, lat0))
    lon, lat = offset_point((lon0, lat0), sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    return lat, lon
