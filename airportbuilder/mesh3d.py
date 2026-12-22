"""Geometrie für die 3D-Vorschau: X-Plane-OBJ8-Modelle und Facades (.fac) als Dreiecksnetze.

Koordinaten der Ausgabe wie in X-Plane-OBJ: x = Osten, y = oben, z = Süden (Meter).
Facades werden so zusammengesetzt wie in X-Plane: pro Wand die SPELLING-Folge, deren Länge
am besten passt, gestreckt auf die Wandlänge; Stockwerk (FLOOR) nach gewünschter Höhe.
Facades im älteren Format (Typ 1, X-Plane 8/9) werden aus ihren Texturkacheln gebaut.
Angehängte Zusatzobjekte, gekrümmte Segmente und Animationen werden weggelassen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import cached_property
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
    """Nahansicht (LODs ab 0 m) eines OBJ8, ohne Animationen; nur benutzte Eckpunkte."""
    mesh = Mesh()
    vts: list[tuple] = []
    idx: list[int] = []
    near = True           # LODs, die ab 0 m gelten, zeigt X-Plane gemeinsam
    draped = own_drape = False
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
        elif k == "TEXTURE_DRAPED":
            own_drape = True
        elif k == "ATTR_draped":
            draped = True
        elif k == "ATTR_no_draped":
            draped = False
        elif k == "ATTR_LOD" and len(t) > 1:
            near = float(t[1]) <= 0
        elif k == "TRIS" and len(t) >= 3 and near and not (draped and own_drape):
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

    # erst nach dem Einlesen der Datei abfragen: das Ergebnis wird gemerkt
    @cached_property
    def zmin(self) -> float:
        return min((v[2] for v in self.verts), default=0.0)

    @cached_property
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
class TileWall:
    """Wand einer Typ-1-Facade: Texturkacheln (von, bis) in Texturanteilen."""
    min_len: float
    max_len: float
    scale: tuple[float, float] = (10.0, 10.0)           # Meter je ganzer Textur
    left: list[tuple[float, float]] = field(default_factory=list)
    center: list[tuple[float, float]] = field(default_factory=list)
    right: list[tuple[float, float]] = field(default_factory=list)
    bottom: list[tuple[float, float]] = field(default_factory=list)
    middle: list[tuple[float, float]] = field(default_factory=list)
    top: list[tuple[float, float]] = field(default_factory=list)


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
    tile_walls: list[TileWall] = field(default_factory=list)      # nur Typ 1
    roof_uv: list[tuple[float, float]] = field(default_factory=list)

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
    tile: TileWall | None = None
    tex_size = (1.0, 1.0)
    lods = 0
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
        elif floor is None and k == "LOD":
            lods += 1
            tile = None
        elif floor is None and k == "TEX_SIZE" and len(t) >= 3:
            tex_size = (float(t[1]) or 1.0, float(t[2]) or 1.0)
        elif floor is None and k == "ROOF" and len(t) >= 3 and lods <= 1:
            fac.roof_uv.append((float(t[1]) / tex_size[0], float(t[2]) / tex_size[1]))
        elif floor is None and k == "WALL" and len(t) >= 3 and lods <= 1:
            tile = TileWall(float(t[1]), float(t[2]))
            fac.tile_walls.append(tile)
        elif tile is not None and k == "SCALE" and len(t) >= 3:
            tile.scale = (float(t[1]) or 10.0, float(t[2]) or 10.0)
        elif tile is not None and k in ("LEFT", "CENTER", "RIGHT") and len(t) >= 3:
            getattr(tile, k.lower()).append((float(t[1]) / tex_size[0], float(t[2]) / tex_size[0]))
        elif tile is not None and k in ("BOTTOM", "MIDDLE", "TOP") and len(t) >= 3:
            getattr(tile, k.lower()).append((float(t[1]) / tex_size[1], float(t[2]) / tex_size[1]))
        elif k == "SPELLING" and wall is not None:
            try:
                wall.spellings.append([int(x) for x in t[1:]])
            except ValueError:
                pass
    return fac


def _spelling_for(floor: Floor, length: float, wall: int | None = None) -> list[int]:
    # In der DSF kann je Wand eine bestimmte Wandart vorgegeben sein
    chosen = floor.walls[wall] if wall is not None and 0 <= wall < len(floor.walls) else None
    walls = [chosen] if chosen is not None and chosen.spellings else [w for w in floor.walls if w.min_len <= length <= w.max_len and w.spellings] or \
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


def build_wall(mesh: Mesh, floor: Floor, a: tuple[float, float], b: tuple[float, float],
               wall: int | None = None) -> None:
    """Eine Wand von a nach b (Osten/Norden in Metern); außen liegt rechts in Laufrichtung."""
    ln = math.hypot(b[0] - a[0], b[1] - a[1])
    if ln < 0.3:
        return
    sp = _spelling_for(floor, ln, wall)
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


def _tiles(length: float, scale: float, first: list, repeat: list, last: list) -> list[tuple[float, float, float]]:
    """Kacheln (Breite m, Textur von, bis) für eine Strecke: abwechselnd von beiden Enden,
    die mittleren werden wiederholt, bis die Länge erreicht ist."""
    def size(t):
        return max(abs(t[1] - t[0]) * scale, 0.05)

    head, tail, used = [], [], 0.0
    a, z = list(first), list(reversed(last))
    while a or z:
        for src, dst in ((a, head), (z, tail)):
            if src:
                t = src.pop(0)
                if dst or head or tail:
                    if used + size(t) > length * 1.1:
                        a, z = [], []
                        break
                dst.append(t)
                used += size(t)
    mid = []
    span = sum(size(t) for t in repeat)
    if span > 0 and (length - used > 0.3 * span or not (head or tail)):
        count = min(200 * len(repeat), max(1, round((length - used) / span * len(repeat))))
        mid = [repeat[i % len(repeat)] for i in range(count)]
    return [(size(t), t[0], t[1]) for t in head + mid + tail[::-1]]


def build_tile_wall(mesh: Mesh, w: TileWall, a: tuple[float, float], b: tuple[float, float], height: float) -> float:
    """Wand einer Typ-1-Facade aus Texturkacheln; liefert die gebaute Höhe."""
    ln = math.hypot(b[0] - a[0], b[1] - a[1])
    if ln < 0.05:
        return 0.0
    cols = _tiles(ln, w.scale[0], w.left, w.center, w.right)
    rows = _tiles(height, w.scale[1], w.bottom, w.middle, w.top)
    if not cols or not rows:
        return 0.0
    k = ln / sum(c[0] for c in cols)
    ue, un = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
    y = 0.0
    for rh, t0, t1 in rows:
        d = 0.0
        for cw, s0, s1 in cols:
            base = len(mesh.pos) // 3
            for dd, yy, u, v in ((d, y, s0, t0), (d + cw * k, y, s1, t0),
                                 (d + cw * k, y + rh, s1, t1), (d, y + rh, s0, t1)):
                mesh.add_vertex(a[0] + ue * dd, yy, -(a[1] + un * dd), u, v, un, 0, ue)
            mesh.idx += [base, base + 1, base + 2, base, base + 2, base + 3]
            d += cw * k
        y += rh
    return y


def _tile_roof(mesh: Mesh, ring: list[tuple[float, float]], height: float, uv: list[tuple[float, float]]) -> None:
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    us, vs = [p[0] for p in uv], [p[1] for p in uv]
    dx, dy = max(max(xs) - min(xs), 0.1), max(max(ys) - min(ys), 0.1)
    base = len(mesh.pos) // 3
    for e, n in ring:
        mesh.add_vertex(e, height, -n, min(us) + (e - min(xs)) / dx * (max(us) - min(us)),
                        min(vs) + (n - min(ys)) / dy * (max(vs) - min(vs)))
    mesh.idx += [base + i for tri in _triangulate(ring) for i in tri]


def _edges(pts: list, kinds: list[int] | None, closed: bool) -> tuple[list, list[tuple]]:
    """(Punkte, Wände als (a, b, Wandart)); geschlossene Umrisse immer gegen den Uhrzeigersinn."""
    n = len(pts)
    ks: list = list(kinds) if kinds else [None] * n
    if not closed:
        return pts, [(pts[i], pts[i + 1], ks[i]) for i in range(n - 1)]
    if sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])) < 0:
        pts = pts[::-1]
        ks = [ks[(n - 2 - j) % n] for j in range(n)]
    return pts, [(pts[i], pts[(i + 1) % n], ks[i]) for i in range(n)]


def facade_meshes(fac: Facade, local_lines: list[list[tuple[float, float]]], height: float,
                  wall_kinds: list[list[int] | None] | None = None) -> list[Mesh]:
    """Netze einer Facade für die geschriebenen Linien/Ringe (lokale Meter).

    wall_kinds: je Linie die in der DSF vorgegebene Wandart pro Punkt (sonst automatisch)."""
    walls = Mesh(texture=fac.wall_tex)
    roof = Mesh(texture=fac.roof_tex or fac.wall_tex)
    kinds = wall_kinds or [None] * len(local_lines)
    floor = fac.floor_for(height)
    if floor is None:
        usable = [w for w in fac.tile_walls if (w.left or w.center or w.right) and (w.bottom or w.middle or w.top)]
        if not usable:
            return []
        for pts, ks in zip(local_lines, kinds):
            ring, edges = _edges(list(pts), ks, fac.ring)
            top = 0.0
            for a, b, k in edges:
                ln = math.hypot(b[0] - a[0], b[1] - a[1])
                w = fac.tile_walls[k] if k is not None and 0 <= k < len(fac.tile_walls) else None
                if w not in usable:
                    w = next((x for x in usable if x.min_len <= ln <= x.max_len), usable[0])
                top = max(top, build_tile_wall(walls, w, a, b, height))
            if fac.ring and fac.roof_uv and top > 0:
                _tile_roof(roof, ring, top, fac.roof_uv)
        return [m for m in (walls, roof) if m.idx]
    for pts, ks in zip(local_lines, kinds):
        ring, edges = _edges(list(pts), ks, fac.ring)
        for a, b, k in edges:
            build_wall(walls, floor, a, b, k)
        if fac.ring and fac.roof_mesh and floor.roof_height > 0:
            build_roof(roof, ring, floor.roof_height, fac.roof_scale)
    return [m for m in (walls, roof) if m.idx]


# ------------------------------------------------------------------ AGP (Autogen Point)

@dataclass
class AgpPart:
    path: str
    x: float                 # Osten/Norden in Metern bei Kurs 0
    y: float
    heading: float = 0.0
    dz: float = 0.0
    scraper: tuple[float, float, float] | None = None      # min, max, Stufe: wächst mit der Höhe aus der DSF

    def lift(self, agl: float | None) -> float:
        if self.scraper is None:
            return self.dz
        lo, hi, step = self.scraper
        if agl is None or agl <= lo or step <= 0:
            return 0.0
        return min(hi - lo, math.floor((agl - lo) / step) * step)


@dataclass
class Agp:
    texture: Path | None = None
    tile: list[tuple[float, float, float, float]] = field(default_factory=list)   # x, y, u, v
    objects: list[AgpPart] = field(default_factory=list)
    facades: list[tuple[str, float, list[tuple[float, float]], list[int] | None]] = field(default_factory=list)


def parse_agp(path: Path) -> Agp:
    """Autogen Point: Bodenkachel mit Objekten und Facades (erste Kachel der Datei)."""
    agp = Agp()
    objs: list[str] = []
    facs: list[str] = []
    ts = tt = 1.0                 # Texturgröße in Pixeln
    width: float = 1.0            # Meter je Texturbreite
    rot, hide, tiles, mesh_shader = 0, False, 0, False
    anchor: tuple[float, float] | None = None
    tile_px: list[tuple[float, float]] = []
    raw_objs: list[tuple] = []
    raw_facs: list[tuple] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        t = line.split()
        if not t:
            continue
        k, a = t[0], t[1:]
        try:
            if k == "TEXTURE" and a and not mesh_shader:
                agp.texture = _resolve_tex(path.parent, " ".join(a))
            elif k == "MESH_SHADER":
                mesh_shader = True
            elif k == "TEXTURE_SCALE":
                ts, tt = float(a[0]) or 1.0, float(a[1]) or 1.0
            elif k == "TEXTURE_WIDTH":
                width = float(a[0])
            elif k == "OBJECT" and a:
                objs.append(" ".join(a))
            elif k == "FACADE" and a:
                facs.append(" ".join(a))
            elif k == "HIDE_TILES":
                hide = True
            elif k == "ROTATION":
                rot = int(a[0]) % 4
            elif k == "TILE":
                tiles += 1
                if tiles == 1:
                    x1, y1, x2, y2 = map(float, a[:4])
                    tile_px = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                    anchor = ((x1 + x2) / 2, (y1 + y2) / 2)
            elif tiles > 1:
                continue
            elif k == "ANCHOR_PT":
                anchor = (float(a[0]), float(a[1]))
            elif k == "CROP_POLY":
                v = list(map(float, a))
                tile_px = list(zip(v[::2], v[1::2]))
            elif k in ("OBJ_DRAPED", "OBJ_GRADED"):
                raw_objs.append((float(a[0]), float(a[1]), float(a[2]), 0.0, int(a[3]), None))
            elif k == "OBJ_DELTA":
                raw_objs.append((float(a[0]), float(a[1]), float(a[2]), float(a[3]), int(a[4]), None))
            elif k == "OBJ_SCRAPER":
                raw_objs.append((float(a[0]), float(a[1]), float(a[2]), 0.0, int(a[3]),
                                 (float(a[4]), float(a[5]), float(a[6]))))
            elif k == "FAC":
                v = list(map(float, a[2:]))
                raw_facs.append((int(a[0]), float(a[1]), list(zip(v[::2], v[1::2])), None))
            elif k == "FAC_WALLS":
                v = list(map(float, a[2:]))
                raw_facs.append((int(a[0]), float(a[1]), list(zip(v[::3], v[1::3])), [int(x) for x in v[2::3]]))
        except (ValueError, IndexError):
            continue
    m = width / ts                 # Meter je Pixel (quadratische Pixel)
    ax, ay = anchor or (0.0, 0.0)

    def loc(px: float, py: float) -> tuple[float, float]:
        x, y = (px - ax) * m, (py - ay) * m
        for _ in range(rot):
            x, y = y, -x
        return x, y

    if not hide and agp.texture is not None:
        agp.tile = [(*loc(x, y), x / ts, y / tt) for x, y in tile_px]
    for x, y, r, dz, i, scraper in raw_objs:
        if 0 <= i < len(objs):
            agp.objects.append(AgpPart(objs[i], *loc(x, y), (r + 90 * rot) % 360, dz, scraper))
    for i, h, pts, ks in raw_facs:
        if 0 <= i < len(facs):
            agp.facades.append((facs[i], h, [loc(x, y) for x, y in pts], ks))
    return agp
