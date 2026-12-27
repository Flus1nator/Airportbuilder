"""Lokaler Webserver für die Oberfläche (nur 127.0.0.1, mit Zufalls-Token gegen fremde Webseiten)."""

from __future__ import annotations

import contextlib
import errno
import json
import math
import re
import mimetypes
import secrets
import threading
import time
import traceback
import urllib.error
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np

from . import __version__
from .aptdat import Airport
from . import custompack, userlib
from .base import auto_base, connected, dims_text, pack_folder
from .base import sources as list_sources
from .builder import Prepared, assign_facades, build_project, default_cache_dir, load_airport, prepare
from .dsf import find_dsftool
from .facades import placement_preview
from .geo import expand_bbox
from .geo import centroid, point_in_ring
from .imports import load_import_data, new_import, object_edit, replacement_category
from . import airports, objmap
from .landmark_group_api import ROUTES as LANDMARK_GROUP_ROUTES
from .landmarks_api import ROUTES as LANDMARK_ROUTES
from .packtools_api import ROUTES as PACK_ROUTES
from .airfield_api import ROUTES as AIRFIELD_ROUTES
from .library_api import ROUTES as LIBRARY_ROUTES
from .models import subtype_models
from .auto_api import ROUTES as AUTO_ROUTES
from .photo_api import ROUTES as PHOTO_ROUTES
from . import changes, changes_api, claude_api, instance, ortho4xp_import, ortho_api, ortho_sources, ortho_tiles, photo_search, provider_file, refine, region, route_api, savefile, work, workstate
from .xpimport import ROUTES as XP_ROUTES
from .phototex import PhotoStore
from .replace import ROUTES as REPLACE_ROUTES
from .claude_prompt import ROUTES as CLAUDE_PROMPT_ROUTES
from .claude_desktop import ROUTES as CLAUDE_DESKTOP_ROUTES
from .claude_tasks import ROUTES as CLAUDE_TASK_ROUTES
from .claude_airport import ROUTES as CLAUDE_AIRPORT_ROUTES      # meldet auch die Auftragsart an
from . import claude_bridges, claude_landmarks, claude_routes  # noqa: F401  (melden ihre Auftragsarten an)
from .subtypes import SUBTYPES, for_ui
from .scene import MeshStore, TextureStore, base_scene, building_scene
from .imagery import dds_to_jpeg, find_textures, texture_preview
from .layout import parse_layout, suggest_lighting
from .library import FacadeLibrary, load_library
from .buildings import DEFAULT_HEIGHTS
from .project import CATEGORY_LABELS, Project, ProjectBuilding, collect_buildings, load_project, save_project
from .settings import detect_xplane_roots, is_xplane_root, load_settings, save_settings, settings_path

WEB_DIR = Path(__file__).resolve().parent / "web"


class Log(list):
    """Protokoll seit der letzten Aktion. Die Seite merkt sich, wie weit sie gelesen hat: Die Zählung läuft nach clear() weiter,
    sonst erschienen alte Zeilen bei der nächsten Aktion noch einmal."""
    start = 0

    def clear(self) -> None:
        self.start += len(self)
        super().clear()

    def since(self, n: int) -> dict:
        end = self.start + len(self)
        return {"lines": self[max(0, n - self.start):] if n <= end else [], "next": end}


class AppState:
    def __init__(self) -> None:
        self.token = instance.token()        # bleibt über Programmstarts gleich
        self.boot = secrets.token_hex(8)     # je Start neu, sichtbar in /api/ping
        self._settled: set[str] = set()     # X-Plane-Ordner, deren unterbrochene Eingriffe schon geprüft sind
        self._settle_lock = threading.RLock()
        self.browser_mode = False            # Oberfläche läuft im Standardbrowser (kein eigenes Fenster)
        self.pick_folder = None              # Ordnerauswahl des eigenen Fensters (app.py)
        self.pick_save = None                # „Speichern unter“ des eigenen Fensters
        self.quit_event = threading.Event()  # "Beenden" im Browser-Modus
        self.settings = load_settings()
        from .settings import broken_file      # erst nach dem Laden lesen
        if not self.settings.get("xplane_root"):
            roots = detect_xplane_roots()
            if roots:
                self.settings["xplane_root"] = str(roots[0])
        self.airports: dict[str, Airport] = {}
        self.ortho: dict[str, Path] = {}
        self._lib: FacadeLibrary | None = None
        self._lib_root: str | None = None
        self.log_lines = Log()
        self.lock = threading.Lock()
        self.cache_dir = default_cache_dir()
        self.textures = TextureStore(self.cache_dir)
        self.meshes = MeshStore(self.cache_dir, self.textures)
        self.photos = PhotoStore(self.cache_dir / "fotos")
        self.orthos = ortho_api.Orthos(self.cache_dir)
        self.scan: dict[str, dict] = {}               # Vorschläge der letzten Untersuchung (landmarks_api)
        self.region_marks: dict[str, dict] = {}       # Landmarken der letzten Untersuchung einer Region, unabhängig von scan
        self.landmark_choices: dict[str, dict] = {}   # zuletzt gefundene OSM-Gebäude (landmarks_api)
        self.unsaved = False                 # die Seite meldet Ungespeichertes: Fenster nicht ohne Rückfrage schließen
        self.moved = False                   # läuft auf einem Ausweichport
        self.task = None                     # laufender Import oder Rückbau (changes_api.Task)
        self.claude_tasks: dict[str, dict] = {}   # Aufträge „Mit Claude“ (claude_tasks)
        self.auto = None                     # laufende Erzeugung aus Fotos (auto_api.Job)
        if broken_file:
            self.log(f"Die Einstellungen waren beschädigt. Es gelten wieder die Vorgaben; "
                     f"die alte Datei liegt unter {broken_file}.")

    def names(self) -> dict[str, str]:
        return objmap.load_name_index(self.cache_dir / "msfs_names.json")

    def log(self, msg: str) -> None:
        work.step()
        with self.lock:
            self.log_lines.append(msg)

    @property
    def root(self) -> Path:
        r = self.settings.get("xplane_root")
        if not r or not is_xplane_root(r):
            raise ValueError("Bitte zuerst den X-Plane-12-Ordner in den Einstellungen wählen.")
        self._settle(str(r))
        return Path(r)

    def _settle(self, root: str) -> None:
        """Vor dem ersten Zugriff auf eine X-Plane-Installation: einen durch Absturz unterbrochenen Eingriff zurücknehmen."""
        with self._settle_lock:
            if root in self._settled:
                return
            self._settled.add(root)
            try:
                changes.settle_packs(Path(root), self.log, self.settings)
            except Exception as ex:  # noqa: BLE001 - darf den Start nicht verhindern
                self.log(f"Unterbrochene Eingriffe ließen sich nicht prüfen: {ex}")

    def library(self) -> FacadeLibrary:
        if self._lib is None or self._lib_root != str(self.root):
            self._lib = load_library(self.root)
            self._lib_root = str(self.root)
        return self._lib

    def airport(self, icao: str) -> Airport:
        icao = icao.upper()
        if icao not in self.airports:
            self.airports[icao] = airports.cached_airport(self.root, icao) or load_airport(self.root, icao)
        return self.airports[icao]


