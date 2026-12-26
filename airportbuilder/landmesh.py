"""Netze und Texturen für Landmarken: Grundkörper, OBJ8-Ausgabe und erzeugte Texturen (keine fremden Bilder).

Koordinaten wie in X-Plane-OBJ: x = Osten, y = oben, z = Süden, in Metern ab dem Einsetzpunkt.
Jedes Material ist ein waagerechter Streifen der Textur. In u wiederholt es sich beliebig oft, senkrecht werden
Flächen an den Kachelgrenzen geteilt."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

import numpy as np
from PIL import Image

Pt = tuple[float, float]
P3 = Sequence[float]
Mat = tuple[str, str]                   # (Art, Farbe "#rrggbb")

ROW, WIDTH, PAD = 64, 256, 3            # Streifenhöhe, Texturbreite und Rand gegen Übersprechen (Pixel)
# Art -> Größe einer Kachel in Metern (Breite, Höhe); Höhe 0: ohne senkrechte Teilung
TILES = {"plain": (8.0, 0.0), "metal": (6.0, 0.0), "lamp": (4.0, 0.0), "rust": (6.0, 0.0),
         "concrete": (12.0, 6.0), "plates": (8.8, 4.86), "brick": (4.0, 2.0), "windows": (9.0, 3.6),
         "brickwindows": (9.0, 4.0), "glass": (6.0, 3.0)}
NAMED = {"black": "#2a2a2a", "grey": "#8a8d8c", "gray": "#8a8d8c", "red": "#a03028", "green": "#4f7f4a",
         "white": "#eeeeee", "blue": "#48657f", "beige": "#cfc5ad", "brown": "#7a5a42", "yellow": "#d8b84a",
         "silver": "#b9bdc1", "lightgrey": "#c2c5c6", "lightgray": "#c2c5c6", "darkgrey": "#55585a",
         "darkgray": "#55585a", "orange": "#c8742e", "maroon": "#6a2a26", "tan": "#c4ab86"}


def color(value: str | None, default: str = "#8a8d8c") -> str:
    """Farbangabe aus OSM als "#rrggbb"; Unbekanntes ergibt den Standard."""
    v = (value or "").strip().lower()
    v = NAMED.get(v, v)
    if len(v) == 4 and v[0] == "#":
        v = "#" + "".join(c * 2 for c in v[1:])
    if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdef" for c in v[1:]):
        return v
    return default


# ------------------------------------------------------------------ Grundrisse

def area(ring: Sequence[Pt]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, [*ring[1:], ring[0]])) / 2


def outline(ring: Sequence[P3]) -> list[Pt]:
    """Offener Ring ohne doppelte Punkte, von oben gesehen gegen den Uhrzeigersinn (z zeigt nach Süden)."""
    out: list[Pt] = []
    for p in ring:
        if not out or math.dist(p, out[-1]) > 0.02:
            out.append((float(p[0]), float(p[1])))
    while len(out) > 1 and math.dist(out[0], out[-1]) <= 0.02:
        out.pop()
    return out if area(out) < 0 else out[::-1]


def triangulate(ring: Sequence[Pt]) -> list[tuple[int, int, int]]:
    """Dreiecke eines einfachen Vielecks (Ohren abschneiden)."""
    idx, out, s = list(range(len(ring))), [], 1 if area(ring) > 0 else -1

    def turn(a: Pt, b: Pt, c: Pt) -> float:
        return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) * s

    while len(idx) > 3:
        for i in range(len(idx)):
            a, b, c = idx[i - 1], idx[i], idx[(i + 1) % len(idx)]
            pa, pb, pc = ring[a], ring[b], ring[c]
            t = turn(pa, pb, pc)
            if abs(t) < 1e-9:           # Punkt auf der Geraden: keine Fläche
                idx.pop(i)
                break
            if t > 0 and not any(turn(pa, pb, ring[k]) >= 0 and turn(pb, pc, ring[k]) >= 0
                                 and turn(pc, pa, ring[k]) >= 0 for k in idx if k not in (a, b, c)):
                out.append((a, b, c))
                idx.pop(i)
                break
        else:                           # überschneidet sich selbst: Rest weglassen
            return out
    return out + ([(idx[0], idx[1], idx[2])] if len(idx) == 3 else [])


# ------------------------------------------------------------------ Netz

def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else np.array((0.0, 1.0, 0.0))


@dataclass
class _Part:
    pos: list[tuple] = field(default_factory=list)
    nrm: list[tuple] = field(default_factory=list)
    uv: list[Pt] = field(default_factory=list)      # in Metern; je drei Ecken ein Dreieck


class Mesh:
    """Dreiecke nach Material. Die Eckenfolge richtet sich nach der Normalen (Außenseite)."""

    def __init__(self) -> None:
        self.parts: dict[Mat, _Part] = {}

    @property
    def triangles(self) -> int:
        return sum(len(p.pos) // 3 for p in self.parts.values())

    def points(self) -> np.ndarray:
        return np.array([q for p in self.parts.values() for q in p.pos], float).reshape(-1, 3)

    def tri(self, mat: Mat, pts: Sequence[P3], nrm: Sequence[P3] | None = None,
            uv: Sequence[Pt] | None = None, out: P3 | None = None) -> None:
        """out: grobe Richtung der Außenseite, wenn keine Normalen angegeben sind."""
        # einzelne Zahlen statt numpy: bei drei Werten rund zehnmal schneller, und ein Bauwerk hat Zehntausende Dreiecke
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = pts = [tuple(map(float, p)) for p in pts]
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        x, y, z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(x * x + y * y + z * z)
        if n < 1e-9:
            return
        if nrm is None:
            face = (x / n, y / n, z / n)
            if out is not None and face[0] * out[0] + face[1] * out[1] + face[2] * out[2] < 0:
                face = (-face[0], -face[1], -face[2])
            nrm = (face, face, face)
        uv = uv or ((0, 0),) * 3
        order = (0, 1, 2)
        if sum(x * m[0] + y * m[1] + z * m[2] for m in nrm) > 0:
            order = (0, 2, 1)           # X-Plane: Vorderseite im Uhrzeigersinn
        part = self.parts.setdefault(mat, _Part())
        for i in order:
            part.pos.append(pts[i])
            part.nrm.append(tuple(float(v) for v in nrm[i]))
            part.uv.append(tuple(float(v) for v in uv[i]))

    def quad(self, mat: Mat, a: P3, b: P3, c: P3, d: P3, nrm: Sequence[P3] | None = None,
             uv: Sequence[Pt] | None = None, out: P3 | None = None) -> None:
        for i, j, k in ((0, 1, 2), (0, 2, 3)):
            p = (a, b, c, d)
            self.tri(mat, (p[i], p[j], p[k]), nrm and (nrm[i], nrm[j], nrm[k]), uv and (uv[i], uv[j], uv[k]), out)

    # -------------------------------------------------------------- Körper

    def wall(self, mat: Mat, a: Pt, b: Pt, y0: float, y1: float, u0: float = 0.0, na: P3 | None = None,
             nb: P3 | None = None, top: tuple[float, float] | None = None) -> None:
        """Senkrechte Wand von a nach b (Außenseite rechts der Laufrichtung bei Ringen aus outline).
        top: abweichende Oberkanten an a und b (schräges Dach)."""
        length = math.dist(a, b)
        if length < 0.02 or y1 <= y0:
            return
        n = ((a[1] - b[1]) / length, 0.0, (b[0] - a[0]) / length)
        na, nb = na or n, nb or n
        step = TILES[mat[0]][1]
        rows = max(1, math.ceil((y1 - y0) / step - 0.02)) if step else 1
        if top:
            rows = 1
        u1 = u0 + length
        for r in range(rows):
            lo, hi = y0 + (y1 - y0) * r / rows, y0 + (y1 - y0) * (r + 1) / rows
            ta, tb = top if top else (hi, hi)
            v = step or 1.0
            va, vb = ((v * (ta - lo) / (hi - lo), v * (tb - lo) / (hi - lo)) if top else (v, v))
            self.quad(mat, (a[0], lo, a[1]), (b[0], lo, b[1]), (b[0], tb, b[1]), (a[0], ta, a[1]),
                      (na, nb, nb, na), ((u0, 0), (u1, 0), (u1, min(vb, v)), (u0, min(va, v))))

    def prism(self, ring: Sequence[P3], y0: float, y1: float, mat: Mat, roof: Mat | None = None, smooth: bool = False,
              tops: Sequence[float] | None = None, floor: bool = False) -> None:
        """Körper mit Grundriss. tops: Höhe der Oberkante je Ringpunkt (nach outline(ring) sortiert)."""
        r = outline(ring)
        n = len(r)
        if n < 3:
            return
        normals: list[P3 | None] = [None] * n
        if smooth:
            c = np.mean(np.array(r), axis=0)
            normals = [tuple(_unit(np.array((p[0] - c[0], 0.0, p[1] - c[1])))) for p in r]
        u = 0.0
        for i in range(n):
            j = (i + 1) % n
            self.wall(mat, r[i], r[j], y0, y1, u, normals[i], normals[j], (tops[i], tops[j]) if tops else None)
            u += math.dist(r[i], r[j])
        for t in triangulate(r):
            self.tri(roof or mat, [(r[k][0], tops[k] if tops else y1, r[k][1]) for k in t], out=(0, 1, 0),
                     uv=[_flat_uv(roof or mat, r[k]) for k in t])
            if floor:
                self.tri(roof or mat, [(r[k][0], y0, r[k][1]) for k in t], out=(0, -1, 0),
                         uv=[_flat_uv(roof or mat, r[k]) for k in t])

    def tube(self, a: P3, b: P3, r: float, mat: Mat, sides: int = 6, r2: float | None = None, caps: bool = False) -> None:
        """Rohr oder Kegelstumpf; vier Seiten ergeben ein Kantprofil mit flachen Seiten."""
        p, q = np.asarray(a, float), np.asarray(b, float)
        length = float(np.linalg.norm(q - p))
        if length < 0.01:
            return
        d = (q - p) / length
        u = _unit(np.cross(d, (0, 1, 0) if abs(d[1]) < 0.95 else (1, 0, 0)))
        v = np.cross(d, u)
        r2 = r if r2 is None else r2
        ring = [math.cos(2 * math.pi * (i + 0.5) / sides) * u + math.sin(2 * math.pi * (i + 0.5) / sides) * v
                for i in range(sides + 1)]
        for i in range(sides):
            o, o2 = ring[i], ring[i + 1]
            nrm = None if sides <= 4 else (o, o2, o2, o)
            self.quad(mat, p + o * r, p + o2 * r, q + o2 * r2, q + o * r2, nrm,
                      ((0, i), (0, i + 1), (length, i + 1), (length, i)), out=o + o2)
        if caps:
            for end, rad, s in ((p, r, -1), (q, r2, 1)):
                for i in range(sides):
                    self.tri(mat, (end, end + ring[i] * rad, end + ring[i + 1] * rad), out=d * s)

    def lathe(self, center: Pt, profile: Sequence[Pt], mat: Mat | Callable[[float], Mat], sides: int = 24) -> None:
        """Drehkörper: profile = (Radius, Höhe) von unten nach oben."""
        cx, cz = center
        for (r0, y0), (r1, y1) in zip(profile, profile[1:]):
            m = mat((y0 + y1) / 2) if callable(mat) else mat
            ny, nr = r0 - r1, y1 - y0
            k = math.hypot(ny, nr) or 1.0
            step = TILES[m[0]][1]
            rows = max(1, math.ceil(abs(y1 - y0) / step - 0.02)) if step else 1
            for q in range(rows):
                f0, f1 = q / rows, (q + 1) / rows
                a0, a1 = r0 + (r1 - r0) * f0, r0 + (r1 - r0) * f1
                b0, b1 = y0 + (y1 - y0) * f0, y0 + (y1 - y0) * f1
                for i in range(sides):
                    t0, t1 = 2 * math.pi * i / sides, 2 * math.pi * (i + 1) / sides
                    n0, n1 = ((math.cos(t) * nr / k, ny / k, math.sin(t) * nr / k) for t in (t0, t1))
                    rad = max(r0, r1)
                    self.quad(m, (cx + a0 * math.cos(t0), b0, cz + a0 * math.sin(t0)),
                              (cx + a0 * math.cos(t1), b0, cz + a0 * math.sin(t1)),
                              (cx + a1 * math.cos(t1), b1, cz + a1 * math.sin(t1)),
                              (cx + a1 * math.cos(t0), b1, cz + a1 * math.sin(t0)), (n0, n1, n1, n0),
                              ((t0 * rad, 0), (t1 * rad, 0), (t1 * rad, step or 1), (t0 * rad, step or 1)))

    def ellipsoid(self, c: P3, r: P3, mat: Mat, sides: int = 12, rows: int = 8) -> None:
        def at(i: int, j: int) -> tuple[P3, P3]:
            la, lo = math.pi * (j / rows - 0.5), 2 * math.pi * i / sides
            d = (math.cos(la) * math.cos(lo), math.sin(la), math.cos(la) * math.sin(lo))
            return ([c[k] + r[k] * d[k] for k in range(3)], tuple(_unit(np.array([d[k] / r[k] for k in range(3)]))))
        for i in range(sides):
            for j in range(rows):
                q = [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)]
                self.quad(mat, *(p for p, _ in q), [n for _, n in q])

    def path(self, pts: Sequence[P3], r: float, mat: Mat, sides: int = 6) -> None:
        for a, b in zip(pts, pts[1:]):
            self.tube(a, b, r, mat, sides)

    def lattice(self, a: P3, b: P3, size: float, mat: Mat, chord: float = 0.12, end: float | None = None,
                panel: float = 1.6) -> None:
        """Fachwerkträger mit vier Gurten und Streben. end: Breite an den Enden (sonst überall gleich)."""
        p, q = np.asarray(a, float), np.asarray(b, float)
        length = float(np.linalg.norm(q - p))
        d = (q - p) / length
        u = _unit(np.cross(d, (0, 1, 0) if abs(d[1]) < 0.95 else (1, 0, 0)))
        v = np.cross(d, u)
        n = max(2, round(length / (size * panel)))
        end = size if end is None else end
        frames = []
        for i in range(n + 1):
            t = i / n
            s = (end + (size - end) * min(1.0, 4 * t, 4 * (1 - t))) / 2
            c = p + d * length * t
            frames.append([c + u * s + v * s, c - u * s + v * s, c - u * s - v * s, c + u * s - v * s])
        for i, (f, g) in enumerate(zip(frames, frames[1:])):
            for k in range(4):
                self.tube(f[k], g[k], chord, mat, 4)
                m = (k + 1) % 4
                self.tube(*((f[k], g[m]) if i % 2 else (f[m], g[k])), chord * 0.55, mat, 3)

    # -------------------------------------------------------------- Ausgabe

    def json(self, texture: str) -> dict:
        """Ein Netz für die 3D-Vorschau (texture: Verweis, den die Oberfläche lädt)."""
        pos, nrm, uv = [], [], []
        for _, p, coords in self._placed():
            pos += [round(v, 3) for q in p.pos for v in q]
            nrm += [round(v, 3) for q in p.nrm for v in q]
            uv += [round(v, 5) for q in coords for v in q]
        return {"tex": texture, "pos": pos, "nrm": nrm, "uv": uv, "idx": list(range(len(pos) // 3))}

    def _placed(self) -> Iterable[tuple[Mat, _Part, list[Pt]]]:
        mats = list(self.parts)
        height = texture_height(len(mats))
        for row, mat in enumerate(mats):
            p, (tw, th) = self.parts[mat], TILES[mat[0]]
            v0, dv = 1 - ((row + 1) * ROW - PAD) / height, (ROW - 2 * PAD) / height
            yield mat, p, [(u / tw, v0 + dv * (min(1.0, max(0.0, v / th)) if th else 0.5)) for u, v in p.uv]

    def obj8(self, texture: str, lit: str | None) -> str:
        """OBJ8 ohne doppelte Ecken."""
        verts: dict[str, int] = {}
        idx: list[int] = []
        for _, p, coords in self._placed():
            for (x, y, z), (nx, ny, nz), (u, v) in zip(p.pos, p.nrm, coords):
                line = f"VT {x:.3f} {y:.3f} {z:.3f} {nx:.3f} {ny:.3f} {nz:.3f} {u:.4f} {v:.4f}"
                idx.append(verts.setdefault(line, len(verts)))
        out = ["I", "800", "OBJ", "", f"TEXTURE {texture}"] + ([f"TEXTURE_LIT {lit}"] if lit else [])
        out += [f"POINT_COUNTS {len(verts)} 0 0 {len(idx)}", "", *verts, ""]
        full = len(idx) // 10 * 10
        out += ["IDX10 " + " ".join(map(str, idx[k:k + 10])) for k in range(0, full, 10)]
        out += [f"IDX {i}" for i in idx[full:]]
        # weithin sichtbar: ohne eigene Angabe blendet X-Plane schlanke Modelle zu früh aus
        return "\n".join(out + ["", "ATTR_LOD 0 40000", f"TRIS 0 {len(idx)}", ""])


def _flat_uv(mat: Mat, p: Pt) -> Pt:
    """Waagerechte Fläche: v pendelt, damit die Kachel nicht verlassen wird."""
    th = TILES[mat[0]][1]
    if not th:
        return p[0], 0.0
    return p[0], th / 2


# ------------------------------------------------------------------ Texturen

def texture_height(rows: int) -> int:
    h = ROW
    while h < rows * ROW:
        h *= 2
    return h


def _rgb(hexa: str) -> np.ndarray:
    return np.array([int(hexa[i:i + 2], 16) for i in (1, 3, 5)], float)


def _strip(kind: str, hexa: str, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Bild und Nachtbild eines Streifens (ohne Rand), waagerecht nahtlos."""
    h, w = ROW - 2 * PAD, WIDTH
    base = np.ones((h, w, 3)) * _rgb(hexa)
    lit = np.zeros((h, w, 3))
    x, y = np.arange(w), np.arange(h)[:, None]
    grain = rng.normal(0, 1, (h, w))
    waves = sum(np.sin(2 * math.pi * (k * x / w + rng.random())) * rng.random() for k in (1, 2, 5, 9))
    gain = 1 + 0.012 * grain + 0.018 * waves

    def cells(nx: int, ny: int, gap_x: int, gap_y: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Fensterraster: Maske, Spalten- und Zeilennummer."""
        cx, cy = w / nx, h / ny
        inside = (x % cx >= gap_x) & (x % cx < cx - gap_x) & (y % cy >= gap_y) & (y % cy < cy - gap_y)
        return inside, (x // cx).astype(int) * np.ones_like(y), (y // cy).astype(int) * np.ones_like(x)

    if kind == "plates":                    # genietete Blechschüsse mit Stützen (Scheibengasbehälter)
        sheet = np.floor(y * 6 / h)
        gain = gain * (1 + 0.05 * rng.normal(0, 1, 6)[sheet.astype(int)]) * np.where(y * 6 % h < 7, 0.86, 1.0)
        gain = gain * np.where(x % w < 5, 0.72, 1.0) * np.where((x >= 5) & (x < 8), 1.12, 1.0)
    elif kind == "concrete":
        gain = gain * np.where(y < 1, 0.85, 1.0) * np.where(x % 64 < 1, 0.92, 1.0)
        streak = np.repeat(rng.normal(0, 0.03, w // 4), 4)
        gain = gain * (1 + streak * (0.4 + 0.6 * y / h))
    elif kind == "rust":
        spots = np.repeat(np.repeat(rng.normal(0, 0.09, (h // 4 + 1, w // 8)), 4, 0)[:h], 8, 1)
        gain = gain * (1 + spots + 0.04 * grain)
    elif kind in ("brick", "brickwindows"):
        courses = 28 if kind == "brick" else 29
        row = np.floor(y * courses / h).astype(int)
        gain = gain * (1 + 0.06 * rng.normal(0, 1, courses)[row]) * np.where(row % 2, 0.95, 1.04) * (1 + 0.04 * grain)
    if kind in ("windows", "brickwindows"):
        inside, col, _ = cells(6, 1, 9, 13 if kind == "windows" else 12)
        glass = np.array((52, 64, 76), float) * (1 + 0.25 * rng.random(6)[col % 6])[..., None]
        base = np.where(inside[..., None], glass, base)
        on = np.array((1, 0, 1, 0, 0, 1))[col % 6] * inside
        lit = on[..., None] * np.array((235, 196, 128), float)
        bar = inside & ((x % (w / 6)).astype(int) == int(w / 12))
        base = np.where(bar[..., None], _rgb(hexa) * 0.9, base)
    elif kind == "glass":
        inside, col, line = cells(8, 2, 2, 2)
        shade = 1 + 0.22 * rng.normal(0, 1, (2, 8))[line % 2, col % 8]
        sky = np.array((214, 228, 238), float) * 0.25
        base = np.where(inside[..., None], (base * 0.8 + sky) * np.clip(shade, 0.6, 1.3)[..., None], base * 0.45)
        lit = (inside * (rng.random((2, 8)) > 0.55)[line % 2, col % 8])[..., None] * np.array((190, 172, 128), float)
    elif kind == "lamp":
        lit = base.copy()
    return np.clip(base * gain[..., None], 0, 255), np.clip(lit, 0, 255)


def textures(mesh: Mesh) -> tuple[Image.Image, Image.Image | None]:
    """Textur und Nachttextur (nur wenn etwas leuchtet) zu einem Netz."""
    h = texture_height(len(mesh.parts))
    day, night = np.zeros((h, WIDTH, 3), np.uint8), np.zeros((h, WIDTH, 3), np.uint8)
    for row, (kind, hexa) in enumerate(mesh.parts):
        rng = np.random.default_rng(int(hexa[1:], 16) + len(kind))
        for img, part in zip((day, night), _strip(kind, hexa, rng)):
            strip = np.pad(part.astype(np.uint8), ((PAD, PAD), (0, 0), (0, 0)), mode="edge")
            img[row * ROW:(row + 1) * ROW] = strip
    return Image.fromarray(day), Image.fromarray(night) if night.any() else None


def write(mesh: Mesh, folder: Path, name: str) -> list[Path]:
    """OBJ und Texturen eines Netzes in einen Ordner schreiben."""
    folder.mkdir(parents=True, exist_ok=True)
    day, night = textures(mesh)
    files = [folder / f"{name}.obj", folder / f"{name}.png"]
    day.save(files[1])
    lit = folder / f"{name}_LIT.png"
    if night:
        night.save(lit)
        files.append(lit)
    files[0].write_text(mesh.obj8(files[1].name, lit.name if night else None), encoding="ascii", newline="\n")
    return files
