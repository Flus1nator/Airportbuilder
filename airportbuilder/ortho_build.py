"""Orthos und Overlays als X-Plane-Pakete schreiben und in die scenery_packs.ini eintragen."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from . import __version__
from .dsf import Tile, compile_dsf, tile_name, tile_relpath
from .ortho_grid import Cell, cell_at, pixel_size_m
from .ortho_mesh import (WATER, Mesh, dsf_text_folder, global_dsf, grid_lines, overlay_text, split_triangles, with_uv,
                         write_dsf)
from .ortho_plan import OVERLAY_PACK, PACK_PREFIX
from .ortho_sources import Source, TileStore
from .ortho_tex import SIZE, Tone, cell_image, hide_missing, missing_share, shore_alpha, write_dds

Log = Callable[[str], None]
Progress = Callable[[int, int], None]
WORKERS = max(2, min(4, (os.cpu_count() or 4) // 2))
MANIFEST = "airportbuilder_ortho.json"


class Cancelled(Exception):
    pass


def texture_name(cell: Cell, src: Source) -> str:
    return f"{cell.y}_{cell.x}_{src.key}{cell.zl}"


# ------------------------------------------------------------------ Netz den Texturen zuordnen

def assign(tri: np.ndarray, cells: list[Cell]) -> dict[Cell, np.ndarray]:
    """Dreiecke (bereits an den Texturgrenzen geteilt) auf die Texturen verteilen."""
    known = set(cells)
    mid = tri[:, :, :2].mean(1)
    fine = max((c.zl for c in cells), default=14)
    groups: dict[Cell | None, list[int]] = {}
    memo: dict[Cell, Cell | None] = {}
    for i, (lon, lat) in enumerate(mid.tolist()):
        c = cell_at(lat, lon, fine)
        if c not in memo:
            memo[c] = next((p for zl in range(fine, 13, -1) if (p := cell_at(lat, lon, zl)) in known), None)
        groups.setdefault(memo[c], []).append(i)
    return {c: tri[idx] for c, idx in groups.items() if c is not None}


def shore_triangles(cell: Cell, tri: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Wasserdreiecke, auf denen vom Luftbild noch etwas zu sehen ist."""
    uv = with_uv(tri, cell.bounds)[..., 5:]
    n = alpha.shape[0]
    x0, x1 = np.floor(uv[..., 0].min(1) * n).astype(int), np.ceil(uv[..., 0].max(1) * n).astype(int)
    y0, y1 = np.floor((1 - uv[..., 1].max(1)) * n).astype(int), np.ceil((1 - uv[..., 1].min(1)) * n).astype(int)
    keep = [bool(alpha[max(0, a):b + 1, max(0, c):d + 1].any()) for a, b, c, d in zip(y0, y1, x0, x1)]
    return tri[np.array(keep, bool)]


def terrain_text(cell: Cell, name: str, water: bool) -> str:
    s, w, n, e = cell.bounds
    lat, lon = (s + n) / 2, (w + e) / 2
    size = round(pixel_size_m(lat, cell.zl) * SIZE)
    lines = ["A", "800", "TERRAIN", "", f"LOAD_CENTER {lat:.5f} {lon:.5f} {size} {SIZE}",
             f"BASE_TEX_NOWRAP ../textures/{name}.dds"]
    return "\n".join(lines + (["WET", "NO_SHADOW"] if water else ["NO_ALPHA"])) + "\n"


# ------------------------------------------------------------------ Paket einer Kachel

def pack_folder(root: Path, tile: Tile, target: Path | None = None) -> Path:
    return (Path(target) if target else Path(root) / "Custom Scenery") / f"{PACK_PREFIX}{tile_name(tile)}"


def _signature(src: Source, tones: list[Tone]) -> str:
    return hashlib.sha1(repr((src.key, tones)).encode()).hexdigest()[:12]