# ------------------------------------------------------------------ Hilfen

def error_text(ex: BaseException) -> str:
    """Fehlertext für die Oberfläche, nie leer (z. B. bei AssertionError oder MemoryError ohne Text)."""
    if isinstance(ex, (ValueError, RuntimeError)) and str(ex):
        return str(ex)
    if isinstance(ex, OSError) and not isinstance(ex, urllib.error.URLError):
        if ex.errno == errno.ENOSPC:
            return "Auf dem Laufwerk ist kein Platz mehr."
        if isinstance(ex, PermissionError) and ex.filename:
            return f"Kein Zugriff auf „{ex.filename}“. Ist die Datei noch in einem anderen Programm offen, zum Beispiel in X-Plane?"
        if isinstance(ex, FileNotFoundError) and ex.filename:
            return f"„{ex.filename}“ wurde nicht gefunden."
    where = traceback.extract_tb(ex.__traceback__)
    at = f" in {Path(where[-1].filename).name}:{where[-1].lineno}" if where else ""
    return f"{type(ex).__name__}{': ' + str(ex) if str(ex) else ''}{at}"


def log_error(where: str) -> None:
    """Fehler samt Aufrufliste in fehler.log festhalten (die exe hat keine Konsole)."""
    traceback.print_exc()
    try:
        p = settings_path().parent / "fehler.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if p.is_file() and p.stat().st_size < 1_000_000 else "w"
        with open(p, mode, encoding="utf-8", errors="replace") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} Airportbuilder {__version__} {where}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def to_json(data: Any) -> str:
    """JSON ohne NaN/Infinity: die sind in JSON ungültig, der Browser könnte die Antwort nicht lesen."""
    def clean(v: Any) -> Any:
        if isinstance(v, float):
            return v if math.isfinite(v) else 0.0
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        return v

    def plain(v: Any) -> Any:
        """numpy-Werte kennt JSON nicht."""
        if isinstance(v, (np.generic, np.ndarray)):
            return clean(v.tolist())
        raise TypeError(f"Object of type {type(v).__name__} is not JSON serializable")

    try:
        return json.dumps(data, ensure_ascii=False, allow_nan=False, default=plain)
    except ValueError:
        return json.dumps(clean(data), ensure_ascii=False)


# ------------------------------------------------------------------ API-Funktionen

def api_state(st: AppState, _: dict) -> dict:
    from .update import leftovers
    return {"version": __version__, "update_result": leftovers(), "settings": claude_api.public_settings(st.settings), "browser_mode": st.browser_mode,
            "detected_roots": [str(p) for p in detect_xplane_roots()],
            "categories": CATEGORY_LABELS, "default_heights": DEFAULT_HEIGHTS, "subtypes": for_ui(),
            "library_default": str(userlib.default_dir()), "can_pick_folder": st.pick_folder is not None,
            **_sources(st)}


def _sources(st: AppState) -> dict:
    return {"ortho_sources": [{"key": s.key, "title": s.title, "credit": s.credit, "extern": s.extern}
                              for s in ortho_sources.catalog(st.settings)]}


