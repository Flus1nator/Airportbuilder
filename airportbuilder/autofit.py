"""Kamerastandort und Gebäudeform aus Fotos bestimmen, ganz ohne Eingaben von Hand.

Bekannt sind Grundriss und ungefähre Höhe (amtliche Daten oder Karte). Gesucht wird je Foto die Kamera, bei der
die Umrisse des Modells mit dem erkannten Gebäude und mit den Linien im Bild übereinstimmen: erst ein grobes
Raster rund um das Gebäude, dann Verfeinerung mit einer Evolutionsstrategie (CMA-ES).

Kamera = [x, y, z, Richtung, Neigung, Rollen, Brennweite / Bildbreite], Koordinaten wie in photomodel."""

from __future__ import annotations

import copy
import functools
import json
import math

import cv2
import numpy as np

from . import photomodel, vision

GOOD = .46              # bis zu dieser Abweichung gilt die Lage eines Fotos als erkannt
STEP = np.array([2., 2., .25, .08, .04, .01, .1])
Mesh = tuple[np.ndarray, np.ndarray, np.ndarray, list]          # Punkte, Dreiecke, Fläche je Dreieck, Flächennamen


# ------------------------------------------------------------------ Abbildung

def mesh_of(bodies: list[dict]) -> Mesh:
    """Wände und Dächer als Dreiecke in Vorlagen-Koordinaten."""
    pts, tri, kind, keys, n = [], [], [], [], 0
    for f in photomodel.build({"bodies": bodies}):
        if f.kind in photomodel.SOLID or not f.mesh.idx:
            continue
        p = np.array(f.mesh.pos, float).reshape(-1, 3)
        i = np.array(f.mesh.idx).reshape(-1, 3)
        pts.append(np.c_[p[:, 0], -p[:, 2], p[:, 1]])
        tri.append(i + n)
        kind += [len(keys)] * len(i)
        keys.append(f.key)
        n += len(p)
    return np.concatenate(pts), np.concatenate(tri), np.array(kind), keys


