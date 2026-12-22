"""3D-Szene für die Vorschau zusammenstellen (so, wie X-Plane das Projekt bauen würde)."""

from __future__ import annotations

import hashlib
import io
import math
import re
import threading
from pathlib import Path
from typing import Callable

from .base import Assets, BaseItem, BaseScenery, Resolution, dims_text, flat_winding
from .buildings import Building
from .geo import to_local
from .imports import imports_base
from .library import FacadeLibrary
from .models import assets_of
from .mesh3d import Facade, Mesh, facade_meshes, parse_facade, parse_obj8

COLORS = {"hangar": "#8fa7c4", "terminal": "#b9a6d6", "office": "#a8c6c8", "commercial": "#b8c9a8",
          "industrial": "#c9b98f", "residential": "#d6aaa0", "small": "#a7acb5", "tower": "#d6a6c8",
          "generic": "#b0b8c8"}


Report = Callable[[str, Exception], None]      # meldet ein Modell, das sich nicht darstellen lässt


def _quiet(path: str, ex: Exception) -> None:
    pass


class TextureStore:
    """Nur registrierte Dateien dürfen über /api/tex ausgeliefert werden."""

    def __init__(self, cache_dir: Path) -> None:
        self.paths: dict[str, Path] = {}
        self.cache_dir = cache_dir
        self.lock = threading.Lock()

    def key(self, p: Path | None) -> str | None:
        if p is None:
            return None
        k = hashlib.sha1(str(p).encode()).hexdigest()[:16]
        with self.lock:
            self.paths[k] = p
        return k

    def full(self, k: str) -> bytes | None:
        """Textur in voller Größe ohne Transparenz für den Textur-Editor."""
        p = self.paths.get(k)
        if p is None or not p.is_file():
            return None
        from PIL import Image
        with Image.open(p) as im:
            buf = io.BytesIO()
            im.convert("RGBA").convert("RGB").save(buf, "PNG", compress_level=1)
        return buf.getvalue()

    def png(self, k: str, max_px: int = 2048) -> bytes | None:
        p = self.paths.get(k)
        if p is None or not p.is_file():
            return None
        from PIL import Image
        st = p.stat()
        ck = hashlib.sha1(f"{p}|{st.st_mtime}|{max_px}".encode()).hexdigest()[:20]
        out = self.cache_dir / "tex3d" / f"{ck}.png"
        if out.is_file():
            return out.read_bytes()
        with Image.open(p) as im:
            im = im.convert("RGBA")
            if max(im.size) > max_px:
                im.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            im.save(buf, "PNG", compress_level=3)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(buf.getvalue())
        return buf.getvalue()


class MeshStore:
    def __init__(self, cache_dir: Path, textures: TextureStore) -> None:
        self.cache_dir = cache_dir
        self.textures = textures
        self.facades: dict[tuple[Path, int], Facade | None] = {}
        self.objs: dict[str, dict] = {}
        self.base_files: dict[str, Path] = {}      # Modelle der Ausgangsszenerie

    def register(self, p: Path) -> str:
        """Verweis auf eine Modelldatei der Ausgangsszenerie (nur diese liefert /api/mesh aus)."""
        ref = "base/" + hashlib.sha1(str(p).encode()).hexdigest()[:16]
        self.base_files[ref] = p
        return ref

    def facade(self, p: Path) -> Facade | None:
        k = (p, p.stat().st_mtime_ns if p.is_file() else 0)      # eigene Bibliothek: Datei kann sich ändern
        if k not in self.facades:
            try:
                self.facades[k] = parse_facade(p)
            except (OSError, ValueError, IndexError):
                self.facades[k] = None
        return self.facades[k]

    def resolve_ref(self, ref: str, lib: FacadeLibrary | None) -> Path | None:
        m = re.fullmatch(r"imports/([A-Za-z0-9_]+)/objects/([A-Za-z0-9_.-]+\.obj)", ref)
        if m:
            for d in imports_base(self.cache_dir).glob(f"*/{m.group(1)}"):
                f = d / "objects" / m.group(2)
                if f.is_file():
                    return f
            return None
        if ref in self.base_files:
            return self.base_files[ref]
        if lib is not None:
            for p in lib.real_paths.get(ref) or []:
                if Path(p).is_file():
                    return Path(p)
        return None

    def obj_json(self, ref: str, lib: FacadeLibrary | None) -> dict | None:
        p = self.resolve_ref(ref, lib)
        if p is None:
            return None
        key = f"{p}|{p.stat().st_mtime}"
        if key not in self.objs:
            m = parse_obj8(p)
            d = m.to_json(self.textures.key)
            d["lit"] = self.textures.key(m.lit)
            self.objs[key] = d
        return self.objs[key]


