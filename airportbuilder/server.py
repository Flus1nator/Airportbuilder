"""Lokaler Webserver für die Oberfläche (nur 127.0.0.1, mit Zufalls-Token gegen fremde Webseiten)."""

from __future__ import annotations

import json
import mimetypes
import secrets
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .aptdat import Airport
from .builder import assign_facades, build_project, default_cache_dir, default_output_dir, load_airport
from .facades import choose_facade, placement_preview
from .geo import expand_bbox, oriented_dims
from .imports import apply_imports, load_import_data, new_import
from .imagery import dds_to_jpeg, find_textures, texture_preview
from .layout import parse_layout, suggest_lighting
from .library import FacadeLibrary, load_library
from .buildings import DEFAULT_HEIGHTS
from .project import CATEGORY_LABELS, Project, ProjectBuilding, collect_buildings, load_project, save_project
from .settings import detect_xplane_roots, is_xplane_root, load_settings, save_settings

WEB_DIR = Path(__file__).resolve().parent / "web"


class AppState:
    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(16)
        self.settings = load_settings()
        if not self.settings.get("xplane_root"):
            roots = detect_xplane_roots()
            if roots:
                self.settings["xplane_root"] = str(roots[0])
        self.airports: dict[str, Airport] = {}
        self.ortho: dict[str, Path] = {}
        self._lib: FacadeLibrary | None = None
        self._lib_root: str | None = None
        self.log_lines: list[str] = []
        self.lock = threading.Lock()
        self.cache_dir = default_cache_dir()

    def log(self, msg: str) -> None:
        with self.lock:
            self.log_lines.append(msg)

    @property
    def root(self) -> Path:
        r = self.settings.get("xplane_root")
        if not r or not is_xplane_root(r):
            raise ValueError("Bitte zuerst den X-Plane-12-Ordner in den Einstellungen wählen.")
        return Path(r)

    def library(self) -> FacadeLibrary:
        if self._lib is None or self._lib_root != str(self.root):
            self._lib = load_library(self.root)
            self._lib_root = str(self.root)
        return self._lib

    def airport(self, icao: str) -> Airport:
        icao = icao.upper()
        if icao not in self.airports:
            self.airports[icao] = load_airport(self.root, icao)
        return self.airports[icao]


# ------------------------------------------------------------------ API-Funktionen

def api_state(st: AppState, _: dict) -> dict:
    return {"version": __version__, "settings": st.settings,
            "detected_roots": [str(p) for p in detect_xplane_roots()],
            "categories": CATEGORY_LABELS, "default_heights": DEFAULT_HEIGHTS}


def api_settings(st: AppState, body: dict) -> dict:
    for k in ("xplane_root", "dsftool", "exclude_autogen", "use_nrw", "margin_m", "only_inside_aerodrome"):
        if k in body:
            st.settings[k] = body[k]
    save_settings(st.settings)
    ok = bool(st.settings.get("xplane_root")) and is_xplane_root(st.settings["xplane_root"])
    return {"settings": st.settings, "xplane_ok": ok}


def api_open(st: AppState, body: dict) -> dict:
    icao = body["icao"].strip().upper()
    st.log_lines.clear()
    st.settings["last_icao"] = icao
    save_settings(st.settings)
    ap = st.airport(icao)
    st.log(f"{ap.icao} {ap.name} geladen")
    project = None if body.get("reload_buildings") else load_project(icao)
    if project is None:
        blds, sources = collect_buildings(
            ap, st.cache_dir, float(st.settings.get("margin_m", 400)),
            bool(st.settings.get("only_inside_aerodrome", True)), bool(st.settings.get("use_nrw", True)),
            log=st.log)
        old = load_project(icao)
        project = Project(icao=icao, buildings=blds, sources=sources,
                          layout_edits=old.layout_edits if old else {"runways": {}, "points": [], "added": []})
        save_project(project)
    layout = parse_layout(ap)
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
    return {"layout": layout, "project": project.to_json(), "ortho": ortho}


def api_save(st: AppState, body: dict) -> dict:
    p = Project.from_json(body["project"])
    path = save_project(p)
    return {"saved": str(path)}


def api_facades(st: AppState, body: dict) -> dict:
    lib = st.library()
    cat = body.get("category", "generic")
    width = body.get("width")
    if body.get("ring") and len(body["ring"]) >= 3:
        width = oriented_dims([tuple(p) for p in body["ring"]])[1]
    auto = None
    if cat == "tower":
        auto = lib.choose_object("tower", 8, body.get("id", "x"))
    if not auto and body.get("ring") and len(body["ring"]) >= 3:
        b = ProjectBuilding(id=str(body.get("id", "x")), ring=body["ring"], category=cat,
                            height_m=float(body.get("height_m") or DEFAULT_HEIGHTS.get(cat, 6.0))).to_building()
        if b:
            auto = choose_facade(b, lib)
    auto = auto or lib.choose(cat, body.get("id", "x"), width or None)
    return {"suggested": lib.candidates(cat)[:200], "auto": auto,
            "all": lib.building_facades() if body.get("include_all") else []}


