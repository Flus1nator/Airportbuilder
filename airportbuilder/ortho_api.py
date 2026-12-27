"""Oberfläche für Route und Orthos: Route einlesen, planen, Vorschau liefern, im Hintergrund erzeugen."""

from __future__ import annotations

import hashlib
import io
import math
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from . import changes, ortho_ahead, ortho_build, ortho_rate, ortho_tex, ortho_tiles, route_api
from .dsf import Tile, find_dsftool, tile_name
from .geo import distance_m, meters_per_degree
from .ortho_grid import HIGH_ZL, MAX_ZL, MIN_ZL, TILE_BYTES, TILES, Cell, cell_at, tile_lat, tile_lon, tile_xy
from .ortho_mesh import Mesh, global_dsf, load_mesh
from .ortho_plan import (OVERLAY_PACK, PACK_PREFIX, LandMask, Options, Samples, existing_ortho, existing_overlay, plan_cells, sample_route, scenery_packs, summary,
                         tiles_of_route)
from .ortho_sources import Source, TileStore, allowed, blank, capture_date, catalog, choose
from .ortho_tex import Tone, apply_tones, cell_image, neighbour_tones, shore_alpha
from .route import Route, Waypoint, parse_route
from .settings import save_settings

if TYPE_CHECKING:
    from .server import AppState


STATES = ("neu", "vorhanden", "meer", "ohne_quelle", "ohne_gelaende")   # jeder Status, den die Oberfläche beschriften muss
PROFILE = -1                                # „Flugprofil optimiert“: Detailstufe nach Flughöhe
QUALITIES = (PROFILE, 19, 18, 16, 14)       # dazu Sehr hoch, Hoch, Mittel, Niedrig: ganze Route in dieser Stufe


@dataclass
class TilePlan:
    tile: Tile
    state: str                              # neu | vorhanden | meer | ohne_quelle | ohne_gelaende
    cells: list[Cell] = field(default_factory=list)
    source: Source | None = None
    date: str = ""
    hint: str = ""                          # nicht erreichbare Dienste
    mesh: Mesh | None = None
    mask: LandMask | None = None
    tones: list[Tone] = field(default_factory=list)
    existing: dict | None = None
    choices: dict[int, list[Cell]] = field(default_factory=dict)     # Texturen je Qualitätsstufe
    coast: set[Cell] = field(default_factory=set)       # Texturen mit Alphakanal, über alle Qualitätsstufen
    tile_bytes: dict[int, int] = field(default_factory=dict)         # mittlere Größe einer Bildkachel je Detailstufe
    missing_zl: int = 0                     # so viele Detailstufen liegen vorhandene Orthos unter dem Wunsch

    def to_json(self) -> dict:
        lat, lon = self.tile
        return {"id": tile_name(self.tile), "bounds": [[lat, lon], [lat + 1, lon + 1]], "state": self.state,
                "source": self.source.title if self.source else "", "credit": self.source.credit if self.source else "",
                "date": self.date, "hint": self.hint, "existing": self.existing, "missing_zl": self.missing_zl,
                "matched": [t.side for t in self.tones],
                "cells": [[c.zl, *[round(v, 6) for v in c.bounds]] for c in self.cells], **_size([self], lambda t: t.cells)}


def _size(tiles: list[TilePlan], pick) -> dict:
    """Umfang der Texturen, die pick je Kachel liefert. Alle Anzeigen und die Platzprüfung rechnen hiermit."""
    cells: list[Cell] = []
    coast: set[Cell] = set()
    load = 0
    for t in tiles:
        mine = list(pick(t))
        cells += mine
        coast |= t.coast
        load += sum(t.tile_bytes.get(c.zl, TILE_BYTES) for c in mine)
    return summary(cells, coast, round(load / len(cells)) if cells else TILE_BYTES)


class Plan:
    def __init__(self, route: Route, options: Options, samples: Samples | None) -> None:
        self.route, self.options, self.samples = route, options, samples
        self.tiles: dict[Tile, TilePlan] = {}
        self.version = str(time.time_ns())
        self.by_quality: dict[int, Samples] = {}
        self.wishes: dict[str, tuple] = {}  # nur beim Aktualisieren einzelner Kacheln
        self.source: str | None = None      # in Schritt 2 gewählte Bildquelle: "" = Automatisch, None = wie in den Einstellungen

    def leaf(self, zl: int, x: int, y: int) -> tuple[TilePlan, Cell] | None:
        """Geplante Textur, in der diese Kachel liegt."""
        lat, lon = tile_lat(y + 0.5, zl), tile_lon(x + 0.5, zl)
        tp = self.tiles.get((math.floor(lat), math.floor(lon)))
        if tp is None or tp.state != "neu":
            return None
        known = self.known(tp)
        for z in range(MAX_ZL, MIN_ZL - 1, -1):
            c = cell_at(lat, lon, z)
            if c in known:
                return tp, c
        return None

    def known(self, tp: TilePlan) -> set[Cell]:
        if not hasattr(tp, "_known"):
            tp._known = set(tp.cells)
        return tp._known

    def lands(self, tile: Tile) -> list[np.ndarray]:
        """Land dieser Kachel und ihrer Nachbarn: die Küste geht über Kachelgrenzen hinweg."""
        return [t.mesh.land for k, t in self.tiles.items() if t.mesh and max(abs(k[0] - tile[0]), abs(k[1] - tile[1])) <= 1]


