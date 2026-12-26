"""„Mit Claude“ im Reiter „Landmarken“: Funde und Karte an Claude geben, gelieferte Orte prüfen und als Landmarken erzeugen."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import re
import secrets
import time
from typing import TYPE_CHECKING

from PIL import Image, ImageOps

from . import claude_api, claude_tasks, landmark_groups, landmark_scan, landmark_sites, landmarks, landmarks_api, photo_search
from .geo import distance_m, to_local

if TYPE_CHECKING:
    from .server import AppState

NEAR_M = 150                    # so nah muss ein passendes Bauwerk der Karte liegen
UNSURE = "Lage nicht bestätigt"
DOWN = "Der Kartendienst antwortet nicht, die Lage ist nicht geprüft."
DOWN_S = 60                     # so lange wird ein ausgefallener Dienst nicht für jedes Objekt neu gefragt
MAX_TEMPLATE = 8000             # Zeichen je Vorlage, damit der Auftrag kopierbar bleibt
MAX_PHOTOS = 12
CATS = landmark_scan.CATS
# Was in der Karte als passendes Bauwerk einer Kategorie zählt
MARKS = {
    "lock": ("[lock=yes]", '[waterway~"^(lock|lock_gate)$"]'),
    "sights": ('[man_made~"^(tower|communications_tower|chimney|cooling_tower|lighthouse|windmill|water_tower|mast|bridge|obelisk)$"]',
               "[historic]", "[tourism=attraction]", "[building][name]", "[building][wikidata]"),
    "stadium": ("[leisure=stadium]", "[building=stadium]"),
    "industry": ("[landuse=industrial]", "[man_made=works]", "[power=plant]", '[man_made~"^(chimney|cooling_tower|storage_tank|silo|gasometer)$"]'),
    "harbour": ("[landuse=harbour]", "[industrial=port]", "[leisure=marina]", '[man_made~"^(pier|crane)$"]', "[landuse=industrial]"),
    "attraction": ("[historic]", '[tourism~"^(attraction|museum)$"]', '[building~"^(castle|palace)$"]', "[man_made=tower]"),
    "church": ('[building~"^(church|cathedral|chapel)$"]', "[amenity=place_of_worship]"),
    "heliport": ('[aeroway~"^(helipad|heliport)$"]',),
}
AREAS = ("stadium", "industry", "harbour")      # große Gelände: Ein Punkt mitten darin liegt weit vom Umriss

RULES = f"""So lieferst du Landmarken:
- cat ist eine Kategorie: {", ".join(f"{k} ({v})" for k, v in CATS.items())}.
- lat und lon nennen die Mitte des Bauwerks und stammen aus den Angaben oder aus der Kartensuche. Rate keine Koordinaten.
- osm ist die OpenStreetMap-Kennung wie „way/123“, sonst leer. height ist die Höhe in Metern, 0 wenn unbekannt.
- group ist leer. Gehören mehrere Landmarken zusammen, zum Beispiel alle Schleusen eines Kanals, bekommen alle denselben Gruppennamen.
- bodies = null heißt: Das Programm baut die Landmarke selbst aus der Karte. Nur wenn du sie genauer bauen kannst, lieferst du
  Baukörper. Dann ist der Nullpunkt der Punkt lat/lon am Boden, x zeigt nach Osten und y nach Norden.
