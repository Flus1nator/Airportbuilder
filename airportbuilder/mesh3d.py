"""Geometrie für die 3D-Vorschau: X-Plane-OBJ8-Modelle und Facades (.fac) als Dreiecksnetze.

Koordinaten der Ausgabe wie in X-Plane-OBJ: x = Osten, y = oben, z = Süden (Meter).
Facades werden so zusammengesetzt wie in X-Plane: pro Wand die SPELLING-Folge, deren Länge
am besten passt, gestreckt auf die Wandlänge; Stockwerk (FLOOR) nach gewünschter Höhe.
Angehängte Zusatzobjekte, gekrümmte Segmente und Animationen werden weggelassen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .imagery import texture_paths


# ------------------------------------------------------------------ OBJ8

@dataclass
class Mesh:
    texture: Path | None = None
    lit: Path | None = None
    pos: list[float] = field(default_factory=list)      # x, y, z, ...
    uv: list[float] = field(default_factory=list)
    nrm: list[float] = field(default_factory=list)
    idx: list[int] = field(default_factory=list)
    blend: bool = False

    def add_vertex(self, x: float, y: float, z: float, u: float, v: float,
                   nx: float = 0.0, ny: float = 1.0, nz: float = 0.0) -> int:
        self.pos += (round(x, 3), round(y, 3), round(z, 3))
        self.uv += (round(u, 4), round(v, 4))
        self.nrm += (round(nx, 3), round(ny, 3), round(nz, 3))
        return len(self.pos) // 3 - 1

    def to_json(self, tex_key) -> dict:
        return {"tex": tex_key(self.texture) if self.texture else None,
                "pos": self.pos, "uv": self.uv, "nrm": self.nrm, "idx": self.idx}


def _resolve_tex(base: Path, name: str) -> Path | None:
    p = base / name.replace("\\", "/")
    for c in (p, p.with_suffix(".dds"), p.with_suffix(".png")):
        if c.is_file():
            return c
    return None


def parse_obj8(path: Path, max_tris: int = 400_000) -> Mesh:
    """Erste LOD eines OBJ8, ohne Animationen; nur benutzte Eckpunkte."""
    mesh = Mesh()
    vts: list[tuple] = []
    idx: list[int] = []
    lod = 0
    text = path.read_text(encoding="utf-8", errors="replace")
    used: dict[int, int] = {}
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        k = t[0]
        if k == "VT" and len(t) >= 9:
            vts.append(tuple(float(x) for x in t[1:9]))
        elif k == "IDX10" or k == "IDX":
            idx.extend(int(x) for x in t[1:])
        elif k == "TEXTURE" and len(t) > 1:
            mesh.texture = _resolve_tex(path.parent, " ".join(t[1:]))
        elif k == "TEXTURE_LIT" and len(t) > 1:
            mesh.lit = _resolve_tex(path.parent, " ".join(t[1:]))
        elif k == "ATTR_LOD":
            lod += 1
        elif k == "TRIS" and len(t) >= 3 and lod <= 1:
            off, cnt = int(t[1]), int(t[2])
            for i in idx[off:off + cnt]:
                if i >= len(vts):
                    continue
                if i not in used:
                    x, y, z, nx, ny, nz, u, v = vts[i]
                    used[i] = mesh.add_vertex(x, y, z, u, v, nx, ny, nz)
                mesh.idx.append(used[i])
            if len(mesh.idx) > 3 * max_tris:
                break
    return mesh


# ------------------------------------------------------------------ Facades

@dataclass
class Segment:
    verts: list[tuple[float, ...]] = field(default_factory=list)   # x y z nx ny nz u v
    idx: list[int] = field(default_factory=list)

    @property
    def zmin(self) -> float:
        return min((v[2] for v in self.verts), default=0.0)

    @property
    def zmax(self) -> float:
        return max((v[2] for v in self.verts), default=0.0)

    @property
    def length(self) -> float:
        return self.zmax - self.zmin


@dataclass
class Wall:
    min_len: float
    max_len: float
    spellings: list[list[int]] = field(default_factory=list)


@dataclass
class Floor:
    roof_height: float = 0.0
    segments: dict[int, Segment] = field(default_factory=dict)
    walls: list[Wall] = field(default_factory=list)


@dataclass
class Facade:
    ring: bool = True
    wall_tex: Path | None = None
    roof_tex: Path | None = None
    roof_scale: tuple[float, float] = (10.0, 10.0)
    roof_mesh: bool = True
    floors: list[Floor] = field(default_factory=list)

    def floor_for(self, height: float) -> Floor | None:
        good = [f for f in self.floors if f.segments and f.walls]
        if not good:
            return None
        if all(f.roof_height == 0 for f in good):
            return good[0]
        return min(good, key=lambda f: abs(f.roof_height - height))


def parse_facade(path: Path) -> Facade:
    fac = Facade()
    shader = "wall"
    floor: Floor | None = None
    seg: Segment | None = None
    wall: Wall | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        t = line.split()
        if not t:
            continue
        k = t[0]
        if k == "VERTEX" and seg is not None and len(t) >= 9:
            seg.verts.append(tuple(float(x) for x in t[1:9]))
        elif k == "IDX" and seg is not None:
            seg.idx.extend(int(x) for x in t[1:])
        elif k == "RING" and len(t) > 1:
            fac.ring = t[1] != "0"
        elif k == "NO_ROOF_MESH":
            fac.roof_mesh = False
        elif k == "SHADER_WALL":
            shader = "wall"
        elif k == "SHADER_ROOF":
            shader = "roof"
        elif k == "TEXTURE" and len(t) > 1:
            p = _resolve_tex(path.parent, " ".join(t[1:]))
            if shader == "roof":
                fac.roof_tex = fac.roof_tex or p
            else:
                fac.wall_tex = fac.wall_tex or p
        elif k == "ROOF_SCALE" and len(t) >= 3:
            try:
                fac.roof_scale = (float(t[1]), float(t[2]))
            except ValueError:
                pass
        elif k == "FLOOR":
            floor = Floor()
            fac.floors.append(floor)
            seg, wall = None, None
        elif k == "ROOF_HEIGHT" and floor is not None and len(t) > 1:
            try:
                floor.roof_height = max(floor.roof_height, float(t[1]))
            except ValueError:
                pass
        elif k == "SEGMENT" and floor is not None and len(t) > 1:
            seg = Segment()
            floor.segments[int(t[1])] = seg
        elif k == "SEGMENT_CURVED":
            seg = None
        elif k == "WALL" and floor is not None and len(t) >= 3:
            seg = None
            try:
                wall = Wall(float(t[1]), float(t[2]))
            except ValueError:
                wall = Wall(0, 1e9)
            floor.walls.append(wall)
        elif k == "SPELLING" and wall is not None:
            try:
                wall.spellings.append([int(x) for x in t[1:]])
            except ValueError:
                pass
    return fac


def _spelling_for(floor: Floor, length: float) -> list[int]:
    walls = [w for w in floor.walls if w.min_len <= length <= w.max_len and w.spellings] or \
        [w for w in floor.walls if w.spellings]
    if not walls:
        return []
    best, best_err = [], None
    for sp in walls[0].spellings:
        total = sum(floor.segments[i].length for i in sp if i in floor.segments)
        if total <= 0:
            continue
        err = abs(math.log(length / total))
        if best_err is None or err < best_err:
            best, best_err = sp, err
    return best


def build_wall(mesh: Mesh, floor: Floor, a: tuple[float, float], b: tuple[float, float]) -> None:
    """Eine Wand von a nach b (Osten/Norden in Metern); außen liegt rechts in Laufrichtung."""
    ln = math.hypot(b[0] - a[0], b[1] - a[1])
    if ln < 0.3:
        return
    sp = _spelling_for(floor, ln)
    total = sum(floor.segments[i].length for i in sp if i in floor.segments)
    if total <= 0:
        return
    k = ln / total
    ue, un = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
    re_, rn = un, -ue                                 # rechts
    d = 0.0
    for i in sp:
        s = floor.segments.get(i)
        if s is None or not s.verts:
            continue
        base = len(mesh.pos) // 3
        zmax = s.zmax
        for x, y, z, nx, ny, nz, u, v in s.verts:
            along = d + (zmax - z) * k
            e = a[0] + ue * along + re_ * x
            n = a[1] + un * along + rn * x
            # Normale: x-Anteil nach rechts, z-Anteil entgegen der Laufrichtung
            ne = re_ * nx - ue * nz
            nn = rn * nx - un * nz
            mesh.add_vertex(e, y, -n, u, v, ne, ny, -nn)
        mesh.idx += [base + j for j in s.idx]
        d += s.length * k


def _triangulate(pts: list[tuple[float, float]]) -> list[tuple[int, int, int]]:
    """Ear clipping für einfache Polygone (CCW)."""
    idx = list(range(len(pts)))
    out = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for j in range(len(idx)):
            i0, i1, i2 = idx[j - 1], idx[j], idx[(j + 1) % len(idx)]
            a, b, c = pts[i0], pts[i1], pts[i2]
            if cross(a, b, c) <= 1e-9:
                continue
            if any(cross(a, b, pts[m]) > 0 and cross(b, c, pts[m]) > 0 and cross(c, a, pts[m]) > 0
                   for m in idx if m not in (i0, i1, i2)):
                continue
            out.append((i0, i1, i2))
            idx.pop(j)
            break
        else:
            break
    if len(idx) == 3:
        out.append(tuple(idx))
    return out


def build_roof(mesh: Mesh, pts: list[tuple[float, float]], height: float, scale: tuple[float, float]) -> None:
    base = len(mesh.pos) // 3
    for e, n in pts:
        mesh.add_vertex(e, height, -n, e / max(scale[0], 0.1), n / max(scale[1], 0.1))
    mesh.idx += [base + i for tri in _triangulate(pts) for i in tri]


def facade_meshes(fac: Facade, local_lines: list[list[tuple[float, float]]], height: float) -> list[Mesh]:
    """Netze einer Facade für die geschriebenen Linien/Ringe (lokale Meter)."""
    floor = fac.floor_for(height)
    walls = Mesh(texture=fac.wall_tex)
    roof = Mesh(texture=fac.roof_tex or fac.wall_tex)
    if floor is None:
        return []
    for pts in local_lines:
        if fac.ring:
            ring = list(pts)
            area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))
            if area < 0:
                ring.reverse()
            for a, b in zip(ring, ring[1:] + ring[:1]):
                build_wall(walls, floor, a, b)
            if fac.roof_mesh and floor.roof_height > 0:
                build_roof(roof, ring, floor.roof_height, fac.roof_scale)
        else:
            for a, b in zip(pts, pts[1:]):
                build_wall(walls, floor, a, b)
    return [m for m in (walls, roof) if m.idx]