def _local(pts, origin) -> list[tuple[float, float]]:
    return [(round(x, 2), round(y, 2)) for x, y in to_local(pts, origin)]


def box_mesh(ring_local: list[tuple[float, float]], height: float) -> Mesh:
    """Ersatzkörper, wenn die Facade nicht lesbar ist."""
    m = Mesh()
    ring = list(ring_local)
    if sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) < 0:
        ring.reverse()
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        b0 = len(m.pos) // 3
        for x, y, h in ((ax, ay, 0), (bx, by, 0), (bx, by, height), (ax, ay, height)):
            m.add_vertex(x, h, -y, 0, 0)
        m.idx += [b0, b0 + 1, b0 + 2, b0, b0 + 2, b0 + 3]
    from .mesh3d import build_roof
    build_roof(m, ring, height, (10, 10))
    return m


def building_scene(buildings: list[Building], imported: list[Building], lib: FacadeLibrary,
                   store: MeshStore, origin: tuple[float, float], report: Report = _quiet) -> dict:
    """{'buildings': [...], 'objects': [...]} mit lokalen Koordinaten um origin (lon, lat)."""
    blds, objs = [], []
    for b in buildings:
        sel = b.osm_id
        if b.obj:
            x, y = to_local([b.pos or b.center], origin)[0]
            dims = dims_text(b.ring, b.model_height_m or b.height_m)
            if b.obj.lower().endswith(".agp"):
                assets = assets_of(lib)
                real = assets.resolve(b.obj)
                try:
                    meshes, parts = agp_geometry(real, assets, store, x, y, b.heading_deg, b.agl) if real else ([], [])
                except Exception as ex:  # noqa: BLE001 – dann eben ein Ersatzkörper
                    report(b.obj, ex)
                    meshes, parts = [], []
                fallback = not meshes and not parts
                if fallback:
                    meshes = [box_mesh(_local(b.ring, origin), b.height_m)]
                blds.append({"id": sel, "name": b.name, "category": b.category, "facade": b.obj,
                             "color": COLORS.get(b.category, COLORS["generic"]), "fallback": fallback,
                             "height": b.model_height_m or b.height_m, "dims": dims, "parts": parts,
                             "meshes": [m.to_json(store.textures.key) for m in meshes]})
                continue
            for o in (b.obj, *b.parts):
                objs.append({"id": sel, "kind": "generated", "ref": o, "x": round(x, 2), "z": round(-y, 2),
                             "heading": b.heading_deg, "name": b.name, "category": b.category, "dims": dims})
            continue
        if not b.facade:
            continue
        lines = [_local(pts, origin) for pts in (b.polys or [b.ring])]
        meshes: list[Mesh] = []
        real = next((Path(p) for p in lib.real_paths.get(b.facade) or [] if Path(p).is_file()), None)
        fac = store.facade(real) if real else None
        if fac is not None:
            try:
                meshes = facade_meshes(fac, lines, b.height_m)
            except Exception as ex:  # noqa: BLE001 – dann eben ein Ersatzkörper
                report(b.facade, ex)
        fallback = not meshes
        if fallback:
            meshes = [box_mesh(_local(b.ring, origin), b.model_height_m or b.height_m)]
        blds.append({"id": sel, "name": b.name, "category": b.category, "facade": b.facade,
                     "color": COLORS.get(b.category, COLORS["generic"]), "fallback": fallback,
                     "height": b.model_height_m or b.height_m,
                     "dims": dims_text(b.ring, b.model_height_m or b.height_m),
                     "meshes": [m.to_json(store.textures.key) for m in meshes]})
    for b in imported:
        x, y = to_local([b.pos or b.center], origin)[0]
        # IDs: "<import>:<n>:<teil>" (Modell) oder "<import>:L<n>" (Bibliotheksobjekt)
        m = re.fullmatch(r"([A-Za-z0-9_]+):(L?)(\d+)(?::\d+)?", b.osm_id)
        sel = f"imp:{m.group(1)}:{'l' if m.group(2) else 'o'}:{m.group(3)}" if m else b.osm_id
        objs.append({"id": sel, "kind": "library" if m and m.group(2) else "import", "ref": b.obj,
                     "x": round(x, 2), "z": round(-y, 2), "heading": b.heading_deg, "name": b.name})
    return {"buildings": blds, "objects": objs}


