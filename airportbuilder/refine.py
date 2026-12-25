"""„Erneut generieren“: ein erzeugtes Gebäude nach den angekreuzten Wünschen verbessern."""

from __future__ import annotations

import copy
import math
from typing import TYPE_CHECKING, Callable

from . import landmark_sites, landmarks, photomodel
from .geo import point_in_ring, to_local

if TYPE_CHECKING:
    from .server import AppState

WINDOW_LEVEL = 3.4


def _main(recipe: dict) -> dict:
    """Größter Baukörper"""
    return max(recipe["bodies"], key=lambda b: abs(photomodel._area(photomodel.footprint(b))) * b["h"])


def _has_photo(spec: dict) -> bool:
    return bool(spec.get("same")) or any(i.get("type") == "photo" for i in spec.get("items") or [])


def height(recipe: dict, want: float) -> str:
    now = photomodel.bounds(photomodel.build(recipe))[4]
    if not 2 <= want <= 400:
        raise ValueError("Die Höhe muss zwischen 2 und 400 m liegen.")
    k = want / now
    for b in recipe["bodies"]:
        b["h"] = round(b["h"] * k, 2)
        b["z"] = round((b.get("z") or 0) * k, 2)
        if b.get("roof"):
            b["roof"]["h"] = round((b["roof"].get("h") or 0) * k, 2)
        for key, spec in b["faces"].items():
            for it in spec.get("items") or [] if key.startswith("w") else []:
                if it.get("rect"):              # Fotos und Fenster wachsen mit der Wand
                    x, y, w, h = it["rect"]
                    it["rect"] = [x, round(y * k, 3), w, round(h * k, 3)]
    return f"Höhe jetzt {want:.1f} m".replace(".", ",")


def roof(recipe: dict, kind: str) -> str:
    names = {"flat": "Flachdach", "gable": "Satteldach", "shed": "Pultdach", "arch": "Bogendach"}
    if kind not in names:
        raise ValueError("Diese Dachform gibt es nicht.")
    b = _main(recipe)
    pts = photomodel.footprint(b)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    ln, wd = max(xs) - min(xs), max(ys) - min(ys)
    old = b.get("roof") or {}
    if kind in ("gable", "arch") and b["shape"] not in ("box",):
        return f"{names[kind]} geht nur auf rechteckigen Baukörpern"
    rise = round(min(ln, wd) * {"flat": .1, "gable": .22, "shed": .1, "arch": .18}[kind], 1)
    was = old.get("h") or 0 if old.get("type", "flat") != "flat" else 0
    now = rise if kind != "flat" else 0
    b["h"] = round(max(2.0, b["h"] + was - now), 2)       # der höchste Punkt bleibt
    b["roof"] = {**old, "type": kind, "h": rise or 1.5, "dir": 0 if ln >= wd else 90, "over": .4 if kind != "flat" else old.get("over", .2), "thick": old.get("thick", .2)}
    return names[kind]


