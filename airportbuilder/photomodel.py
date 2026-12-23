"""Gebäude aus Baukörpern: Geometrie für „Gebäude aus Fotos“.

Eine Vorlage ("recipe") besteht aus Baukörpern (Quader, Rundbau, Vieleck, freier Grundriss). Jede Wand und
jedes Dach ist eine Fläche mit eigenem Bild in Metern, auf das phototex.py Material, Fotos, Fenster usw. malt.

Koordinaten der Vorlage: x nach rechts, y nach hinten, z nach oben (Meter). „Vorne“ zeigt nach -y.
In X-Plane (Kurs 0) heißt das: x = Osten, y = Norden."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .mesh3d import Mesh, _triangulate

Pt = tuple[float, float]
MERGE_DEG, MERGE_M = 32.0, 3.0          # kurze Kanten mit kleinem Knick bilden zusammen eine gebogene Wand
MAX_BODIES, MAX_POINTS = 60, 200
BOX_LABELS = ("Vorne", "Rechts", "Hinten", "Links")
SHAPES = {"box": "Quader", "round": "Rundbau", "ngon": "Vieleck / Zylinder", "poly": "Freier Grundriss"}
SOLID = ("edge", "soffit", "rail")


@dataclass
class Face:
    """Eine sichtbare Fläche. mesh.uv läuft über das Bild der Fläche (0..1, v von unten)."""
    key: str                                # "<Baukörper>/<Fläche>"
    label: str
    kind: str                               # wall | roof | edge | soffit | rail
    w: float = 1.0                          # Größe des Bildes in Metern
    h: float = 1.0
    quad: list[Pt] = field(default_factory=list)     # Ecken der Fläche im Bild: unten links, unten rechts, oben rechts, oben links
    spec: dict = field(default_factory=dict)
    mesh: Mesh = field(default_factory=Mesh)


def _num(d: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(d.get(key, default))
    except (TypeError, ValueError):
        v = default
    return min(hi, max(lo, v if math.isfinite(v) else default))


def footprint(b: dict) -> list[Pt]:
    """Grundriss eines Baukörpers gegen den Uhrzeigersinn, in seinem eigenen Koordinatensystem."""
    shape = b.get("shape", "box")
    ln, wd = _num(b, "l", 10, 0.05, 500), _num(b, "w", 10, 0.05, 500)
    if shape == "round":                    # Rechteck mit halbrundem Kopf nach vorne
        r = wd / 2
        ln = max(ln, r + 0.1)
        cy = -ln / 2 + r
        arc = [(r * math.cos(math.pi + math.pi * i / 16), cy + r * math.sin(math.pi + math.pi * i / 16)) for i in range(17)]
        return arc + [(r, ln / 2), (-r, ln / 2)]
    if shape == "ngon":
        n = int(_num(b, "n", 8, 3, 48))
        r = _num(b, "d", 6, 0.02, 300) / 2 / math.cos(math.pi / n)
        a0 = -math.pi / 2 - math.pi / n
        return [(r * math.cos(a0 + 2 * math.pi * i / n), r * math.sin(a0 + 2 * math.pi * i / n)) for i in range(n)]
    if shape == "poly":
        pts = [(float(p[0]), float(p[1])) for p in (b.get("pts") or [])[:MAX_POINTS]]
        pts = [p for i, p in enumerate(pts) if math.dist(p, pts[i - 1]) > 0.02]
        if len(pts) < 3:
            raise ValueError(f"„{b.get('name', '')}“ hat keinen gültigen Grundriss.")
        return pts if _area(pts) > 0 else pts[::-1]
    return [(-ln / 2, -wd / 2), (ln / 2, -wd / 2), (ln / 2, wd / 2), (-ln / 2, wd / 2)]


def _area(pts: list[Pt]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def _outset(pts: list[Pt], d: float) -> list[Pt]:
    """Vieleck um d nach außen verschieben (gleiche Eckenzahl, spitze Ecken begrenzt)."""
    if abs(d) < 1e-6:
        return list(pts)
    out = []
    for i, p in enumerate(pts):
        a, c = pts[i - 1], pts[(i + 1) % len(pts)]
        n1, n2 = _normal(a, p), _normal(p, c)
        k = 1 + n1[0] * n2[0] + n1[1] * n2[1]
        s = d / max(k, 0.3)
        out.append((p[0] + (n1[0] + n2[0]) * s, p[1] + (n1[1] + n2[1]) * s))
    return out


def _normal(a: Pt, b: Pt) -> Pt:
    """Nach außen zeigende Normale einer Kante (Vieleck gegen den Uhrzeigersinn)."""
    ln = math.dist(a, b) or 1.0
    return (b[1] - a[1]) / ln, -(b[0] - a[0]) / ln


def wall_groups(pts: list[Pt]) -> list[list[int]]:
    """Kanten zu Wänden zusammenfassen: jede Wand ist eine Liste aufeinander folgender Kanten."""
    n = len(pts)

    def joined(i: int) -> bool:             # gehört Kante i zur selben Wand wie Kante i-1?
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        if math.dist(a, b) > MERGE_M or math.dist(b, c) > MERGE_M:
            return False
        n1, n2 = _normal(a, b), _normal(b, c)
        return n1[0] * n2[0] + n1[1] * n2[1] > math.cos(math.radians(MERGE_DEG))

    start = next((i for i in range(n) if not joined(i)), None)
    if start is None:
        return [list(range(n))]
    groups: list[list[int]] = []
    for k in range(n):
        i = (start + k) % n
        if k and joined(i):
            groups[-1].append(i)
        else:
            groups.append([i])
    return sorted(groups, key=lambda g: g[0])


class _Roof:
    """Höhe der Dachfläche über dem Grundriss (setzt sich über den Rand hinaus fort)."""

    def __init__(self, b: dict, pts: list[Pt], height: float) -> None:
        r = b.get("roof") or {}
        self.kind = r.get("type", "flat")
        self.rise = _num(r, "h", 1.5, 0, 100) if self.kind in ("shed", "gable", "arch") else 0.0
        a = math.radians(_num(r, "dir", 0, -360, 360))
        self.d = (math.sin(a), math.cos(a))         # 0 = nach hinten, 90 = nach rechts
        self.height = height
        ts = [p[0] * self.d[0] + p[1] * self.d[1] for p in pts]
        self.lo, self.span = min(ts), (max(ts) - min(ts)) or 1.0
        self.breaks = {"gable": [0.5], "arch": [i / 12 for i in range(1, 12)]}.get(self.kind, []) if self.rise else []

    def t(self, p: Pt) -> float:
        return (p[0] * self.d[0] + p[1] * self.d[1] - self.lo) / self.span

    def z(self, p: Pt) -> float:
        t = self.t(p)
        if self.kind == "shed":
            return self.height + self.rise * t
        if self.kind == "gable":
            return self.height + self.rise * (1 - abs(2 * t - 1))
        if self.kind == "arch":
            return self.height + self.rise * 4 * t * (1 - t)
        return self.height

    def normal(self, t: float) -> tuple[float, float, float]:
        k = {"shed": 1.0, "gable": 2.0 if t < 0.5 else -2.0, "arch": 4 - 8 * t}.get(self.kind, 0.0) * self.rise / self.span
        ln = math.sqrt(1 + k * k)
        return -k * self.d[0] / ln, -k * self.d[1] / ln, 1 / ln

    def stations(self, a: Pt, b: Pt) -> list[Pt]:
        """a und alle Knickpunkte bis vor b."""
        ta, tb = self.t(a), self.t(b)
        cuts = sorted((x - ta) / (tb - ta) for x in self.breaks if abs(tb - ta) > 1e-9 and 1e-4 < (x - ta) / (tb - ta) < 1 - 1e-4)
        return [a] + [(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k) for k in cuts]


def _clip(poly: list[Pt], t, lo: float, hi: float) -> list[Pt]:
    """Teil eines Vielecks mit lo <= t <= hi."""
    for sign, lim in ((1, lo), (-1, -hi)):
        out: list[Pt] = []
        for a, b in zip(poly, poly[1:] + poly[:1]):
            ta, tb = sign * t(a) - lim, sign * t(b) - lim
            if ta >= 0:
                out.append(a)
            if (ta >= 0) != (tb >= 0):
                k = ta / (ta - tb)
                out.append((a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k))
        poly = out
        if len(poly) < 3:
            return []
    return poly


class _Builder:
    """Schreibt Eckpunkte eines Baukörpers gedreht und verschoben in X-Plane-Koordinaten (y oben, z Süden)."""

    def __init__(self, b: dict) -> None:
        a = math.radians(_num(b, "rot", 0, -360, 360))
        self.c, self.s = math.cos(a), math.sin(a)
        self.x, self.y, self.z = _num(b, "x", 0, -1000, 1000), _num(b, "y", 0, -1000, 1000), _num(b, "z", 0, -50, 500)

    def vertex(self, f: Face, p: Pt, z: float, n: tuple[float, float, float], uv: Pt) -> int:
        x, y = p[0] * self.c + p[1] * self.s + self.x, -p[0] * self.s + p[1] * self.c + self.y
        nx, ny = n[0] * self.c + n[1] * self.s, -n[0] * self.s + n[1] * self.c
        m = f.mesh
        m.pos += (round(x, 4), round(z + self.z, 4), round(-y, 4))
        m.nrm += (round(nx, 4), round(n[2], 4), round(-ny, 4))
        m.uv += (round(uv[0], 5), round(uv[1], 5))
        return len(m.pos) // 3 - 1


def _tri(m: Mesh, a: int, b: int, c: int) -> None:
    """Dreieck mit der Vorderseite nach außen anfügen (X-Plane zählt im Uhrzeigersinn)."""
    p, n = m.pos, m.nrm
    u = [p[3 * b + i] - p[3 * a + i] for i in range(3)]
    v = [p[3 * c + i] - p[3 * a + i] for i in range(3)]
    cr = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    if math.sqrt(sum(x * x for x in cr)) < 1e-7:
        return
    m.idx += [a, c, b] if sum(cr[i] * n[3 * a + i] for i in range(3)) > 0 else [a, b, c]


def body_faces(b: dict) -> list[Face]:
    """Alle Flächen eines Baukörpers."""
    bid, specs = str(b.get("id") or "b"), b.get("faces") or {}
    pts, height, out = footprint(b), _num(b, "h", 5, 0.01, 400), _Builder(b)
    taper = _num(b, "top", 1, 0.02, 10)
    if abs(taper - 1) < 1e-3:
        taper = 1.0
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    top = [(cx + (p[0] - cx) * taper, cy + (p[1] - cy) * taper) for p in pts]
    r = dict(b.get("roof") or {})
    if taper != 1 and r.get("type") not in ("none", None):
        r["type"] = "flat"                  # schräge Wände nur mit flachem Dach
    roof = _Roof({**b, "roof": r}, top, height)
    faces: list[Face] = []

    def face(part: str, label: str, kind: str) -> Face:
        f = Face(f"{bid}/{part}", label, kind, spec=specs.get(part) or {})
        faces.append(f)
        return f

    # ---- Wände
    n = len(pts)
    edge_n = []
    for i in range(n):
        a, e, ta = pts[i], pts[(i + 1) % n], top[i]
        nx, ny = _normal(a, e)
        out_by = (ta[0] - a[0]) * nx + (ta[1] - a[1]) * ny      # wie weit die Wand oben vorspringt
        ln = math.hypot(out_by, height)
        edge_n.append((nx * height / ln, ny * height / ln, -out_by / ln))
    groups = wall_groups(pts)
    for g in groups:
        i0 = g[0]
        curved = len(g) > 1
        label = _wall_label(b, i0, len(g) > 1, len(groups) == 1)
        f = face(f"w{i0}", label, "wall")
        cols: list[tuple[Pt, Pt, float, float, float, tuple]] = []         # unten, oben, s unten, s oben, z oben, Normale
        sb = st = 0.0
        slant = 0.0
        for gi, i in enumerate(g):
            a, e, ta, te = pts[i], pts[(i + 1) % n], top[i], top[(i + 1) % n]
            lb, lt = math.dist(a, e), math.dist(ta, te)
            mid, midt = ((a[0] + e[0]) / 2, (a[1] + e[1]) / 2), ((ta[0] + te[0]) / 2, (ta[1] + te[1]) / 2)
            slant = max(slant, math.hypot(math.dist(mid, midt), height))
            nrm = edge_n[i]
            prev = edge_n[g[gi - 1]] if gi else (edge_n[g[-1]] if len(g) == n else nrm)
            st_pts = roof.stations(ta, te)
            for k, q in enumerate(st_pts):
                share = math.dist(ta, q) / (lt or 1)
                p = (a[0] + (e[0] - a[0]) * share, a[1] + (e[1] - a[1]) * share)
                cols.append((p, q, sb + lb * share, st + lt * share, roof.z(q), _mean(prev, nrm) if k == 0 and curved else nrm))
            sb, st = sb + lb, st + lt
            if gi == len(g) - 1:
                last = _mean(edge_n[g[0]], nrm) if len(g) == n else nrm
                cols.append((e, te, sb, st, roof.z(te), last))
        f.w = max(sb, st)
        scale = slant / height                                   # schräge Wand: Bild in wahrer Länge
        f.h = max(c[4] for c in cols) * scale
        ob, ot = (f.w - sb) / 2, (f.w - st) / 2
        f.quad = [(ob, 0.0), (ob + sb, 0.0), (ot + st, cols[-1][4] * scale), (ot, cols[0][4] * scale)]
        ids = [(out.vertex(f, c[0], 0.0, c[5], ((ob + c[2]) / f.w, 0.0)),
                out.vertex(f, c[1], c[4], c[5], ((ot + c[3]) / f.w, c[4] * scale / f.h))) for c in cols]
        for (a0, a1), (b0, b1) in zip(ids, ids[1:]):
            _tri(f.mesh, a0, b0, b1)
            _tri(f.mesh, a0, b1, a1)

    if r.get("type") == "none":
        thick = 0.0
        line = top
    else:
        thick, over = _num(r, "thick", 0.2, 0, 5), _num(r, "over", 0, 0, 10)
        line = _outset(top, over)
        _roof_faces(face, out, roof, top, line, thick, over)
    rail = b.get("rail")
    if rail:
        _rail(face("rail", "Geländer", "rail"), out, _outset(top, _num(rail, "out", 0, -20, 10)), height + thick,
              _num(rail, "h", 1.0, 0.2, 5))
    return faces


def _wall_label(b: dict, i: int, curved: bool, only: bool) -> str:
    shape = b.get("shape", "box")
    if shape == "box":
        return BOX_LABELS[i]
    if only:
        return "Mantel"
    if shape == "round":
        return {16: "Rechts", 17: "Hinten", 18: "Links"}.get(i, "Rundung vorne")
    return "Rundung" if curved else f"Seite {i + 1}"


def _mean(a: tuple, b: tuple) -> tuple[float, float, float]:
    v = [a[i] + b[i] for i in range(3)]
    ln = math.sqrt(sum(x * x for x in v)) or 1.0
    return v[0] / ln, v[1] / ln, v[2] / ln


def _roof_faces(face, out: _Builder, roof: _Roof, top: list[Pt], line: list[Pt], thick: float, over: float) -> None:
    f = face("roof", "Dach", "roof")
    e = (roof.d[1], -roof.d[0])             # Bild: oben = Richtung der Dachneigung (sonst hinten)
    us, vs = [p[0] * e[0] + p[1] * e[1] for p in line], [p[0] * roof.d[0] + p[1] * roof.d[1] for p in line]
    u0, v0 = min(us), min(vs)
    f.w, f.h = max(max(us) - u0, 0.01), max(max(vs) - v0, 0.01)
    f.quad = [(0.0, 0.0), (f.w, 0.0), (f.w, f.h), (0.0, f.h)]

    def uv(p: Pt) -> Pt:
        return (p[0] * e[0] + p[1] * e[1] - u0) / f.w, (p[0] * roof.d[0] + p[1] * roof.d[1] - v0) / f.h

    cuts = [-1e9, *roof.breaks, 1e9]
    for lo, hi in zip(cuts, cuts[1:]):
        piece = _clip(line, roof.t, lo, hi) if roof.breaks else line
        if len(piece) < 3:
            continue
        ids = []
        for p in piece:
            t = roof.t(p)
            nrm = roof.normal(t) if roof.kind == "arch" else roof.normal((max(lo, -1) + min(hi, 2)) / 2)
            ids.append(out.vertex(f, p, roof.z(p) + thick, nrm, uv(p)))
        for a, b, c in _triangulate(piece):
            _tri(f.mesh, ids[a], ids[b], ids[c])

    if thick > 0.005:
        f = face("edge", "Dachkante", "edge")
        for a, b in zip(line, line[1:] + line[:1]):
            nx, ny = _normal(a, b)
            st = roof.stations(a, b) + [b]
            ids = [(out.vertex(f, p, roof.z(p), (nx, ny, 0), (.5, .5)),
                    out.vertex(f, p, roof.z(p) + thick, (nx, ny, 0), (.5, .5))) for p in st]
            for (a0, a1), (b0, b1) in zip(ids, ids[1:]):
                _tri(f.mesh, a0, b0, b1)
                _tri(f.mesh, a0, b1, a1)
    if over > 0.005:
        f = face("soffit", "Dachunterseite", "soffit")
        n = len(top)
        for i in range(n):
            inner = roof.stations(top[i], top[(i + 1) % n]) + [top[(i + 1) % n]]
            a, b, ln = line[i], line[(i + 1) % n], math.dist(top[i], top[(i + 1) % n]) or 1.0
            ids = []
            for p in inner:
                k = math.dist(top[i], p) / ln
                q = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
                ids.append((out.vertex(f, p, roof.z(p), (0, 0, -1), (.5, .5)), out.vertex(f, q, roof.z(q), (0, 0, -1), (.5, .5))))
            for (a0, a1), (b0, b1) in zip(ids, ids[1:]):
                _tri(f.mesh, a0, a1, b1)
                _tri(f.mesh, a0, b1, b0)


def _rail(f: Face, out: _Builder, line: list[Pt], z: float, h: float) -> None:
    def beam(a: tuple, b: tuple, t: float) -> None:
        """Vierkantstab von a nach b (x, y, z)."""
        d = [b[i] - a[i] for i in range(3)]
        flat = math.hypot(d[0], d[1])
        s1 = (d[1] / flat, -d[0] / flat, 0.0) if flat > 1e-6 else (1.0, 0.0, 0.0)
        s2 = (0.0, 0.0, 1.0) if flat > 1e-6 else (0.0, 1.0, 0.0)
        for n, o in ((s1, s2), (s2, s1), ([-x for x in s1], s2), ([-x for x in s2], s1)):
            ids = []
            for q in (a, b):
                for k in (-1, 1):
                    v = [q[i] + (n[i] + k * o[i]) * t / 2 for i in range(3)]
                    ids.append(out.vertex(f, (v[0], v[1]), v[2], tuple(n), (.5, .5)))
            _tri(f.mesh, ids[0], ids[1], ids[3])
            _tri(f.mesh, ids[0], ids[3], ids[2])

    for a, b in zip(line, line[1:] + line[:1]):
        ln = math.dist(a, b)
        if ln < 0.02:
            continue
        for k, t in ((1.0, 0.06), (0.66, 0.03), (0.33, 0.03)):
            beam((*a, z + h * k), (*b, z + h * k), t)
        n = max(1, math.ceil(ln / 1.4))
        for i in range(n):
            p = (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
            beam((*p, z), (*p, z + h), 0.05)


def check(recipe: dict) -> dict:
    """Grobe Prüfung einer Vorlage aus der Oberfläche oder aus einer Datei."""
    bodies = recipe.get("bodies")
    if not isinstance(bodies, list) or not bodies:
        raise ValueError("Das Gebäude hat noch keinen Baukörper.")
    if len(bodies) > MAX_BODIES:
        raise ValueError(f"Höchstens {MAX_BODIES} Baukörper sind möglich.")
    seen = set()
    for b in bodies:
        if not isinstance(b, dict) or b.get("shape", "box") not in SHAPES or not re.fullmatch(r"\w{1,20}", str(b.get("id") or "")):
            raise ValueError("Ungültiger Baukörper.")
        if b["id"] in seen:
            raise ValueError("Zwei Baukörper haben dieselbe Kennung.")
        seen.add(b["id"])
    return recipe


def build(recipe: dict) -> list[Face]:
    """Alle Flächen der Vorlage; Verweise „wie Fläche …“ sind aufgelöst."""
    faces = [f for b in check(recipe)["bodies"] if not b.get("hidden") for f in body_faces(b)]
    by_key = {f.key: f for f in faces}
    specs = {f.key: f.spec for f in faces}
    for f in faces:
        seen, spec = {f.key}, specs[f.key]
        while spec.get("same") in by_key and spec["same"] not in seen:
            seen.add(spec["same"])
            spec = specs[spec["same"]]
        f.spec = {k: v for k, v in spec.items() if k != "same"}
    return faces


def bounds(faces: list[Face]) -> tuple[float, float, float, float, float]:
    """(x0, x1, y0, y1, Höhe) in Vorlagen-Koordinaten."""
    xs = [x for f in faces for x in f.mesh.pos[0::3]]
    zs = [z for f in faces for z in f.mesh.pos[2::3]]
    ys = [y for f in faces for y in f.mesh.pos[1::3]]
    if not xs:
        raise ValueError("Das Gebäude hat keine sichtbaren Flächen.")
    return min(xs), max(xs), -max(zs), -min(zs), max(ys)


def obj8(faces: list[Face], place: dict[str, tuple[float, float, float, float]], center: Pt, texture: str,
         normal: str | None, lit: str | None) -> str:
    """OBJ8-Datei. place: Lage jedes Flächenbildes im Texturbogen (u0, v0, Breite, Höhe; v von unten)."""
    vt, idx = [], []
    for f in faces:
        u0, v0, du, dv = place[f.key]
        m, base = f.mesh, len(vt)
        for i in range(len(m.pos) // 3):
            x, y, z = m.pos[3 * i:3 * i + 3]
            nx, ny, nz = m.nrm[3 * i:3 * i + 3]
            u, v = m.uv[2 * i:2 * i + 2]
            vt.append(f"VT {x - center[0]:.4f} {y:.4f} {z + center[1]:.4f} {nx:.4f} {ny:.4f} {nz:.4f} "
                      f"{u0 + u * du:.6f} {v0 + v * dv:.6f}")
        idx += [base + i for i in m.idx]
    lines = ["I", "800", "OBJ", "", f"TEXTURE {texture}"]
    if lit:
        lines.append(f"TEXTURE_LIT {lit}")
    if normal:
        lines += [f"TEXTURE_NORMAL {normal}", "NORMAL_METALNESS"]
    lines += ["GLOBAL_specular 1.0", f"POINT_COUNTS {len(vt)} 0 0 {len(idx)}", "", *vt, ""]
    k = 0
    while k + 10 <= len(idx):
        lines.append("IDX10 " + " ".join(map(str, idx[k:k + 10])))
        k += 10
    lines += [f"IDX {i}" for i in idx[k:]]
    lines += ["", f"TRIS 0 {len(idx)}", ""]
    return "\n".join(lines)