def project(cam: np.ndarray, pts: np.ndarray, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Bildpunkte und Entfernung in Blickrichtung."""
    yaw, pitch, roll = cam[3:6]
    fw = np.array([math.sin(yaw) * math.cos(pitch), math.cos(yaw) * math.cos(pitch), math.sin(pitch)])
    right = np.array([math.cos(yaw), -math.sin(yaw), 0])
    up = np.cross(right, fw)
    c, s = math.cos(roll), math.sin(roll)
    q = (pts - cam[:3]) @ np.array([right * c + up * s, up * c - right * s, fw]).T
    z = np.maximum(q[:, 2], .3)
    f = cam[6] * w
    return np.c_[w / 2 + f * q[:, 0] / z, h / 2 - f * q[:, 1] / z], q[:, 2]


def idmap(cam: np.ndarray, mesh: Mesh, w: int, h: int) -> np.ndarray:
    """Welche Fläche ist an welchem Bildpunkt zu sehen (0 = keine, sonst Nummer + 1)."""
    pts, tri, kind, _ = mesh
    uv, z = project(cam, pts, w, h)
    a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
    front = np.einsum("ij,ij->i", np.cross(b - a, c - a), cam[:3] - a) < 0
    ok = front & (z[tri].min(1) > .3)
    far = np.linalg.norm((a + b + c) / 3 - cam[:3], axis=1)
    img = np.zeros((h, w), np.uint8)
    shapes = np.round(np.clip(uv[tri], -4000, 4000 + max(w, h)) * 8).astype(np.int32)
    for i in np.argsort(-far):
        if ok[i]:
            cv2.fillConvexPoly(img, shapes[i], int(kind[i]) + 1, cv2.LINE_8, 3)
    return img


# ------------------------------------------------------------------ Bewertung

@functools.lru_cache(maxsize=2)
def _photo(path: str) -> tuple[np.ndarray, np.ndarray]:
    im = vision.shrink(vision.read(path), 1600)
    return im, vision.groups(vision.classes(im))


class Cost:
    """Abweichung zwischen Modell und Foto bei einer Bildbreite von w Punkten."""

    def __init__(self, path: str, w: int, edges: float = 0.0, focal: float | None = None) -> None:
        im, g = _photo(path)
        self.w, self.h, self.edges, self.focal = w, round(w * im.shape[0] / im.shape[1]), edges, focal
        self.g = cv2.resize(g, (w, self.h), interpolation=cv2.INTER_NEAREST)
        self.sky, self.ground, self.house = (self.g == v for v in (vision.SKY, vision.GROUND, vision.BUILDING))
        self.n = max(1, int(self.house.sum()))
        if edges:
            gray = cv2.cvtColor(cv2.resize(im, (w * 2, self.h * 2), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
            found = cv2.createLineSegmentDetector().detect(gray)[0]
            e = np.full((self.h, w), 255, np.uint8)
            for x0, y0, x1, y1 in (found.reshape(-1, 4) / 2 if found is not None else ()):
                if math.hypot(x1 - x0, y1 - y0) > w / 40:
                    cv2.line(e, (int(x0), int(y0)), (int(x1), int(y1)), 0, 1)
            self.dist = np.minimum(cv2.distanceTransform(e, cv2.DIST_L2, 3), w * .02) / (w * .02)

    def __call__(self, cam: np.ndarray, mesh: Mesh) -> float:
        if not .3 < cam[6] < 8 or cam[2] <= 0:
            return 9.0
        x = idmap(cam, mesh, self.w, self.h)
        m = x > 0
        if m.sum() < .02 * m.size:
            return 5.0
        missed, cols = self.house & ~m, m.any(0)
        near = missed[:, cols].sum()
        v = ((m & self.sky).sum() + .7 * (m & self.ground).sum() + near + .7 * (missed.sum() - near)) / self.n
        if self.edges:
            e = (x[1:, 1:] != x[:-1, 1:]) | (x[1:, 1:] != x[1:, :-1])
            v += self.edges * (self.dist[1:, 1:][e].mean() if e.any() else 1)
        # Erwartung: Augenhöhe, waagerecht, übliche Brennweite (genauer, wenn sie im Foto steht)
        f0, spread = (self.focal, .12) if self.focal else (.85, .5)
        return float(v + (cam[2] - 1.7) ** 2 * .02 + (cam[5] / .05) ** 2 * .01 + (cam[4] / .2) ** 2 * .01
                     + (math.log(cam[6] / f0) / spread) ** 2 * .01)


def cma(fn, x0, sigma, n: int = 600, pop: int = 14) -> tuple[float, np.ndarray]:
    """Kleine CMA-ES (Hansen): sucht das Minimum von fn, höchstens n Auswertungen."""
    rng = np.random.default_rng(0)
    d, m, sigma = len(x0), np.array(x0, float), np.array(sigma, float)
    cov, s, mu = np.eye(d), 1.0, pop // 2
    w = np.log(mu + .5) - np.log(np.arange(1, mu + 1))
    w /= w.sum()
    me = 1 / (w ** 2).sum()
    cs, cc = (me + 2) / (d + me + 5), 4 / (d + 4)
    c1 = 2 / ((d + 1.3) ** 2 + me)
    cm = min(1 - c1, 2 * (me - 2 + 1 / me) / ((d + 2) ** 2 + me))
    ps, pc, best = np.zeros(d), np.zeros(d), (9e9, m)
    for _ in range(n // pop):
        ev, b = np.linalg.eigh(cov)
        dd = np.sqrt(np.maximum(ev, 1e-12))
        y = (rng.standard_normal((pop, d)) * dd) @ b.T
        xs = m + s * y * sigma
        f = np.array([fn(x) for x in xs])
        o = np.argsort(f)
        if f[o[0]] < best[0]:
            best = (float(f[o[0]]), xs[o[0]].copy())
        yw = w @ y[o[:mu]]
        m = m + s * yw * sigma
        ps = (1 - cs) * ps + math.sqrt(cs * (2 - cs) * me) * (b @ ((b.T @ yw) / dd))
        s *= math.exp(cs / (1 + cs) * (np.linalg.norm(ps) / math.sqrt(d) - 1))
        pc = (1 - cc) * pc + math.sqrt(cc * (2 - cc) * me) * yw
        cov = (1 - c1 - cm) * cov + c1 * np.outer(pc, pc) + cm * (y[o[:mu]].T * w) @ y[o[:mu]]
        if s < 1e-3:
            break
    return best


# ------------------------------------------------------------------ Form

class Shape:
    """Baukörper mit veränderlichen Maßen. tower: dieser Körper bekommt oben eine verglaste Kanzel."""

    def __init__(self, bodies: list[dict], tower: str | None = None) -> None:
        self.bodies, self.tower, self._cache = copy.deepcopy(bodies), tower, {}
        rows: list[tuple[float, float, float]] = []             # Startwert, Schrittweite, erlaubte Streuung
        for b in self.bodies:
            if b["id"] == tower:
                pts = np.array(photomodel.footprint(b))
                lo, hi = pts.min(0), pts.max(0)
                wd = float(min(hi - lo))
                cy = lo[1] + wd / 2 if hi[1] - lo[1] > wd else (lo[1] + hi[1]) / 2
                cx = lo[0] + wd / 2 if hi[0] - lo[0] > 1.5 * wd else (lo[0] + hi[0]) / 2
                rows += [(b["h"] * .66, .8, 2.5), (cx, wd * .08, 2.), (cy, wd * .08, 2.), (wd * .85, wd * .08, 1.5),
                         (1.18, .06, .12), (b["h"] * .93, .5, 1.2)]
            else:
                rows.append((b["h"], b["h"] * .06, b["h"] * .15))
                if b["roof"]["type"] not in ("flat", "none"):
                    rows.append((b["roof"]["h"], .3, .7))
        self.x0, self.step, self.spread = (np.array(v) for v in zip(*rows))

    def build(self, x) -> list[dict]:
        out, it = [], iter(float(v) for v in x)
        for b in copy.deepcopy(self.bodies):
            if b["id"] != self.tower:
                b["h"] = round(max(2., next(it)), 3)
                if b["roof"]["type"] not in ("flat", "none"):
                    b["roof"]["h"] = round(max(.05, next(it)), 3)
                out.append(b)
                continue
            h, cx, cy, d, top, total = (next(it) for _ in range(6))
            b["h"] = round(max(2., h), 3)
            b["roof"].update(type="flat", over=.15)
            z = b["h"] + b["roof"]["thick"]
            a = math.radians(b.get("rot") or 0)
            out += [b, {"id": f"{b['id']}k", "name": "Kanzel", "shape": "ngon", "n": 8, "d": round(max(1.5, d), 3),
                        "h": round(max(1.2, total - z), 3), "top": round(min(1.6, max(.7, top)), 3),
                        "x": round(b["x"] + cx * math.cos(a) + cy * math.sin(a), 3),
                        "y": round(b["y"] - cx * math.sin(a) + cy * math.cos(a), 3), "z": round(z + b["z"], 3),
                        "rot": b.get("rot") or 0, "roof": {"type": "flat", "h": 1.5, "dir": 0, "over": .12, "thick": .15},
                        "faces": {}}]
        return out

    def mesh(self, x) -> Mesh:
        parts = []
        for b in self.build(x):
            k = json.dumps(b, sort_keys=True)
            if k not in self._cache:
                if len(self._cache) > 4000:
                    self._cache.clear()
                self._cache[k] = mesh_of([b])
            parts.append(self._cache[k])
        n = np.cumsum([0] + [len(p[0]) for p in parts])
        k = np.cumsum([0] + [len(p[3]) for p in parts])
        return (np.concatenate([p[0] for p in parts]), np.concatenate([p[1] + i for p, i in zip(parts, n)]),
                np.concatenate([p[2] + i for p, i in zip(parts, k)]), [key for p in parts for key in p[3]])

    def off(self, x) -> float:
        """Strafe für Maße, die weit vom Ausgangswert liegen."""
        return .012 * float((((np.asarray(x) - self.x0) / self.spread) ** 2).sum())


def variants(bodies: list[dict], tower: str | None, sure_roof: bool) -> list[tuple[list[dict], str | None]]:
    """Mögliche Deutungen: mit oder ohne Kanzel, Gefälle des Pultdachs, bei unbekanntem Dach auch Satteldach."""
    main = bodies[0]
    roofs = [main["roof"]]
    if main["roof"]["type"] == "shed":
        roofs.append({**main["roof"], "dir": (main["roof"].get("dir", 0) + 180) % 360})
    elif main["roof"]["type"] == "flat" and not sure_roof and main["shape"] == "box":
        ln, wd = main["l"], main["w"]
        roofs.append({**main["roof"], "type": "gable", "h": round(min(ln, wd) * .2, 1), "dir": 0 if ln >= wd else 90})
    return [([{**main, "roof": r}, *bodies[1:]], t) for t in ([tower, None] if tower else [None]) for r in roofs]


# ------------------------------------------------------------------ Suche (läuft in eigenen Prozessen)

def search(path: str, mesh: Mesh, focal: float | None, keep: int = 4) -> list[tuple[float, np.ndarray]]:
    """Kamerastandorte ohne Vorwissen, der beste zuerst."""
    pts = mesh[0]
    mid = (pts.min(0) + pts.max(0)) / 2
    r = float(np.linalg.norm((pts.max(0) - pts.min(0))[:2])) / 2
    low = Cost(path, 144, focal=focal)
    aims = [(0., 0.)] + [(r * .55 * math.cos(a), r * .55 * math.sin(a)) for a in np.arange(6) * math.pi / 3]
    res = []
    for az in np.arange(48) * math.pi / 24:
        for f in ((focal,) if focal else (.7, 1.1, 2.)):
            for k in (.7, 1.1, 1.7, 2.6):
                d = k * r * f * 1.6
                x, y = mid[0] - d * math.sin(az), mid[1] - d * math.cos(az)
                for ax, ay in aims:
                    yaw = math.atan2(mid[0] + ax - x, mid[1] + ay - y)
                    for pitch in (.02, .15):
                        c = np.array([x, y, 1.7, yaw, pitch, 0, f])
                        res.append((low(c, mesh), c))
    res.sort(key=lambda v: v[0])

    def distinct(items, n, turn, dist):
        out = []
        for v, c in items:
            if all(abs((c[3] - q[3] + math.pi) % (2 * math.pi) - math.pi) > turn or math.dist(c[:2], q[:2]) > dist for _, q in out):
                out.append((v, c))
                if len(out) >= n:
                    break
        return out

    step = np.array([r * .15, r * .15, .3, .12, .05, .015, .15])
    mids = sorted((cma(lambda x: low(x, mesh), c, step, 420) for _, c in distinct(res, 24, .2, r * .5)), key=lambda v: v[0])
    high = Cost(path, 320, .6, focal)
    fine = [cma(lambda x: high(x, mesh), c, step * .35, 700) for _, c in distinct(mids, keep, .1, r * .2)]
    return sorted(fine, key=lambda v: v[0])


def _joint(cost: Cost, shape: Shape, cam, x, n: int, k: float = 1.) -> tuple[float, np.ndarray]:
    """Kamera und Form gemeinsam verbessern."""
    return cma(lambda v: cost(v[:7], shape.mesh(v[7:])) + shape.off(v[7:]), np.r_[cam, x],
               np.r_[STEP, shape.step] * k, n, pop=16)


def job_first(path: str, focal: float | None, bodies: list[dict], tower: str | None) -> tuple[float, np.ndarray]:
    """Ein Foto mit einer Deutung: (Abweichung, Kamera + Maße)."""
    shape = Shape(bodies, tower)
    found = search(path, shape.mesh(shape.x0), focal)
    cost = Cost(path, 320, .6, focal)
    return min((_joint(cost, shape, c, shape.x0, 1000) for _, c in found[:2]), key=lambda r: r[0])


def job_refine(path: str, focal: float | None, bodies: list[dict], tower: str | None, v: np.ndarray) -> tuple[float, np.ndarray]:
    shape, cost = Shape(bodies, tower), Cost(path, 480, .6, focal)
    return min((_joint(cost, shape, v[:7], v[7:], 1600, k) for k in (.3, .6)), key=lambda r: r[0])


def job_pose(path: str, focal: float | None, bodies: list[dict]) -> list[tuple[float, np.ndarray]]:
    """Kamera eines Fotos bei fester Form; weitere Vorschläge folgen dahinter."""
    mesh, cost = mesh_of(bodies), Cost(path, 480, .6, focal)
    found = search(path, mesh, focal, keep=5)
    return sorted((cma(lambda c: cost(c, mesh), c, STEP * .4, 700) for _, c in found[:4]), key=lambda r: r[0])


def job_shape(photos: list[tuple], bodies: list[dict], tower: str | None, x: np.ndarray) -> np.ndarray:
    """Maße mit allen erkannten Fotos zugleich verbessern (photos: Pfad, Brennweite, Kamera)."""
    shape = Shape(bodies, tower)
    costs = [(Cost(p, 480, .6, f), np.asarray(c)) for p, f, c in photos]

    def total(v) -> float:
        m = shape.mesh(v)
        return sum(c(cam, m) for c, cam in costs) / len(costs) + shape.off(v)

    return cma(total, x, shape.step * .4, 700, pop=12)[1]


def job_polish(path: str, focal: float | None, bodies: list[dict], cam) -> tuple[float, np.ndarray]:
    mesh, cost = mesh_of(bodies), Cost(path, 640, .8, focal)
    return cma(lambda c: cost(c, mesh), cam, STEP * .15, 500)


def outline(cam, mesh: Mesh, w: int, h: int) -> list[list[list[float]]]:
    """Sichtbare Kanten des Modells als Linienzüge (0..1), zum Einzeichnen in das Foto."""
    k = 960 / max(w, h)
    sw, sh = max(2, round(w * k)), max(2, round(h * k))
    x = idmap(np.asarray(cam), mesh, sw, sh)
    lines = []
    for i in np.unique(x):
        if i:
            for c in cv2.findContours((x == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
                c = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2)
                if len(c) > 2:
                    lines.append([[round(float(a) / sw, 4), round(float(b) / sh, 4)] for a, b in c])
    return lines