def openings(recipe: dict) -> str:
    """Fensterreihen, eine Tür und bei Hallen Tore auf Wände ohne Foto."""
    hall = recipe.get("category") in ("hangar", "industrial", "cargo", "fire_station")
    n, gate, rows = 0, False, landmark_sites.window_rows(WINDOW_LEVEL)
    faces = sorted((f for f in photomodel.build(recipe) if f.kind == "wall"), key=lambda f: -f.w * f.h)
    by_id = {b["id"]: b for b in recipe["bodies"]}
    for f in faces:
        bid, part = f.key.split("/")
        spec = by_id[bid]["faces"].setdefault(part, {})
        if any(w in by_id[bid].get("name", "") for w in landmark_sites.PLAIN) or _has_photo(spec) or f.w < 3 or f.h < 2.6 or any(i.get("type") in ("window", "door", "gate") for i in spec.get("items") or []) or (by_id[bid].get("z") or 0) > 1 and f.h < 3:
            continue
        items = list(spec.get("items") or [])
        ground = (by_id[bid].get("z") or 0) < .5
        if hall and ground and not gate and f.w > 9 and f.h > 4:
            w, h = min(f.w * .6, 24.0), min(f.h * .8, 9.0)
            items.append({"type": "gate", "rect": [round((f.w - w) / 2, 2), 0, round(w, 2), round(h, 2)], "color": "#9aa3a8", "color2": "#5b6469"})
            gate = True
        elif hall:
            w = f.w - 1.6                       # Lichtband unter dem Dach
            if f.h > 3.5:
                items.append({"type": "window", "rect": [.8, round(f.h - 1.7, 2), round(w, 2), .9], "cols": max(1, int(w // 1.6)), "rows": 1, "color": "#d9dbd8", "color2": "#3a4a54", "frame": .06})
        else:
            items += rows(f)
            if ground and not n:
                items.append({"type": "door", "rect": [round(max(.2, f.w / 2 - .6), 2), 0, 1.2, 2.2], "color": "#6b7378", "color2": "#39444b"})
        if len(items) > len(spec.get("items") or []):
            spec["items"] = items
            n += 1
    return f"Fenster und Tore auf {n} Wänden ergänzt" if n else "Alle Wände zeigen schon Fotos oder Fenster"


def colors(st: "AppState", recipe: dict) -> str:
    ids = [p["id"] for p in recipe.get("photos") or []]
    tones = landmark_sites.palette([st.photos.path(i) for i in ids]) if ids else None
    if not tones:
        return "Aus den Fotos ließen sich keine klaren Farben lesen"
    n = landmark_sites.recolor(recipe, tones)
    return f"Farben der Fotos auf {n} Wänden" if n else "Alle Wände zeigen schon Fotos"


def details(recipe: dict) -> str:
    """Geländer, Dachaufbauten oder Dachüberstand, dazu ein Vordach."""
    b = _main(recipe)
    used = {x["id"] for x in recipe["bodies"]}
    pts = photomodel.footprint(b)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    ln, wd = max(xs) - min(xs), max(ys) - min(ys)
    if any(x.get("name") in ("Dachaufbau", "Vordach") for x in recipe["bodies"]):
        return "Die Details sind schon dran"
    turn = math.radians(-float(b.get("rot") or 0))
    new = []

    def add(name: str, x: float, y: float, z: float, l: float, w: float, h: float, color: str) -> None:
        if len(recipe["bodies"]) + len(new) >= photomodel.MAX_BODIES:
            return
        n = next(i for i in range(1, 999) if f"k{i}" not in used)
        used.add(f"k{n}")
        px, py = b["x"] + x * math.cos(turn) - y * math.sin(turn), b["y"] + x * math.sin(turn) + y * math.cos(turn)
        body = {"id": f"k{n}", "name": name, "shape": "box", "l": round(l, 2), "w": round(w, 2), "h": h, "x": round(px, 2), "y": round(py, 2), "z": round(z, 2), "rot": b.get("rot") or 0,
                "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .1}, "faces": {}}
        new.append(landmark_sites.paint(body, ("farbe", color), ("farbe", color)))

    top, text = (b.get("z") or 0) + b["h"], []
    if (b.get("roof") or {}).get("type", "flat") in ("flat", "none"):
        if not b.get("rail") and min(ln, wd) > 3:
            b["rail"] = {"h": 1.1, "out": 0}
            text.append("Geländer")
        if min(ln, wd) > 8:
            add("Dachaufbau", (min(xs) + max(xs)) / 2 + ln * .18, (min(ys) + max(ys)) / 2, top, min(6, ln * .2), min(4, wd * .25), 2.2, "#a9adad")
            add("Dachaufbau", (min(xs) + max(xs)) / 2 - ln * .2, (min(ys) + max(ys)) / 2 + wd * .12, top, min(3, ln * .12), min(2.4, wd * .2), 1.3, "#8f9699")
            text.append("Dachaufbauten")
    else:
        b["roof"]["over"] = max(.6, b["roof"].get("over") or 0)
        text.append("Dachüberstand")
    if (b.get("z") or 0) < .5 and b["shape"] == "box" and b["h"] > 3.6 and ln > 5:
        add("Vordach", 0, -wd / 2 - .8, 2.6, min(4, ln * .3), 1.6, .2, "#7f878b")
        text.append("Vordach")
    recipe["bodies"] += new
    return ", ".join(text) + " ergänzt" if text else "Hier passen keine weiteren Details"


def outline(st: "AppState", recipe: dict) -> str:
    """Grundriss des größten Baukörpers durch den Umriss aus OpenStreetMap ersetzen."""
    site = recipe.get("site")
    if not site:
        return "Ohne Standort gibt es keinen Umriss aus der Karte"
    b, here = _main(recipe), (float(site["lon"]), float(site["lat"]))
    near = landmark_sites.shapes(landmarks.fetch_osm(here[1], here[0], 200, st.cache_dir))
    h = math.radians(float(site["heading"]))
    c, s = math.cos(h), math.sin(h)
    turn = math.radians(-float(b.get("rot") or 0))
    size, best = abs(photomodel._area(photomodel.footprint(b))), None
    for x in near:
        if not x["closed"] or x["tags"].get("building", "no") == "no":
            continue
        pts = [(px * c - py * s, px * s + py * c) for px, py in to_local(x["pts"][:-1], here)]
        mid = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        area = abs(photomodel._area(pts))
        if (point_in_ring((b["x"], b["y"]), pts) or math.dist(mid, (b["x"], b["y"])) < 6) and .5 < area / size < 2:
            if best is None or abs(area - size) < abs(best[0] - size):
                best = (area, landmark_sites._simple(pts))
    if best is None or len(best[1]) < 3:
        return "Die Karte kennt keinen genaueren Umriss"
    cur = [(b["x"] + x * math.cos(turn) - y * math.sin(turn), b["y"] + x * math.sin(turn) + y * math.cos(turn)) for x, y in photomodel.footprint(b)]
    if len(cur) == len(best[1]) and all(min(math.dist(p, q) for q in cur) < .3 for p in best[1]):
        return "Der Umriss stimmt schon mit der Karte überein"
    if len(best[1]) != len(cur) and any(_has_photo(f) for k, f in b["faces"].items() if k.startswith("w")) and len(best[1]) < 5:
        return "Der Umriss der Karte ist nicht genauer"
    mx, my = sum(p[0] for p in best[1]) / len(best[1]), sum(p[1] for p in best[1]) / len(best[1])
    old = {f.key.split("/")[1]: f for f in photomodel.body_faces(b)}
    wall = next((copy.deepcopy(f.spec) for f in old.values() if f.kind == "wall" and not _has_photo(f.spec) and f.spec), {"mat": "putz", "color": "#cfcbc0"})
    top = copy.deepcopy(b["faces"].get("roof") or {"mat": "pappe", "color": "#6d7072"})
    for k in ("l", "w", "d", "n"):
        b.pop(k, None)
    b.update(shape="poly", rot=0, x=round(mx, 2), y=round(my, 2), pts=[[round(p[0] - mx, 2), round(p[1] - my, 2)] for p in best[1]], faces={})
    if b["roof"]["type"] in ("gable", "arch"):
        b["roof"]["type"] = "flat"
    landmark_sites.paint(b, (wall.get("mat") or "putz", wall.get("color") or "#cfcbc0"), (top.get("mat") or "pappe", top.get("color") or "#6d7072"))
    return f"Umriss der Karte mit {len(best[1])} Ecken. Fotos auf diesen Wänden bitte neu auflegen"


def api_refine(st: "AppState", body: dict) -> dict:
    """{recipe, wants: {height?, roof?, windows?, colors?, details?, outline?}} -> verbesserte Vorlage und was geändert wurde."""
    recipe, wants = photomodel.check(copy.deepcopy(body["recipe"])), body.get("wants") or {}
    for b in recipe["bodies"]:
        b.setdefault("faces", {})
        for k in ("x", "y", "z"):
            b[k] = float(b.get(k) or 0)
    steps: list[tuple[str, Callable[[], str]]] = [
        ("outline", lambda: outline(st, recipe)), ("roof", lambda: roof(recipe, str(wants["roof"]))), ("height", lambda: height(recipe, float(wants["height"]))),
        ("colors", lambda: colors(st, recipe)), ("windows", lambda: openings(recipe)), ("details", lambda: details(recipe))]
    notes = []
    for key, run in steps:
        if wants.get(key):
            try:
                notes.append(run())
            except OSError:
                notes.append("OpenStreetMap antwortet gerade nicht")
    if not notes:
        raise ValueError("Bitte ankreuzen, was besser werden soll.")
    photomodel.build(recipe)
    return {"recipe": recipe, "notes": notes}


ROUTES = {"/api/photo_refine": api_refine}