def api_providers(st: AppState, body: dict) -> dict:
    """Weitere Bildanbieter laden: `file` Inhalt einer Anbieterdatei, `dir` Ortho4XP-Ordner (leer: von GitHub),
    `remove` entfernen, `auto` Abfrage beim Start."""
    old = dict(st.settings)
    # Herkunft: "" noch nie geladen, "github", "eigene" (Datei oder Ordner) oder "aus" (entfernt)
    origin = old.get("ortho_provider_origin") or ("eigene" if old.get("ortho_providers") else "")
    new: dict = {"ortho_provider_file": "", "ortho_provider_stamp": ""}
    changed = True
    if body.get("remove"):
        new |= {"ortho_providers": [], "ortho_provider_origin": "aus"}
    elif "file" in body:
        new |= {"ortho_providers": provider_file.read(body["file"]), "ortho_provider_origin": "eigene"}
    elif body.get("dir"):
        new |= {"ortho_providers": ortho4xp_import.read_providers(body["dir"]), "ortho_provider_origin": "eigene"}
    elif body.get("auto") and (origin not in ("", "github") or not old.get("check_updates", True)
                               or time.time() - old.get("ortho_provider_checked", 0) < 86400):
        changed = False
    else:
        found = ortho4xp_import.from_github(old.get("ortho_provider_stamp", "") if origin == "github" and old.get("ortho_providers") else "")
        if body.get("auto") and st.settings.get("ortho_provider_origin") != old.get("ortho_provider_origin"):   # inzwischen selbst gewählt
            return {"changed": False, "settings": claude_api.public_settings(st.settings), **_sources(st)}
        if found:
            new |= {"ortho_providers": found[1], "ortho_provider_stamp": found[0], "ortho_provider_origin": "github"}
        else:
            changed, new = False, {}
        new["ortho_provider_checked"] = time.time()
    if changed and new.get("ortho_providers") and "file" not in body:       # zum Mitnehmen auf einen anderen Rechner
        path = settings_path().with_name("Bildanbieter.json")
        provider_file.write(new["ortho_providers"], path)
        new["ortho_provider_file"] = str(path)
    if changed or "ortho_provider_checked" in new:
        st.settings.update(new)
        save_settings(st.settings)
    return {"changed": changed, "settings": claude_api.public_settings(st.settings), **_sources(st)}


def api_settings(st: AppState, body: dict) -> dict:
    new = dict(st.settings)
    for k in ("xplane_root", "dsftool", "exclude_autogen", "use_nrw", "margin_m", "only_inside_aerodrome",
              "check_updates", "openaip_key", "ortho_dir", "work_dir", "backup_dir", "backup_on", "simbrief_user",
              "ortho_sources", "ortho_source", "photo_sources", "port", "claude_way", "claude_auto"):
        if k in body:
            new[k] = body[k]
    if isinstance(body.get("photo_sources"), dict):      # nur die genannten Quellen ändern, die übrigen bleiben
        new["photo_sources"] = {**(st.settings.get("photo_sources") or {}), **body["photo_sources"]}
    root = body.get("xplane_root")
    if root and root != st.settings.get("xplane_root") and not is_xplane_root(root):
        raise ValueError("Das ist kein X-Plane-12-Ordner. Der bisherige Ordner bleibt eingestellt.")
    if new.get("claude_way") not in (None, "prompt", "desktop", "api"):
        raise ValueError("Diesen Weg zu Claude gibt es nicht.")
    if new.get("port") is not None and not instance.valid(new["port"]):
        raise ValueError("Der Port muss zwischen 1024 und 65535 liegen.")
    changes.check_folders(new)
    st.settings.update(new)
    save_settings(st.settings)
    ok = bool(st.settings.get("xplane_root")) and is_xplane_root(st.settings["xplane_root"])
    return {"settings": claude_api.public_settings(st.settings), "xplane_ok": ok, **_sources(st)}


def api_open(st: AppState, body: dict) -> dict:
    icao = body["icao"].strip().upper()
    st.log_lines.clear()
    st.settings["last_icao"] = icao
    save_settings(st.settings)
    ap = st.airport(icao)
    st.log(f"{ap.icao} {ap.name} geladen")
    def broken(path: Path) -> None:
        st.log(f"Die gespeicherte Bearbeitung von {icao} war beschädigt. Der Flughafen wird neu geladen; "
               f"die alte Datei liegt unter {path}.")

    project = None if body.get("reload_buildings") else load_project(icao, on_broken=broken)
    if project is None:
        failed: list[bool] = []
        blds, sources = collect_buildings(
            ap, st.cache_dir, float(st.settings.get("margin_m", 400)),
            bool(st.settings.get("only_inside_aerodrome", True)), bool(st.settings.get("use_nrw", True)),
            log=st.log, failed=failed)
        old = load_project(icao, on_broken=broken)
        if failed and old and old.buildings:
            project = old                       # das gescheiterte „Neu laden“ ersetzt nichts
        else:
            project = Project(icao=icao, buildings=blds, sources=sources,
                              layout_edits=old.layout_edits if old else {"runways": {}, "points": [], "added": []},
                              base=old.base if old else {}, trees=old.trees if old else {})
            if not failed:                      # sonst bliebe der Flughafen so: Das nächste Öffnen fragt neu
                save_project(project)
    base_sources = list_sources(st.root, icao)
    known = {(s["kind"], s["pack"]) for s in base_sources}
    if (project.base.get("kind"), project.base.get("pack") or "") not in known:
        # neu, aus einer älteren Version oder das Paket gibt es nicht mehr
        project.base = {**auto_base(st.root, icao), "choices": project.base.get("choices") or {}}
    layout = parse_layout(ap, project.layout_edits)
    pts = ap.coordinates()
    bbox = expand_bbox([p[0] for p in pts], [p[1] for p in pts], 1500)
    ortho = []
    try:
        for t in find_textures(st.root, bbox):
            st.ortho[t.key] = t.path
            s, w, n, e = t.bounds
            ortho.append({"key": t.key, "bounds": [[s, w], [n, e]], "zoom": t.zoom, "provider": t.provider})
    except OSError as ex:
        st.log(f"Luftbilder nicht lesbar: {ex}")
    st.log(f"{len(project.buildings)} Gebäude, {len(ortho)} Luftbild-Kacheln")
    return {"layout": layout, "project": project.to_json(), "ortho": ortho, "base_sources": base_sources}


def api_airports(st: AppState, body: dict) -> dict:
    """Alle Flughäfen für die Karte (beim ersten Mal wird die apt.dat durchsucht)."""
    return airports.markers(st.root, st.cache_dir, st.log)


def api_airport_info(st: AppState, body: dict) -> dict:
    return airports.profile(st.root, st.cache_dir, str(body["icao"]))