def base_scene(base: BaseScenery, res: Resolution, store: MeshStore, origin: tuple[float, float],
               describe: dict[str, str], report: Report = _quiet) -> list[dict]:
    """Stehen bleibende Gebäude und Objekte der Ausgangsszenerie für die 3D-Vorschau.

    describe: Kurzbeschreibung je erzeugtem Gebäude (für den Vergleich)."""
    out = []
    for b in res.kept:
        if not b.visible:
            continue
        try:
            meshes, parts = _base_geometry(b, base, store, origin)
        except Exception as ex:  # noqa: BLE001 – dann eben ein Ersatzkörper
            report(b.item.path, ex)
            meshes, parts = [], []
        if not meshes and not parts:
            if len(b.ring) < 3 or not b.building:
                continue
            meshes = [box_mesh(_local(b.ring, origin), b.height)]
            fallback = True
        else:
            fallback = False
        alts = [g for g in res.links.get(b.key) or []]
        out.append({"id": "base:" + b.key, "key": b.key, "building": b.building, "name": b.name,
                    "path": b.item.path, "fallback": fallback,
                    "dims": dims_text(b.ring, b.height) if len(b.ring) >= 3 else "",
                    "alternatives": [{"id": g, "text": describe.get(g, "")} for g in alts],
                    "parts": parts, "meshes": [m.to_json(store.textures.key) for m in meshes]})
    return out


def _part(store: MeshStore, p: Path, x: float, y: float, up: float, heading: float) -> dict:
    return {"ref": store.register(p), "x": round(x, 2), "y": round(up, 2), "z": round(-y, 2),
            "heading": round(heading % 360, 2)}


def _base_geometry(b: BaseItem, base: BaseScenery, store: MeshStore,
                   origin: tuple[float, float]) -> tuple[list[Mesh], list[dict]]:
    assets, it = base.assets, b.item
    real = assets.resolve(it.path)
    if real is None:
        return [], []
    if it.path.lower().endswith(".fac"):
        fac = store.facade(real)
        if fac is None:
            return [], []
        pts, kinds = flat_winding(it.windings[0], fac.ring)
        return facade_meshes(fac, [_local(pts, origin)], it.param or b.height, [kinds]), []
    x0, y0 = to_local([(it.lon, it.lat)], origin)[0]
    ground = 0.0
    if it.elevation is not None and not it.path.lower().endswith(".agp"):
        ground = it.elevation if it.agl else it.elevation - base.elevation_m
        if not -5 < ground < 300:       # unplausibel (Gelände liegt anders als die Platzhöhe)
            ground = 0.0

    if not it.path.lower().endswith(".agp"):
        return [], [_part(store, real, x0, y0, ground, it.heading)]
    return agp_geometry(real, assets, store, x0, y0, it.heading, it.elevation if it.agl else None)


def agp_geometry(real: Path, assets: "Assets", store: MeshStore, x0: float, y0: float, heading: float,
                 agl: float | None) -> tuple[list[Mesh], list[dict]]:
    """Zusammengesetztes Modell (.agp) an einer Stelle: (Netze, Verweise auf Objekte)."""
    agp = assets.agp(real)
    if agp is None:
        return [], []
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)

    def world(x: float, y: float) -> tuple[float, float]:
        return x0 + x * c + y * s, y0 - x * s + y * c

    parts, meshes = [], []
    for o in agp.objects:
        p = assets.resolve(o.path, real.parent)
        if p is not None:
            parts.append(_part(store, p, *world(o.x, o.y), o.lift(agl), heading + o.heading))
    for path, height, pts, kinds in agp.facades:
        p = assets.resolve(path, real.parent)
        fac = store.facade(p) if p else None
        if fac is not None:
            meshes += facade_meshes(fac, [[world(*q) for q in pts]], height, [kinds])
    if len(agp.tile) >= 3:
        m = Mesh(texture=agp.texture)
        for x, y, u, v in agp.tile:
            e, n = world(x, y)
            m.add_vertex(e, 0.04, -n, u, v)
        for i in range(1, len(agp.tile) - 1):
            m.idx += [0, i, i + 1]
        meshes.append(m)
    return meshes, parts
