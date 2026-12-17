"""Texturen importierter Modelle für X-Plane 12 aufbereiten („rendern“).

Ältere Szenerien (FSX-Erbe, auch in vielen MSFS-Paketen) haben kleine, stark komprimierte
Texturen (256–512 px, DXT1) und kein PBR-Material. In X-Plane 12 wirken sie neben den
Laminar-Gebäuden (2k-Albedo + Normal-/Material-Map) grob und flach. Deshalb:

* Albedo hochskalieren (Lanczos, bis 4x, höchstens 2048 px), Blockartefakte glätten, nachschärfen
  und ein feines Detailkorn einrechnen, wie es die XP12-Texturen haben.
* Eine Normal-Map im X-Plane-Format erzeugen (``NORMAL_METALNESS``): R/G = Normale,
  B = Metallanteil, A = Glanz (1 = glänzend). Liegt eine echte Normal-Map bei, wird sie
  übernommen (grüner Kanal gedreht, weil glTF die Texturkoordinate v andersherum zählt).
* Leuchttexturen (LIT) nur hochskalieren.

Nur Pillow, kein numpy, damit die App ohne weitere Pakete läuft.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

MAX_PX = 2048


@dataclass
class Material:
    metallic: float = 0.0      # 0 = Kunststoff/Stein, 1 = Metall
    roughness: float = 0.7     # 0 = spiegelnd, 1 = matt


def target_size(w: int, h: int, max_px: int = MAX_PX) -> tuple[int, int]:
    f = 1
    while f < 4 and max(w, h) * f * 2 <= max_px:
        f *= 2
    if max(w, h) < 1024 and f < 2 and max(w, h) * 2 <= max_px:
        f = 2
    return w * f, h * f


def _open(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    return im.convert("RGBA")


def upscale(im, size: tuple[int, int], detail: float = 0.0):
    """Hochskalieren mit Lanczos, leichtem Nachschärfen und optionalem Detailkorn (0..1)."""
    from PIL import Image, ImageChops, ImageFilter
    if im.size == size and not detail:
        return im
    factor = size[0] / im.size[0]
    rgb, a = im.convert("RGB"), im.getchannel("A")
    if factor > 1:
        # DXT-Blöcke (4x4) vor dem Vergrößern leicht glätten
        rgb = rgb.filter(ImageFilter.SMOOTH) if min(im.size) >= 64 else rgb
    rgb = rgb.resize(size, Image.LANCZOS)
    a = a.resize(size, Image.BICUBIC)
    if factor > 1:
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=max(1.0, factor * 0.6), percent=70, threshold=2))
    if detail > 0:
        noise = Image.effect_noise(size, 40).filter(ImageFilter.GaussianBlur(0.5))
        n3 = Image.merge("RGB", (noise, noise, noise))
        rgb = Image.blend(rgb, ImageChops.overlay(rgb, n3), min(0.35, detail))
    out = rgb.convert("RGBA")
    out.putalpha(a)
    return out


def height_normal_map(albedo, mat: Material, strength: float = 1.0):
    """Normal-/Material-Map aus der Helligkeit der Albedo (Kanten = Fugen, Bleche, Fenster)."""
    from PIL import Image, ImageFilter
    size = albedo.size
    lum = albedo.convert("L")
    height = lum.filter(ImageFilter.GaussianBlur(max(0.6, size[0] / 1024)))
    fine = Image.effect_noise(size, 18).filter(ImageFilter.GaussianBlur(0.7))
    height = Image.blend(height, fine, 0.12)
    s = max(1.0, 4.0 / max(strength, 0.05))
    # X-Plane: v zeigt im Bild nach oben -> G = +dH/dZeile, R = -dH/dx
    kr = ImageFilter.Kernel((3, 3), [1, 0, -1, 2, 0, -2, 1, 0, -1], scale=s, offset=128)
    kg = ImageFilter.Kernel((3, 3), [-1, -2, -1, 0, 0, 0, 1, 2, 1], scale=s, offset=128)
    r, g = height.filter(kr), height.filter(kg)
    b = Image.new("L", size, int(round(255 * max(0.0, min(1.0, mat.metallic)))))
    gloss = 1.0 - max(0.0, min(1.0, mat.roughness))
    # dunkle (verschmutzte) Stellen etwas matter
    a = lum.point(lambda v: int(round(255 * gloss * (0.75 + 0.25 * v / 255))))
    return Image.merge("RGBA", (r, g, b, a))


def convert_normal_map(nml, size: tuple[int, int], mat: Material, mr=None):
    """glTF-Normal-Map (+ Metal/Rough-Map) ins X-Plane-Format umrechnen."""
    from PIL import Image, ImageOps
    nml = nml.convert("RGB").resize(size, Image.LANCZOS)
    r, g, _ = nml.split()
    g = ImageOps.invert(g)
    if mr is not None:
        mr = mr.convert("RGB").resize(size, Image.BICUBIC)
        _, rough, metal = mr.split()
        b = metal.point(lambda v: int(v * mat.metallic)) if mat.metallic < 1 else metal
        a = rough.point(lambda v: 255 - int(v * mat.roughness))
    else:
        b = Image.new("L", size, int(round(255 * mat.metallic)))
        a = Image.new("L", size, int(round(255 * (1 - mat.roughness))))
    return Image.merge("RGBA", (r, g, b, a))


def render_textures(albedo_data: bytes | None, mat: Material, normal_data: bytes | None = None,
                    mr_data: bytes | None = None, lit_data: bytes | None = None,
                    enhance: bool = True) -> dict:
    """Liefert {"albedo": Image, "normal": Image|None, "lit": Image|None, "src_px": int, "px": int}."""
    res: dict = {"albedo": None, "normal": None, "lit": None, "src_px": 0, "px": 0}
    if albedo_data is None:
        return res
    alb = _open(albedo_data)
    res["src_px"] = max(alb.size)
    size = target_size(*alb.size) if enhance else alb.size
    res["albedo"] = upscale(alb, size, detail=0.18 if enhance and size != alb.size else 0.0)
    res["px"] = max(size)
    if normal_data is not None:
        try:
            mr = _open(mr_data) if mr_data else None
            res["normal"] = convert_normal_map(_open(normal_data), size, mat, mr)
        except Exception:  # noqa: BLE001 - unlesbare Normal-Map: selbst erzeugen
            res["normal"] = None
    if res["normal"] is None and enhance:
        res["normal"] = height_normal_map(res["albedo"], mat)
    if lit_data is not None:
        try:
            lit = _open(lit_data)
            res["lit"] = upscale(lit, size) if lit.size != size else lit
        except Exception:  # noqa: BLE001
            res["lit"] = None
    return res