def api_pick_folder(st: AppState, body: dict) -> dict:
    if st.pick_folder is None:
        raise ValueError("Die Ordnerauswahl gibt es nur im eigenen Fenster. Bitte den Pfad eintippen.")
    return {"path": st.pick_folder(str(body.get("start") or ""))}


def api_save(st: AppState, body: dict) -> dict:
    p = Project.from_json(body["project"])
    path = save_project(p)
    return {"saved": str(path)}


def api_facades(st: AppState, body: dict) -> dict:
    """Modelle zur Auswahl (Facades und fertige Objekte) und die automatische Wahl."""
    lib = st.library()
    cat, sub = body.get("category", "generic"), body.get("subtype") or ""
    auto = None
    if body.get("ring") and len(body["ring"]) >= 3:
        b = ProjectBuilding(id=str(body.get("id", "x")), ring=body["ring"], category=cat, subtype=sub,
                            height_source=str(body.get("height_source") or "manual"),
                            height_m=float(body.get("height_m") or DEFAULT_HEIGHTS.get(cat, 6.0))).to_building()
        if b:
            assign_facades([b], lib)
            auto = b.obj or b.facade
    models = subtype_models(lib, cat, sub) if sub else []
    if not models:
        models = lib.candidates(cat)
        if cat == "tower":                  # ohne Unterkategorie alle Tower anbieten, keine Bürohäuser
            models = sorted({m for k in SUBTYPES["tower"] for m in subtype_models(lib, "tower", k)}) or models
    return {"suggested": models[:300], "auto": auto,
            "all": sorted(set(lib.building_facades()) | {m for m in lib.current_objects() + lib.agps
                                                         if m not in lib.deprecated}) if body.get("include_all") else []}


def api_placement(st: AppState, body: dict) -> dict:
    """Was X-Plane aus den Gebäuden des Projekts tatsächlich baut (Facade, Form, Höhe)."""
    project = Project.from_json(body["project"])
    p = _prepared(st, project)
    res = p.resolution
    return {"items": placement_preview(p.buildings, st.library()), "replaced": sorted(p.replaced),
            "base": _base_info(st, project, p),
            # erzeugte Gebäude, an deren Stelle das Original stehen bleibt bzw. die es ersetzen
            "base_hidden": sorted(res.hidden), "base_replaces": res.replaces}


def _prepared(st: AppState, project: Project) -> Prepared:
    """Gebäude, Importe und Ausgangsszenerie genau so vorbereiten wie beim Bauen."""
    return prepare(project, st.root, st.library(), st.airport(project.icao))


def _base_info(st: AppState, project: Project, p: Prepared) -> dict:
    """Kurzfassung der Ausgangsszenerie für Seitenleiste und 3D-Vorschau."""
    if p.base is None:
        return {"kind": "none"}
    ids = {b.key for b in p.base.items if b.building}
    dropped = [k for k in ids if p.resolution.dropped.get(k) in ("alternative", "entfernt")]
    return {"kind": p.base.kind, "title": p.base.title, "buildings": len(ids),
            "others": sum(b.visible for b in p.base.items) - len(ids),
            "matched": sum(1 for v in p.resolution.links.values() if v), "exchanged": len(dropped),
            "problems": p.base.problems,
            "modified": p.base.kind == "custom" and custompack.is_modified(p.base.folder)}


def api_scene(st: AppState, body: dict) -> dict:
    """Alles für die 3D-Vorschau: Facades als fertige Netze, Objekte als Verweise."""
    project = Project.from_json(body["project"])
    ap = st.airport(project.icao)
    lat0, lon0 = ap.reference_point()
    p = _prepared(st, project)
    bad: set[str] = set()

    def report(path: str, ex: Exception) -> None:
        if path not in bad:
            bad.add(path)
            st.log(f"3D-Vorschau: {path} nicht darstellbar ({error_text(ex)})")

    sc = building_scene(p.buildings, p.imported, st.library(), st.meshes, (lon0, lat0), report)
    sc["origin"] = [lon0, lat0]
    sc["base"], sc["base_info"] = [], _base_info(st, project, p)
    sc["base_replaces"], sc["removed"] = p.resolution.replaces, []
    if p.base is not None:
        text = {pb.id: f"{pb.name or CATEGORY_LABELS.get(pb.category, pb.category)}, "
                       + dims_text([tuple(q) for q in pb.ring], pb.height_m) for pb in project.buildings}
        sc["base"] = base_scene(p.base, p.resolution, st.meshes, (lon0, lat0), text, report)
        names = {b.key: b.name for b in p.base.items}
        sc["removed"] = [{"key": k, "name": names[k]} for k, c in (project.base.get("choices") or {}).items()
                         if c == "removed" and k in names]
    return sc


