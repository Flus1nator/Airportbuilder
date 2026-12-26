"""„Mit Claude“ in den Reitern „Orthos“ und „Route“: Claude schlägt Kacheln oder eine Strecke vor, geprüft wird hier,
gestartet wird nichts."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from . import claude_tasks, navdata, ortho_sources, ortho_tiles, route_api
from .claude_landmarks import bbox_of, clean, number, search_map
from .geo import distance_m

if TYPE_CHECKING:
    from .server import AppState

MAX_TILES = 6                   # wie im Reiter „Orthos“
MAX_LISTED = 60
MAX_POINTS = 60
FAR_NM = 20                     # weiter darf ein genannter Punkt nicht von den Navigationsdaten abweichen
ZOOMS = (14, 15, 16, 17, 18, 19)
_IDENT = re.compile(r"[A-Z0-9]{2,5}")
_KINDS = {11: "fix", 2: "ndb", 3: "vor"}

TILE_RULES = f"""So lieferst du Orthos:
- Liefere genau einen Kachelsatz mit höchstens {MAX_TILES} Kacheln. Eine Kachel ist ein Grad mal ein Grad und heißt nach ihrer
  Südwestecke, zum Beispiel +51+007 (51° bis 52° Nord, 7° bis 8° Ost).
- zl ist die Detailstufe von 14 (grob) bis 19 (sehr fein). Jede Stufe mehr braucht rund viermal so viel Platz.
- source ist der Name einer Quelle aus den Angaben oder „Automatisch“.
- Es wird nichts gestartet. Der Nutzer prüft und erzeugt selbst."""
ROUTE_RULES = f"""So lieferst du eine Route:
- Liefere genau eine Route. start und goal sind ICAO-Codes von Flugplätzen. Bei einem Rundflug sind beide gleich.
- points sind die Wegpunkte dazwischen, in Flugrichtung, höchstens {MAX_POINTS}. Bei IFR ist jeder Name eine echte Kennung aus den
  Navigationsdaten. Bei VFR darfst du Orte mit ihrem Namen nennen, mit Koordinaten aus den Angaben oder der Kartensuche.