def api_placement(st: AppState, body: dict) -> dict:
    """Was X-Plane aus den Gebäuden des Projekts tatsächlich baut (Facade, Form, Höhe)."""
    project = Project.from_json(body["project"])
    buildings = [b for b in (pb.to_building() for pb in project.buildings if not pb.excluded) if b]
    buildings, _, replaced, _ = apply_imports(buildings, project.imports, default_cache_dir(), st.log)
    assign_facades(buildings, st.library())
    return {"items": placement_preview(buildings, st.library()), "replaced": sorted(replaced)}


def _import_objects(data: dict) -> list[dict]:
    return [{"name": o["name"], "ring": o["ring"], "building": o["building"], "height_m": o["height_m"],
             "lon": o["lon"], "lat": o["lat"]} for o in data["objects"]]


def api_import(st: AppState, body: dict) -> dict:
    """Fremd-Szenerie (MSFS-Paketordner oder ZIP) umwandeln."""
    source = str(body.get("source", "")).strip().strip('"')
    if not source or not Path(source).exists():
        raise ValueError("Pfad nicht gefunden: " + source)
    st.log_lines.clear()
    entry = new_import(body["icao"], source, default_cache_dir(), st.log)
    data = load_import_data(entry, default_cache_dir())
    return {"entry": entry, "objects": _import_objects(data) if data else [], "log": st.log_lines}


def api_import_data(st: AppState, body: dict) -> dict:
    data = load_import_data(body.get("entry") or {}, default_cache_dir())
    return {"objects": _import_objects(data) if data else [], "missing": data is None}


def api_suggest(st: AppState, body: dict) -> dict:
    return {"edits": suggest_lighting(st.airport(body["icao"]))}


def api_build(st: AppState, body: dict) -> dict:
    project = Project.from_json(body["project"])
    save_project(project)
    st.log_lines.clear()
    dsftool = st.settings.get("dsftool") or None
    res = build_project(project, st.root, dsftool=Path(dsftool) if dsftool else None,
                        exclude_autogen=bool(st.settings.get("exclude_autogen", True)),
                        airport=st.airport(project.icao), log=st.log)
    return {"output_dir": str(res.output_dir), "compiled": res.compiled, "warnings": res.warnings,
            "buildings": len(res.buildings), "log": st.log_lines}


def api_output_dir(st: AppState, body: dict) -> dict:
    return {"output_dir": str(default_output_dir(st.root, body["icao"]))}


POST_ROUTES = {
    "/api/settings": api_settings, "/api/open": api_open, "/api/save": api_save,
    "/api/facades": api_facades, "/api/suggest_lighting": api_suggest, "/api/build": api_build,
    "/api/output_dir": api_output_dir, "/api/placement": api_placement,
    "/api/import": api_import, "/api/import_data": api_import_data,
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
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _authorized(self, query: dict) -> bool:
            tok = self.headers.get("X-Token") or (query.get("t") or [""])[0]
            return secrets.compare_digest(tok, st.token)

        def do_GET(self) -> None:  # noqa: N802
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            path = url.path
            if path in ("/", "/index.html"):
                if not self._authorized(q):
                    return self._send(403, b"Forbidden", "text/plain")
                html = (WEB_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", st.token)
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            if path.startswith("/static/"):
                f = (WEB_DIR / path[len("/static/"):]).resolve()
                if WEB_DIR not in f.parents or not f.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                return self._send(200, f.read_bytes(), ctype, cache=False)
            if not self._authorized(q):
                return self._send(403, b"Forbidden", "text/plain")
            try:
                if path == "/api/state":
                    return self._json(200, api_state(st, {}))
                if path == "/api/log":
                    since = int((q.get("since") or ["0"])[0])
                    return self._json(200, {"lines": st.log_lines[since:], "next": len(st.log_lines)})
                if path.startswith("/ortho/") and path.endswith(".jpg"):
                    key = path[len("/ortho/"):-4]
                    if key not in st.ortho:
                        return self._send(404, b"unknown", "text/plain")
                    jpg = dds_to_jpeg(st.ortho[key], st.cache_dir)
                    return self._send(200, jpg.read_bytes(), "image/jpeg", cache=True)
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
                traceback.print_exc()
                return self._json(500, {"error": str(ex)})

        def do_POST(self) -> None:  # noqa: N802
            url = urllib.parse.urlparse(self.path)
            if not self._authorized(urllib.parse.parse_qs(url.query)):
                return self._send(403, b"Forbidden", "text/plain")
            fn = POST_ROUTES.get(url.path)
            if fn is None:
                return self._send(404, b"not found", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                return self._json(200, fn(st, body))
            except Exception as ex:  # noqa: BLE001
                traceback.print_exc()
                st.log(f"FEHLER: {ex}")
                return self._json(400, {"error": str(ex)})

    return Handler


def start_server(port: int = 0) -> tuple[ThreadingHTTPServer, AppState, str]:
    st = AppState()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={st.token}"
    return srv, st, url