class Job:
    def __init__(self) -> None:
        self.step, self.done, self.total, self.error, self.finished = "Vorbereiten", 0, 0, "", False
        self.stop = threading.Event()
        self.clock = ortho_build.Clock()
        self.result: dict | None = None
        self.change = ""                    # Kennung der Änderung im Protokoll

    def to_json(self) -> dict:
        return {"step": self.step, "done": self.done, "total": self.total, "error": self.error,
                "finished": self.finished, "result": self.result, "change": self.change,
                "left_s": None if self.finished else self.clock.left(self.done, self.total)}


class Orthos:
    """Zustand der Oberfläche: aktueller Plan, Kachelspeicher, laufende Erzeugung."""

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self.store = TileStore(cache / "ortho_kacheln")
        self.plan: Plan | None = None
        self.job: Job | None = None
        self.lock = threading.Lock()
        self.ahead: ortho_ahead.Ahead | None = None         # Vorarbeiten während der Vorschau
        self.ahead_lock = threading.Lock()
        self.ratings = ortho_rate.Cache()
        self.mesh_lock = threading.Lock()                   # Prüfung und Einstufung entpacken nie gleichzeitig dasselbe Gelände


def _mesh(o: Orthos, tool: Path, root: Path, tile: Tile) -> Mesh | None:
    with o.mesh_lock:
        return load_mesh(tool, root, tile, o.cache)


def _open_edge(plan: Plan, cell: Cell) -> bool:
    """Braucht die Textur einen Alphakanal? An der Küste und dort, wo sie über das bekannte Gelände hinausragt."""
    s, w, n, e = cell.bounds
    for tile in ((la, lo) for la in range(math.floor(s), math.ceil(n)) for lo in range(math.floor(w), math.ceil(e))):
        tp = plan.tiles.get(tile)
        if tp is None or tp.mask is None or not tp.mask.inland(cell.bounds):
            return True
    return False


def _measure(plan: Plan, store: TileStore) -> None:
    """Küstentexturen und Bildgrößen feststellen. Danach bleiben die Zahlen gleich, auch wenn die Vorschau weitere Bilder lädt."""
    for tp in plan.tiles.values():
        if tp.state == "neu" and tp.source is not None:
            every = set(tp.cells).union(*tp.choices.values())
            tp.coast = {c for c in every if _open_edge(plan, c)}
            tp.tile_bytes = {zl: store.tile_bytes(tp.source, zl) for zl in {c.zl for c in every}}


def _tool(st: "AppState") -> Path:
    tool = find_dsftool(st.settings.get("dsftool") or None, st.root)
    if tool is None:
        raise ValueError("Für Orthos und Overlays wird DSFTool gebraucht (Einstellungen, Laminars Werkzeuge laden).")
    return tool


# ------------------------------------------------------------------ Route und Plan

def api_import(st: "AppState", body: dict) -> dict:
    return parse_route(str(body["name"]), str(body["text"])).to_json()


def api_airport(st: "AppState", body: dict) -> dict:
    """„Route“ aus einem einzigen Flughafen: Orthos im Umkreis, ohne Flugplanung."""
    ap = st.airport(str(body["icao"]))
    lat, lon = ap.reference_point()
    r = Route([Waypoint(lat, lon, ap.icao, None, True)], f"Umgebung {ap.icao}")
    return r.to_json()


def make_plan(st: "AppState", route: Route, opt: Options, renew: set[str], source: str | None = None) -> Plan:
    if not route.points:
        raise ValueError("Die Route hat keine Wegpunkte.")
    if route.length_m() > 3_000_000:
        raise ValueError("Die Route ist länger als 1600 NM. Bitte in Abschnitten planen.")
    root, tool, o = st.root, _tool(st), st.orthos
    rough = sample_route(route, opt)
    tiles = tiles_of_route(rough, opt.corridor_m if len(route.points) > 1 else opt.airport_m)
    packs = scenery_packs(root)
    meshes: dict[Tile, Mesh | None] = {}
    for t in tiles:
        st.log(f"Gelände {tile_name(t)} aus X-Plane lesen …")
        meshes[t] = _mesh(o, tool, root, t)

    def ground(lat: float, lon: float) -> float:
        m = meshes.get((math.floor(lat), math.floor(lon)))
        return m.ground_ft(lat, lon) if m else 0.0

    full = sample_route(route, replace(opt, vfr=True, max_zl=MAX_ZL), ground)
    now = opt.max_zl if opt.vfr else PROFILE
    levels = {q: full.capped(q) for q in {*QUALITIES, now} if q != PROFILE}
    levels[PROFILE] = sample_route(route, replace(opt, vfr=False, max_zl=HIGH_ZL), ground)
    plan = Plan(route, opt, levels[now])
    plan.by_quality, plan.source = levels, source
    for t in tiles:
        mesh = meshes[t]
        tp = plan.tiles[t] = TilePlan(t, "neu", mesh=mesh)
        ex = existing_ortho(packs, t)
        if ex is not None:
            tp.existing = {"pack": ex.pack.name, "folder": str(ex.pack), "own": ex.own, "zl": {str(k): v for k, v in sorted(ex.zls.items())}}
        if mesh is None:
            tp.state = "vorhanden" if ex else "ohne_gelaende"
            continue
        tp.mask = LandMask(mesh)
        if not tp.mask.land.any():
            tp.state = "meer"
            continue
        tp.choices = {q: plan_cells(t, s, tp.mask, HIGH_ZL if q == PROFILE else q) for q, s in levels.items()}
        tp.cells = tp.choices[now]
        if ex is not None and tile_name(t) not in renew:
            tp.state = "vorhanden"
            want = max(c.zl for c in tp.cells)
            tp.missing_zl = max(0, want - max(ex.zls)) if ex.zls else 0
            continue
        _find_source(st, tp, packs, source)
    _measure(plan, o.store)
    st.log(f"Route geprüft: {sum(len(t.cells) for t in plan.tiles.values() if t.state == 'neu')} neue Texturen")
    return plan


