"""Auftragsart „Flughafen“ für „Mit Claude“: Claude baut Gebäude und Anlagen eines ganzen Flughafens nach.

Pisten, Rollwege und Lichter bleiben aus den X-Plane-Daten. Ein Objekt ist ein Gebäude. „Übernehmen“ legt je Objekt eine
Vorlage in der eigenen Bibliothek an; die Oberfläche setzt die Gebäude dann in das geöffnete Projekt."""

from __future__ import annotations

import base64
import json
import math
import time
from typing import TYPE_CHECKING

from . import claude_context, claude_tasks, ortho_sources, photo_api, photomodel, userlib
from .geo import centroid, clean_ring, meters_per_degree, oriented_dims, point_in_ring, to_local
from .layout import parse_layout
from .models import place_ring
from .project import CATEGORY_LABELS, Project, ProjectBuilding, load_project
from .replace import covered

if TYPE_CHECKING:
    from .server import AppState

WISH = "Baue den ganzen Flughafen nach, Terminal und Tower möglichst genau."
FAR_M = 3000.0              # weiter weg vom Platz liegt kein Gebäude des Flughafens
TAXI_HALF_M = 4.0           # Rollwege sind in den Daten Mittellinien ohne Breite
OVERHEAD_M = 6.0            # was höher beginnt (Brücken, Vordächer), steht nicht auf der Fläche
MAX_LISTED = 300            # Gebäude mit allen Angaben im Auftrag
MAX_RING = 40
MAX_TAXI_POINTS, MAX_APRONS, MAX_APRON_POINTS = 1500, 60, 24
CLOSE_UPS = 4               # Luftbilder der größten Gebäude
UNSURE = "Lage nicht bestätigt"
_word = claude_context._word


# ------------------------------------------------------------------ Stand des Flughafens

def _project(st: "AppState", icao: str) -> Project:
    """Der Stand, den die Oberfläche zuletzt geschickt hat, sonst der gespeicherte."""
    data = (getattr(st, "claude_airport_open", None) or {}).get(icao)
    project = Project.from_json(data) if data else load_project(icao)
    if project is None:
        raise ValueError("Bitte zuerst den Flughafen öffnen.")
    return project


def _icao(ref: dict) -> str:
    icao = str(ref.get("icao") or "").strip().upper()
    if not icao:
        raise ValueError("Bitte zuerst einen Flughafen öffnen.")
    return icao


def _frame(b: ProjectBuilding) -> dict | None:
    """Nullpunkt, Kurs und Umriss eines Gebäudes, so wie Claude sein Modell anlegen soll."""
    ring = clean_ring([tuple(p) for p in b.ring])
    if len(ring) < 3:
        return None
    heading = (oriented_dims(ring)[2] - 90) % 360           # Längsachse entlang x, vorne eher nach Süden
    if 90 < heading < 270:
        heading = (heading + 180) % 360
    at = centroid(ring)
    pts = claude_context._local(ring, {"lon": at[0], "lat": at[1], "heading": heading})
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    lon, lat = place_ring([(mx, my)], at, heading)[0]
    return {"b": b, "ring": ring, "lon": lon, "lat": lat, "heading": heading, "l": max(xs) - min(xs), "w": max(ys) - min(ys),
            "pts": [(x - mx, y - my) for x, y in pts]}


def _frames(project: Project) -> list[dict]:
    """Gebäude, die gebaut werden, die größten zuerst."""
    out = [f for b in project.buildings if not b.excluded and (f := _frame(b))]
    return sorted(out, key=lambda f: -f["l"] * f["w"])


def _label(b: ProjectBuilding) -> str:
    return _word(b.name, 80) or CATEGORY_LABELS.get(b.category, "Gebäude")


# ------------------------------------------------------------------ Text

def _xy(pts: list, origin: tuple[float, float]) -> list[str]:
    return [f"{x:.0f},{y:.0f}" for x, y in to_local(pts, origin)]