def api_base_choice(st: AppState, body: dict) -> dict:
    """Ein Gebäude der Ausgangsszenerie austauschen, entfernen oder zurückholen.

    action: "alt" (erzeugtes Gebäude statt des Originals), "original", "removed", oder für alle
    Gebäude "all_alt" / "all_original" / "restore_removed". Statt key geht auch building_id (erzeugtes Gebäude).
    Antwort: neue choices, ggf. ein neu angelegtes Gebäude und IDs, die wieder gebaut werden sollen."""
    project = Project.from_json(body["project"])
    action = body.get("action")
    choices = dict(project.base.get("choices") or {})
    p = _prepared(st, project)
    if p.base is None:
        raise ValueError("Es ist keine Ausgangsszenerie gewählt.")
    links = p.resolution.links
    if action == "all_original":
        return {"choices": {}, "building": None, "include": [], "select": None}
    if action == "all_alt":
        for key, gids in links.items():
            if gids and choices.get(key) != "removed":
                choices[key] = "alt"
        return {"choices": choices, "building": None, "include": [], "select": None}
    if action == "restore_removed":
        return {"choices": {k: c for k, c in choices.items() if c != "removed"}, "building": None, "include": [],
                "select": None}
    gid = body.get("building_id")
    if gid:
        keys = [k for k, gids in links.items() if gid in gids]
    else:
        keys = [body.get("key")]
    items = [b for b in p.base.items if b.key in keys]
    if not items:
        raise ValueError("Das Gebäude gibt es in der Ausgangsszenerie nicht (mehr).")
    if action == "original":
        for k in keys:
            choices.pop(k, None)
        trial = Project.from_json({**body["project"], "base": {**project.base, "choices": choices}})
        if gid and gid not in _prepared(st, trial).resolution.hidden:
            # steht nur da, weil Nachbarn getauscht wurden: diese mit zurücknehmen
            for k in connected(p.resolution, keys):
                if choices.get(k) == "alt":
                    del choices[k]
        return {"choices": choices, "building": None, "include": [], "select": "base:" + items[0].key}
    if action == "removed":
        for b in items:
            choices[b.key] = "removed"
        return {"choices": choices, "building": None, "include": [], "select": None}
    if action != "alt":
        raise ValueError("Unbekannte Aktion.")
    if not any(b.building for b in items):
        raise ValueError("Für dieses Objekt gibt es kein erzeugtes Gebäude.")
    for b in items:
        choices[b.key] = "alt"
    found = [g for b in items for g in links.get(b.key) or []]
    if gid or found:
        return {"choices": choices, "building": None, "include": [], "select": gid or found[0]}
    # Vom Nutzer weggelassenes Gebäude an dieser Stelle wieder aufnehmen
    ring = items[0].ring
    include = [pb.id for pb in project.buildings if pb.excluded and len(pb.ring) >= 3
               and point_in_ring(centroid([tuple(q) for q in pb.ring]), ring)]
    if include:
        return {"choices": choices, "building": None, "include": include, "select": include[0]}
    # Weder amtliche Daten noch OSM kennen das Gebäude: aus dem Grundriss des Originals anlegen
    cat, h = replacement_category({"name": items[0].item.path, "ring": ring,
                                   "height_m": items[0].height})
    pb = ProjectBuilding(id="base:" + items[0].key, ring=[list(q) for q in ring], category=cat, height_m=round(h, 1),
                         source="base", name=items[0].name, height_source="base")
    return {"choices": choices, "building": pb.__dict__, "include": [], "select": pb.id}


def api_base_restore(st: AppState, body: dict) -> dict:
    """Von uns geändertes Custom-Scenery-Paket in den Originalzustand zurückversetzen."""
    folder = pack_folder(st.root, body["icao"], body["pack"])
    if title := changes.edited_by(folder):
        raise ValueError(f"An „{folder.name}“ hat auch der Reiter „Tools“ etwas geändert („{title}“). Bitte diese Änderung zuerst unter „Änderungen“ rückgängig machen.")
    done = custompack.restore(folder)
    if done:
        st.log(f"„{folder.name}“ ist wieder im Originalzustand.")
    return {"restored": done}


def _import_objects(data: dict) -> list[dict]:
    return [{"name": o["name"], "ring": o["ring"], "building": o["building"], "height_m": o["height_m"],
             "lon": o["lon"], "lat": o["lat"], "heading": o.get("heading", 0)} for o in data["objects"]]


def _library_types(st: AppState, data: dict) -> list[dict]:
    """Je MSFS-Bibliotheksobjekt (GUID): Anzahl, Name, aktuelle Zuordnung."""
    lib = st.library()
    user, names, objects = objmap.load_map(), st.names(), lib.current_objects()
    counts: dict[str, int] = {}
    for it in data.get("library") or []:
        counts[it["guid"]] = counts.get(it["guid"], 0) + 1
    out = []
    for g, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        r = objmap.resolve(g, user, names, objects, lib.xp12_path)
        out.append({"guid": g, "count": n, **r})
    return out


def _import_payload(st: AppState, data: dict | None) -> dict:
    if data is None:
        return {"objects": [], "library": [], "types": [], "missing": True}
    lib_items = [{"guid": i["guid"], "lon": i["lon"], "lat": i["lat"], "heading": i["heading"]}
                 for i in data.get("library") or []]
    try:
        types = _library_types(st, data)
    except ValueError:      # X-Plane-Ordner noch nicht gesetzt
        types = []
    return {"objects": _import_objects(data), "library": lib_items, "types": types, "missing": False,
            "old_format": "library" not in data}


def api_import(st: AppState, body: dict) -> dict:
    """Fremd-Szenerie (MSFS-Paketordner oder ZIP) umwandeln."""
    source = str(body.get("source", "")).strip().strip('"')
    if not source or not Path(source).exists():
        raise ValueError("Pfad nicht gefunden: " + source)
    st.log_lines.clear()
    entry = new_import(body["icao"], source, default_cache_dir(), st.log,
                       enhance=bool(body.get("enhance", True)))
    from .project import add_import
    imports = add_import(list(body.get("imports") or []), entry)
    entry = imports[-1]
    data = load_import_data(entry, default_cache_dir())
    return {"entry": entry, "imports": imports, **_import_payload(st, data), "log": st.log_lines}


def api_import_data(st: AppState, body: dict) -> dict:
    return _import_payload(st, load_import_data(body.get("entry") or {}, default_cache_dir()))