def _find_source(st: "AppState", tp: TilePlan, packs: list[Path], source: str | None = None) -> None:
    """Bildquelle, Aufnahmedatum und Farbangleich an die Nachbarn."""
    pts = [((c.bounds[0] + c.bounds[2]) / 2, (c.bounds[1] + c.bounds[3]) / 2) for c in tp.cells][::max(1, len(tp.cells) // 8)]
    o = st.orthos
    settings = st.settings if source is None else {**st.settings, "ortho_source": source}
    tp.source = choose(o.store, tp.tile, pts, settings)
    tp.hint = ", ".join(o.store.failures(pts, tp.source))
    if tp.source is None:
        tp.state = "ohne_quelle"
        return
    tp.date = capture_date(tp.source, *pts[len(pts) // 2])
    tp.tones = neighbour_tones(packs, tp.tile, tp.source, o.store)


def make_tile_plan(st: "AppState", wishes: dict[str, dict], source: str | None = None) -> Plan:
    """Vorhandene Kacheln in anderer Detailstufe neu erzeugen. wishes: {Kachel: {zl, all, folder}}"""
    root, tool, o = st.root, _tool(st), st.orthos
    packs = scenery_packs(root)
    tiles = [ortho_tiles.parse_tile(n) for n in sorted(wishes)]
    mid = [Waypoint(la + .5, lo + .5, tile_name((la, lo))) for la, lo in tiles]
    opt = Options(vfr=True, max_zl=max(int(w["zl"]) for w in wishes.values()))
    plan = Plan(Route(mid, "Kacheln " + ", ".join(sorted(wishes))), opt, None)
    plan.wishes = {n: (int(w["zl"]), bool(w.get("all"))) for n, w in wishes.items()}
    plan.source = source
    for t in tiles:
        w = wishes[tile_name(t)]
        st.log(f"Gelände {tile_name(t)} aus X-Plane lesen …")
        mesh = _mesh(o, tool, root, t)
        tp = plan.tiles[t] = TilePlan(t, "neu", mesh=mesh)
        old = next((x for x in ortho_tiles.inventory(st.settings, root)
                    if x["tile"] == tile_name(t) and x["folder"] == w.get("folder")), None)
        if old and old["state"] in ("aktiv", "verdeckt"):      # im Backup oder ausgeschaltet: in X-Plane gibt es nichts zu ersetzen
            tp.existing = {k: old[k] for k in ("pack", "folder", "own", "zl")}
        if mesh is None:
            tp.state = "ohne_gelaende"
            continue
        tp.mask = LandMask(mesh)
        fine = None if w.get("all") or not old else ortho_tiles.old_cells(Path(old["folder"]), t)
        tp.choices = {zl: ortho_tiles.cells_for(t, tp.mask, zl, fine) for zl in range(MIN_ZL, MAX_ZL + 1)}
        tp.cells = tp.choices[min(MAX_ZL, max(MIN_ZL, int(w["zl"])))]
        if not tp.cells:
            tp.state = "meer"
            continue
        _find_source(st, tp, packs, source)
    _measure(plan, o.store)
    return plan


def _profile(plan: Plan) -> list[list[float]]:
    if plan.samples is None:                # einzelne Kacheln statt einer Route
        return []
    s, out, d = plan.samples, [], 0.0
    ground = lambda la, lo: (m.ground_ft(la, lo) if (t := plan.tiles.get((math.floor(la), math.floor(lo)))) and (m := t.mesh) else 0)  # noqa: E731
    for i in range(len(s.lat)):
        if i:
            d += distance_m((s.lon[i - 1], s.lat[i - 1]), (s.lon[i], s.lat[i]))
        out.append([round(d / 1852, 2), round(float(s.alt_ft[i])), min(plan.options.max_zl, int(s.zl[i])), round(ground(s.lat[i], s.lon[i])),
                    round(float(s.lat[i]), 5), round(float(s.lon[i]), 5)])
    return out


def _marks(plan: Plan) -> list[list]:
    """Die Wegpunkte im Höhenprofil: Strecke in NM, Höhe in Fuß, Name."""
    if plan.samples is None or len(plan.route.points) < 2:
        return []
    line, pts, d, out = _profile(plan), plan.route.points, 0.0, []
    for i, p in enumerate(pts):
        if i:
            d += distance_m((pts[i - 1].lon, pts[i - 1].lat), (p.lon, p.lat)) / 1852
        out.append([round(d, 2), round(float(np.interp(d, [x[0] for x in line], [x[1] for x in line]))), p.name])
    return out


def api_plan(st: "AppState", body: dict) -> dict:
    ortho_ahead.stop(st)
    st.orthos.store.try_again()
    st.log_lines.clear()
    plan = make_plan(st, Route.from_json(body["route"]), Options.from_json(body.get("options") or {}),
                     set(body.get("renew") or []), _wanted_source(body))
    o = st.orthos
    with o.lock:
        o.plan = plan
    return _shown(st, plan)


def _wanted_source(body: dict) -> str | None:
    """source: "" = Automatisch, sonst der Schlüssel einer Quelle. Fehlt die Angabe, gilt die aus den Einstellungen."""
    return None if body.get("source") is None else str(body["source"])


def _shown(st: "AppState", plan: Plan) -> dict:
    """Antwort auf eine Prüfung. Während der Nutzer sie ansieht, wird schon vorgearbeitet."""
    d = _plan_json(st, plan)
    ortho_ahead.start(st, plan)
    return d


def api_ahead(st: "AppState", body: dict) -> dict:
    """Schalter „Schon während der Vorschau laden“ (on), dazu der Halt, sobald ein Plan nicht mehr gilt (version)."""
    o = st.orthos
    if "on" in body:
        st.settings["ortho_ahead"] = bool(body["on"])
        save_settings(st.settings)
        if not body["on"]:
            ortho_ahead.discard(st)
        elif o.plan is not None:
            ortho_ahead.start(st, o.plan)
    elif body.get("version"):
        ortho_ahead.stop(st, str(body["version"]))
    return ortho_ahead.to_json(st)


def _quality(plan: Plan) -> int:
    return PROFILE if plan.samples is not None and not plan.options.vfr else plan.options.max_zl


def _plan_json(st: "AppState", plan: Plan) -> dict:
    new = [t for t in plan.tiles.values() if t.state == "neu"]
    folder = changes.work_dir(st.settings, st.root)
    return {"version": plan.version, "tiles": [t.to_json() for t in plan.tiles.values()], "total": _size(new, lambda t: t.cells),
            "profile": _profile(plan), "marks": _marks(plan), "length_nm": round(plan.route.length_m() / 1852, 1), "folder": str(folder),
            "free_mb": ortho_build.free_mb(folder) + ortho_ahead.size_mb(st), "single_tiles": plan.samples is None, "quality": _quality(plan),
            "qualities": [{**_size(new, lambda t, q=zl: t.choices.get(q, ())), "zl": zl}
                          for zl in (QUALITIES if plan.samples is not None else range(MAX_ZL, MIN_ZL - 1, -1))]}


def api_quality(st: "AppState", body: dict) -> dict:
    """Qualitätsstufe wechseln, ohne die Route neu zu prüfen."""
    o, zl = st.orthos, int(body["zl"])
    with o.lock:
        plan = o.plan
        if plan is None or plan.version != body.get("version"):
            raise ValueError("Der Plan ist nicht mehr aktuell. Bitte noch einmal prüfen.")
        if o.job is not None and not o.job.finished:
            raise ValueError("Es werden gerade Orthos erzeugt.")
        new = Plan(plan.route, replace(plan.options, vfr=zl != PROFILE, max_zl=HIGH_ZL if zl == PROFILE else zl),
                   plan.by_quality.get(zl, plan.samples))
        new.by_quality = plan.by_quality
        new.wishes, new.source = plan.wishes, plan.source
        for k, t in plan.tiles.items():
            if zl not in t.choices and t.state == "neu":
                raise ValueError("Diese Qualitätsstufe gibt es nicht.")
            new.tiles[k] = replace(t, cells=t.choices.get(zl, t.cells))
        o.plan = new
    return _shown(st, new)


def api_tile_plan(st: "AppState", body: dict) -> dict:
    ortho_ahead.stop(st)
    st.orthos.store.try_again()
    st.log_lines.clear()
    wishes = {str(w["tile"]): w for w in body["tiles"]}
    if not 1 <= len(wishes) <= 6:
        raise ValueError("Bitte ein bis sechs Kacheln auswählen.")
    plan = make_tile_plan(st, wishes, _wanted_source(body))
    with st.orthos.lock:
        st.orthos.plan = plan
    return _shown(st, plan)


# ------------------------------------------------------------------ Kachel auf der Karte angeklickt

# Stichproben über die Kachel, von der Mitte nach außen: an Land ist so meist schon der erste Abruf ein Treffer
_SPOTS = sorted(((a / 10, b / 10) for a in (1, 3, 5, 7, 9) for b in (1, 3, 5, 7, 9)), key=lambda p: math.dist(p, (.5, .5)))


def _land_points(st: "AppState", tile: Tile) -> list[tuple[float, float]]:
    """Orte auf dem Land der Kachel, für Inseln und Küsten zwischen den Stichproben."""
    tool = find_dsftool(st.settings.get("dsftool") or None, st.root)
    mesh = _mesh(st.orthos, tool, st.root, tile) if tool else None
    if mesh is None or not len(mesh.land):
        return []
    mid = mesh.land[:, :, :2].mean(1)
    return [(float(lat), float(lon)) for lon, lat in mid[::max(1, len(mid) // 25)]]


def _look_source(st: "AppState", tile: Tile) -> tuple[str | None, bool]:
    """(Name der Bildquelle oder None, ob sich das prüfen ließ)."""
    lat, lon = tile
    first = st.settings.get("ortho_source") or ""
    sources = sorted((s for s in allowed(st.settings) if s.covers(lat, lon, lat + 1, lon + 1)), key=lambda s: (s.key != first, s.extern))
    down: set[str] = set()

    def find(points: list[tuple[float, float]]) -> str | None:
        for s in sources:
            for la, lo in points:
                if s.key in down or not s.covers(la, lo, la, lo):
                    continue
                x, y = tile_xy(la, lo, 14)
                try:
                    data = st.orthos.store.get(s, 14, int(x), int(y))
                except RuntimeError:
                    down.add(s.key)                 # ein ausgefallener Dienst wird nicht an jeder Stelle erneut gefragt
                    continue
                if data and not blank(Image.open(io.BytesIO(data))):
                    return s.title
        return None

    title = find([(lat + a, lon + b) for a, b in _SPOTS])
    if title is None and sources and not down:
        title = find(_land_points(st, tile))
    return title, title is not None or not down


def api_tile_look(st: "AppState", body: dict) -> dict:
    """Sofortauskunft zu angeklickten Kacheln: Gibt es Gelände von X-Plane und freie Luftbilder?"""
    st.orthos.store.try_again()
    names, tiles = _picked(body)
    out = []
    for name, t in zip(names, tiles):
        terrain = global_dsf(st.root, t) is not None
        source, checked = _look_source(st, t) if terrain else (None, True)
        out.append({"tile": name, "terrain": terrain, "source": source, "checked": checked})
    return {"tiles": out}


def _picked(body: dict) -> tuple[list[str], list[Tile]]:
    """Die auf der Karte gewählten Kacheln einer Anfrage."""
    names = [str(n) for n in body.get("tiles") or []]
    if len(names) > 6:
        raise ValueError("Bitte höchstens sechs Kacheln auswählen.")
    tiles = [ortho_tiles.parse_tile(n) for n in names]
    for n, (lat, lon) in zip(names, tiles):
        if not (-90 <= lat < 90 and -180 <= lon < 180):
            raise ValueError(f"Unbekannte Kachel: {n}")
    return names, tiles


# ------------------------------------------------------------------ Bildquelle: einstufen und merken

def _rate_points(st: "AppState", tile: Tile) -> list[tuple[float, float]]:
    """9 Stellen zum Messen, möglichst an Land: über dem Meer fehlen Bilder auch bei guten Quellen."""
    try:
        land = _land_points(st, tile)
    except (OSError, RuntimeError, ValueError):            # ohne lesbares Gelände gleichmäßig über die Kachel
        land = []
    return land[::max(1, len(land) // ortho_rate.SPOTS)][:ortho_rate.SPOTS] if land else ortho_rate.grid(tile)


def api_ortho_rate(st: "AppState", body: dict) -> dict:
    """Die eingeschalteten Bildquellen für diese Kacheln und Detailstufe als gut, mittel oder schlecht."""
    _, tiles = _picked(body)
    zl = int(body.get("zl") or HIGH_ZL)
    if not MIN_ZL <= zl <= MAX_ZL:
        raise ValueError("Diese Detailstufe gibt es nicht.")
    sources = allowed(st.settings)
    places = {t: _rate_points(st, t) for t in tiles if any(s.covers(t[0], t[1], t[0] + 1, t[1] + 1) for s in sources)}
    return {"items": ortho_rate.rate(st.orthos.store, st.orthos.ratings, sources, places, zl)}


def api_ortho_star(st: "AppState", body: dict) -> dict:
    """Lieblingsquelle merken, leer = Automatisch. Dieselbe Einstellung wie „Bevorzugte Quelle“."""
    key = str(body.get("key") or "")
    if key and key not in {s.key for s in catalog(st.settings)}:
        raise ValueError("Diese Bildquelle gibt es nicht.")
    run = st.orthos.ahead
    working = run is not None and run.thread.is_alive()
    st.settings["ortho_source"] = key
    save_settings(st.settings)
    # Die geänderte Einstellung hält die Vorarbeiten an, der angezeigte Plan gilt aber weiter
    if working and run.plan is st.orthos.plan:
        ortho_ahead.start(st, run.plan)
    return {"ortho_source": key}


# ------------------------------------------------------------------ Vorschau

def preview_tile(o: Orthos, z: int, x: int, y: int) -> tuple[bytes, str] | None:
    """Kartenkachel genau in der Schärfe und Farbe, die später in X-Plane liegt."""
    plan = o.plan
    if plan is None or not 10 <= z <= 21:
        return None
    if z < MIN_ZL:                          # aus der gröbsten Stufe, darunter hat der Dienst andere Farben
        hit = _coarse_leaf(plan, z, x, y)
        if hit is None:
            return None
        k = 2 ** (MIN_ZL - z)
        im = o.store.mosaic(hit.source, MIN_ZL, x * k, y * k, k).resize((256, 256), Image.BOX)
        tp = hit
    else:
        found = plan.leaf(z, x, y)
        if found is None:
            return None
        tp, c = found
        if z <= c.zl:
            data = o.store.get(tp.source, z, x, y)
            if data is None:
                return None
            im = Image.open(io.BytesIO(data)).convert("RGB")
        else:
            k = 2 ** (z - c.zl)
            data = o.store.get(tp.source, c.zl, x // k, y // k)
            if data is None:
                return None
            w = 256 / k
            box = (x % k * w, y % k * w, (x % k + 1) * w, (y % k + 1) * w)
            im = Image.open(io.BytesIO(data)).convert("RGB").resize((256, 256), Image.BILINEAR, box)
    bounds = tile_lat(y + 1, z), tile_lon(x, z), tile_lat(y, z), tile_lon(x + 1, z)
    im = apply_tones(im, bounds, tp.tile, tp.tones)
    show = np.zeros((256, 256), np.uint8)
    for t in plan.tiles.values():           # an Kachelgrenzen gehört die Küste zu zwei Rastern
        if t.mask is not None and t.state == "neu":
            show = np.maximum(show, _near_mask(t.mask, bounds))
    if show.min() == 255:
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        return buf.getvalue(), "image/jpeg"
    if show.max() == 0:
        return None
    im.putalpha(Image.fromarray(show))
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=88)
    return buf.getvalue(), "image/webp"


def _coarse_leaf(plan: Plan, z: int, x: int, y: int) -> TilePlan | None:
    for fx, fy in ((.5, .5), (.05, .05), (.95, .05), (.05, .95), (.95, .95)):
        lat, lon = tile_lat(y + fy, z), tile_lon(x + fx, z)
        tp = plan.tiles.get((math.floor(lat), math.floor(lon)))
        if tp is not None and tp.state == "neu":
            return tp
    return None


def _near_mask(mask: LandMask, bounds: tuple[float, float, float, float]) -> np.ndarray:
    s, w, n, e = bounds
    lat, lon = mask.tile
    z = mask.size
    im = Image.fromarray((mask.near * np.uint8(255)))
    box = ((w - lon) * z, (lat + 1 - n) * z, (e - lon) * z, (lat + 1 - s) * z)
    if box[2] <= 0 or box[3] <= 0 or box[0] >= z or box[1] >= z:
        return np.zeros((256, 256), np.uint8)
    return np.asarray(im.transform((256, 256), Image.AFFINE, ((box[2] - box[0]) / 256, 0, box[0], 0, (box[3] - box[1]) / 256, box[1]),
                                   Image.BILINEAR))


def preview_texture(o: Orthos, zl: int, x: int, y: int, size: int) -> bytes | None:
    """Textur für die 3D-Vorschau, an der Küste mit derselben Ausblendung wie in X-Plane."""
    plan, c = o.plan, Cell(zl, x, y)
    hit = plan.leaf(zl, x + TILES // 2, y + TILES // 2) if plan else None
    if hit is None or hit[1] != c:
        return None
    tp = hit[0]
    im = cell_image(o.store, tp.source, c, tp.tile, tp.tones, min(2048, max(256, size)))
    alpha = shore_alpha(c, plan.lands(tp.tile), im.width)
    buf = io.BytesIO()
    if alpha is None:
        im.save(buf, "JPEG", quality=88)
    else:
        im.putalpha(Image.fromarray(ortho_tex.hide_missing(im, alpha)))
        im.save(buf, "WEBP", quality=88)
    return buf.getvalue()


def api_view(st: "AppState", body: dict) -> dict:
    """Gelände und Texturen rund um einen Punkt der Route für die 3D-Vorschau."""
    plan = st.orthos.plan
    if plan is None:
        raise ValueError("Bitte zuerst die Route prüfen.")
    lat0, lon0 = float(body["lat"]), float(body["lon"])
    radius = min(30000.0, float(body.get("radius_m") or 14000))
    mx, my = meters_per_degree(lat0)
    patches = []
    for tp in plan.tiles.values():
        if tp.state != "neu":
            continue
        for c in tp.cells:
            s, w, n, e = c.bounds
            d = math.hypot(max(w - lon0, lon0 - e, 0) * mx, max(s - lat0, lat0 - n, 0) * my)
            if d > radius:
                continue
            k = min(64, max(16, 16 * 2 ** max(0, HIGH_ZL - c.zl)))  # ein Höhenpunkt je rund 100 m
            v = np.linspace(0, 1, k + 1)
            lats = np.array([tile_lat(c.y + TILES * f, c.zl) for f in v])
            lons = w + (e - w) * v
            patches.append({"zl": c.zl, "x": c.x, "y": c.y, "n": k + 1, "dist": round(d),
                            "px": 2048 if d < 2500 else 1024 if d < 7000 else 512,
                            "xs": [round((v - lon0) * mx, 1) for v in lons], "zs": [round((lat0 - v) * my, 1) for v in lats],
                            "h": _heights(plan, lats, lons)})
    ground = [_heights(plan, np.array([float(p[0])]), np.array([float(p[1])]))[0] for p in body.get("points") or []]
    return {"patches": patches, "origin": [lon0, lat0], "version": plan.version, "ground": ground}


def _heights(plan: Plan, lats: np.ndarray, lons: np.ndarray) -> list[float]:
    la, lo = np.meshgrid(lats, lons, indexing="ij")
    out = np.zeros(la.shape)
    for (tlat, tlon), t in plan.tiles.items():
        if t.mesh is None:
            continue
        ok = (la >= tlat) & (la <= tlat + 1) & (lo >= tlon) & (lo <= tlon + 1)
        if not ok.any():
            continue
        e = t.mesh.elevation
        h, w = e.shape
        i, j = (la[ok] - tlat) * (h - 1), (lo[ok] - tlon) * (w - 1)
        i0, j0 = np.minimum(i.astype(int), h - 2), np.minimum(j.astype(int), w - 2)
        fi, fj = i - i0, j - j0
        out[ok] = (e[i0, j0] * (1 - fi) * (1 - fj) + e[i0 + 1, j0] * fi * (1 - fj) + e[i0, j0 + 1] * (1 - fi) * fj
                   + e[i0 + 1, j0 + 1] * fi * fj)
    return [round(float(v), 1) for v in np.maximum(out, 0).ravel()]


# ------------------------------------------------------------------ Erzeugen

def signature(plan: Plan) -> str:
    """Kennung der Bestellung: Nach einem Abbruch geht es damit in derselben Änderung weiter."""
    pts = [(round(p.lat, 6), round(p.lon, 6)) for p in plan.route.points]
    new = sorted(tile_name(t) for t, p in plan.tiles.items() if p.state == "neu")
    chosen = (plan.source,) if plan.source else ()      # andere Quelle: eigene Änderung, keine Reste der alten im Paket
    return hashlib.sha1(repr((pts, plan.options, new, plan.wishes, *chosen)).encode()).hexdigest()[:16]


def _packs_dir(change: changes.Change) -> Path:
    return change.folder / "pakete"


def _change_for(st: "AppState", plan: Plan, title: str) -> changes.Change:
    sig = signature(plan)
    for c in changes.all_changes():
        if c.get("plan") == sig and c["groups"].get("orthos", {}).get("state") == changes.OPEN and c.folder.is_dir():
            st.log(f"Weiter mit „{c['title']}“, fertige Texturen bleiben.")
            return c
    c = changes.new(st.settings, st.root, title or f"Route {plan.route.name}".strip())
    c["plan"] = sig
    c["groups"]["orthos"] = {"state": changes.OPEN, "items": [], "size": 0, "count": "", "note": ""}
    c.save()
    return c


def _only_tile(pack: Path) -> bool:
    return len(list((pack / "Earth nav data").glob("*/*.dsf"))) == 1


def run_job(st: "AppState", job: Job, plan: Plan, overlays: bool, title: str = "", route: Route | None = None) -> None:
    """Orthos, Overlays und den Flugplan der Route in den Arbeitsordner schreiben. In X-Plane ändert sich dabei nichts."""
    root, tool, o = st.root, _tool(st), st.orthos
    todo = [t for t in plan.tiles.values() if t.state == "neu" and t.cells]
    job.total = sum(len(t.cells) for t in todo)
    warnings, base, folders = [], 0, []
    failed = o.store.failed
    o.store.try_again()
    change = _change_for(st, plan, title)
    job.change = change["id"]
    group = change["groups"]["orthos"]
    if early := ortho_ahead.adopt(st, plan, _packs_dir(change)):
        st.log(f"{early} Texturen waren schon während der Vorschau fertig.")
    for tp in todo:
        name = tile_name(tp.tile)
        it = next((i for i in group["items"] if i["tile"] == name), None)
        if it is None:
            pack = PACK_PREFIX + name                       # ein Ordner je Kachel; ein vorhandener gleichen Namens weicht beim Import
            it = {"kind": "pack", "name": pack, "where": str(_packs_dir(change) / pack), "size": 0, "tile": name, "replace": True}
            if tp.existing and _only_tile(Path(tp.existing["folder"])):     # beim Import ausschalten, nicht löschen
                it["replaces_ortho"] = [tp.existing["folder"]]
            group["items"].append(it)
        folder = Path(it["where"])
        folder.mkdir(parents=True, exist_ok=True)
        changes.mark(folder, change, "orthos")
        change.save()
        folders.append(folder)
        job.step = f"Luftbilder {name}"
        st.log(f"{name}: {len(tp.cells)} Texturen aus {tp.source.title}")

        def progress(done: int, _: int, start: int = base) -> None:
            job.done = start + done

        alphas, gaps = ortho_build.build_textures(folder, tp.tile, tp.cells, tp.source, o.store, plan.lands(tp.tile),
                                                  tp.tones, job.stop, progress, st.log)
        base += len(tp.cells)
        if gaps:
            warnings.append(f"{name}: In {len(gaps)} Texturen fehlt auf Land stellenweise das Luftbild.")
        job.step = f"Gelände {name}"
        if not tp.mesh.folder.is_dir():                     # seit der Prüfung importiert: Der Zwischenspeicher ist schon geleert
            tp.mesh = _mesh(o, tool, root, tp.tile)
        out = ortho_build.build_terrain(folder, tool, tp.mesh, tp.cells, tp.source, alphas)
        st.log(f"{name}: Gelände geschrieben ({out.stat().st_size / 1e6:.0f} MB)")
    if overlays:                                    # vor dem Abschluss der Orthos: ein Abbruch lässt sich fortsetzen
        warnings += make_overlays(st, change, list(plan.tiles), job, {t.tile for t in todo})
    if o.store.failed > failed:
        warnings.append(f"{o.store.failed - failed} Bildkacheln ließen sich nicht laden.")
    if route is not None:
        try:
            route_api.add_flightplan(st, change, route)
        except (OSError, ValueError) as ex:             # daran sollen fertige Orthos nicht scheitern
            warnings.append(f"Der Flugplan ließ sich nicht schreiben: {ex}")
    changes.set_group(change, "orthos", folders, f"{job.total} Texturen, {len(folders)} Kachel{'n' if len(folders) != 1 else ''}",
                      note=" ".join(warnings))
    for w in warnings:
        st.log("WARNUNG: " + w)
    st.log(f"Erzeugt: {change['title']}. In X-Plane ist noch nichts geändert.")
    job.result = {"change": change["id"], "title": change["title"], "warnings": warnings}


def make_overlays(st: "AppState", change: changes.Change, tiles: list[Tile], job: Job | None = None,
                  new: set[Tile] = frozenset()) -> list[str]:
    """Overlays für Kacheln mit Orthos in den Arbeitsordner schreiben. new: Orthos derselben Änderung."""
    root, tool = st.root, _tool(st)
    warnings, done = [], []
    earlier = change["groups"].get("overlays")          # nach einem Abbruch in denselben Ordner
    folder = Path(earlier["items"][0]["where"]) if earlier else _packs_dir(change) / OVERLAY_PACK      # immer derselbe Name: Der Import setzt die Kacheln zusammen
    packs = scenery_packs(root)
    for t in tiles:
        if job is not None:
            if job.stop.is_set():
                raise ortho_build.Cancelled
            job.step = f"Overlay {tile_name(t)}"
        if other := existing_overlay(packs, t):         # sonst stünde alles doppelt
            st.log(f"Overlay {tile_name(t)}: „{other.name}“ deckt die Kachel schon ab.")
            continue
        if t not in new and existing_ortho(packs, t) is None:
            if job is None:                             # auf der Route ist das der Normalfall (Meer, keine Bildquelle)
                warnings.append(f"Overlay {tile_name(t)} ausgelassen: Ohne Orthos zeigt X-Plane Straßen, Wälder und Autogen "
                                "dort selbst, mit Overlay stünden sie doppelt.")
            continue
        if ortho_build.build_overlay(root, t, tool, st.orthos.cache, st.log, folder) is None:
            warnings.append(f"Kein Overlay für {tile_name(t)}: X-Planes Standardszenerie fehlt dort.")
        else:
            done.append(t)
    if done:
        changes.set_group(change, "overlays", [folder], ", ".join(tile_name(t) for t in done))
    return warnings


def api_build(st: "AppState", body: dict) -> dict:
    o = st.orthos
    route = Route.from_json(body["route"]) if body.get("route") else None       # fehlt bei einzelnen Kacheln
    with o.lock:
        plan = o.plan
        if plan is None or plan.version != body.get("version"):
            raise ValueError("Der Plan ist nicht mehr aktuell. Bitte die Route noch einmal prüfen.")
        if o.job is not None and not o.job.finished:
            raise ValueError("Es werden bereits Orthos erzeugt.")
        need = _size([t for t in plan.tiles.values() if t.state == "neu"], lambda t: t.cells)["disk_mb"]
        free = ortho_build.free_mb(changes.work_dir(st.settings, st.root)) + ortho_ahead.size_mb(st)
        if need * 1.05 > free:
            raise ValueError(f"Zu wenig Speicherplatz: gebraucht werden rund {need / 1000:.1f} GB, frei sind {free / 1000:.1f} GB. "
                             "In den Einstellungen lässt sich ein anderer Arbeitsordner wählen.")
        _tool(st)
        st.log_lines.clear()
        job = o.job = Job()

    def work() -> None:
        from .server import error_text, log_error
        try:
            run_job(st, job, plan, bool(body.get("overlays")), str(body.get("title") or ""), route)
        except ortho_build.Cancelled:
            job.error = "abgebrochen"
            st.log("Abgebrochen. Fertige Texturen bleiben, beim nächsten Start geht es dort weiter.")
        except Exception as ex:  # noqa: BLE001
            log_error("Ortho-Erzeugung")
            job.error = error_text(ex)
            st.log(f"FEHLER: {job.error}")
        finally:
            job.finished = True

    threading.Thread(target=work, daemon=True, name="orthos").start()
    return job.to_json()


def api_status(st: "AppState", body: dict) -> dict:
    return st.orthos.job.to_json() if st.orthos.job else {"finished": True, "result": None, "error": ""}


def api_cancel(st: "AppState", body: dict) -> dict:
    if st.orthos.job:
        st.orthos.job.stop.set()
    return {}


def free_after_import(st: "AppState", change: changes.Change, groups: list[str]) -> int:
    """Nach gelungenem Import der Orthos: Downloads und entpacktes Gelände dieser Kacheln löschen (Bytes)."""
    group = change["groups"].get("orthos")
    job = st.orthos.job
    if "orthos" not in groups or group is None or group["state"] != changes.ACTIVE or (job is not None and not job.finished):
        return 0
    freed = sum(ortho_build.free_cache(st.orthos.cache, ortho_tiles.parse_tile(i["tile"])) for i in group["items"] if i.get("tile"))
    if freed:
        st.log(f"Zwischenspeicher geleert: {freed / 1e6:.0f} MB")
    return freed


def airport_tiles(ap) -> list[Tile]:
    pts = ap.coordinates()
    return sorted({(math.floor(la), math.floor(lo)) for la, lo in pts})


def overlays_for_airport(st: "AppState", change: changes.Change, ap) -> list[str]:
    """Beim Erzeugen eines Airports: Overlay seiner Kachel(n), ganz ohne Route."""
    return make_overlays(st, change, airport_tiles(ap))


ROUTES = {"/api/route/import": api_import, "/api/route/airport": api_airport, "/api/route/plan": api_plan,
          "/api/route/quality": api_quality, "/api/tiles/plan": api_tile_plan, "/api/tiles/look": api_tile_look, "/api/tiles/ahead": api_ahead,
          "/api/ortho_rate": api_ortho_rate, "/api/ortho_star": api_ortho_star,
          "/api/route/view": api_view, "/api/route/build": api_build, "/api/route/status": api_status,
          "/api/route/cancel": api_cancel}


def get(st: "AppState", path: str, q: dict) -> tuple[bytes, str] | None:
    """Bilder für Karte und 3D-Vorschau"""
    try:
        zl, x, y = (int(q[k][0]) for k in ("z", "x", "y"))
    except (KeyError, ValueError, IndexError):
        return None
    if path == "/api/route/tile":
        return preview_tile(st.orthos, zl, x, y)
    data = preview_texture(st.orthos, zl, x, y, int((q.get("px") or ["1024"])[0]))
    return (data, "image/webp" if data[:4] == b"RIFF" else "image/jpeg") if data else None
