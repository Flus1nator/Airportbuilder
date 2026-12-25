"""Region untersuchen: Orthos, Landmarken und Airports im Kartenrahmen zusammen prüfen und Verbesserungen vorschlagen."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

from . import airports, changes, changes_api, landmarks_api, ortho_api, ortho_tiles, scenery_ini
from .base import custom_packs
from .dsf import Tile, tile_name
from .ortho_mesh import global_dsf
from .ortho_plan import existing_overlay, scenery_packs
from .ortho_sources import available

if TYPE_CHECKING:
    from .server import AppState

STATES = ("custom", "aus", "3d", "leer")   # jeder Status, den die Oberfläche beschriften muss
MAX_PLAN = 6                    # so viele Kacheln nimmt eine Aktualisierung auf einmal
NEW_ZL, BETTER_ZL = 16, 17
NO_TERRAIN, NO_IMAGES = "Hier ist kein Gelände von X-Plane installiert.", "Hier gibt es keine freien Luftbilder."
MAX_AIRPORTS = 60
ORDER = {"heavy": 0, "airline": 1, "jet": 2, "ga": 3, "light": 4, "water": 5, "heli": 6}


def tiles_in(box: tuple[float, float, float, float]) -> list[Tile]:
    """1°-Kacheln im Rahmen. Wer nur am Rand angeschnitten ist, zählt nicht mit."""
    s, w, n, e = box
    out = []
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            high, wide = min(n, lat + 1) - max(s, lat), min(e, lon + 1) - max(w, lon)
            if high >= min(.15, (n - s) / 3) and wide >= min(.15, (e - w) / 3):
                out.append((lat, lon))
    return out


def _names(tiles: list[str]) -> str:
    return ", ".join(tiles[:6]) + (f" und {len(tiles) - 6} weitere" if len(tiles) > 6 else "")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def look_at_orthos(settings: dict, root: Path, box: tuple[float, float, float, float]) -> tuple[list[dict], list[dict]]:
    """(Kacheln, Vorschläge)"""
    inside = [tile_name(t) for t in tiles_in(box)]
    by_name = {tile_name(t): t for t in tiles_in(box)}
    have: dict[str, list[dict]] = {}
    for x in ortho_tiles.inventory(settings, root):
        if x["tile"] in by_name:
            have.setdefault(x["tile"], []).append(x)
    packs = scenery_packs(root)
    rows, wake, new, nowhere, coarse, double, bare = [], [], [], [], [], [], []
    for name in inside:
        found = have.get(name, [])
        on = next((x for x in found if x["state"] == "aktiv"), None)
        best = on or (found[0] if found else None)
        zl = max((int(z) for z in best["zl"]), default=0) if best else 0
        why = "" if global_dsf(root, by_name[name]) else NO_TERRAIN
        if best is None and not why and not available(settings, by_name[name]):
            why = NO_IMAGES
        rows.append({"tile": name, "state": best["state"] if best else "fehlt", "zl": zl, "pack": best["pack"] if best else "",
                     "own": bool(best and best["own"]), "why": why})
        if best is None and why == NO_TERRAIN:
            continue                            # meist offenes Meer, dazu gibt es nichts vorzuschlagen
        if on is None:
            (wake if found else new if available(settings, by_name[name]) else nowhere).append(name)
            continue
        if zl <= 15 and available(settings, by_name[name]):
            coarse.append(name)
        if any(x["state"] == "verdeckt" for x in found):
            double.append(name)
        if existing_overlay(packs, by_name[name]) is None and global_dsf(root, by_name[name]):
            bare.append(name)
    rows.sort(key=lambda r: bool(r["why"]))     # was sich nicht erzeugen lässt, steht hinten
    tips = []
    if wake:
        tips.append({"kind": "orthos", "title": f"{_count(len(wake), 'vorhandene Ortho-Kachel', 'vorhandene Ortho-Kacheln')} einschalten",
                     "text": f"{_names(wake)}: liegt fertig auf der Festplatte, ist in X-Plane aber nicht aktiv.",
                     "action": {"do": "tiles", "tiles": wake, "label": "Kacheln ansehen"}})
    if new:
        tips.append({"kind": "orthos", "title": f"Orthos für {_count(len(new), 'Kachel', 'Kacheln')} erzeugen",
                     "text": f"{_names(new)}: hier fehlen Orthos, freie Luftbilder gibt es."
                             + (f" Geprüft werden die ersten {MAX_PLAN}." if len(new) > MAX_PLAN else ""),
                     "action": {"do": "plan", "tiles": new[:MAX_PLAN], "zl": NEW_ZL, "all": True, "label": "Datenmenge prüfen"}})
    if coarse:
        tips.append({"kind": "orthos", "title": f"Detailstufe von {_count(len(coarse), 'Kachel', 'Kacheln')} erhöhen",
                     "text": f"{_names(coarse)}: höchstens ZL15, beim tiefen Flug wirkt das unscharf.",
                     "action": {"do": "tiles", "tiles": coarse[:MAX_PLAN], "zl": BETTER_ZL, "label": "Neue Stufe wählen"}})
    if double:
        tips.append({"kind": "orthos", "title": f"{_count(len(double), 'Kachel ist', 'Kacheln sind')} doppelt eingetragen",
                     "text": f"{_names(double)}: X-Plane zeigt nur das obere Paket, das andere belegt nur Platz.",
                     "action": {"do": "tiles", "tiles": double, "label": "Kacheln ansehen"}})
    if bare:
        tips.append({"kind": "orthos", "title": "Straßen, Wälder und Autogen ergänzen",
                     "text": f"{_names(bare)}: Orthos ohne Overlay, die Landschaft bleibt dort flach.",
                     "action": {"do": "overlays", "tiles": bare, "label": "Overlays erzeugen"}})
    if nowhere:
        tips.append({"kind": "info", "title": f"Keine freien Luftbilder für {_count(len(nowhere), 'Kachel', 'Kacheln')}",
                     "text": f"{_names(nowhere)}: Orthos lassen sich hier noch nicht erzeugen."})
    return rows, tips


def look_at_airports(root: Path, cache: Path, box: tuple[float, float, float, float], log) -> tuple[list[dict], int, list[dict]]:
    """(Airports, Zahl der nicht aufgeführten, Vorschläge)"""
    s, w, n, e = box
    installed = airports.installed_packs(root)
    found = [a for a in airports.load_index(root, cache, log).values()
             if not a["closed"] and s <= a["lat"] <= n and w <= a["lon"] <= e and (a["cls"] not in ("heli", "water") or a["id"] in installed)]
    found.sort(key=lambda a: (a["id"] not in installed, ORDER.get(a["cls"], 9), a["name"]))
    rows, plain, double, off = [], [], [], []
    for a in found:
        packs = installed.get(a["id"], [])
        state = "3d" if a["has3d"] else "leer"
        if packs:
            enabled = {p["name"]: p["enabled"] for p in custom_packs(root, a["id"])}
            on = [p for p in packs if enabled.get(p, True)]
            state = "custom" if on else "aus"
            if len(on) > 1:
                double.append((a, on))
            if not on:
                off.append(a)
        elif state == "leer" and a["cls"] in ("heavy", "airline", "jet", "ga"):
            plain.append(a)
        rows.append({"id": a["id"], "icao": a["icao"] or a["id"], "name": a["name"], "lat": a["lat"], "lon": a["lon"], "state": state, "packs": packs})
    tips = []
    for a in plain[:5]:
        tips.append({"kind": "airport", "title": f"{a['icao'] or a['id']} {a['name']} ausbauen",
                     "text": "X-Plane zeigt hier einen Standard-Airport ohne 3D-Gebäude.",
                     "action": {"do": "airport", "icao": a["id"], "label": "Airport öffnen"}})
    for a, on in double:
        tips.append({"kind": "airport", "title": f"{a['icao'] or a['id']}: {len(on)} Szenerien gleichzeitig aktiv",
                     "text": f"{', '.join(on)}. Gebäude können doppelt stehen, X-Plane nimmt das Layout des obersten Pakets."})
    for a in off:
        tips.append({"kind": "airport", "title": f"{a['icao'] or a['id']}: installierte Szenerie ist abgeschaltet",
                     "text": f"{', '.join(installed[a['id']])} steht als inaktiv in der scenery_packs.ini."})
    return rows[:MAX_AIRPORTS], max(0, len(rows) - MAX_AIRPORTS), tips


def api_region(st: "AppState", body: dict) -> dict:
    box = tuple(float(v) for v in body["bbox"])
    if len(box) != 4 or not (-85 <= box[0] < box[2] <= 85 and -180 <= box[1] < box[3] <= 180):
        raise ValueError("Der Ausschnitt ist ungültig. Bitte die Karte verschieben oder näher heranzoomen.")
    root = st.root
    notes, tips = [], []
    try:
        marks = landmarks_api.api_scan(st, {"bbox": list(box)})     # leert das Protokoll, deshalb zuerst
        if marks["note"]:
            notes.append(marks["note"])
        st.region_marks = dict(st.scan)
    except ValueError as ex:
        st.scan = {}
        st.region_marks = {}
        marks = {"items": [], "more": 0, "note": "", "km": 0}
        notes.append(f"Landmarken konnten nicht geprüft werden. {ex}")
    st.log("Orthos und Airports werden geprüft …")
    tiles, ortho_tips = look_at_orthos(st.settings, root, box)
    ports, more, port_tips = look_at_airports(root, st.cache_dir, box, st.log)
    missing = sum(x["status"] == "fehlt" for x in marks["items"])
    simple = sum(x["status"] == "einfach" for x in marks["items"])
    if missing or simple:
        parts = [_count(missing, "fehlt", "fehlen")] if missing else []
        parts += [f"{simple} nur als einfache Form vorhanden"] if simple else []
        tips.append({"kind": "landmarken", "title": f"{_count(missing + simple, 'Landmarke', 'Landmarken')} ergänzen", "text": ", ".join(parts) + ".",
                     "action": {"do": "landmarks", "label": "Vorschläge auswählen"}})
    tips = ortho_tips + tips + port_tips
    fixes = sum(bool(p["fix"]) and not p.get("away") for p in scenery_ini.check(root)["problems"])
    if fixes:
        tips.append({"kind": "reihenfolge", "title": "scenery_packs.ini aufräumen",
                     "text": f"{_count(fixes, 'Auffälligkeit', 'Auffälligkeiten')} bei Reihenfolge und Einträgen, gilt für die ganze Installation.",
                     "action": {"do": "check", "label": "Szenerie-Check öffnen"}})
    tips.sort(key=lambda t: t["kind"] == "info")
    return {"tiles": tiles, "airports": ports, "more_airports": more, "landmarks": marks, "tips": tips, "notes": notes}


def api_overlays(st: "AppState", body: dict) -> dict:
    """Overlays für Kacheln, die schon Orthos haben, in den Arbeitsordner schreiben."""
    tiles = [ortho_tiles.parse_tile(str(t)) for t in body["tiles"]][:40]
    st.log_lines.clear()
    change = changes.new(st.settings, st.root, "Overlays")
    try:
        warnings = ortho_api.make_overlays(st, change, tiles)
    except BaseException:
        changes.discard(change)
        raise
    if not change["groups"]:
        changes.discard(change)
        raise ValueError(" ".join(warnings) or "Für diese Kacheln gibt es schon Overlays.")
    return {"change": changes_api.view(change), "warnings": warnings}


ROUTES = {"/api/region": api_region, "/api/region/overlays": api_overlays}