def api_import_replace(st: AppState, body: dict) -> dict:
    """Importiertes Modell durch ein Airportbuilder-Gebäude ersetzen.

    Liegt dort schon ein erzeugtes Gebäude, erscheint es wieder; sonst wird eines aus dem
    Grundriss des Modells angelegt (danach im Gebäude-Editor frei anpassbar)."""
    project = Project.from_json(body["project"])
    entry = next((e for e in project.imports if e.get("id") == body["entry_id"]), None)
    data = load_import_data(entry or {}, default_cache_dir())
    if entry is None or data is None:
        raise ValueError("Import nicht gefunden.")
    k = int(body["index"])
    o = data["objects"][k]
    from .imports import _moved
    ring = _moved(o, object_edit(entry, f"o:{k}"))[3]
    if len(ring) < 3:
        raise ValueError("Das Modell hat keine Grundfläche.")
    existing = []
    for pb in project.buildings:
        c = centroid([tuple(p) for p in pb.ring])
        if point_in_ring(c, ring):
            existing.append(pb.id)
    if existing:
        return {"building": None, "existing": existing}
    cat, h = replacement_category(o)
    from .geo import clean_ring
    r = clean_ring(ring)
    pb = ProjectBuilding(id=f"import:{entry['id']}:{k}", ring=[list(p) for p in r], category=cat,
                         height_m=round(h, 1), source="import", name=o.get("name", ""),
                         height_source="import")
    return {"building": pb.__dict__, "existing": []}


def api_libmap(st: AppState, body: dict) -> dict:
    """Zuordnung MSFS-Bibliotheksobjekt -> X-Plane-Objekt speichern (gilt für alle Importe)."""
    m = objmap.load_map()
    g = str(body["guid"])
    if body.get("reset"):
        m.pop(g, None)
    else:
        xp = body.get("xp") or None
        if xp and xp not in st.library().real_paths:
            raise ValueError("Unbekanntes X-Plane-Objekt: " + xp)
        m[g] = {"xp": xp, "vary": bool(body.get("vary")), "heading_offset": float(body.get("heading_offset") or 0),
                "name": str(body.get("name") or "")}
    objmap.save_map(m)
    lib = st.library()
    return {"mapping": objmap.resolve(g, m, st.names(), lib.current_objects(), lib.xp12_path)}


def api_libobjects(st: AppState, body: dict) -> dict:
    return {"objects": st.library().current_objects()}


def api_msfs_scan(st: AppState, body: dict) -> dict:
    """Modellnamen aus der MSFS-Installation lesen (für Zuordnungsvorschläge)."""
    st.log_lines.clear()
    roots = [Path(body["path"])] if body.get("path") else objmap.msfs_package_roots()
    roots = [r for r in roots if r.is_dir()]
    if not roots:
        raise ValueError("Keine MSFS-Installation gefunden. Bitte den Paketordner angeben "
                         "(der Ordner mit „Official“ und „Community“).")
    st.log("Durchsuche " + ", ".join(map(str, roots)) + " …")
    idx = objmap.build_name_index(roots, st.cache_dir / "msfs_names.json", st.log)
    return {"names": len(idx), "roots": [str(r) for r in roots]}


def api_suggest(st: AppState, body: dict) -> dict:
    return {"edits": suggest_lighting(st.airport(body["icao"]))}


def api_build(st: AppState, body: dict) -> dict:
    project = Project.from_json(body["project"])
    save_project(project)
    st.log_lines.clear()
    dsftool = st.settings.get("dsftool") or None
    if find_dsftool(dsftool, st.root) is None:         # Suche vom Programmstart läuft noch oder war erfolglos
        api_tools_check(st, {})
    ap = st.airport(project.icao)
    change = changes.new(st.settings, st.root, f"Airport {project.icao} {ap.name}")
    change["icao"] = project.icao
    try:
        res = build_project(project, st.root, dsftool=Path(dsftool) if dsftool else None,
                            exclude_autogen=bool(st.settings.get("exclude_autogen", True)),
                            airport=ap, log=st.log, stage=change.folder / "pakete")
        count = f"{len(res.buildings) + len(res.imported)} Gebäude"
        if res.edits:
            changes.set_merge(change, "airport", res.output_dir, res.edits, count, res.own)
        else:
            changes.set_group(change, "airport", [res.output_dir], count, replace=True)
        if body.get("overlays"):
            res.warnings += ortho_api.overlays_for_airport(st, change, ap)
    except BaseException:
        changes.discard(change)
        raise
    for old in changes.all_changes():       # überholte, nie importierte Fassungen desselben Airports
        if old["id"] != change["id"] and old.get("icao") == project.icao and not changes.partial(old) \
                and all(g["state"] == changes.READY for g in old["groups"].values()):
            changes.discard(old)
    return {"change": changes_api.view(change), "compiled": res.compiled, "warnings": res.warnings,
            "buildings": len(res.buildings), "log": st.log_lines}


def api_scenery_search(st: AppState, body: dict) -> dict:
    """Kostenlose und Payware-Szenerien für den Airport suchen, nur Verbesserungen liefern."""
    from .aptdat import global_apt_dat
    from .scenery_search import search
    icao = body["icao"].strip().upper()
    ap = st.airport(icao)
    try:
        apt = global_apt_dat(st.root)
    except FileNotFoundError:
        apt = None
    return search(st.root, icao, ap.name, default_cache_dir(), apt_path=apt,
                  refresh=bool(body.get("refresh")), log=st.log)


def api_open_url(st: AppState, body: dict) -> dict:
    """Link im Standardbrowser öffnen (das App-Fenster selbst bleibt beim Airportbuilder)."""
    import webbrowser
    url = str(body.get("url", ""))
    if not re.match(r"^https://[A-Za-z0-9.-]+(/|$)", url):
        raise ValueError("Nur https-Links werden geöffnet.")
    webbrowser.open(url)
    return {"opened": url}