- Nach Gewässern, Orten und Bauwerken suchst du mit karte_suchen, falls du das Werkzeug hast. Suche nur den Namen, zum Beispiel
  „Wesel-Datteln-Kanal“. Ohne Werkzeug nimmst du die Funde aus den Angaben und sagst, was dort fehlt."""


def clean(text: object, limit: int = 80) -> str:
    """Namen aus der Karte: eine Zeile, begrenzt."""
    return " ".join(str(text or "").split())[:limit]


def number(value: object, lo: float, hi: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError(f"{what} fehlt oder ist unmöglich.")
    return float(value)


def bbox_of(ref: dict) -> tuple[float, float, float, float] | None:
    try:
        s, w, n, e = (float(v) for v in ref.get("bbox") or ())
    except (TypeError, ValueError):
        return None
    return (s, w, n, e) if -85 <= s < n <= 85 and -180 <= w < e <= 180 else None


# ------------------------------------------------------------------ Kartensuche

def _down(st: "AppState") -> bool:
    return time.monotonic() - getattr(st, "claude_map_down", -1e9) < DOWN_S


def _ask(st: "AppState", query: str, timeout: float) -> dict:
    """Overpass wie beim Untersuchen: mehrere Server, Antworten zwei Wochen gemerkt."""
    if _down(st):
        raise ValueError(DOWN)
    try:
        return landmark_scan._cached(st.cache_dir, query, getattr(st, "log", None) or (lambda _: None), timeout)
    except (ValueError, OSError):
        st.claude_map_down = time.monotonic()
        raise ValueError("OpenStreetMap antwortet gerade nicht.") from None


def _seen(st: "AppState") -> list[tuple[str, float, float]]:
    if getattr(st, "claude_seen", None) is None:
        st.claude_seen = []
    return st.claude_seen


def _query(text: str, box: tuple | None) -> str:
    exact = " ".join(re.sub(r'["\\\x00-\x1f]', " ", text).split())[:80]     # nichts, was die Abfrage verlassen kann
    loose = re.sub(r"[^\w '-]", ".", exact)                                 # keine Zeichen mit Bedeutung im Suchmuster
    around = ""
    if box and landmark_scan.span_km(box) <= 200:
        s, w, n, e = box
        around = f'nwr["name"~"{loose}",i]({s:.3f},{w:.3f},{n:.3f},{e:.3f});out tags center 40;'
    return (f'[out:json][timeout:50];(relation[waterway]["name"="{exact}"];way[waterway]["name"="{exact}"];)->.w;(.w;way(r.w);)->.all;'
            ".all out tags center 600;way(around.all:120)[lock=yes];out tags bb 300;"
            '(way(around.all:120)[waterway~"^(weir|dam)$"];way(around.all:150)[man_made~"^(pumping_station|bridge|water_tower|tower)$"];);'
            f'out tags center 80;nwr["name"="{exact}"];out tags center 20;{around}')


def _at(x: dict) -> tuple[float, float] | None:
    p = x.get("center") or x
    if "lat" not in p and (b := x.get("bounds")):
        p = {"lat": (b["minlat"] + b["maxlat"]) / 2, "lon": (b["minlon"] + b["maxlon"]) / 2}
    return (p["lat"], p["lon"]) if "lat" in p and "lon" in p else None


def _line(x: dict, at: tuple[float, float]) -> str:
    t = x.get("tags") or {}
    what = next((f"{k}={clean(t[k], 30)}" for k in ("waterway", "man_made", "building", "historic", "tourism", "leisure", "landuse",
                                                    "aeroway", "place", "natural") if t.get(k)), "")
    return f"- {clean(t.get('name')) or 'ohne Namen'} | {at[0]:.5f}, {at[1]:.5f} | {x.get('type')}/{x.get('id')}" + (f" | {what}" if what else "")


def search_map(st: "AppState", ref: dict, text: str) -> str:
    """Benannte Gewässer, Orte und Bauwerke. Zu einem Gewässer kommen Verlauf, Schleusen und Bauwerke am Ufer."""
    data = _ask(st, _query(text, bbox_of(ref)), 50).get("elements", [])
    course = [p for x in data if (x.get("tags") or {}).get("waterway") and "bounds" not in x and (p := _at(x))]
    locks = landmark_scan._sites([x for x in data if x.get("bounds")], {"lock"})
    out, have = [], set()
    if course:
        line = sorted(set(course), key=lambda p: p[1])
        step = max(1, math.ceil(len(line) / 40))
        out.append("Verlauf des Gewässers, Punkte von West nach Ost: " + "; ".join(f"{a:.4f},{b:.4f}" for a, b in line[::step]))
    if locks:
        locks.sort(key=lambda e: e["lon"])
        _seen(st).extend(("lock", e["lat"], e["lon"]) for e in locks)
        out.append(f"Schleusen am Gewässer ({len(locks)}), von West nach Ost:\n" + "\n".join(
            f"- {clean(e['name'])} | {e['lat']:.5f}, {e['lon']:.5f} | {e['osm']} | {e['chambers']} Kammer(n), {e['size']} m lang" for e in locks))
    lines = []
    for x in data:
        key, at = (x.get("type"), x.get("id")), _at(x)
        t = x.get("tags") or {}
        if at is None or key in have or "bounds" in x or t.get("lock") == "yes" or (x.get("type") == "way" and t.get("waterway") in ("canal", "river", "stream")):
            continue
        have.add(key)
        lines.append(_line(x, at))
    if lines:
        out.append("Weitere Treffer und Bauwerke:\n" + "\n".join(lines[:80]))
        if len(lines) > 80:
            out.append(f"{len(lines) - 80} weitere Treffer sind nicht aufgeführt. Suche genauer.")
    return "\n\n".join(out) or "Nichts gefunden. Suche nur den genauen Namen, so wie er in der Karte steht."


def confirmed(st: "AppState", cat: str, lat: float, lon: float) -> bool | None:
    """Steht im Umkreis von 150 m ein passendes Bauwerk in der Karte? None: nicht prüfbar."""
    here = (lon, lat)
    known = [*_seen(st), *((e.get("cat") or "sights", e["lat"], e["lon"]) for e in (getattr(st, "scan", None) or {}).values())]
    if any(c == cat and distance_m((b, a), here) <= NEAR_M for c, a, b in known):
        return True
    spot = f"{lat:.5f},{lon:.5f}"
    parts = "".join(f"nwr{m}(around:{NEAR_M},{spot});" for m in MARKS[cat])
    inside = f"is_in({spot})->.i;" if cat in AREAS else ""
    if cat in AREAS:
        parts += "".join(f"wr{m}(pivot.i);" for m in MARKS[cat])
    try:
        return bool(_ask(st, f"[out:json][timeout:20];{inside}({parts});out ids 1;", 20).get("elements"))
    except ValueError:
        return None


# ------------------------------------------------------------------ Angaben für den Auftrag

def _finds(st: "AppState", ref: dict) -> list[dict]:
    """Gewählte Funde, sonst alle Funde im Rahmen."""
    if ref.get("ids"):
        out = []
        for i in ref["ids"]:
            try:
                out.append(landmarks_api._find(st, str(i)))
            except (ValueError, OSError) as ex:
                st.log(f"Ausgelassen: {ex}")
        return out
    box = bbox_of(ref)
    return [e for e in (getattr(st, "scan", None) or {}).values()
            if box is None or box[0] <= e["lat"] <= box[2] and box[1] <= e["lon"] <= box[3]]


def _fact(e: dict) -> str:
    h = f", Höhe {e['height']} m{' (geschätzt)' if e.get('estimated') else ''}" if e.get("height") else ""
    return f"- {clean(e.get('name'))} | cat {e.get('cat') or 'sights'} | {e['lat']:.6f}, {e['lon']:.6f} | {e.get('osm') or 'ohne Kennung'}{h}"


def _outline(st: "AppState", e: dict) -> str:
    """Umrisse um den Fund in Metern (x Osten, y Norden), die größten zuerst."""
    radius = min(landmark_sites.RADIUS.get(e.get("kind"), 130.0), max(130.0, float(e.get("reach") or 0) + 40))
    found = landmark_sites._near(e, st.cache_dir, radius)
    found.sort(key=lambda s: -landmark_sites._area(s["pts"]))
    out = []
    for s in found[:8]:
        t = s["tags"]
        kind = next((f"{k}={clean(t[k], 30)}" for k in ("lock", "waterway", "building", "man_made", "leisure", "landuse", "aeroway") if t.get(k)), "Fläche")
        pts = to_local(s["pts"], (e["lon"], e["lat"]))
        step = max(1, math.ceil(len(pts) / 24))
        out.append(f"  {kind}: " + " ".join(f"{x:.0f},{y:.0f}" for x, y in pts[::step]))
    return "\n".join(out)


def _template(st: "AppState", e: dict) -> str:
    recipe, _ = landmark_sites.design(e, st.cache_dir)
    text = claude_api.compact_recipe(recipe)
    return text if len(text) <= MAX_TEMPLATE else "zu groß für den Auftrag, bitte bodies = null oder selbst bauen"


def _details(st: "AppState", finds: list[dict]) -> str:
    out, used = [], 0
    for n, e in enumerate(finds):
        block = [f"{clean(e.get('name'))}:"]
        for label, make in (("Umrisse", _outline), ("Lokale Vorlage", _template)):
            try:
                text = make(st, e)
            except (ValueError, OSError, KeyError) as ex:
                text = f"nicht verfügbar ({ex})"
            block.append(f" {label}:\n{text}")
        text = "\n".join(block)
        used += len(text)
        if used > claude_tasks.MAX_PROMPT // 2:
            out.append(f"Für {len(finds) - n} weitere Funde fehlen Umrisse und Vorlage, der Auftrag wäre sonst zu groß.")
            break
        out.append(text)
    return "\n\n".join(out)


def _photo_ids(ref: dict) -> list[tuple[str, str]]:
    """(Fund, Foto), höchstens zwei je gewähltem Fund."""
    chosen = ref.get("photos") if isinstance(ref.get("photos"), dict) else {}
    return [(str(i), str(p)) for i in ref.get("ids") or [] for p in (chosen.get(i) or [])[:2]][:MAX_PHOTOS]


class Landmarks(claude_tasks.Kind):
    key, item, items, builds, searches = "landmarks", "Landmarke", "Landmarken", True, True
    rules = RULES

    def context(self, st: "AppState", ref: dict) -> dict:
        chosen, finds, box = bool(ref.get("ids")), _finds(st, ref), bbox_of(ref)
        if chosen and not finds:
            raise ValueError("Die ausgewählten Funde gibt es nicht mehr. Bitte den Bereich noch einmal untersuchen.")
        parts = []
        if box:
            s, w, n, e = box
            parts.append({"key": "frame", "label": "Rahmen der Karte", "text": f"Süd {s}, West {w}, Nord {n}, Ost {e}"})
        if finds:
            what = "ausgewählte Funde" if chosen else "Funde im Rahmen"
            parts.append({"key": "finds", "label": f"{len(finds)} {what}", "text": "\n".join(map(_fact, finds))})
        if chosen:
            parts.append({"key": "details", "label": "Umrisse und lokale Vorlage je Fund", "text": _details(st, finds)})
        if photos := _photo_ids(ref):
            parts.append({"key": "images", "label": f"{len(photos)} Foto{'s' if len(photos) != 1 else ''}", "text": ""})
        return {"title": "Landmarken erzeugen", "wish": "Baue die ausgewählten Funde möglichst genau nach." if chosen else "",
                "total": len(finds) if chosen else None, "parts": parts}

    def images(self, st: "AppState", ref: dict, budget: int) -> list[dict]:
        out, used = [], 0
        names = {e["id"]: clean(e.get("name")) for e in _finds(st, ref)} if ref.get("ids") else {}
        for ident, pid in _photo_ids(ref):
            try:
                got = photo_search.fetch(pid, st.photos, st.cache_dir)
                with Image.open(st.photos.path(got["id"])) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((1280, 1280))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=80)
            except (ValueError, OSError, KeyError) as ex:
                st.log(f"Foto ausgelassen: {ex}")
                continue
            data = buf.getvalue()
            if used + len(data) > budget:
                st.log("Weitere Fotos sind für eine Antwort zu groß und fehlen.")
                break
            used += len(data)
            out.append({"caption": f"Foto zu {names.get(ident, ident)}", "type": "image/jpeg", "data": base64.b64encode(data).decode()})
        return out

    def schema(self) -> dict:
        text, num = {"type": "string"}, {"type": "number"}
        return claude_tasks.obj({"name": text, "cat": {"type": "string", "enum": list(CATS)}, "lat": num, "lon": num, "osm": text,
                                 "height": num, "group": text,
                                 "bodies": {"anyOf": [{"type": "array", "items": claude_tasks.BODY}, {"type": "null"}]}})

    def check(self, st: "AppState", ref: dict, data: dict) -> tuple[dict, list[str]]:
        cat = data.get("cat")
        if cat not in CATS:
            raise ValueError(f"cat muss eines davon sein: {', '.join(CATS)}.")
        lat, lon = number(data.get("lat"), -80, 80, "lat"), number(data.get("lon"), -180, 180, "lon")
        height = number(data.get("height") or 0, 0, 700, "height")
        name, notes = data["name"], []
        osm = str(data.get("osm") or "")
        out = {"name": name, "cat": cat, "lat": round(lat, 7), "lon": round(lon, 7), "height": round(height, 1),
               "osm": osm if re.fullmatch(r"(node|way|relation)/\d{1,19}", osm) else "", "group": clean(data.get("group")), "recipe": None}
        if data.get("bodies") is not None:
            out["recipe"], notes = claude_tasks.recipe_of(name, "tower" if height > 40 else "generic", data["bodies"])
            out["recipe"]["site"] = {"icao": "", "lon": out["lon"], "lat": out["lat"], "heading": 0.0}
        found = confirmed(st, cat, lat, lon)
        if not found:
            out["_flag"] = UNSURE
            if found is None:
                notes = [*notes, DOWN]
        return out, notes

    def recipe(self, st: "AppState", ref: dict, data: dict) -> dict | None:
        return data.get("recipe")

    def brief(self, data: dict) -> dict:
        return {"lat": data["lat"], "lon": data["lon"], "cat": data["cat"], "group": data["group"]}

    def search(self, st: "AppState", ref: dict, text: str) -> str:
        return search_map(st, ref, text)

    def apply(self, st: "AppState", ref: dict, objs: list[dict]) -> dict:
        """Erzeugen wie „Ausgewählte erzeugen lokal“: ansehen und importieren folgen in den gewohnten Schritten. Alles oder nichts."""
        if not landmarks_api._lock.acquire(blocking=False):
            raise ValueError("Die Landmarken werden gerade schon gebaut.")
        made, failed = [], []
        try:
            for o in objs:
                try:
                    e = _build(st, ref, o)
                except (ValueError, OSError) as ex:
                    failed.append(f"{o['name']}: {ex}")
                    continue
                made.append(e["id"])
                landmarks_api.remember([e])                 # gleich merken, damit ein Abbruch nichts Verwaistes hinterlässt
            if not failed:
                _group(objs)
        finally:
            landmarks_api._lock.release()
        if failed:
            if made:
                landmarks_api.api_drop(st, {"ids": made})
            raise ValueError("Nicht erzeugt, es wurde nichts übernommen. " + " ".join(failed) + " Bitte diese abwählen.")
        return {**landmarks_api.api_list(st, {}), "ids": made}


def _match(st: "AppState", o: dict) -> dict | None:
    """Der Fund der Liste, den Claude meint."""
    scan = [e for e in (getattr(st, "scan", None) or {}).values() if (e.get("cat") or "sights") == o["cat"]]
    if o["osm"] and (hit := next((e for e in scan if e.get("osm") == o["osm"]), None)):
        return hit
    here = (o["lon"], o["lat"])
    near = min(scan, key=lambda e: distance_m((e["lon"], e["lat"]), here), default=None)
    return near if near and distance_m((near["lon"], near["lat"]), here) <= NEAR_M else None


def _build(st: "AppState", ref: dict, o: dict) -> dict:
    """Ein geliefertes Objekt als erzeugte Landmarke."""
    hit, state = _match(st, o), landmarks.load_state()
    kind = o["cat"] if o["cat"] in landmark_sites.MAKERS else None
    if hit:
        e = dict(landmarks_api._find(st, hit["id"]))
        if o["height"] >= 5 and e.get("estimated") and e.get("model") != "site" and not e.get("item"):
            e = landmark_scan.with_height({**e, "height": o["height"]}, o["height"])
    else:
        e = {"id": "claude_" + hashlib.sha1(f"{o['name']}{o['lat']}{o['lon']}".encode()).hexdigest()[:12], "cat": o["cat"],
             "group": CATS[o["cat"]], "lat": o["lat"], "lon": o["lon"], "height": o["height"], "estimated": False,
             "source": "Claude", "osm": o["osm"], "reach": 0, "model": "site", **({"kind": kind} if kind else {})}
    for k in ("status", "info", "score", "tags", "default_height"):
        e.pop(k, None)
    e.update(name=o["name"], cat=o["cat"], claude_group=o["group"])
    # Schon erzeugte oder selbst bearbeitete Landmarken bleiben, wie sie sind
    if e["id"] in state["made"] or e["id"] in state["models"]:
        e["id"] = "claude_" + secrets.token_hex(6)
        for k in ("item", "zones"):
            e.pop(k, None)
    if o["recipe"]:
        e = {k: v for k, v in e.items() if k not in ("item", "raw", "zones", "params", "note")}
        e["model"] = "site"
        return landmarks_api._save_recipe(st, e, {**o["recipe"], "name": o["name"], "landmark": e["id"]})
    if e.get("item") or e.get("raw"):
        return e
    photos = [str(p) for p in ((ref.get("photos") or {}).get(hit["id"]) or [])] if hit else []
    if e.get("model") == "site" and (hit or kind):
        return landmarks_api._make(st, e, photos)
    if not hit:
        e = _from_building(st, e, o)
    landmarks.build_mesh(e)
    return e


def _from_building(st: "AppState", e: dict, o: dict) -> dict:
    """Wahrzeichen ohne Fund in der Liste: das Gebäude der Karte an dieser Stelle."""
    here = (o["lon"], o["lat"])
    found = landmarks.buildings_from_osm(landmarks.fetch_osm(o["lat"], o["lon"], cache=st.cache_dir))
    b = next((x for x in found if x["osm"] == o["osm"]), None) or next(
        (x for x in sorted(found, key=lambda x: distance_m((x["lon"], x["lat"]), here)) if distance_m((x["lon"], x["lat"]), here) <= 80), None)
    if b is None:
        raise ValueError("An dieser Stelle kennt die Karte kein Bauwerk, das sich daraus bauen lässt.")
    return {**landmarks.custom_entry(b), "id": e["id"], "name": e["name"], "cat": e["cat"], "claude_group": e["claude_group"]}


def _group(objs: list[dict]) -> None:
    """Gleiche Gruppennamen werden eine Gruppe, auch wenn die Landmarken einzeln übernommen werden."""
    state = landmarks.load_state()
    for name in dict.fromkeys(o["group"] for o in objs if o["group"]):
        members = [e for e in state["made"].values() if e.get("claude_group") == name]
        if len(members) > 1:
            old = next((g for g in state["groups"] if g["name"] == name), None)
            landmark_groups.store(state, landmark_groups.make(name, members, old["id"] if old else ""))
    landmarks.save_state(state)


claude_tasks.register(Landmarks())
