"""Ansichten eines Gebäudemodells als ein Bild, damit Claude sein Ergebnis prüfen kann. Gerechnet ohne Grafikkarte."""

from __future__ import annotations

import base64
import io
import math
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image, ImageDraw

from . import photomodel, phototex

if TYPE_CHECKING:
    from .server import AppState

SKY, GROUND = (214, 226, 236), (150, 160, 140)
CELL = (500, 380)
# Name, Blickrichtung waagerecht (0 = von vorn, 90 = von rechts), Neigung
VIEWS = (("Vorne", 0, 0), ("Rechts", 90, 0), ("Oben", 0, 90), ("Hinten", 180, 0), ("Links", 270, 0), ("Von vorn rechts oben", 35, 28))


def _axes(turn: float, tilt: float) -> np.ndarray:
    """Zeilen: Bild-rechts, Bild-oben, zum Betrachter hin; x rechts, y hinten, z oben."""
    a, t = math.radians(turn), math.radians(tilt)
    right = (math.cos(a), math.sin(a), 0)
    to = (math.sin(a) * math.cos(t), -math.cos(a) * math.cos(t), math.sin(t))
    up = (-math.sin(a) * math.sin(t), math.cos(a) * math.sin(t), math.cos(t))
    return np.array([right, up, to])


def _load(st: "AppState", faces: list) -> list[tuple]:
    out = []
    folder = st.cache_dir / "fotobau"
    for f in faces:
        if not f.mesh.idx:
            continue
        p = np.array(f.mesh.pos, float).reshape(-1, 3)
        tex = None
        if f.kind not in photomodel.SOLID:
            try:
                with Image.open(phototex.preview_png(f, st.photos, folder, 512)) as im:
                    tex = np.asarray(im.convert("RGB"), np.float32)
            except (OSError, ValueError):
                pass                                    # fehlendes Foto: die Farbe der Fläche genügt
        if tex is None:
            tex = np.array([[phototex.solid_color(f)]], np.float32)
        nrm = np.array(f.mesh.nrm, float).reshape(-1, 3)
        out.append((np.stack([p[:, 0], -p[:, 2], p[:, 1]], 1), np.stack([nrm[:, 0], -nrm[:, 2], nrm[:, 1]], 1),
                    np.array(f.mesh.uv, float).reshape(-1, 2), np.array(f.mesh.idx, int).reshape(-1, 3), tex))
    return out


def _draw(parts: list[tuple], axes: np.ndarray, size: tuple[int, int], scale: float, mid: np.ndarray, floor: bool) -> np.ndarray:
    w, h = size
    img = np.empty((h, w, 3), np.float32)
    img[:] = SKY if floor else GROUND
    if floor:                                           # Boden in den waagerechten Ansichten
        y0 = h / 2 - (axes[1] @ (np.array([mid[0], mid[1], 0]) - mid)) * scale
        img[max(0, min(h, round(y0))):] = GROUND
    depth = np.full((h, w), -1e9)
    sun = np.array([-.35, -.55, .76])
    for pos, nrm, uv, idx, tex in parts:
        q = (pos - mid) @ axes.T
        sx, sy, sz = w / 2 + q[:, 0] * scale, h / 2 - q[:, 1] * scale, q[:, 2]
        light = .62 + .38 * np.clip(nrm @ sun, 0, 1)
        th, tw = tex.shape[:2]
        for tri in idx:
            x, y = sx[tri], sy[tri]
            x0, x1 = max(0, math.floor(x.min())), min(w, math.ceil(x.max()) + 1)
            y0, y1 = max(0, math.floor(y.min())), min(h, math.ceil(y.max()) + 1)
            area = (x[1] - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (y[1] - y[0])
            if x0 >= x1 or y0 >= y1 or abs(area) < 1e-6:
                continue
            gx, gy = np.arange(x0, x1)[None] + .5, np.arange(y0, y1)[:, None] + .5
            b = ((gx - x[0]) * (y[2] - y[0]) - (x[2] - x[0]) * (gy - y[0])) / area
            c = ((x[1] - x[0]) * (gy - y[0]) - (gx - x[0]) * (y[1] - y[0])) / area
            a = 1 - b - c
            z = a * sz[tri[0]] + b * sz[tri[1]] + c * sz[tri[2]]
            hit = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6) & (z > depth[y0:y1, x0:x1])
            if not hit.any():
                continue
            a, b, c = a[hit], b[hit], c[hit]
            u = a * uv[tri[0], 0] + b * uv[tri[1], 0] + c * uv[tri[2], 0]
            v = a * uv[tri[0], 1] + b * uv[tri[1], 1] + c * uv[tri[2], 1]
            col = tex[np.clip(((1 - v) * th).astype(int), 0, th - 1), np.clip((u * tw).astype(int), 0, tw - 1)]
            img[y0:y1, x0:x1][hit] = col * light[tri].mean()
            depth[y0:y1, x0:x1][hit] = z[hit]
    return img


def sheet(st: "AppState", recipe: dict) -> bytes:
    """Sechs Ansichten im selben Maßstab je Bild, mit Beschriftung und Maßstabsbalken, als JPEG."""
    faces = photomodel.build(recipe)
    x0, x1, y0, y1, _ = photomodel.bounds(faces)
    zs = [z for f in faces for z in f.mesh.pos[1::3]]
    z0, z1 = min(0.0, min(zs)), max(zs)
    parts, (w, h), top = _load(st, faces), CELL, 26
    mid = np.array([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2])
    corners = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]) - mid
    out = Image.new("RGB", (3 * w, 2 * (h + top)), (30, 34, 40))
    d = ImageDraw.Draw(out)
    for i, (name, turn, tilt) in enumerate(VIEWS):
        axes = _axes(turn, tilt)
        half = np.abs(corners @ axes.T).max(0)
        scale = min((w - 40) / 2 / max(half[0], .5), (h - 50) / 2 / max(half[1], .5))
        im = Image.fromarray(np.clip(_draw(parts, axes, CELL, scale, mid, tilt == 0), 0, 255).astype(np.uint8))
        left, upper = i % 3 * w, i // 3 * (h + top)
        out.paste(im, (left, upper + top))
        d.text((left + 10, upper + 5), name + (" (hinten ist oben)" if name == "Oben" else ""), fill=(255, 255, 255), font_size=15)
        bar = next(b for b in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000) if b * scale >= 50)
        x, y = left + 14, upper + top + h - 10
        d.line((x, y, x + bar * scale, y), fill=(20, 20, 20), width=3)
        d.text((x, y - 19), f"{bar} m", fill=(20, 20, 20), font_size=14)
        d.line((left, upper, left, upper + h + top), fill=(30, 34, 40), width=3)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def image(st: "AppState", recipe: dict, caption: str) -> dict:
    return {"caption": caption, "type": "image/jpeg", "data": base64.b64encode(sheet(st, recipe)).decode("ascii")}