- rule ist VFR oder IFR. name ist ein kurzer deutscher Name der Route."""


class _Single(claude_tasks.Kind):
    """Eine Art, bei der immer nur ein Vorschlag gilt."""

    searches = True

    def search(self, st: "AppState", ref: dict, text: str) -> str:
        return search_map(st, ref, text)

    def only(self, objs: list[dict]) -> dict:
        if len(objs) != 1:
            raise ValueError(f"Bitte nur einen Vorschlag ankreuzen, mehrere {self.items} passen nicht gleichzeitig.")
        return objs[0]


def _sources(st: "AppState") -> list:
    """Eingerichtete Quellen. Nur ihre Namen gehen in den Auftrag, nie Adressen."""
    return [s for s in ortho_sources.allowed(st.settings) if "://" not in s.title]


class Orthos(_Single):
    key, item, items, rules = "orthos", "Kachelsatz", "Kachelsätze", TILE_RULES

    def context(self, st: "AppState", ref: dict) -> dict:
        parts = []
        chosen = [str(t) for t in ref.get("tiles") or []][:MAX_TILES]
        box = bbox_of(ref)
        if chosen:
            parts.append({"key": "chosen", "label": f"{len(chosen)} gewählte Kacheln", "text": ", ".join(chosen)})
        if box:
            s, w, n, e = box
            parts.append({"key": "frame", "label": "Ausschnitt der Karte", "text": f"Süd {s}, West {w}, Nord {n}, Ost {e}"})
        try:
            have = ortho_tiles.inventory(st.settings, st.root)
        except (ValueError, OSError) as ex:
            st.log(f"Vorhandene Orthos fehlen im Auftrag: {ex}")
            have = []
        if have:
            lines = [f"{t['tile']}: {t['state']}, Stufen {', '.join(map(str, sorted(t['zl'])))}" for t in have]
            more = f"\n{len(lines) - MAX_LISTED} weitere sind nicht aufgeführt." if len(lines) > MAX_LISTED else ""
            parts.append({"key": "have", "label": f"{len(lines)} vorhandene Ortho-Kacheln", "text": "\n".join(lines[:MAX_LISTED]) + more})
        names = [s.title for s in _sources(st)]
        parts.append({"key": "sources", "label": f"{len(names)} Bildquellen (nur Namen)", "text": ", ".join(["Automatisch", *names])})
        return {"title": "Orthos auswählen", "wish": "", "total": 1, "parts": parts}

    def schema(self) -> dict:
        text = {"type": "string"}
        return claude_tasks.obj({"name": text, "tiles": {"type": "array", "items": text}, "zl": {"type": "integer", "enum": list(ZOOMS)},
                                 "source": text})

    def check(self, st: "AppState", ref: dict, data: dict) -> tuple[dict, list[str]]:
        tiles = data.get("tiles")
        if not isinstance(tiles, list) or not tiles:
            raise ValueError("Es fehlen die Kacheln.")
        names = list(dict.fromkeys(str(t).strip() for t in tiles))
        if len(names) > MAX_TILES:
            raise ValueError(f"{len(names)} Kacheln sind zu viele, höchstens {MAX_TILES} auf einmal.")
        spots = []
        for n in names:
            lat, lon = ortho_tiles.parse_tile(n)
            if not (-85 <= lat <= 84 and -180 <= lon <= 179):
                raise ValueError(f"Die Kachel {n} gibt es nicht.")
            if not ortho_sources.available(st.settings, (lat, lon)):
                raise ValueError(f"Für die Kachel {n} ist keine Bildquelle eingerichtet.")
            spots.append((n, lat, lon))
        zl = data.get("zl")
        if isinstance(zl, bool) or zl not in ZOOMS:
            raise ValueError("zl muss zwischen 14 und 19 liegen.")
        want = clean(data.get("source")).casefold()
        key, title = "", "Automatisch"
        if want not in ("", "automatisch"):
            src = next((s for s in _sources(st) if want in (s.title.casefold(), s.key.casefold())), None)
            if src is None:
                raise ValueError(f"Die Bildquelle „{clean(data.get('source'))}“ ist nicht eingerichtet.")
            for n, lat, lon in spots:
                if not src.covers(lat, lon, lat + 1, lon + 1):
                    raise ValueError(f"Die Bildquelle „{src.title}“ deckt die Kachel {n} nicht ab.")
            key, title = src.key, src.title
        return {"name": data["name"], "tiles": names, "zl": int(zl), "source": key, "source_title": title}, []

    def brief(self, data: dict) -> dict:
        return {"tiles": data["tiles"], "zl": data["zl"], "source": data["source_title"]}

    def apply(self, st: "AppState", ref: dict, objs: list[dict]) -> dict:
        o = self.only(objs)
        return {"tiles": o["tiles"], "zl": o["zl"], "source": o["source"]}


def _airport(st: "AppState", code: object):
    return route_api._airport(st, str(code or "")[:8])


def _known(st: "AppState", d, name: str, lat: float, lon: float) -> tuple[float, float, str]:
    """Kennung in den Navigationsdaten oder als Flugplatz suchen: (Breite, Länge, Art)."""
    found = [(d.pos[k], _KINDS.get(k[2], "")) for k in d.pos if k[0] == name]
    if not found:
        try:
            a = _airport(st, name)
        except ValueError:
            raise ValueError(f"Die Kennung {name} gibt es in den Navigationsdaten nicht.") from None
        found = [((a.lat, a.lon), "")]
    (a, b), kind = min(found, key=lambda f: distance_m((f[0][1], f[0][0]), (lon, lat)))
    if distance_m((b, a), (lon, lat)) > FAR_NM * 1852:
        raise ValueError(f"Die Kennung {name} liegt laut Navigationsdaten bei {a:.4f}, {b:.4f}, nicht bei den genannten Koordinaten.")
    return a, b, kind


class Routes(_Single):
    key, item, items, rules = "route", "Route", "Routen", ROUTE_RULES

    def context(self, st: "AppState", ref: dict) -> dict:
        parts = []
        route = ref.get("route") if isinstance(ref.get("route"), list) else []
        if route:
            lines = [f"{clean(p[2]) or 'freier Punkt'} {float(p[0]):.4f}, {float(p[1]):.4f}" for p in route[:200]
                     if isinstance(p, list) and len(p) == 3]
            parts.append({"key": "route", "label": f"Bisherige Route mit {len(lines)} Punkten", "text": "\n".join(lines)})
        rules = str(ref.get("rules") or "vfr").upper()
        parts.append({"key": "rules", "label": "Flugregeln und Höhe", "text": f"{clean(rules, 3)}, {clean(ref.get('alt'), 6) or '?'} ft"})
        if box := bbox_of(ref):
            s, w, n, e = box
            parts.append({"key": "frame", "label": "Ausschnitt der Karte", "text": f"Süd {s}, West {w}, Nord {n}, Ost {e}"})
        return {"title": "Route planen", "wish": "", "total": 1, "parts": parts}

    def schema(self) -> dict:
        text, num = {"type": "string"}, {"type": "number"}
        return claude_tasks.obj({"name": text, "start": text, "goal": text,
                                 "points": {"type": "array", "items": claude_tasks.obj({"name": text, "lat": num, "lon": num})},
                                 "rule": {"type": "string", "enum": ["VFR", "IFR"]}})

    def check(self, st: "AppState", ref: dict, data: dict) -> tuple[dict, list[str]]:
        rule = data.get("rule")
        if rule not in ("VFR", "IFR"):
            raise ValueError("rule muss VFR oder IFR sein.")
        start, goal = _airport(st, data.get("start")), _airport(st, data.get("goal"))
        given = data.get("points")
        if not isinstance(given, list) or len(given) > MAX_POINTS:
            raise ValueError(f"points muss eine Liste mit höchstens {MAX_POINTS} Punkten sein.")
        try:
            nav = navdata.load(st.root)
        except (ValueError, OSError):
            nav = None
        notes, flag, points = [], "", []
        for p in given:
            if not isinstance(p, dict):
                raise ValueError("Jeder Punkt braucht name, lat und lon.")
            name = clean(p.get("name"), 40)
            lat, lon = number(p.get("lat"), -85, 85, "lat"), number(p.get("lon"), -180, 180, "lon")
            kind = ""
            # Start und Ziel stehen schon fest
            if name.upper() in (start.name, goal.name) and any(distance_m((a.lon, a.lat), (lon, lat)) < 5000 for a in (start, goal)):
                continue
            if rule == "IFR" or _IDENT.fullmatch(name):
                if nav is None:
                    flag, notes = "nicht geprüft", ["Die Navigationsdaten fehlen, die Kennungen sind nicht geprüft."]
                else:
                    lat, lon, kind = _known(st, nav, name, lat, lon)
            points.append({"name": name, "lat": round(lat, 6), "lon": round(lon, 6), "kind": kind})
        if (start.lat, start.lon) == (goal.lat, goal.lon) and (not points or rule == "IFR"):
            raise ValueError("Start und Ziel sind gleich. Ein Rundflug braucht Wegpunkte und VFR.")
        ends = [{"name": a.name, "lat": a.lat, "lon": a.lon, "alt_ft": a.alt_ft, "airport": True} for a in (start, goal)]
        out = {"name": data["name"], "start": start.name, "goal": goal.name, "rule": rule, "points": [ends[0], *points, ends[1]]}
        return {**out, **({"_flag": flag} if flag else {})}, notes

    def brief(self, data: dict) -> dict:
        return {"line": [[p["lat"], p["lon"]] for p in data["points"]], "rule": data["rule"],
                "via": " ".join(p["name"] for p in data["points"] if p["name"])[:400]}

    def apply(self, st: "AppState", ref: dict, objs: list[dict]) -> dict:
        o = self.only(objs)
        vfr = o["rule"] == "VFR"
        try:
            alt = min(60000.0, max(500.0, float(ref.get("alt"))))
        except (TypeError, ValueError):
            alt = 5000.0
        # Eine IFR-Strecke in Sichtflughöhe würde der Planer wieder als Sichtflug deuten
        if not vfr and alt <= 9500:
            alt = 24000.0
        return {"name": "", "points": o["points"], "vfr": vfr, "cruise_ft": alt, "notes": [f"Vorschlag von Claude: {o['name']}."]}


claude_tasks.register(Orthos())
claude_tasks.register(Routes())
