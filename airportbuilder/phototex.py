"""Bilder der Gebäudeflächen: Material, entzerrte Fotoausschnitte, Fenster, Tore, Türen und Schriften.

Jede Fläche (photomodel.Face) bekommt ein eigenes Bild in festem Maßstab (Pixel je Meter). Beim Speichern
kommen alle Bilder zusammen auf einen Texturbogen mit Normal-Map und Nachtlicht für X-Plane 12.

Alles mit Pillow und offline. Die Erkennung aus Fotos (autofit.py, autobake.py) liefert nur fertige Wandbilder zu."""

from __future__ import annotations

import functools
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from .photomodel import SOLID, Face

MATERIALS = {"putz": "Putz", "farbe": "Glatte Farbe", "trapez": "Trapezblech", "well": "Wellblech / Welleternit",
             "ziegel": "Ziegelmauerwerk", "beton": "Beton", "holz": "Holzbretter", "glas": "Glas",
             "pappe": "Dachpappe", "dachziegel": "Dachziegel"}
ITEMS = {"photo": "Fotoausschnitt", "window": "Fenster", "gate": "Tor", "door": "Tür", "text": "Schrift", "area": "Farbfläche"}
DEFAULTS = {"wall": ("putz", "#e6e3dc"), "roof": ("pappe", "#55585c"), "edge": ("farbe", "#4a4d52"),
            "soffit": ("farbe", "#c9c7c0"), "rail": ("farbe", "#3a3d42")}
MAX_PHOTO, MAX_ATLAS, PAD, MAX_ITEMS = 4096, 4096, 4, 60
RENDER_VERSION = 2
FONTS = Path(__file__).resolve().parent / "web" / "vendor" / "fonts"
_ID = re.compile(r"^[0-9a-f]{16}$")


# ------------------------------------------------------------------ Fotos

