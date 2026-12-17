"""DSF-Textdatei für Overlay-Szenerie erzeugen und mit Laminars DSFTool kompilieren."""

from __future__ import annotations

import math
import os
import shutil
import sys
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from .buildings import Building
from .geo import centroid

Tile = tuple[int, int]  # (lat, lon) der Südwestecke


def tile_of(lon: float, lat: float) -> Tile:
    return math.floor(lat), math.floor(lon)


def tile_name(tile: Tile) -> str:
    lat, lon = tile
    return f"{lat:+03d}{lon:+04d}"


def tile_folder(tile: Tile) -> str:
    lat, lon = tile
    return f"{math.floor(lat / 10) * 10:+03d}{math.floor(lon / 10) * 10:+04d}"


def tile_relpath(tile: Tile) -> Path:
    return Path("Earth nav data") / tile_folder(tile) / f"{tile_name(tile)}.dsf"


def group_by_tile(buildings: Iterable[Building]) -> tuple[dict[Tile, list[Building]], list[Building]]:
    """Gruppiert nach Kachel; Gebäude über Kachelgrenzen kommen in die zweite Liste."""
    tiles: dict[Tile, list[Building]] = defaultdict(list)
    crossing: list[Building] = []
    for b in buildings:
        ts = {tile_of(lon, lat) for lon, lat in b.ring}
        if len(ts) == 1:
            tiles[ts.pop()].append(b)
        else:
            crossing.append(b)
    return dict(tiles), crossing


def _clip_bbox(bbox: tuple[float, float, float, float], tile: Tile) -> tuple[float, float, float, float] | None:
    s, w, n, e = bbox
    lat, lon = tile
    s, n = max(s, lat), min(n, lat + 1)
    w, e = max(w, lon), min(e, lon + 1)
    if s >= n or w >= e:
        return None
    return s, w, n, e


def dsf_text(tile: Tile, buildings: list[Building],
             exclusion_bbox: tuple[float, float, float, float] | None = None,
             exclude: Iterable[str] = ("obj", "fac", "for")) -> str:
    lat, lon = tile
    defs: list[str] = []
    index: dict[str, int] = {}
    obj_defs: list[str] = []
    obj_index: dict[str, int] = {}
    for b in buildings:
        if b.obj:
            if b.obj not in obj_index:
                obj_index[b.obj] = len(obj_defs)
                obj_defs.append(b.obj)
        elif b.facade and b.facade not in index:
            index[b.facade] = len(defs)
            defs.append(b.facade)

    out = ["I", "800 written by Airportbuilder", "DSF2TEXT", ""]
    out.append("PROPERTY sim/planet earth")
    out.append("PROPERTY sim/overlay 1")
    out.append("PROPERTY sim/require_object 1/0")
    out.append("PROPERTY sim/require_facade 6/0")
    out.append("PROPERTY sim/creation_agent Airportbuilder")
    if exclusion_bbox:
        clipped = _clip_bbox(exclusion_bbox, tile)
        if clipped:
            s, w, n, e = clipped
            for kind in exclude:
                out.append(f"PROPERTY sim/exclude_{kind} {w:.6f}/{s:.6f}/{e:.6f}/{n:.6f}")
    out.append(f"PROPERTY sim/west {lon}")
    out.append(f"PROPERTY sim/east {lon + 1}")
    out.append(f"PROPERTY sim/north {lat + 1}")
    out.append(f"PROPERTY sim/south {lat}")
    out.append("")
    for d in obj_defs:
        out.append(f"OBJECT_DEF {d}")
    for d in defs:
        out.append(f"POLYGON_DEF {d}")
    out.append("")
    for b in buildings:
        if b.obj:
            cx, cy = b.pos or centroid(b.ring)
            out.append(f"# OSM {b.osm_id} {b.category} {b.name}".rstrip())
            out.append(f"OBJECT {obj_index[b.obj]} {cx:.9f} {cy:.9f} {b.heading_deg:.1f}")
    for b in buildings:
        if b.obj or not b.facade:
            continue
        out.append(f"# OSM {b.osm_id} {b.category} {b.height_m:.1f}m ({b.height_source}) {b.name}".rstrip())
        # DSFTool erwartet ganzzahlige Polygon-Parameter (Höhe in Metern)
        # RING-0-Facades (Hallen, Garagen) sind Linien aus zwei Punkten, sonst der Grundriss.
        for pts in (b.polys or [b.ring]):
            height = b.dsf_height or max(1, round(b.height_m))
            out.append(f"BEGIN_POLYGON {index[b.facade]} {height} 2")
            out.append("BEGIN_WINDING")
            for x, y in pts:
                out.append(f"POLYGON_POINT {x:.9f} {y:.9f}")
            out.append("END_WINDING")
            out.append("END_POLYGON")
    return "\n".join(out) + "\n"


def find_dsftool(explicit: os.PathLike | str | None = None, xplane_root: os.PathLike | str | None = None) -> Path | None:
    names = ["DSFTool.exe", "DSFTool", "dsftool"]
    if explicit:
        p = Path(explicit)
        if p.is_dir():
            for n in names:
                if (p / n).is_file():
                    return p / n
        elif p.is_file():
            return p
    here = Path(__file__).resolve().parent.parent
    dirs = [here, here / "tools", Path.cwd(), Path.cwd() / "tools"]
    if getattr(sys, "frozen", False):  # Windows-exe: neben Airportbuilder.exe suchen
        exe_dir = Path(sys.executable).resolve().parent
        dirs = [exe_dir, exe_dir / "tools"] + dirs
    if xplane_root:
        dirs += [Path(xplane_root) / "xptools", Path(xplane_root) / "Tools"]
    for d in dirs:
        for n in names:
            if (d / n).is_file():
                return d / n
    for n in names:
        found = shutil.which(n)
        if found:
            return Path(found)
    return None


def compile_dsf(dsftool: os.PathLike | str, text_path: os.PathLike | str, dsf_path: os.PathLike | str) -> str:
    Path(dsf_path).parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [str(dsftool), "--text2dsf", str(text_path), str(dsf_path)],
        capture_output=True, text=True, timeout=300,
    )
    log = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 or not Path(dsf_path).is_file():
        raise RuntimeError(f"DSFTool-Fehler (Code {proc.returncode}):\n{log}")
    return log
