"""3D-Szene für die Vorschau zusammenstellen (so, wie X-Plane das Projekt bauen würde)."""

from __future__ import annotations

import hashlib
import io
import re
import threading
from pathlib import Path

from .buildings import Building
from .geo import to_local
from .imports import imports_base
from .library import FacadeLibrary
from .mesh3d import Facade, Mesh, facade_meshes, parse_facade, parse_obj8

COLORS = {"hangar": "#8fa7c4", "terminal": "#b9a6d6", "office": "#a8c6c8", "commercial": "#b8c9a8",
          "industrial": "#c9b98f", "residential": "#d6aaa0", "small": "#a7acb5", "tower": "#d6a6c8",
          "generic": "#b0b8c8"}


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
        self.facades: dict[Path, Facade | None] = {}
        self.objs: dict[str, dict] = {}

    def facade(self, p: Path) -> Facade | None:
        if p not in self.facades:
            try:
                self.facades[p] = parse_facade(p)
            except (OSError, ValueError):
                self.facades[p] = None
        return self.facades[p]

    def resolve_ref(self, ref: str, lib: FacadeLibrary | None) -> Path | None:
        m = re.fullmatch(r"imports/([A-Za-z0-9_]+)/objects/([A-Za-z0-9_.-]+\.obj)", ref)
        if m:
            for d in imports_base(self.cache_dir).glob(f"*/{m.group(1)}"):
                f = d / "objects" / m.group(2)
                if f.is_file():
                    return f
            return None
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
                   store: MeshStore, origin: tuple[float, float]) -> dict:
    """{'buildings': [...], 'objects': [...]} mit lokalen Koordinaten um origin (lon, lat)."""
    blds, objs = [], []
    for b in buildings:
        sel = b.osm_id
        if b.obj:
            x, y = to_local([b.pos or b.center], origin)[0]
            objs.append({"id": sel, "kind": "generated", "ref": b.obj, "x": round(x, 2), "z": round(-y, 2),
                         "heading": b.heading_deg, "name": b.name})
            continue
        if not b.facade:
            continue
        lines = [_local(pts, origin) for pts in (b.polys or [b.ring])]
        meshes: list[Mesh] = []
        real = next((Path(p) for p in lib.real_paths.get(b.facade) or [] if Path(p).is_file()), None)
        fac = store.facade(real) if real else None
        if fac is not None:
            meshes = facade_meshes(fac, lines, b.height_m)
        fallback = not meshes
        if fallback:
            meshes = [box_mesh(_local(b.ring, origin), b.model_height_m or b.height_m)]
        blds.append({"id": sel, "name": b.name, "category": b.category, "facade": b.facade,
                     "color": COLORS.get(b.category, COLORS["generic"]), "fallback": fallback,
                     "height": b.model_height_m or b.height_m,
                     "meshes": [m.to_json(store.textures.key) for m in meshes]})
    for b in imported:
        x, y = to_local([b.pos or b.center], origin)[0]
        # IDs: "<import>:<n>:<teil>" (Modell) oder "<import>:L<n>" (Bibliotheksobjekt)
        m = re.fullmatch(r"([A-Za-z0-9_]+):(L?)(\d+)(?::\d+)?", b.osm_id)
        sel = f"imp:{m.group(1)}:{'l' if m.group(2) else 'o'}:{m.group(3)}" if m else b.osm_id
        objs.append({"id": sel, "kind": "library" if m and m.group(2) else "import", "ref": b.obj,
                     "x": round(x, 2), "z": round(-y, 2), "heading": b.heading_deg, "name": b.name})
    return {"buildings": blds, "objects": objs}