def build_textures(folder: Path, tile: Tile, cells: list[Cell], src: Source, store: TileStore, lands: list[np.ndarray],
                   tones: list[Tone], stop: threading.Event, progress: Progress) -> tuple[dict[Cell, np.ndarray], list[Cell]]:
    """Alle Texturen erzeugen. Vorhandene bleiben: nach einem Abbruch geht es dort weiter.

    Liefert die Deckkraft der Küstentexturen und die Texturen, denen auf Land Bilder fehlen."""
    tex = folder / "textures"
    tex.mkdir(parents=True, exist_ok=True)
    mf = folder / MANIFEST
    try:
        done = json.loads(mf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        done = {}
    sig = _signature(src, tones)
    if done.get("signature") != sig:                # andere Quelle oder Farben: alles neu
        done = {"signature": sig, "generator": f"Airportbuilder {__version__}", "textures": {}}
    lock = threading.Lock()
    count = [0]

    def one(cell: Cell) -> tuple[Cell, np.ndarray | None, float]:
        if stop.is_set():
            raise Cancelled
        alpha = shore_alpha(cell, lands)
        name = texture_name(cell, src)
        out = tex / f"{name}.dds"
        old = done["textures"].get(name)
        if old is not None and out.is_file():
            if alpha is not None and old.get("hidden"):     # Deckkraft hing vom Bild ab
                alpha = np.load(tex / f"{name}.npy")
            return cell, alpha, old["missing"]
        im = cell_image(store, src, cell, tile, tones, stop=stop)
        if stop.is_set():
            raise Cancelled
        info = {"missing": missing_share(im, alpha), "hidden": False}
        if alpha is not None:
            shown = hide_missing(im, alpha)
            if shown is not alpha:
                np.save(tex / f"{name}.npy", shown)
                info["hidden"], alpha = True, shown
        write_dds(out, im, alpha)
        with lock:
            done["textures"][name] = info
        return cell, alpha, info["missing"]

    alphas: dict[Cell, np.ndarray] = {}
    gaps: list[Cell] = []
    pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="textur")
    try:
        for f in as_completed([pool.submit(one, c) for c in cells]):
            cell, alpha, missing = f.result()
            if alpha is not None:
                alphas[cell] = alpha
            if missing > 0.02:
                gaps.append(cell)
            count[0] += 1
            progress(count[0], len(cells))
    except BaseException:
        stop.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        with lock:
            mf.write_text(json.dumps(done, indent=1), encoding="utf-8")
    return alphas, gaps


def build_terrain(folder: Path, tool: Path, mesh: Mesh, cells: list[Cell], src: Source, alphas: dict[Cell, np.ndarray]) -> Path:
    """Netz teilen, Texturen zuordnen und die DSF schreiben (zuletzt, damit X-Plane nie ein halbes Paket lädt)."""
    ter = folder / "terrain"
    ter.mkdir(parents=True, exist_ok=True)
    fine = max(c.zl for c in cells)
    lines = grid_lines(mesh.tile, fine)
    land = assign(split_triangles(mesh.land, *lines), cells)
    # Wasser an denselben Linien teilen, sonst entstünden an der Küste Lücken im Netz
    water = split_triangles(mesh.water, *lines)
    terrains, patches = [WATER], [(0, water, True)]
    for cell, tri in sorted(land.items()):
        name = texture_name(cell, src)
        (ter / f"{name}.ter").write_text(terrain_text(cell, name, False), encoding="utf-8", newline="\n")
        patches.append((len(terrains), with_uv(tri, cell.bounds), True))
        terrains.append(f"terrain/{name}.ter")
    for cell, tri in sorted(assign(water, list(alphas)).items() if alphas else []):
        tri = shore_triangles(cell, tri, alphas[cell])
        if not len(tri):
            continue
        name = texture_name(cell, src)
        (ter / f"{name}_wasser.ter").write_text(terrain_text(cell, name, True), encoding="utf-8", newline="\n")
        patches.append((len(terrains), with_uv(tri, cell.bounds), False))
        terrains.append(f"terrain/{name}_wasser.ter")
    out = folder / tile_relpath(mesh.tile)
    write_dsf(tool, mesh, terrains, patches, out)
    keep = {Path(t).name for t in terrains}
    for f in ter.glob("*.ter"):
        if f.name not in keep:
            f.unlink()
    used = {texture_name(c, src) for c in cells}
    for f in (folder / "textures").iterdir():
        if f.suffix in (".dds", ".npy", ".part") and f.stem not in used:
            f.unlink()
    (folder / "README_Airportbuilder.txt").write_text(
        f"Orthofotos {tile_name(mesh.tile)}, erzeugt mit Airportbuilder {__version__} am {datetime.now():%d.%m.%Y}.\n"
        f"Luftbilder: {src.title}. {src.credit}\nGelände: X-Plane Global Scenery (Laminar Research). "
        "Nicht weitergeben: Das Geländenetz stammt aus deiner X-Plane-Installation.\n", encoding="utf-8")
    return out