def api_update_check(st: AppState, body: dict) -> dict:
    """Gibt es auf GitHub eine neuere Version?"""
    from . import update
    return update.check()


# ------------------------------------------------------------------ Beenden, Update

def busy_reason(st: AppState) -> str | None:
    """Was ein Beenden gerade abbrechen würde, sonst None."""
    if st.orthos.job is not None and not st.orthos.job.finished:
        return "Orthos werden gerade erzeugt."
    if st.task is not None and not st.task.finished:
        return f"{st.task.step} läuft."
    if st.auto is not None and not st.auto.finished:
        return "Ein Gebäude wird gerade aus Fotos erzeugt."
    return None


def _refusal(st: AppState, body: dict) -> dict | None:
    reason = None if body.get("force") else busy_reason(st)
    return {"busy": reason} if reason else None


def _leave(st: AppState) -> None:
    """Aufträge anhalten, die Antwort ausliefern, dann beenden. Ein angehaltener Ortho-Auftrag vermerkt
    dabei seine fertigen Texturen, deshalb wird auf sein Ende gewartet (höchstens 20 Sekunden)."""
    def run() -> None:
        for job in (st.orthos.job, st.auto):
            if job is not None:
                job.stop.set()
        end = time.monotonic() + 20
        while busy_reason(st) and time.monotonic() < end:
            time.sleep(.1)
        st.quit_event.set()

    threading.Timer(.5, run).start()


def api_busy(st: AppState, body: dict) -> dict:
    """Für die Rückfrage vor „Bearbeitung beenden“, Beenden und Update. keeps: Fertiges bleibt beim Abbruch erhalten."""
    job = st.orthos.job
    return {"busy": busy_reason(st), "keeps": job is not None and not job.finished}


def api_unsaved(st: AppState, body: dict) -> dict:
    st.unsaved = bool(body.get("dirty"))
    return {}


def api_update_install(st: AppState, body: dict) -> dict:
    """Neue Version laden, einspielen und neu starten."""
    from . import update
    if refused := _refusal(st, body):
        return refused
    st.log_lines.clear()
    last = [-1]

    def progress(done: int, size: int) -> None:
        pct = done * 100 // size if size else 0
        if pct // 10 != last[0]:
            last[0] = pct // 10
            st.log(f"  {pct} % von {size / 1e6:.0f} MB")

    res = update.install(progress, st.log)
    _leave(st)                                  # das neue Programm wartet darauf
    return res


def _root_or_none(st: AppState) -> Path | None:
    r = st.settings.get("xplane_root")
    return Path(r) if r and is_xplane_root(r) else None


def api_tools_check(st: AppState, body: dict) -> dict:
    """Beim Start: DSFTool und DDSTool vorhanden? Fehlende aus dem X-Plane-Ordner kopieren."""
    from . import tools
    return tools.ensure(_root_or_none(st), st.log)


def api_tools_download(st: AppState, body: dict) -> dict:
    """Fehlende Werkzeuge von Laminars Server laden (nur auf Knopfdruck)."""
    from . import tools
    st.log_lines.clear()
    return tools.download(st.log)


def api_quit(st: AppState, body: dict) -> dict:
    """Programm beenden: Knopf im Browser, Rückfrage beim Schließen des eigenen Fensters."""
    if refused := _refusal(st, body):
        return refused
    _leave(st)
    return {"quit": True}


POST_ROUTES = {
    "/api/settings": api_settings, "/api/open": api_open, "/api/save": api_save,
    "/api/facades": api_facades, "/api/suggest_lighting": api_suggest, "/api/build": api_build,
    "/api/placement": api_placement,
    "/api/import": api_import, "/api/import_data": api_import_data,
    "/api/import_replace": api_import_replace, "/api/libmap": api_libmap, "/api/libobjects": api_libobjects,
    "/api/msfs_scan": api_msfs_scan, "/api/scene": api_scene,
    "/api/base_choice": api_base_choice, "/api/base_restore": api_base_restore,
    **LIBRARY_ROUTES, **REPLACE_ROUTES, **PHOTO_ROUTES, **AUTO_ROUTES, **XP_ROUTES, **ortho_api.ROUTES,
    **LANDMARK_ROUTES, **LANDMARK_GROUP_ROUTES, **AIRFIELD_ROUTES, **PACK_ROUTES, **changes_api.ROUTES, **ortho_tiles.ROUTES, **route_api.ROUTES,
    **region.ROUTES, **photo_search.ROUTES, **refine.ROUTES, **claude_api.ROUTES, **CLAUDE_PROMPT_ROUTES, **CLAUDE_DESKTOP_ROUTES,
    **CLAUDE_TASK_ROUTES, **CLAUDE_AIRPORT_ROUTES,
    "/api/airports": api_airports, "/api/airport_info": api_airport_info,
    "/api/pick_folder": api_pick_folder, "/api/log/save": savefile.api_save_log,
    "/api/scenery_search": api_scenery_search, "/api/quit": api_quit,
    "/api/busy": api_busy, "/api/unsaved": api_unsaved,
    "/api/tools_check": api_tools_check, "/api/tools_download": api_tools_download,
    "/api/providers": api_providers,
    "/api/update_check": api_update_check, "/api/update_install": api_update_install, "/api/open_url": api_open_url,
    **workstate.ROUTES, **work.ROUTES,
}