def _thin(pts: list, limit: int) -> list:
    """Höchstens limit Punkte, gleichmäßig über den Umriss verteilt."""
    return pts if len(pts) <= limit else [pts[i * len(pts) // limit] for i in range(limit)]


def _surfaces(layout: dict) -> str:
    lat, lon = layout["center"]
    origin = (lon, lat)
    kx, ky = meters_per_degree(lat)
    feats = layout["features"]["features"]
    out = [f"Bezugspunkt: lat {lat:.6f}, lon {lon:.6f}. Die Flächen stehen in Metern als x,y ab diesem Punkt (x nach Osten, y nach Norden). "
           f"Ein Grad Breite sind {ky:.0f} m, ein Grad Länge sind hier {kx:.0f} m. Auf Pisten und Rollwegen darf kein Gebäude stehen."]
    for r in layout["runways"]:
        ends = _xy([(e["lon"], e["lat"]) for e in r["ends"]], origin)
        out.append(f"- Piste {_word(r['name'], 20)}: {r['width']:.0f} m breit, von {ends[0]} bis {ends[1]}")
    taxi: dict[str, list[str]] = {}
    used = left = 0
    for f in feats:
        if f["properties"]["kind"] != "taxi_edge" or f["properties"].get("runway"):
            continue
        if used >= MAX_TAXI_POINTS:
            left += 1
            continue
        used += 2
        taxi.setdefault(_word(f["properties"].get("name"), 20) or "ohne Namen", []).append(">".join(_xy(f["geometry"]["coordinates"], origin)))
    out += [f"- Rollweg {name}: {'; '.join(parts)}" for name, parts in taxi.items()]
    if left:
        out.append(f"- {left} weitere Rollwegstücke sind nicht genannt. Das Programm prüft sie trotzdem.")
    aprons = [f for f in feats if f["properties"]["kind"] == "pavement" and f["geometry"]["coordinates"]]
    aprons.sort(key=lambda f: -len(f["geometry"]["coordinates"][0]))
    for f in aprons[:MAX_APRONS]:
        ring = _xy(_thin(f["geometry"]["coordinates"][0], MAX_APRON_POINTS), origin)
        out.append(f"- Befestigte Fläche {_word(f['properties'].get('name'), 40) or 'ohne Namen'}: {' '.join(ring)}")
    if len(aprons) > MAX_APRONS:
        out.append(f"- {len(aprons) - MAX_APRONS} weitere befestigte Flächen sind nicht genannt.")
    return "\n".join(out)


def _buildings(frames: list[dict]) -> str:
    out = []
    for no, f in enumerate(frames[:MAX_LISTED], 1):
        b = f["b"]
        ring = "; ".join(f"{x:.1f},{y:.1f}" for x, y in _thin(f["pts"], MAX_RING))
        source = claude_context.HEIGHTS.get(b.height_source, "Herkunft nicht bekannt")
        out.append(f"- Nr. {no}, id {b.id}, „{_label(b)}“, {CATEGORY_LABELS.get(b.category, b.category)}: lon {f['lon']:.7f}, lat {f['lat']:.7f}, "
                   f"heading {f['heading']:.1f}, {f['l']:.1f} × {f['w']:.1f} m, Höhe {b.height_m:.1f} m ({source})"
                   f"{', Dach: ' + _word(b.roof, 30) if b.roof else ''}{', hat schon ein fertiges Modell' if b.obj else ''}. Umriss x,y: {ring}")
    if len(frames) > MAX_LISTED:
        out.append(f"- {len(frames) - MAX_LISTED} kleinere Gebäude sind nicht genannt. Sie bleiben, wie sie sind.")
    return "\n".join(out) or "- In der Karte steht an diesem Flughafen kein Gebäude."


# ------------------------------------------------------------------ Luftbild und Fotos

def _sources(st: "AppState") -> dict:
    return {"ortho_sources": st.settings.get("ortho_sources") or {}}     # nur die offenen Quellen, nie die aus der Anbieterdatei


def _has_aerial(st: "AppState", lat: float, lon: float) -> bool:
    return any(p.covers(lat, lon, lat, lon) for s in ortho_sources.allowed(_sources(st)) for p in (s.parts or (s,)))


def _aerial_job(st: "AppState", lat: float, lon: float, side: float) -> dict:
    on = _sources(st)
    key = (str(st.cache_dir), "platz", round(lat, 5), round(lon, 5), round(side), str(sorted(on["ortho_sources"].items())))
    return claude_context._start(key, lambda: claude_context._aerial(st, on, lat, lon, side))


def _marked(a: dict, rings: list[tuple[str, list]], title: str):
    """Luftbild mit roten Umrissen, ihren Nummern, Überschrift und Maßstab."""
    from PIL import ImageDraw
    im = a["im"].convert("RGB")
    d, k = ImageDraw.Draw(im), im.width / a["side"]
    for text, ring in rings:
        px = [(im.width / 2 + x * k, im.height / 2 - y * k) for x, y in to_local(ring, (a["lon"], a["lat"]))]
        d.line([*px, px[0]], fill=(255, 40, 40), width=2)
        if text:
            d.text(centroid(px), text, fill=(255, 255, 0), font_size=13, anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
    bar = next((n for n in (500, 200, 100, 50) if n * k <= im.width / 3), 20)
    d.rectangle((0, 0, im.width, 24), fill=(0, 0, 0))
    d.text((8, 4), f"{title} (Norden oben)", fill=(255, 255, 255), font_size=14)
    d.rectangle((8, im.height - 34, 24 + max(bar * k, 60), im.height - 6), fill=(0, 0, 0))
    d.line((16, im.height - 14, 16 + bar * k, im.height - 14), fill=(255, 255, 255), width=4)
    d.text((16, im.height - 32), f"{bar} m", fill=(255, 255, 255), font_size=14)
    return im


def _own_photos(icao: str) -> list[tuple[dict, dict, list[dict]]]:
    """(Eintrag, Vorlage, Fotos) der Gebäude aus Fotos, die schon an diesem Flughafen stehen."""
    out, room = [], claude_context.MAX_PHOTOS
    for it in userlib.items():
        if room <= 0:
            break
        if not it.get("photo") or (it.get("site") or {}).get("icao") != icao:
            continue
        folder = userlib.item_dir(it["id"])
        try:
            recipe = json.loads((folder / userlib.RECIPE).read_text(encoding="utf-8"))
            photos = [p for p in recipe.get("photos") or [] if isinstance(p, dict) and (folder / f"foto_{p.get('id')}.jpg").is_file()][:room]
        except (OSError, ValueError, AttributeError):
            continue
        if photos:
            room -= len(photos)
            out.append((it, recipe, photos))
    return out


# ------------------------------------------------------------------ Geometrie (alles in Metern)

def _cross(a, b, c, d) -> bool:
    def side(p, q, r) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def _edges(ring: list) -> list:
    return list(zip(ring, ring[1:] + ring[:1]))


def _overlap(p: list, q: list) -> bool:
    return (any(point_in_ring(v, q) for v in p) or any(point_in_ring(v, p) for v in q)
            or any(_cross(a, b, c, d) for a, b in _edges(p) for c, d in _edges(q)))


def _off(p, a, b) -> float:
    """Abstand eines Punkts zu einer Strecke."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _near(ring: list, a, b, away: float) -> bool:
    return (point_in_ring(a, ring) or point_in_ring(b, ring) or any(_cross(a, b, c, d) for c, d in _edges(ring))
            or any(_off(v, a, b) < away for v in ring) or any(_off(v, c, d) < away for c, d in _edges(ring) for v in (a, b)))


def _apart(p: list, q: list, away: float = 0.0) -> bool:
    """Schnelle Vorprüfung: Die umschließenden Rechtecke liegen weiter als away auseinander."""
    for i in (0, 1):
        a, b = [v[i] for v in p], [v[i] for v in q]
        if min(a) - max(b) > away or min(b) - max(a) > away:
            return True
    return False


def _shrunk(ring: list, by: float = 0.5) -> list:
    """Etwas kleiner, damit Wand an Wand nicht als Überschneidung zählt."""
    cx, cy = centroid(ring)
    out = []
    for x, y in ring:
        far = math.hypot(x - cx, y - cy)
        k = max(0.0, far - by) / far if far else 0.0
        out.append((cx + (x - cx) * k, cy + (y - cy) * k))
    return out


def _footprints(recipe: dict, lon: float, lat: float, heading: float) -> list[list]:
    """Grundrisse der Baukörper am Boden auf der Karte."""
    out = []
    for b in recipe["bodies"]:
        if b.get("hidden") or float(b.get("z") or 0) >= OVERHEAD_M:
            continue
        t = math.radians(float(b.get("rot") or 0))
        ring = [(x * math.cos(t) + y * math.sin(t) + float(b.get("x") or 0), y * math.cos(t) - x * math.sin(t) + float(b.get("y") or 0))
                for x, y in photomodel.footprint(b)]
        out.append(place_ring(ring, (lon, lat), heading))
    return out


def _on_surface(layout: dict, rings: list[list], origin: tuple[float, float]) -> str:
    """Name der Piste oder des Rollwegs, auf dem das Gebäude stünde, sonst leer."""
    local = [to_local(r, origin) for r in rings]
    for f in layout["features"]["features"]:
        p = f["properties"]
        if p["kind"] == "runway":
            area = to_local(f["geometry"]["coordinates"][0], origin)
            if area[0] == area[-1]:
                area = area[:-1]
            if any(not _apart(r, area) and _overlap(r, area) for r in local):
                return f"der Piste {_word(p.get('name'), 20)}"
        elif p["kind"] == "taxi_edge":
            a, b = to_local(f["geometry"]["coordinates"], origin)
            if any(not _apart(r, [a, b], TAXI_HALF_M) and _near(r, a, b, TAXI_HALF_M) for r in local):
                what = "der Piste" if p.get("runway") else "dem Rollweg"
                return f"{what} {_word(p.get('name'), 20) or 'ohne Namen'}"
    return ""


def _number(data: dict, key: str) -> float:
    v = data.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{key} muss eine Zahl sein.")
    return float(v)


# ------------------------------------------------------------------ Art des Auftrags

class Airport(claude_tasks.Kind):
    key, item, items, builds = "airport", "Gebäude", "Gebäude", True
    rules = """Baue die Gebäude und Anlagen des Flughafens als 3D-Modelle, ein Objekt je Gebäude. Pisten, Rollwege, Vorfelder und Lichter
kommen aus X-Plane und gehören nicht dazu. Terminal und Tower zuerst und am genauesten.
So liegt ein Objekt in der Welt: lon und lat sind der Ort, an dem der Nullpunkt deines Modells steht. heading ist der Kurs in Grad,
in den die Rückseite (+y) zeigt. Bei heading 0 zeigt +x nach Osten und +y nach Norden, ein größerer heading dreht im Uhrzeigersinn.
Zu jedem Gebäude der Karte stehen lon, lat, heading und sein Umriss x,y genau in diesem System: Übernimm die drei Werte unverändert,
dann kannst du den Umriss direkt in Baukörper umsetzen.
replaces nennt die ids der Gebäude der Karte, die dein Objekt ersetzt. Ein Gebäude, das es in der Karte nicht gibt, hat eine leere
Liste. Liefere es nur, wenn ein Bild oder eine sichere Kenntnis es belegt."""

    def context(self, st: "AppState", ref: dict) -> dict:
        icao = _icao(ref)
        ap, project = st.airport(icao), _project(st, icao)
        layout, frames = parse_layout(ap), _frames(project)
        photos = sum(len(p) for _, _, p in _own_photos(icao))
        parts = [{"key": "flaechen", "label": "Pisten, Rollwege, Vorfelder", "text": _surfaces(layout)},
                 {"key": "gebaeude", "label": f"{len(frames)} Gebäude mit Umriss und Höhe",
                  "text": f"Flughafen {icao} {_word(ap.name, 80)}\n{_buildings(frames)}"}]
        aerial = _has_aerial(st, *layout["center"])
        if aerial or photos:
            shown = " und ".join(filter(None, ["Luftbild" if aerial else "", f"{photos} Foto{'s' if photos != 1 else ''}" if photos else ""]))
            parts.append({"key": "images", "label": shown, "text": ""})
        return {"title": f"Flughafen {icao} bauen", "wish": WISH, "parts": parts,
                "total": min(len(frames), MAX_LISTED) or None}

    def images(self, st: "AppState", ref: dict, budget: int) -> list[dict]:
        icao = _icao(ref)
        if budget <= 0:
            return []
        lat, lon = st.airport(icao).reference_point()
        frames = _frames(_project(st, icao))
        photos = _own_photos(icao)
        jobs: list[tuple[str, list, dict]] = []
        if _has_aerial(st, lat, lon):
            side, mid = 2000.0, (lon, lat)
            if frames:
                pts = [p for f in frames[:MAX_LISTED] for p in f["ring"]]
                mid = ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)
                local = to_local(pts, mid)
                side = max(300.0, min(4000.0, 2 * max(max(abs(x), abs(y)) for x, y in local) + 100))
            rings = [(str(no), f["ring"]) for no, f in enumerate(frames[:MAX_LISTED], 1)]
            jobs.append((f"Übersicht {icao}, Nummern wie in der Gebäudeliste", rings, _aerial_job(st, mid[1], mid[0], side)))
            for no, f in enumerate(frames[:CLOSE_UPS], 1):
                close = max(60.0, min(400.0, math.hypot(f["l"], f["w"]) + 40))
                jobs.append((f"Nr. {no} „{_label(f['b'])}“", [("", f["ring"])], _aerial_job(st, f["lat"], f["lon"], close)))
        claude_context._wait([j for _, _, j in jobs])
        ready = [(t, r, j["value"]) for t, r, j in jobs if j["done"].is_set() and j["value"]]
        out: list[tuple[str, bytes]] = []
        aerial_room = budget * (6 if photos else 10) // 10 if ready else 0
        for i, (title, rings, a) in enumerate(ready):
            share = aerial_room // 2 if i == 0 else aerial_room // 2 // max(1, len(ready) - 1)
            out.append((f"Luftbild: {title}, {a['side']:.0f} × {a['side']:.0f} m. Quelle: {a['credit']}",
                        claude_context._jpg(_marked(a, rings, title), share)))
        count = sum(len(p) for _, _, p in photos)
        for it, recipe, listed in photos:
            folder = userlib.item_dir(it["id"])
            try:
                for p in listed:
                    st.photos.adopt(folder / f"foto_{p['id']}.jpg", str(p["id"]))
                got = claude_context._photos(st, {**recipe, "photos": listed}, None, [], (budget - aerial_room) * len(listed) // count)
            except (OSError, ValueError, KeyError, TypeError):
                continue                            # eine kaputte Vorlage darf den Auftrag nicht aufhalten
            out += [(f"„{_word(it.get('name'), 80)}“, {caption}", data) for caption, data in got]
        return [{"caption": c, "type": "image/jpeg", "data": base64.b64encode(d).decode("ascii")} for c, d in out]

    def schema(self) -> dict:
        number, text = {"type": "number"}, {"type": "string"}
        return claude_tasks.obj({"name": text, "category": {"type": "string", "enum": list(CATEGORY_LABELS)}, "lon": number, "lat": number,
                                 "heading": number, "bodies": {"type": "array", "items": claude_tasks.BODY},
                                 "replaces": {"type": "array", "items": text}})

    def check(self, st: "AppState", ref: dict, data: dict) -> tuple[dict, list[str]]:
        icao = _icao(ref)
        lon, lat, heading = _number(data, "lon"), _number(data, "lat"), _number(data, "heading") % 360
        if abs(lat) > 80 or abs(lon) > 180:
            raise ValueError("lon und lat liegen außerhalb der Erde.")
        ap, project = st.airport(icao), _project(st, icao)
        around = to_local([(o, a) for a, o in ap.coordinates()], (lon, lat))
        away = min((math.hypot(x, y) for x, y in around), default=math.inf)
        if away > FAR_M:
            raise ValueError(f"Das Gebäude liegt {away / 1000:.1f} km vom Flughafen {icao} entfernt. Erlaubt sind 3 km.".replace(".", ",", 1))
        category = data.get("category") if data.get("category") in CATEGORY_LABELS else "generic"
        recipe, notes = claude_tasks.recipe_of(data["name"], category, data.get("bodies"))
        rings = _footprints(recipe, lon, lat, heading)
        if area := _on_surface(parse_layout(ap), rings, (lon, lat)):
            raise ValueError(f"Das Gebäude stünde auf {area}. Bitte Lage oder Größe ändern.")
        asked = data.get("replaces") or []
        if not isinstance(asked, list):
            raise ValueError("replaces muss eine Liste von ids sein.")
        have = {b.id: b for b in project.buildings}
        replaces = list(dict.fromkeys(i for i in asked if isinstance(i, str) and i in have))
        if unknown := [_word(i, 40) for i in asked if not (isinstance(i, str) and i in have)]:
            notes.append(f"Unbekannte Gebäude in replaces weggelassen: {', '.join(unknown[:8])}.")
        recipe["site"] = {"icao": icao, "lon": lon, "lat": lat, "heading": heading}
        recipe["replaces"] = replaces
        # Was das Einsetzen von selbst mit abdeckt, ist keine Überschneidung
        x0, x1, y0, y1, _ = photomodel.bounds(photomodel.build(recipe))
        box = place_ring([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], (lon, lat), heading)
        taken = set(replaces) | set(covered(project.to_json(), {"id": "", "ring": box}))
        local = [_shrunk(to_local(r, (lon, lat))) for r in rings]
        hits = []
        for b in project.buildings:
            if b.excluded or len(b.ring) < 3:
                continue
            other = _shrunk(to_local([tuple(p) for p in b.ring], (lon, lat)))
            if any(not _apart(r, other) and _overlap(r, other) for r in local):
                if b.id not in taken:
                    hits.append(_label(b))
                taken.add(b.id)
        if hits:
            notes.append(f"Überschneidet sich mit {', '.join(f'„{n}“' for n in hits[:5])}, das nicht ersetzt wird.")
        clean = {"name": data["name"], "lon": lon, "lat": lat, "heading": heading, "replaces": replaces, "recipe": recipe}
        if not taken:
            clean["_flag"] = UNSURE         # an dieser Stelle kennt die Karte kein Gebäude
        return clean, notes

    def recipe(self, st: "AppState", ref: dict, data: dict) -> dict | None:
        return data["recipe"]

    def brief(self, data: dict) -> dict:
        return {"lon": data["lon"], "lat": data["lat"]}

    def apply(self, st: "AppState", ref: dict, objs: list[dict]) -> dict:
        items: list[dict] = []
        for o in objs:
            try:
                saved = photo_api.api_photo_save(st, {"recipe": o["recipe"]})
            except Exception as ex:  # noqa: BLE001        nichts Halbes in der Bibliothek, egal woran es liegt
                _delete(st, [i["id"] for i in items])
                raise ValueError(f"„{o['name']}“ ließ sich nicht bauen: {ex} Es wurde nichts übernommen.") from ex
            items.append({"id": saved["item"]["id"], "name": o["name"], "replaces": o["replaces"]})
        _made(st).update(i["id"] for i in items)
        return {"icao": _icao(ref), "items": items}


# ------------------------------------------------------------------ Endpunkte für den Reiter

def _made(st: "AppState") -> set[str]:
    """Bibliothekseinträge, die ein Auftrag in diesem Lauf angelegt hat. Nur sie werden wieder gelöscht."""
    if getattr(st, "claude_airport_made", None) is None:
        st.claude_airport_made = set()
    return st.claude_airport_made


def _delete(st: "AppState", ids: list[str]) -> None:
    for iid in ids:
        try:
            userlib.delete(iid)
        except (OSError, ValueError) as ex:         # Windows: eine Datei ist noch offen. Der Eintrag bleibt dann liegen.
            st.log(f"Ein Eintrag der Bibliothek ließ sich nicht löschen: {ex}")
    if ids:
        userlib.register(st.library())


def api_state(st: "AppState", body: dict) -> dict:
    """Stand des geöffneten Flughafens, auch ungespeichert. Daraus entstehen Auftrag und Prüfung."""
    project = Project.from_json(body["project"])
    if getattr(st, "claude_airport_open", None) is None:
        st.claude_airport_open = {}
    st.claude_airport_open[project.icao.upper()] = project.to_json()
    return {}


def api_place(st: "AppState", body: dict) -> dict:
    """Die neuen Gebäude in das geöffnete Projekt einpassen, jedes wie beim Einsetzen eines einzelnen. Alle oder keines."""
    items = body["items"]
    work = Project.from_json(body["project"]).to_json()
    before = {b["id"] for b in work["buildings"] if b.get("excluded")}
    added, excluded = [], []
    try:
        for i, item in enumerate(items):
            d = photo_api.api_photo_place(st, {"project": work, "id": item["id"], "replaces": item.get("replaces") or []})
            new = d["building"]
            new["id"] = f"manual:{time.time_ns()}{i:03d}"       # unter Windows zählt die Uhr nur grob weiter
            for b in work["buildings"]:
                if b["id"] in d["exclude"]:
                    b["excluded"] = True
            excluded += [x for x in d["exclude"] if x not in before and x not in excluded]
            work["buildings"].append(new)
            added.append(new)
    except Exception:
        _delete(st, [str(i.get("id")) for i in items if str(i.get("id")) in _made(st)])
        raise
    return {"add": added, "exclude": excluded}


def api_drop(st: "AppState", body: dict) -> dict:
    """Nach „Rückgängig“: neue Einträge wieder aus der Bibliothek nehmen, die kein Projekt mehr braucht."""
    project = Project.from_json(body["project"])
    saved = load_project(project.icao)
    used = {userlib.ref_id(b.obj) for p in (project, saved) if p for b in p.buildings}
    gone = [str(i) for i in body.get("ids") or [] if str(i) in _made(st) and str(i) not in used]
    _delete(st, gone)
    return {"deleted": gone}


ROUTES = {"/api/claude_airport_state": api_state, "/api/claude_airport_place": api_place, "/api/claude_airport_drop": api_drop}

claude_tasks.register(Airport())
