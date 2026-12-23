"""Fotos auf die Wände eines Gebäudes legen, wenn die Kamerastandorte bekannt sind (siehe autofit.py).

Jeder Punkt einer Wand wird in die Fotos zurückgerechnet. Autos, Personen, Bäume und Zäune erkennt vision.py; diese
Stellen kommen aus einem anderen Foto oder werden aus der Umgebung ergänzt."""

from __future__ import annotations

import cv2
import numpy as np

from . import autofit, vision
from .photomodel import Face

PPM = 60                # höchste Auflösung der Wandbilder in Pixeln je Meter
MIN_SEEN = .3           # so viel einer Wand muss zu sehen sein, sonst bekommt sie nur Farbe
MIN_RES = 4.            # Foto-Pixel je Meter, darunter ist ein Foto unbrauchbar


class View:
    """Ein Foto mit bekannter Kamera."""

    def __init__(self, path: str, cam, mesh: autofit.Mesh) -> None:
        self.im, self.cam = vision.read(path), np.asarray(cam, float)
        self.h, self.w = self.im.shape[:2]
        lab = vision.classes(self.im, 1280)
        k = max(3, lab.shape[1] // 110)
        bad = cv2.dilate(vision.blocking(lab).astype(np.uint8), np.ones((k, k)))
        self.bad = cv2.resize(bad, (self.w, self.h), interpolation=cv2.INTER_NEAREST)
        self.rail = cv2.resize(vision.railing(lab).astype(np.uint8), (self.w, self.h), interpolation=cv2.INTER_NEAREST)
        self.id = autofit.idmap(self.cam, mesh, self.w, self.h)

    def sample(self, xyz: np.ndarray, inside: np.ndarray, number: int):
        """(Farbe, brauchbar, Fotopixel je Texel) für alle Texel einer Wand."""
        h, w = inside.shape
        uv, z = autofit.project(self.cam, xyz.reshape(-1, 3).astype(float), self.w, self.h)
        u, v = ((uv[:, i].reshape(h, w) - .5).clip(-1e4, 3e4).astype(np.float32) for i in (0, 1))
        ok = inside & (u > 2) & (v > 2) & (u < self.w - 3) & (v < self.h - 3) & (z.reshape(h, w) > .5)
        ok &= cv2.remap(self.id, u, v, cv2.INTER_NEAREST) == number
        ok &= cv2.remap(self.bad, u, v, cv2.INTER_NEAREST) == 0
        res = np.minimum(np.hypot(np.gradient(u, axis=1), np.gradient(v, axis=1)),
                         np.hypot(np.gradient(u, axis=0), np.gradient(v, axis=0)))
        return cv2.remap(self.im, u, v, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE), ok, res


def texels(f: Face, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Raumpunkt zu jedem Bildpunkt einer Fläche und Maske der belegten Bildpunkte."""
    p = np.array(f.mesh.pos, float).reshape(-1, 3)
    p = np.c_[p[:, 0], -p[:, 2], p[:, 1]]
    uv = np.array(f.mesh.uv).reshape(-1, 2) * [w, -h] + [0, h]
    xyz, mask = np.zeros((h, w, 3), np.float32), np.zeros((h, w), np.uint8)
    gy, gx = np.mgrid[:h, :w] + .5
    for t in np.array(f.mesh.idx).reshape(-1, 3):
        a = np.c_[uv[t], np.ones(3)]
        if abs(np.linalg.det(a)) < 1e-6:
            continue
        m = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(m, np.round(uv[t] * 8 - 4).astype(np.int32), 1, cv2.LINE_8, 3)
        i = m > 0
        xyz[i] = np.c_[gx[i], gy[i], np.ones(int(i.sum()))] @ np.linalg.solve(a, p[t])
        mask |= m
    return xyz, mask > 0


def _dominant(img: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """Häufigste Farbe (BGR) der brauchbaren Bildpunkte, unempfindlich gegen Fenster und Schriften."""
    px = img[ok]
    if len(px) > 20000:
        px = px[:: len(px) // 20000]
    q = (px.astype(int) // 24) @ np.array([1, 16, 256])
    values, counts = np.unique(q, return_counts=True)
    return np.median(px[q == values[counts.argmax()]], 0)


def _fill(img: np.ndarray, hole: np.ndarray, ppm: float) -> np.ndarray:
    """Lücken aus der Umgebung ergänzen; im Inneren großer Lücken geht das Bild in die Wandfarbe über."""
    if not hole.any() or hole.all():
        return img
    ok, (h, w), k = ~hole, hole.shape, max(1., ppm / 12)
    sw, sh = max(4, int(w / k)), max(4, int(h / k))
    share = cv2.resize(ok.astype(np.float32), (sw, sh), interpolation=cv2.INTER_AREA)
    low = cv2.resize(img.astype(np.float32) * ok[..., None], (sw, sh), interpolation=cv2.INTER_AREA)
    low = low / np.maximum(share, .05)[..., None]
    empty = (share <= .5).astype(np.uint8)
    small = cv2.inpaint(low.clip(0, 255).astype(np.uint8), empty, 4, cv2.INPAINT_TELEA).astype(np.float32)
    deep = (cv2.distanceTransform(empty, cv2.DIST_L2, 3) / 12 / .6).clip(0, 1)[..., None] * .95
    small = small * (1 - deep) + _dominant(img, ok) * deep
    big = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC) + np.random.default_rng(1).normal(0, 3, (h, w, 1))
    m = cv2.GaussianBlur(cv2.dilate(hole.astype(np.float32), np.ones((3, 3))), (0, 0), 1.2)[..., None]
    return (img * (1 - m) + big * m).clip(0, 255).astype(np.uint8)


def _solid(ok: np.ndarray, ppm: float) -> np.ndarray:
    """Kleine Inseln zwischen Hindernissen (Räder, Schatten, Laub) weglassen."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ok.astype(np.uint8), connectivity=4)
    keep = stats[:, cv2.CC_STAT_AREA] >= min(.6 * ppm * ppm, .25 * ok.sum())
    keep[0] = False
    return keep[lab]


def _patch(img: np.ndarray, ok: np.ndarray, other: np.ndarray, ok2: np.ndarray, ppm: float) -> tuple[np.ndarray, np.ndarray]:
    """Lücken mit einem zweiten Foto schließen, aber nur wo es am Rand der Lücke farblich passt."""
    both, new = ok & ok2, ok2 & ~ok
    if not new.any():
        return img, ok
    other = other.astype(np.float32)
    if both.sum() > 200:
        other = other * (np.median(img[both], 0) / np.maximum(np.median(other[both], 0), 1)).clip(.5, 2)
    ring = np.ones((max(3, int(ppm * .25)) | 1,) * 2, np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(new.astype(np.uint8))
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 9:
            continue
        e = ring.shape[0]
        box = np.s_[max(0, y - e):y + h + e, max(0, x - e):x + w + e]
        part = lab[box] == i
        edge = (cv2.dilate(part.astype(np.uint8), ring) > 0) & both[box]
        if edge.sum() > 20 and np.abs(img[box][edge] - other[box][edge]).mean() > 42:
            continue                                        # dort steht im anderen Foto etwas anderes
        m = np.maximum(cv2.GaussianBlur(part.astype(np.float32), (0, 0), 2) * ok2[box], part)[..., None]
        img[box] = img[box] * (1 - m) + other[box] * m
        ok[box] |= part
    return img, ok


def bake(faces: list[Face], views: dict[str, View], mesh: autofit.Mesh, tick=lambda share: None) -> dict[str, dict]:
    """Wandbilder: Fläche -> {"image" (BGR), "ppm", "seen", "res", "photos", "color"}."""
    number = {k: i + 1 for i, k in enumerate(mesh[3])}
    walls = [f for f in faces if f.kind == "wall" and f.key in number]
    out = {}
    for no, f in enumerate(walls):
        tick(no / len(walls))
        probe_xyz, probe_in = texels(f, max(8, int(f.w * 8)), max(8, int(f.h * 8)))
        rank = []
        for name, v in views.items():
            _, ok, res = v.sample(probe_xyz, probe_in, number[f.key])
            if ok.sum() >= .08 * probe_in.sum() and (r := float(np.median(res[ok])) * 8) >= MIN_RES:
                rank.append((r ** .7 * ok.sum() / probe_in.sum(), r, name))
        if not rank:
            continue
        rank.sort(reverse=True)
        ppm = min(PPM, max(16., rank[0][1] * 1.3), 4000 / max(f.w, f.h))
        w, h = max(8, round(f.w * ppm)), max(8, round(f.h * ppm))
        xyz, inside = texels(f, w, h)
        img = ok = None
        for _, r, name in rank:
            rgb, good, _ = views[name].sample(xyz, inside, number[f.key])
            good = _solid(good, ppm)
            if img is None:
                img, ok = rgb.astype(np.float32), good
            elif r > rank[0][1] * .15:
                img, ok = _patch(img, ok, rgb, good, ppm)
        img = img.clip(0, 255).astype(np.uint8)
        seen = float(ok.sum() / max(1, inside.sum()))
        if ok.sum() < 60:
            continue
        out[f.key] = {"image": _fill(img, ~ok, ppm), "ppm": ppm, "seen": round(seen, 3), "res": round(rank[0][1], 1),
                      "photos": [n for *_, n in rank], "color": _dominant(img, ok)}
    return out


def even_light(baked: dict[str, dict]) -> None:
    """Schatten herausrechnen: helle Wände eines Baukörpers bekommen dieselbe Helligkeit (X-Plane beleuchtet selbst)."""
    by_body: dict[str, list[dict]] = {}
    for key, b in baked.items():
        by_body.setdefault(key.split("/")[0], []).append(b)
    for group in by_body.values():
        ref = max((b["color"] for b in group), key=lambda c: c.sum())
        if ref.mean() < 130:
            continue                                        # dunkle oder verglaste Körper bleiben, wie sie sind
        for b in group:
            if .25 * ref.mean() < b["color"].mean() < .93 * ref.mean():
                gain = (ref / np.maximum(b["color"], 1)).clip(1, 2.8)
                b["image"] = (b["image"] * gain).clip(0, 255).astype(np.uint8)
                b["color"] = ref.copy()


def has_railing(views: dict[str, View], faces: list[Face], mesh: autofit.Mesh, cab: str) -> bool:
    """Ist am Fuß der Kanzel ein Geländer zu erkennen?"""
    nums = [i + 1 for i, k in enumerate(mesh[3]) if k.startswith(cab + "/w")]
    for v in views.values():
        m = np.isin(v.id, nums)
        if m.sum() > 400:
            ys = np.where(m.any(1))[0]
            low = m.copy()
            low[: int(ys[0] + (ys[-1] - ys[0]) * .55)] = False
            if low.sum() and v.rail[low].mean() > .12:
                return True
    return False