class PhotoStore:
    """Fotos nach Inhalt benannt im Zwischenspeicher; beim Speichern wandern sie in den Bibliothekseintrag."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def path(self, pid: str) -> Path:
        if not _ID.match(pid or ""):
            raise ValueError("Ungültiges Foto.")
        return self.folder / f"{pid}.jpg"

    def add(self, data: bytes) -> dict:
        try:
            with Image.open(io.BytesIO(data)) as im:
                focal = _focal(im)
                im = ImageOps.exif_transpose(im).convert("RGB")
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as ex:
            raise ValueError("Dieses Bild lässt sich nicht lesen. Möglich sind JPG, PNG, WebP, BMP und TIFF "
                             "(iPhone-Fotos im HEIC-Format bitte vorher als JPG speichern).") from ex
        if min(im.size) < 8:
            raise ValueError("Das Bild ist zu klein.")
        im.thumbnail((MAX_PHOTO, MAX_PHOTO), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=95, subsampling=0)       # ohne Aufnahmeort und andere Zusatzdaten
        out = self._write(buf.getvalue(), im.size)
        if focal:                                             # im Verhältnis zur Bildbreite
            out["focal"] = round(focal * math.hypot(*im.size) / 43.27 / im.size[0], 3)
        return out

    def _write(self, jpg: bytes, size: tuple[int, int]) -> dict:
        pid = hashlib.sha256(jpg).hexdigest()[:16]
        p = self.path(pid)
        if not p.is_file():
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".neu")
            tmp.write_bytes(jpg)
            tmp.replace(p)
        return {"id": pid, "w": size[0], "h": size[1]}

    def adopt(self, src: Path, pid: str) -> None:
        """Foto aus einem Bibliothekseintrag bereitstellen."""
        p = self.path(pid)
        if not p.is_file() and src.is_file():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(src.read_bytes())

    def open(self, pid: str) -> Image.Image:
        p = self.path(pid)
        if not p.is_file():
            raise ValueError("Ein verwendetes Foto fehlt. Bitte neu laden.")
        return _load(str(p))


def _focal(im: Image.Image) -> float | None:
    """Brennweite umgerechnet auf Kleinbild (mm), wenn die Kamera sie eingetragen hat."""
    try:
        v = float(im.getexif().get_ifd(0x8769).get(41989) or 0)
    except (AttributeError, TypeError, ValueError, ZeroDivisionError, OSError):
        return None
    return v if 8 <= v <= 400 else None


@functools.lru_cache(maxsize=6)
def _load(path: str) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGB")


def homography(src: list, dst: list) -> list[float]:
    """8 Werte für Image.transform(PERSPECTIVE): bildet dst-Punkte (Ausgabe) auf src-Punkte (Foto) ab."""
    rows = []
    for (u, v), (x, y) in zip(src, dst):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    n = 8
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(rows[r][c]))
        if abs(rows[p][c]) < 1e-9:
            raise ValueError("Die vier Eckpunkte im Foto liegen ungünstig (auf einer Linie oder übereinander).")
        rows[c], rows[p] = rows[p], rows[c]
        for r in range(n):
            if r != c:
                k = rows[r][c] / rows[c][c]
                if k:
                    rows[r] = [a - k * b for a, b in zip(rows[r], rows[c])]
    return [rows[i][8] / rows[i][i] for i in range(n)]


def convex(quad: list) -> bool:
    s = []
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4]
        s.append((bx - ax) * (cy - by) - (by - ay) * (cx - bx))
    return all(v > 0 for v in s) or all(v < 0 for v in s)


def quad_of(q) -> list[tuple[float, float]]:
    try:
        out = [(float(p[0]), float(p[1])) for p in q]
    except (TypeError, ValueError, IndexError) as ex:
        raise ValueError("Ungültiger Fotoausschnitt.") from ex
    if len(out) != 4 or not all(math.isfinite(v) for p in out for v in p) or not convex(out):
        raise ValueError("Die vier Ecken des Fotoausschnitts müssen der Reihe nach außen herum liegen.")
    return out


def photo_ratio(quad: list, size: tuple[int, int]) -> float:
    """Breite : Höhe des echten Rechtecks hinter vier Fotoecken (unten links, unten rechts, oben rechts, oben links).

    Annahme: normale Kamera, Bildmitte = optische Achse (Zhang/He, „Whiteboard scanning“). Bei fast
    frontaler Aufnahme ist die Brennweite nicht bestimmbar, dann zählen die mittleren Kantenlängen."""
    quad = quad_of(quad)
    cx, cy = size[0] / 2, size[1] / 2
    m1, m2, m4, m3 = [(x - cx, y - cy, 1.0) for x, y in quad]          # m1 u.l., m2 u.r., m3 o.l., m4 o.r.

    def cross(a, b):
        return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]

    def dot(a, b):
        return sum(p * q for p, q in zip(a, b))

    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = quad
    plain = ((math.hypot(x2 - x1, y2 - y1) + math.hypot(x3 - x4, y3 - y4))
             / max(1e-6, math.hypot(x3 - x2, y3 - y2) + math.hypot(x4 - x1, y4 - y1)))
    d2, d3 = dot(cross(m2, m4), m3), dot(cross(m3, m4), m2)
    if abs(d2) < 1e-9 or abs(d3) < 1e-9:
        return plain
    k2, k3 = dot(cross(m1, m4), m3) / d2, dot(cross(m1, m4), m2) / d3
    n2 = [k2 * a - b for a, b in zip(m2, m1)]
    n3 = [k3 * a - b for a, b in zip(m3, m1)]
    diag = max(size)
    if abs(n2[2] * n3[2]) < 1e-4:                                      # keine Fluchtpunkte in beiden Richtungen
        f2 = (1.0 * diag) ** 2
    else:
        f2 = -(n2[0] * n3[0] + n2[1] * n3[1]) / (n2[2] * n3[2])
        if not (0.4 * diag) ** 2 < f2 < (6 * diag) ** 2:
            f2 = (1.0 * diag) ** 2
    a = (n2[0] ** 2 + n2[1] ** 2) / f2 + n2[2] ** 2
    b = (n3[0] ** 2 + n3[1] ** 2) / f2 + n3[2] ** 2
    r = math.sqrt(a / b) if b > 0 else plain
    return r if 0.02 < r < 50 else plain


def warp(photo: Image.Image, quad: list, dst: list, size: tuple[int, int]) -> tuple[Image.Image, Image.Image]:
    """Fotoausschnitt entzerren: (Bild, Maske der vom Foto gedeckten Fläche). dst in Pixeln der Ausgabe."""
    quad = quad_of(quad)

    def edges(q):
        return [math.dist(q[i], q[(i + 1) % 4]) for i in range(4)]

    shrink = min(a / max(b, 1e-6) for a, b in zip(sorted(edges(quad)), sorted(edges(dst))))
    if shrink > 1.6:                          # viel größeres Foto: erst verkleinern, sonst flimmert das Ergebnis
        k = int(min(8, shrink))
        if k > 1:
            photo = photo.reduce(k)
            quad = [(x / k, y / k) for x, y in quad]
    co = homography(quad, dst)
    img = photo.transform(size, Image.PERSPECTIVE, co, Image.BICUBIC)
    mask = Image.new("L", photo.size, 255).transform(size, Image.PERSPECTIVE, co, Image.NEAREST)
    return img, mask


# ------------------------------------------------------------------ Material

@dataclass
class Layers:
    """Bildebenen einer Fläche: Farbe, Relief (128 = eben), Glanz (0..255), Nachtlicht."""
    rgb: Image.Image
    height: Image.Image
    gloss: Image.Image
    lit: Image.Image | None = None

    def light(self) -> Image.Image:
        if self.lit is None:
            self.lit = Image.new("RGB", self.rgb.size, (0, 0, 0))
        return self.lit


def color(value, default: str = "#808080") -> tuple[int, int, int]:
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(value or ""))
    h = m.group(1) if m else default[1:]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _tint(shade: Image.Image, rgb: tuple[int, int, int], neutral: int = 200) -> Image.Image:
    """Helligkeitsbild (neutral = unverändert) mit einer Farbe multiplizieren."""
    return Image.merge("RGB", [shade.point([min(255, int(c * v / neutral + .5)) for v in range(256)]) for c in rgb])


def _noise(size: tuple[int, int], sigma: float, cell: float = 1.0) -> Image.Image:
    """Rauschen um 128; cell > 1 ergibt weiche Flecken dieser Größe in Pixeln."""
    if cell <= 1:
        return Image.effect_noise(size, sigma)
    small = (max(2, int(size[0] / cell) + 2), max(2, int(size[1] / cell) + 2))
    return Image.effect_noise(small, sigma).resize(size, Image.BICUBIC)


def _wave(n: int, period: float, fn) -> Image.Image:
    """Zeile mit n Pixeln, fn(Phase 0..1) -> 0..255."""
    period = max(period, 1.0)
    return Image.frombytes("L", (n, 1), bytes(max(0, min(255, int(fn((i / period) % 1.0)))) for i in range(n)))


def _add(img: Image.Image, other: Image.Image, scale: float = 1.0) -> Image.Image:
    """img + (other - 128) * scale."""
    lut = [max(0, min(255, int(128 + (v - 128) * scale))) for v in range(256)]
    return ImageChops.add(img, other.point(lut), 1, -128)


def material(name: str, base: tuple[int, int, int], w: int, h: int, ppm: float, dirt: float) -> Layers:
    """Grundfläche w × h Pixel mit ppm Pixeln je Meter."""
    size = (w, h)
    shade, height, gloss = Image.new("L", size, 200), Image.new("L", size, 128), 40
    if name in ("trapez", "well"):
        if name == "trapez":
            def prof(t): return 1.0 if t < .4 else 1 - (t - .4) / .1 if t < .5 else 0.0 if t < .9 else (t - .9) / .1
            period, amp = .25, 90
        else:
            def prof(t): return .5 + .5 * math.cos(2 * math.pi * t)
            period, amp = .18, 110
        p = period * ppm
        height = _wave(w, p, lambda t: 128 + amp * (prof(t) - .5)).resize(size)
        shade = _wave(w, p, lambda t: 200 + 26 * (prof((t + .06) % 1) - prof((t - .06) % 1)) + 14 * (prof(t) - .6)).resize(size)
        shade = _add(shade, _noise(size, 10))
        gloss = 90 if name == "trapez" else 45
    elif name == "ziegel":
        bw, bh, j = .25 * ppm, .0833 * ppm, max(1.0, .012 * ppm)
        shade, height = Image.new("L", size, 205), Image.new("L", size, 95)
        ds, dh = ImageDraw.Draw(shade), ImageDraw.Draw(height)
        for r in range(int(h / bh) + 1):
            for c in range(-1, int(w / bw) + 1):
                x, y = (c + (r % 2) / 2) * bw, r * bh
                box = (x + j / 2, y + j / 2, x + bw - j / 2, y + bh - j / 2)
                if box[2] - box[0] >= 1 and box[3] - box[1] >= 1:
                    ds.rectangle(box, fill=150 + (r * 7919 + c * 104729) % 45)
                    dh.rectangle(box, fill=150)
        shade, gloss = _add(shade, _noise(size, 14)), 25
    elif name == "beton":
        shade = _add(_add(shade, _noise(size, 60, .8 * ppm), .35), _noise(size, 12))
        d, dh = ImageDraw.Draw(shade), ImageDraw.Draw(height)
        step = 2.5 * ppm
        for i in range(1, int(w / step) + 1):
            d.line((i * step, 0, i * step, h), fill=140, width=max(1, int(.015 * ppm)))
            dh.line((i * step, 0, i * step, h), fill=60, width=max(1, int(.015 * ppm)))
        height = _add(height, _noise(size, 14))
    elif name == "holz":
        p = .14 * ppm
        shade = _wave(w, p, lambda t: 110 if t < .07 else 205).resize(size)
        d = ImageDraw.Draw(shade)
        for i in range(int(w / p) + 1):
            d.rectangle((i * p + .07 * p, 0, (i + 1) * p, h), fill=180 + (i * 7919) % 36)
        grain = Image.effect_noise((w, max(2, h // 24)), 26).resize(size, Image.BICUBIC)
        shade = _add(shade, grain, .7)
        height = _wave(w, p, lambda t: 60 if t < .07 else 140).resize(size)
        gloss = 30
    elif name == "glas":
        grad = Image.linear_gradient("L").resize(size).transpose(Image.FLIP_TOP_BOTTOM)
        shade = _add(grad.point([int(120 + v * .5) for v in range(256)]), _noise(size, 70, 1.5 * ppm), .5)
        gloss = 235
    elif name == "pappe":
        shade = _add(_add(shade, _noise(size, 40, .6 * ppm), .4), _noise(size, 30))
        height = _add(height, _noise(size, 30))
        d, step = ImageDraw.Draw(shade), 1.0 * ppm
        for i in range(1, int(w / step) + 1):
            d.line((i * step, 0, i * step, h), fill=150, width=max(1, int(.03 * ppm)))
        gloss = 18
    elif name == "dachziegel":
        pw, ph = .22 * ppm, .34 * ppm
        cols = _wave(w, pw, lambda t: 128 + 90 * math.sin(math.pi * t)).resize(size)
        rows = _wave(h, ph, lambda t: 128 + 60 * (t - .5)).resize((h, 1)).rotate(90, expand=True).resize(size)
        height = _add(cols, rows, .8)
        shade = _add(_add(shade, cols, .35), rows, .5)
        shade, gloss = _add(shade, _noise(size, 40, .3 * ppm), .3), 35
    elif name == "putz":
        shade = _add(_add(shade, _noise(size, 14)), _noise(size, 30, .1 * ppm), .15)
        height, gloss = _add(height, _noise(size, 34)), 15
    else:
        shade, gloss = _add(shade, _noise(size, 5)), 60
    if dirt > 0 and name != "glas":
        shade = _add(shade, _noise(size, 60, 1.7 * ppm), .35 * dirt)
        streak = Image.effect_noise((max(2, int(w / (.12 * ppm)) + 1), max(2, int(h / (3 * ppm)) + 2)), 60).resize(size, Image.BICUBIC)
        shade = _add(shade, streak, .18 * dirt)
        # unten Spritzwasser, oben Schatten der Traufe
        ramp = Image.linear_gradient("L").resize(size)
        shade = ImageChops.subtract(shade, ramp.point([int(max(0, v - 225) * 1.5 * dirt) for v in range(256)]))
    return Layers(_tint(shade, base), height, Image.new("L", size, gloss))


# ------------------------------------------------------------------ Aufgesetzte Teile

def _f(d: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(d.get(key, default))
    except (TypeError, ValueError):
        v = default
    return min(hi, max(lo, v if math.isfinite(v) else default))


def _paste(la: Layers, part: Layers, at: tuple[int, int], mask: Image.Image | None = None) -> None:
    la.rgb.paste(part.rgb, at, mask)
    la.height.paste(part.height, at, mask)
    la.gloss.paste(part.gloss, at, mask)
    if part.lit is not None:
        la.light().paste(part.lit, at, mask)
    elif la.lit is not None:
        la.lit.paste((0, 0, 0), (at[0], at[1], at[0] + part.rgb.width, at[1] + part.rgb.height), mask)


def _window(it: dict, w: int, h: int, ppm: float) -> Layers:
    frame, glass = color(it.get("color"), "#f2f2f0"), color(it.get("color2"), "#3b4a57")
    la = material("glas", glass, w, h, ppm, 0)
    d, dh, dg = ImageDraw.Draw(la.rgb), ImageDraw.Draw(la.height), ImageDraw.Draw(la.gloss)
    dh.rectangle((0, 0, w, h), fill=90)
    t = max(1, round(_f(it, "frame", .07, .01, .5) * ppm))
    cols, rows = int(_f(it, "cols", 2, 1, 40)), int(_f(it, "rows", 1, 1, 40))
    lit = Image.new("RGB", (w, h), (255, 214, 150)) if it.get("lit") else None
    bars = [(0, 0, w, t), (0, h - t, w, h), (0, 0, t, h), (w - t, 0, w, h)]
    bars += [(round(w * i / cols - t / 2), 0, round(w * i / cols + t / 2), h) for i in range(1, cols)]
    bars += [(0, round(h * i / rows - t / 2), w, round(h * i / rows + t / 2)) for i in range(1, rows)]
    if lit is not None:
        lit = ImageChops.multiply(lit, _tint(_add(Image.new("L", (w, h), 170), _noise((w, h), 60, .7 * ppm), .5), (255, 255, 255), 255))
    for b in bars:
        d.rectangle(b, fill=frame)
        dh.rectangle(b, fill=170)
        dg.rectangle(b, fill=70)
        if lit is not None:
            ImageDraw.Draw(lit).rectangle(b, fill=(0, 0, 0))
    blind = round(h * _f(it, "blind", 0, 0, 1))              # Außenjalousie, von oben geschlossen
    if blind > 1:
        p = max(2.0, .08 * ppm)
        col = _wave(blind, p, lambda q: 120 + 95 * q).rotate(-90, expand=True).resize((w, blind))
        la.rgb.paste(_tint(col, (196, 192, 184)), (0, 0))
        la.height.paste(_wave(blind, p, lambda q: 110 + 90 * q).rotate(-90, expand=True).resize((w, blind)), (0, 0))
        dg.rectangle((0, 0, w, blind), fill=70)
        if lit is not None:
            ImageDraw.Draw(lit).rectangle((0, 0, w, blind), fill=(0, 0, 0))
    la.lit = lit
    return la


def _gate(it: dict, w: int, h: int, ppm: float) -> Layers:
    c1, c2 = color(it.get("color"), "#e8e8e6"), color(it.get("color2"), "#b3252b")
    cols, rows = int(_f(it, "cols", 6, 1, 60)), int(_f(it, "rows", 1, 1, 30))
    la = material("trapez", c1, w, h, ppm, .25)
    if it.get("pattern") == "schach":
        other = material("trapez", c2, w, h, ppm, .25)
        m = Image.new("L", (w, h), 0)
        dm = ImageDraw.Draw(m)
        for r in range(rows):
            for c in range(cols):
                if (r + c) % 2 == 0:
                    dm.rectangle((round(w * c / cols), round(h * r / rows), round(w * (c + 1) / cols) - 1, round(h * (r + 1) / rows) - 1), fill=255)
        la.rgb.paste(other.rgb, (0, 0), m)
    d, dh, t = ImageDraw.Draw(la.rgb), ImageDraw.Draw(la.height), max(1, round(.03 * ppm))
    for c in range(cols + 1):
        x = min(w - t, round(w * c / cols))
        d.rectangle((x, 0, x + t - 1, h), fill=tuple(int(v * .55) for v in c1))
        dh.rectangle((x, 0, x + t - 1, h), fill=50)
    d.rectangle((0, 0, w, t), fill=tuple(int(v * .5) for v in c1))
    return la


def _door(it: dict, w: int, h: int, ppm: float) -> Layers:
    leaf = color(it.get("color"), "#6d7378")
    la = material("farbe", leaf, w, h, ppm, .2)
    d, dh, t = ImageDraw.Draw(la.rgb), ImageDraw.Draw(la.height), max(1, round(.06 * ppm))
    edge = tuple(int(v * .6) for v in leaf)
    for b in ((0, 0, w, t), (0, 0, t, h), (w - t, 0, w, h)):
        d.rectangle(b, fill=edge)
        dh.rectangle(b, fill=175)
    if it.get("glass"):
        g = _window({"cols": 1, "color": it.get("color"), "lit": it.get("lit")}, max(2, round(w * .7)), max(2, round(h * .45)), ppm)
        _paste(la, g, (round(w * .15), round(h * .1)))
    k = max(1, round(.03 * ppm))
    d.rectangle((w - t - 4 * k, round(h * .52), w - t - k, round(h * .52) + k), fill=(200, 200, 200))
    return la


@functools.lru_cache(maxsize=4)
def _font(bold: bool, size: int):
    return ImageFont.truetype(str(FONTS / f"LiberationSans-{'Bold' if bold else 'Regular'}.ttf"), size)


def _text(it: dict, w: int, h: int, ppm: float, under: Layers) -> tuple[Layers, Image.Image]:
    text = str(it.get("text") or "")[:120]
    big = 160
    font = _font(bool(it.get("bold")), big)
    x0, y0, x1, y1 = font.getbbox(text or " ")
    m = Image.new("L", (max(1, int(x1 - x0) + 8), max(1, int(y1 - y0) + 8)), 0)
    ImageDraw.Draw(m).text((4 - x0, 4 - y0), text, font=font, fill=255)
    if it.get("italic"):
        s = .2 * m.height
        m = m.transform((int(m.width + s), m.height), Image.AFFINE, (1, .2, -s, 0, 1, 0), Image.BICUBIC)
    k = min(w / m.width, h / m.height)
    if it.get("stretch"):
        m = m.resize((w, h), Image.LANCZOS)
    else:
        m = m.resize((max(1, int(m.width * k)), max(1, int(m.height * k))), Image.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    mask.paste(m, ((w - m.width) // 2, (h - m.height) // 2))
    la = Layers(Image.new("RGB", (w, h), color(it.get("color"), "#26282c")), under.height, Image.new("L", (w, h), 60))
    if it.get("back"):
        bg = material("farbe", color(it.get("color2"), "#e6e6e2"), w, h, ppm, .2)
        bg.rgb.paste(la.rgb, (0, 0), mask)
        return bg, Image.new("L", (w, h), 255)
    return la, mask


def _adjust(img: Image.Image, it: dict) -> Image.Image:
    for key, enh in (("bright", ImageEnhance.Brightness), ("contrast", ImageEnhance.Contrast), ("sat", ImageEnhance.Color)):
        v = _f(it, key, 1, .2, 3)
        if abs(v - 1) > .005:
            img = enh(img).enhance(v)
    return img


def render(face: Face, size: tuple[int, int], photos: PhotoStore) -> Layers:
    """Bild einer Fläche in size Pixeln."""
    spec, (w, h) = face.spec, size
    dm, dc = DEFAULTS[face.kind]
    ppx, ppy = w / face.w, h / face.h
    mat = spec.get("mat") if spec.get("mat") in MATERIALS else dm
    la = material(mat, color(spec.get("color"), dc), w, h, ppx, _f(spec, "dirt", .3, 0, 1))
    for it in (spec.get("items") or [])[:MAX_ITEMS]:
        kind, r = it.get("type"), it.get("rect")
        if kind == "photo" and (not it.get("photo") or not it.get("quad")):
            continue                                     # noch kein Ausschnitt gewählt
        if kind == "photo" and not r:                     # ganze Fläche, auch über schräge Ränder hinaus
            dst = [(x * ppx, h - y * ppy) for x, y in face.quad]
            _photo(la, it, photos, dst, (0, 0), size)
            continue
        if kind not in ITEMS or not isinstance(r, list) or len(r) != 4:
            continue
        x, y, rw, rh = (float(v) for v in r)
        if not (0 < rw < 1000 and 0 < rh < 1000):
            continue
        n, step = int(_f(it, "n", 1, 1, 100)), _f(it, "step", rw, .01, 1000)
        pw, ph = max(1, min(2 * MAX_ATLAS, round(rw * ppx))), max(1, min(2 * MAX_ATLAS, round(rh * ppy)))
        part: tuple[Layers, Image.Image | None] | None = None
        for i in range(n):
            at = (round((x + i * step) * ppx), round(h - (y + rh) * ppy))
            if at[0] >= w or at[1] >= h or at[0] + pw <= 0 or at[1] + ph <= 0:
                continue
            if kind == "photo":
                _photo(la, it, photos, [(0, ph), (pw, ph), (pw, 0), (0, 0)], at, (pw, ph))
                continue
            if part is None:
                if kind == "text":
                    box = (at[0], at[1], at[0] + pw, at[1] + ph)
                    under = Layers(la.rgb.crop(box), la.height.crop(box), la.gloss.crop(box))
                    part = _text(it, pw, ph, ppx, under)
                elif kind == "area":
                    am = it.get("mat") if it.get("mat") in MATERIALS else "farbe"
                    part = material(am, color(it.get("color")), pw, ph, ppx, _f(spec, "dirt", .3, 0, 1)), None
                else:
                    part = {"window": _window, "gate": _gate, "door": _door}[kind](it, pw, ph, ppx), None
            _paste(la, part[0], at, part[1])
    return la


def _photo(la: Layers, it: dict, photos: PhotoStore, dst: list, at: tuple[int, int], size: tuple[int, int]) -> None:
    img, mask = warp(photos.open(it["photo"]), it["quad"], dst, size)
    img = _adjust(img, it)
    if it.get("soft") and min(size) > 8:
        e = max(1, round(min(size) * .06))
        inner = Image.new("L", size, 0)
        inner.paste(255, (e, e, size[0] - e, size[1] - e))
        mask = ImageChops.multiply(mask, inner.filter(ImageFilter.GaussianBlur(e / 2)))
    lum = img.convert("L").filter(ImageFilter.GaussianBlur(1.2))
    relief = lum.point([int(128 + (v - 128) * .3) for v in range(256)])
    # dunkle, glatte Stellen sind meist Glas: etwas Glanz
    gloss = lum.point([110 if v < 60 else max(20, 110 - (v - 60) * 2) for v in range(256)])
    _paste(la, Layers(img, relief, gloss), at, mask)


# ------------------------------------------------------------------ Zusammenstellen

def solid_color(f: Face) -> tuple[int, int, int]:
    return color(f.spec.get("color"), DEFAULTS[f.kind][1])


def render_key(f: Face, size: tuple[int, int]) -> str:
    spec = {k: v for k, v in f.spec.items()}
    raw = json.dumps([RENDER_VERSION, f.kind, round(f.w, 3), round(f.h, 3), f.quad, spec, size], sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def _spec_key(f: Face) -> str:
    return json.dumps([f.kind, f.spec], sort_keys=True, default=str)


def density(f: Face) -> float:
    """Gewünschte Pixel je Meter."""
    items = f.spec.get("items") or []
    return 80.0 if items else 36.0 if f.kind == "roof" else 48.0


def preview_png(f: Face, photos: PhotoStore, folder: Path, max_px: int = 1024) -> Path:
    """Bild der Fläche für die 3D-Ansicht (aus dem Zwischenspeicher, wenn unverändert)."""
    k = min(density(f), max_px / max(f.w, f.h))
    size = (max(2, round(f.w * k)), max(2, round(f.h * k)))
    p = folder / f"{render_key(f, size)}.png"
    if not p.is_file():
        la = render(f, size, photos)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".neu")
        la.rgb.save(tmp, "PNG", compress_level=1)
        tmp.replace(p)
    return p


@dataclass
class Atlas:
    color: Image.Image
    normal: Image.Image
    lit: Image.Image | None
    place: dict[str, tuple[float, float, float, float]]
    ppm: float                              # erreichte Auflösung im Verhältnis zur gewünschten


def _pack(sizes: list[tuple[int, int]], width: int, limit: int) -> tuple[list[tuple[int, int]], int] | None:
    """Rechtecke in Reihen legen; None, wenn sie nicht passen."""
    pos: list = [None] * len(sizes)
    x = y = row = 0
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0])):
        w, h = sizes[i][0] + 2 * PAD, sizes[i][1] + 2 * PAD
        if w > width:
            return None
        if x + w > width:
            x, y, row = 0, y + row, 0
        if y + h > limit:
            return None
        pos[i] = (x + PAD, y + PAD)
        x, row = x + w, max(row, h)
    return pos, y + row


def atlas(faces: list[Face], photos: PhotoStore, limit: int = MAX_ATLAS) -> Atlas:
    """Texturbogen für alle Flächen; gleiche Flächen teilen sich ein Bild."""
    solids: dict[tuple, list[Face]] = {}
    groups: list[list[Face]] = []
    for f in faces:
        if f.kind in SOLID:
            solids.setdefault(solid_color(f), []).append(f)
            continue
        for g in groups:
            if _spec_key(g[0]) == _spec_key(f) and abs(g[0].w / f.w - 1) < .02 and abs(g[0].h / f.h - 1) < .02:
                g.append(f)
                break
        else:
            groups.append([f])
    chip = 8
    scale = 1.0
    while True:
        sizes = [(chip, chip)] * len(solids)
        for g in groups:
            k = density(g[0]) * scale
            sizes.append(tuple(max(4, min(limit - 2 * PAD, round(v * k))) for v in (g[0].w, g[0].h)))
        best = None
        for wd in (256, 512, 1024, 2048, 4096):
            if wd <= limit and (got := _pack(sizes, wd, limit)):
                ht = 1 << max(3, math.ceil(math.log2(max(got[1], 1))))
                if ht <= limit and (best is None or wd * ht < best[1] * best[2]):
                    best = (got[0], wd, ht)
        if best:
            break
        scale *= .9
        if scale < .01:
            raise ValueError("Das Gebäude ist zu groß für eine Textur. Bitte in mehrere Modelle aufteilen.")
    pos, wd, ht = best
    sheet = Layers(Image.new("RGB", (wd, ht), (128, 128, 128)), Image.new("L", (wd, ht), 128), Image.new("L", (wd, ht), 30))
    normal = Image.new("RGBA", (wd, ht), (128, 128, 0, 30))
    place: dict[str, tuple[float, float, float, float]] = {}

    def put(la: Layers, at: tuple[int, int], fs: list[Face]) -> None:
        w, h = la.rgb.size
        nm = normal_map(la.height, la.gloss)
        pairs = [(sheet.rgb, la.rgb), (normal, nm)] + ([(sheet.light(), la.lit)] if la.lit is not None else [])
        for dst, src in pairs:                # Rand wiederholen, damit in der Ferne nichts durchblutet
            dst.paste(src.resize((w + 2 * PAD, h + 2 * PAD), Image.NEAREST, (0, 0, w, h)), (at[0] - PAD, at[1] - PAD))
            dst.paste(src, at)
        for f in fs:
            place[f.key] = ((at[0] + .5) / wd, 1 - (at[1] + h - .5) / ht, (w - 1) / wd, (h - 1) / ht)

    for at, (rgb, fs) in zip(pos, solids.items()):
        put(Layers(Image.new("RGB", (chip, chip), rgb), Image.new("L", (chip, chip), 128), Image.new("L", (chip, chip), 60)), at, fs)
    for at, size, g in zip(pos[len(solids):], sizes[len(solids):], groups):
        put(render(g[0], size, photos), at, g)
    return Atlas(sheet.rgb, normal, sheet.lit, place, scale)


def normal_map(height: Image.Image, gloss: Image.Image, strength: float = 1.0) -> Image.Image:
    """X-Plane-Normal-Map: R/G = Neigung, B = Metall (0), A = Glanz."""
    s = 4.0 / strength
    kr = ImageFilter.Kernel((3, 3), [1, 0, -1, 2, 0, -2, 1, 0, -1], scale=s, offset=128)
    kg = ImageFilter.Kernel((3, 3), [-1, -2, -1, 0, 0, 0, 1, 2, 1], scale=s, offset=128)
    # Rand spiegeln, sonst entsteht am Bildrand eine falsche Kante
    big = ImageOps.expand(height, 1)
    w, h = height.size
    big.paste(height.crop((0, 0, 1, h)), (0, 1))
    big.paste(height.crop((w - 1, 0, w, h)), (w + 1, 1))
    big.paste(big.crop((0, 1, w + 2, 2)), (0, 0))
    big.paste(big.crop((0, h, w + 2, h + 1)), (0, h + 1))
    box = (1, 1, w + 1, h + 1)
    r, g = big.filter(kr).crop(box), big.filter(kg).crop(box)
    return Image.merge("RGBA", (r, g, Image.new("L", height.size, 0), gloss))


def rectified(photos: PhotoStore, pid: str, quad: list, ratio: float) -> dict:
    """Entzerrter Ausschnitt als eigenes Foto (für die Retusche)."""
    q = quad_of(quad)
    w = max(math.dist(q[0], q[1]), math.dist(q[3], q[2]))
    h = max(math.dist(q[1], q[2]), math.dist(q[0], q[3]))
    ratio = min(100.0, max(.01, ratio))
    w, h = (w, w / ratio) if w / ratio >= h else (h * ratio, h)
    k = min(1.0, 3000 / max(w, h))
    size = (max(8, round(w * k)), max(8, round(h * k)))
    img, _ = warp(photos.open(pid), quad, [(0, size[1]), (size[0], size[1]), (size[0], 0), (0, 0)], size)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95, subsampling=0)
    return photos._write(buf.getvalue(), size)