def make_handler(st: AppState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # ruhig bleiben
            pass

        def _send(self, code: int, body: bytes, ctype: str, cache: bool = False) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: Any) -> None:
            self._send(code, to_json(data).encode("utf-8"), "application/json; charset=utf-8")

        def _authorized(self, query: dict) -> bool:
            tok = self.headers.get("X-Token") or (query.get("t") or [""])[0]
            return secrets.compare_digest(tok, st.token)

        def _refuse(self, code: int, text: bytes) -> None:
            """Erst den Inhalt der Anfrage abholen: Sonst bricht Windows die Verbindung ab, bevor die Antwort ankommt."""
            length = self.headers.get("Content-Length") or ""
            left = min(int(length), 1 << 20) if length.isdecimal() else 0
            self.connection.settimeout(5)               # wer nur ankündigt und nichts schickt, wartet hier nicht ewig
            with contextlib.suppress(OSError):
                while left > 0 and (part := self.rfile.read1(min(left, 1 << 16))):
                    left -= len(part)
            self._send(code, text, "text/plain")

        def _local(self) -> bool:
            """Der Schlüssel gilt dauerhaft. Eine fremde Seite, deren Name auf 127.0.0.1 zeigt, kommt trotzdem nicht herein."""
            return re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d+)?", self.headers.get("Host") or "", re.I) is not None

        def do_GET(self) -> None:  # noqa: N802
            if not self._local():
                return self._send(403, b"Forbidden", "text/plain")
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            path = url.path
            if path == "/api/ping":              # ohne Schlüssel, verrät deshalb nichts über den Rechner
                return self._json(200, {"app": "airportbuilder", "version": __version__, "boot": st.boot})
            if path in ("/", "/index.html"):
                if not self._authorized(q):
                    return self._send(403, b"Forbidden", "text/plain")
                html = (WEB_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", st.token)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path.startswith("/static/"):
                f = (WEB_DIR / path[len("/static/"):]).resolve()
                if WEB_DIR not in f.parents or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                # Windows liefert für .js teils text/plain aus der Registry; ES-Module brauchen JS
                ctype = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
                         ".html": "text/html", ".png": "image/png", ".svg": "image/svg+xml"}.get(
                    f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self._send(200, f.read_bytes(), ctype, cache=False)
            if not self._authorized(q):
                return self._send(403, b"Forbidden", "text/plain")
            try:
                if path == "/api/state":
                    return self._json(200, api_state(st, {}))
                if path == "/api/log":
                    since = int((q.get("since") or ["0"])[0])
                    return self._json(200, st.log_lines.since(since))
                if path.startswith("/ortho/") and path.endswith(".jpg"):
                    key = path[len("/ortho/"):-4]
                    if key not in st.ortho:
                        return self._send(404, b"unknown", "text/plain")
                    jpg = dds_to_jpeg(st.ortho[key], st.cache_dir)
                    return self._send(200, jpg.read_bytes(), "image/jpeg", cache=True)
                if path in ("/api/route/tile", "/api/route/texture"):
                    hit = ortho_api.get(st, path, q)
                    if hit is None:
                        return self._send(404, b"kein Bild", "text/plain")
                    return self._send(200, hit[0], hit[1], cache=True)
                if path == "/api/mesh":
                    ref = (q.get("ref") or [""])[0]
                    d = st.meshes.obj_json(ref, st.library())
                    if d is None:
                        return self._json(404, {"error": "Modell nicht gefunden: " + ref})
                    return self._json(200, d)
                if path == "/api/tex":
                    png = st.textures.png((q.get("k") or [""])[0])
                    if png is None:
                        return self._send(404, b"keine Textur", "text/plain")
                    return self._send(200, png, "image/png", cache=True)
                if path == "/api/photo":
                    p = st.photos.path((q.get("id") or [""])[0])
                    if not p.is_file():
                        return self._send(404, b"kein Foto", "text/plain")
                    return self._send(200, p.read_bytes(), "image/jpeg", cache=True)
                if path == "/api/tex_full":
                    png = st.textures.full((q.get("k") or [""])[0])
                    if png is None:
                        return self._send(404, b"keine Textur", "text/plain")
                    return self._send(200, png, "image/png")
                if path == "/api/preview":
                    virt = (q.get("path") or [""])[0]
                    reals = st.library().real_paths.get(virt) or []
                    png = None
                    for r in reals:
                        png = texture_preview(r, st.cache_dir)
                        if png:
                            break
                    if not png:
                        return self._send(404, b"keine Vorschau", "text/plain")
                    return self._send(200, png, "image/png", cache=True)
                return self._send(404, b"not found", "text/plain")
            except Exception as ex:  # noqa: BLE001
                log_error(self.path.split("?")[0])
                return self._json(500, {"error": error_text(ex)})

        def do_POST(self) -> None:  # noqa: N802
            url = urllib.parse.urlparse(self.path)
            if not self._local() or not self._authorized(urllib.parse.parse_qs(url.query)):
                return self._refuse(403, b"Forbidden")
            fn = POST_ROUTES.get(url.path)
            if fn is None:
                return self._refuse(404, b"not found")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                with work.running(self.headers.get("X-Job") or ""):
                    data = fn(st, body)
                return self._json(200, data)
            except work.Cancelled as ex:
                return self._json(400, {"error": str(ex), "stopped": True})
            except Exception as ex:  # noqa: BLE001
                log_error(url.path)
                st.log(f"FEHLER: {error_text(ex)}")
                return self._json(400, {"error": error_text(ex)})

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False         # setzt instance.exclusive je nach System
    request_queue_size = 128            # Die Seite lädt viele Dateien gleichzeitig, bei 5 wies Windows einige ab

    def server_bind(self) -> None:
        instance.exclusive(self.socket)
        super().server_bind()


def start_server(port: int = 0) -> tuple[ThreadingHTTPServer, AppState, str]:
    st = AppState()
    srv = Server(("127.0.0.1", port), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={st.token}"
    return srv, st, url
