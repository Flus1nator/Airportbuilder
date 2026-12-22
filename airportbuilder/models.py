"""Maße von Library-Modellen (.obj/.agp) und Modellwahl für Unterkategorien."""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .facades import facade_info, fits_line_facade, shown_height
from .geo import LonLat, offset_point
from .subtypes import SIZED, get

if TYPE_CHECKING:
    from .base import Assets
    from .buildings import Building
    from .library import FacadeLibrary


@dataclass
class ModelInfo:
    """Grundfläche in Metern (Osten/Norden bei Kurs 0, Nullpunkt = Ursprung des Modells) und Höhe."""
    x0: float
    x1: float
    y0: float
    y1: float
    height: float
    lift: tuple[float, float, float] | None = None      # einstellbare Höhe: min, max, Stufe (AGP)

    @property
    def size(self) -> tuple[float, float]:
        a, b = self.x1 - self.x0, self.y1 - self.y0
        return max(a, b), min(a, b)

    def corners(self) -> list[tuple[float, float]]:
        return [(self.x0, self.y0), (self.x1, self.y0), (self.x1, self.y1), (self.x0, self.y1)]

    def agl_for(self, height: float) -> float | None:
        """Wert für OBJECT_AGL, damit ein höhenverstellbares Modell ungefähr height hoch wird."""
        if self.lift is None:
            return None
        lo, hi, step = self.lift
        n = max(0, round((height - self.height) / step)) if step > 0 else 0
        return min(hi, lo + n * step + (0.01 if n else 0))      # knapp über der Stufe, wegen Rundung in der DSF

    def shown(self, agl: float | None) -> float:
        if self.lift is None or agl is None:
            return self.height
        lo, hi, step = self.lift
        return self.height + min(hi - lo, max(0, math.floor((agl - lo) / step)) * step) if step > 0 else self.height


def is_object(path: str | None) -> bool:
    return bool(path) and not path.lower().endswith(".fac")


def assets_of(lib: "FacadeLibrary") -> "Assets":
    from .base import Assets
    if lib.assets is None:
        lib.assets = Assets(Path(lib.root or "."), lib)
    return lib.assets


def model_info(lib: "FacadeLibrary", virt: str) -> ModelInfo | None:
    from .base import _agp_box
    assets = assets_of(lib)
    real = assets.resolve(virt)
    if real is None:
        return None
    key = (str(real), real.stat().st_mtime_ns)
    if key in lib.model_cache:
        return lib.model_cache[key]
    info = None
    try:
        if virt.lower().endswith(".agp"):
            agp, box = assets.agp(real), _agp_box(real, assets, None)
            if box:
                lift = next((o.scraper for o in agp.objects if o.scraper), None)
                info = ModelInfo(*box, lift)
        elif d := assets.obj_dims(real):
            info = ModelInfo(d[0], d[1], -d[3], -d[2], d[4])
    except (ValueError, OSError):
        info = None
    if info is not None and not all(map(math.isfinite, (info.x0, info.x1, info.y0, info.y1, info.height))):
        info = None
    lib.model_cache[key] = info
    return info


def place_ring(corners: list[tuple[float, float]], at: LonLat, heading: float) -> list[LonLat]:
    """Punkte in Modellkoordinaten um heading (im Uhrzeigersinn) gedreht auf die Karte setzen."""
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)
    return [offset_point(at, x * c + y * s, -x * s + y * c) for x, y in corners]


def subtype_models(lib: "FacadeLibrary", category: str, subtype: str | None) -> list[str]:
    """Aktuelle Modelle der Unterkategorie; veraltete Pfade nur, wenn es sonst keine gibt."""
    sub = get(category, subtype)
    if sub is None:
        return []
    hits = sub.matches(lib.all_models())
    return [p for p in hits if p not in lib.deprecated] or hits


def choose_model(b: "Building", lib: "FacadeLibrary") -> str | None:
    """Modell der Unterkategorie, das nach Größe und Höhe am besten passt (bei jedem Lauf dasselbe)."""
    paths = subtype_models(lib, b.category, b.subtype)
    if not paths:
        return None
    sized = SIZED.get(b.subtype)
    if sized:
        from .library import _pick_sized
        pick = _pick_sized(paths, sized, b.width_m, b.osm_id)
        if pick:
            return pick

    def score(p: str) -> float:
        if not is_object(p):
            info = facade_info(lib, p)
            h = shown_height(info, b.height_m)
            misfit = 1.0 if info is not None and not info.ring and not fits_line_facade(b, info) else 0.0
            return misfit + (abs(math.log(max(h, .5) / max(b.height_m, .5))) if h else 0.5)
        m = model_info(lib, p)
        if m is None:
            return 9.0
        (l0, w0), (l1, w1) = m.size, (max(b.length_m, .5), max(b.width_m, .5))
        h = m.shown(m.agl_for(b.height_m))
        return (abs(math.log(max(l0, .5) / l1)) + abs(math.log(max(w0, .5) / w1))
                + 0.5 * abs(math.log(max(h, .5) / max(b.height_m, .5))))

    scored = [(score(p), p) for p in paths]
    best = min(s for s, _ in scored)
    good = sorted(p for s, p in scored if s <= best + 0.15)
    return good[zlib.crc32(str(b.osm_id).encode()) % len(good)]
