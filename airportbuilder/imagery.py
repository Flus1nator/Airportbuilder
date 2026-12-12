"""Lokale Luftbilder (Ortho4XP-Kacheln) und Textur-Vorschauen aus X-Plane-Dateien.

Ortho4XP benennt Texturen "<y>_<x>_<Anbieter><Zoom>.dds"; jede Textur deckt 16x16 Web-Mercator-Kacheln
der Zoomstufe ab. Daraus ergibt sich die Georeferenz ohne weitere Dateien.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

ORTHO_NAME = re.compile(r"^(\d+)_(\d+)_([A-Za-z0-9]+?)(\d{2})\.dds$", re.IGNORECASE)


@dataclass
class OrthoTexture:
    path: Path
    y: int
    x: int
    provider: str
    zoom: int

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(süd, west, nord, ost)"""
        n = 2 ** self.zoom

        def lat(y: int) -> float:
            return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))

        return lat(self.y + 16), self.x / n * 360 - 180, lat(self.y), (self.x + 16) / n * 360 - 180

    @property
    def key(self) -> str:
        return hashlib.sha1(str(self.path).encode()).hexdigest()[:16]


def ortho_dirs(xplane_root: os.PathLike | str) -> list[Path]:
    root = Path(xplane_root)
    cs = root / "Custom Scenery"
    dirs: list[Path] = []
    if cs.is_dir():
        dirs += [d / "textures" for d in cs.iterdir() if d.is_dir() and "ortho" in d.name.lower()]
    ini = cs / "scenery_packs.ini"
    if ini.is_file():
        for line in ini.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("SCENERY_PACK") and "ortho" in line.lower():
                p = Path(line.split(" ", 1)[1].strip().rstrip("/\\"))
                if not p.is_absolute():
                    p = root / p
                dirs.append(p / "textures")
    seen, out = set(), []
    for d in dirs:
        try:
            key = d.resolve()
        except OSError:
            key = d
        if key not in seen and d.is_dir():
            seen.add(key)
            out.append(d)
    return out


def find_textures(xplane_root: os.PathLike | str, bbox: tuple[float, float, float, float]) -> list[OrthoTexture]:
    s, w, n, e = bbox
    found: dict[tuple[int, int, int], OrthoTexture] = {}
    for d in ortho_dirs(xplane_root):
        for f in d.glob("*.dds"):
            m = ORTHO_NAME.match(f.name)
            if not m:
                continue
            t = OrthoTexture(f, int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4)))
            ts, tw, tn, te = t.bounds
            if ts < n and tn > s and tw < e and te > w:
                found.setdefault((t.zoom, t.y, t.x), t)
    return sorted(found.values(), key=lambda t: t.zoom)


def dds_to_jpeg(path: Path, cache_dir: Path, max_px: int = 4096, quality: int = 85) -> Path:
    from PIL import Image  # Pillow wird nur für Bilder gebraucht

    st = path.stat()
    key = hashlib.sha1(f"{path}|{st.st_mtime}|{max_px}".encode()).hexdigest()[:20]
    out = cache_dir / "ortho" / f"{key}.jpg"
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as im:
        im = im.convert("RGB")
        if max(im.size) > max_px:
            im.thumbnail((max_px, max_px))
        tmp = out.with_suffix(".part")
        im.save(tmp, "JPEG", quality=quality)
    tmp.replace(out)
    return out


# ---------------------------------------------------------------- Textur-Vorschau für Facades/Objekte

def texture_paths(asset: Path) -> list[Path]:
    """TEXTURE-Zeilen einer .fac/.obj-Datei als Dateipfade (DDS bevorzugt, wie X-Plane)."""
    out: list[Path] = []
    try:
        text = asset.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        tok = line.split()
        if len(tok) >= 2 and tok[0] in ("TEXTURE", "TEXTURE_LIT"):
            name = " ".join(tok[1:]).replace("\\", "/")
            p = asset.parent / name
            cands = [p.with_suffix(".dds"), p, p.with_suffix(".png")]
            for c in cands:
                if c.is_file():
                    if c not in out:
                        out.append(c)
                    break
    return out


def texture_preview(asset: Path, cache_dir: Path, size: int = 512) -> bytes | None:
    from PIL import Image

    texs = texture_paths(asset)
    if not texs:
        return None
    tex = texs[0]
    key = hashlib.sha1(f"{tex}|{tex.stat().st_mtime}|{size}".encode()).hexdigest()[:20]
    out = cache_dir / "preview" / f"{key}.png"
    if out.is_file():
        return out.read_bytes()
    with Image.open(tex) as im:
        im = im.convert("RGBA")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "PNG")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buf.getvalue())
    return buf.getvalue()
