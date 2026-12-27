"""DSF-Textdatei für Overlay-Szenerie erzeugen und mit Laminars DSFTool kompilieren."""

from __future__ import annotations

import math
import os
import shutil
import sys
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from .buildings import Building
from .geo import centroid

if TYPE_CHECKING:
    from .dsfread import DsfItem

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


def exclusion_lines(boxes: Iterable[tuple[float, float, float, float]], tile: Tile, kinds: Iterable[str]) -> list[str]:
    out = []
    for box in boxes:
        if clipped := _clip_bbox(box, tile):
            s, w, n, e = clipped
            out += [f"PROPERTY sim/exclude_{kind} {w:.6f}/{s:.6f}/{e:.6f}/{n:.6f}" for kind in kinds]
    return out


def dsf_text(tile: Tile, buildings: list[Building],
             exclusion_bbox: tuple[float, float, float, float] | list[tuple[float, float, float, float]] | None = None,
             exclude: Iterable[str] = ("obj", "fac", "for"), items: "Iterable[DsfItem]" = (),
             no_woods: Iterable[tuple[float, float, float, float]] = ()) -> str:
    """items: unverändert übernommene Elemente der Ausgangsszenerie (kommen vor den Gebäuden).
    exclusion_bbox: ein Ausschlussbereich (Süd, West, Nord, Ost) oder eine Liste davon.
    no_woods: Bereiche, in denen nur Wälder darunterliegender Pakete wegfallen."""
    lat, lon = tile
    defs: list[str] = []
    index: dict[str, int] = {}
    obj_defs: list[str] = []
    obj_index: dict[str, int] = {}
    items = list(items)
    for it in items:
        table, names = (obj_index, obj_defs) if it.kind == "obj" else (index, defs)
        if it.path not in table:
            table[it.path] = len(names)
            names.append(it.path)
    for b in buildings:
        if b.obj:
            for o in (b.obj, *b.parts):
                if o not in obj_index:
                    obj_index[o] = len(obj_defs)
                    obj_defs.append(o)
        elif b.facade and b.facade not in index:
            index[b.facade] = len(defs)
            defs.append(b.facade)

    out = ["I", "800 written by Airportbuilder", "DSF2TEXT", ""]
    out.append("PROPERTY sim/planet earth")
    out.append("PROPERTY sim/overlay 1")
    out.append("PROPERTY sim/require_object 1/0")
    out.append("PROPERTY sim/require_facade 6/0")
    if any(p.lower().endswith(".agp") for p in obj_defs):
        out.append("PROPERTY sim/require_agpoint 1/0")
    out.append("PROPERTY sim/creation_agent Airportbuilder")
    out += exclusion_lines(exclusion_bbox if isinstance(exclusion_bbox, list) else filter(None, [exclusion_bbox]), tile, exclude)
    out += exclusion_lines(no_woods, tile, ("for",))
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
    for it in items:
        out += item_lines(it, (obj_index if it.kind == "obj" else index)[it.path])
    out += building_lines(buildings, obj_index, index)
    return "\n".join(out) + "\n"


def item_lines(it: "DsfItem", idx: int) -> list[str]:
    """Element der Ausgangsszenerie als DSFTool-Text."""
    if it.kind == "obj":
        if it.elevation is None:
            return [f"OBJECT {idx} {it.lon:.9f} {it.lat:.9f} {it.heading:.6f}"]
        # DSFTool erwartet die Höhe vor dem Kurs
        cmd = "OBJECT_AGL" if it.agl else "OBJECT_MSL"
        return [f"{cmd} {idx} {it.lon:.9f} {it.lat:.9f} {it.elevation:.5f} {it.heading:.6f}"]
    out = [f"BEGIN_POLYGON {idx} {it.param} {len(it.windings[0][0])}"]
    for w in it.windings:
        out.append("BEGIN_WINDING")
        out += ["POLYGON_POINT " + " ".join(f"{v:.9f}" for v in p) for p in w]
        out.append("END_WINDING")
    out.append("END_POLYGON")
    return out


def building_lines(buildings: list[Building], obj_index: dict[str, int], index: dict[str, int]) -> list[str]:
    out: list[str] = []
    for b in buildings:
        if b.obj:
            cx, cy = b.pos or centroid(b.ring)
            out.append(f"# OSM {b.osm_id} {b.category} {b.name}".rstrip())
            for o in (b.obj, *b.parts):
                if b.agl is not None:
                    out.append(f"OBJECT_AGL {obj_index[o]} {cx:.9f} {cy:.9f} {b.agl:.3f} {b.heading_deg:.1f}")
                else:
                    out.append(f"OBJECT {obj_index[o]} {cx:.9f} {cy:.9f} {b.heading_deg:.1f}")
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
    return out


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
    from .tools import folders
    dirs += folders()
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


def _run(cmd: list[str], cwd: os.PathLike | str | None = None) -> str:
    # Windows: kein Konsolenfenster aufblitzen lassen
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=300, cwd=cwd,
                          creationflags=flags)
    log = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 or not Path(cmd[-1]).is_file():
        raise RuntimeError(f"DSFTool-Fehler (Code {proc.returncode}):\n{log}")
    return log


def compile_dsf(dsftool: os.PathLike | str, text_path: os.PathLike | str, dsf_path: os.PathLike | str,
                cwd: os.PathLike | str | None = None) -> str:
    Path(dsf_path).parent.mkdir(parents=True, exist_ok=True)
    return _run([str(Path(dsftool).resolve()), "--text2dsf", str(text_path), str(dsf_path)], cwd)


def decompile_dsf(dsftool: os.PathLike | str, dsf_path: Path, text_path: Path) -> str:
    """DSF -> Text. Rasterdaten legt DSFTool neben der Textdatei ab, daher Arbeitsordner = Zielordner."""
    _run([str(Path(dsftool).resolve()), "--dsf2text", str(dsf_path), str(text_path)], text_path.parent)
    return text_path.read_text(encoding="utf-8", errors="surrogateescape")