# ------------------------------------------------------------------ Overlays

def build_overlay(root: Path, tile: Tile, tool: Path, cache: Path, log: Log, target: Path | None = None) -> Path | None:
    """Straßen, Wälder und Autogen der Standardkachel als Overlay, das über den Orthos liegt."""
    src = global_dsf(root, tile)
    if src is None:
        log(f"Overlay {tile_name(tile)}: X-Planes Standardszenerie für diese Kachel ist nicht installiert.")
        return None
    text = dsf_text_folder(tool, src, cache)
    folder = (Path(target) if target else Path(root) / "Custom Scenery") / OVERLAY_PACK
    tmp = text.parent / "overlay.txt"
    n = overlay_text(text, tmp)
    out = folder / tile_relpath(tile)
    part = text.parent / "overlay.dsf"
    try:
        compile_dsf(tool, tmp, part)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(part, out)
    finally:
        tmp.unlink(missing_ok=True)
    log(f"Overlay {tile_name(tile)}: {n['polygone']} Wald- und Autogenflächen, {n['strassen']} Straßen- und Leitungsstücke")
    return folder


# ------------------------------------------------------------------ scenery_packs.ini

_MESH = re.compile(r"ortho|mesh|terrain|^z", re.IGNORECASE)


def _entry(root: Path, folder: Path) -> str:
    try:
        return f"SCENERY_PACK {folder.resolve().relative_to(Path(root).resolve()).as_posix()}/"
    except ValueError:                              # anderes Laufwerk: voller Pfad, wie ihn X-Plane schreibt
        return f"SCENERY_PACK {folder}/"


def register(root: Path, overlays: list[Path], orthos: list[Path]) -> bool:
    """Pakete eintragen: Orthos nach ganz unten zu den Geländepaketen, Overlays direkt darüber."""
    ini = Path(root) / "Custom Scenery" / "scenery_packs.ini"
    try:
        raw = ini.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        raw = "I\n1000 Version\nSCENERY\n\n"
    lines = raw.splitlines()
    new_o, new_v = [_entry(root, p) for p in orthos], [_entry(root, p) for p in overlays]
    have = {x.strip() for x in lines}
    if have.issuperset(new_o + new_v):
        return False
    drop = {x.replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1) for x in new_o + new_v} | set(new_o)
    lines = [x for x in lines if x.strip() not in drop]
    first = len(lines)
    while first and not lines[first - 1].strip():
        first -= 1
    for i, x in enumerate(lines):
        if x.startswith("SCENERY_PACK"):
            name = re.split(r"[/\\]", x.split(" ", 1)[1].strip().rstrip("/\\"))[-1]
            if _MESH.search(name) and "overlay" not in name.lower() and "airports" not in name.lower():
                first = i
                break
    lines[first:first] = [x for x in new_v if x not in lines] + new_o
    if ini.is_file():
        shutil.copy2(ini, ini.with_name(f"scenery_packs.airportbuilder_{datetime.now():%Y%m%d_%H%M%S}.bak"))
    tmp = ini.with_suffix(".neu")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape", newline="\n")
    os.replace(tmp, ini)
    return True


def free_mb(folder: Path) -> int:
    p = Path(folder)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free // 1_000_000


class Clock:
    """Restzeit aus dem bisherigen Tempo."""

    def __init__(self) -> None:
        self.start = time.monotonic()

    def left(self, done: int, total: int) -> int | None:
        if done < 3:
            return None
        return round((time.monotonic() - self.start) / done * (total - done))
