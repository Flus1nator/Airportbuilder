"""Orthos und Overlays als X-Plane-Pakete schreiben und in die scenery_packs.ini eintragen."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from . import __version__, ortho_encode, ortho_fetch
from .dsf import Tile, compile_dsf, tile_name, tile_relpath
from .ortho_grid import Cell, cell_at, pixel_size_m, tile_xy
from .ortho_mesh import (WATER, Mesh, dsf_text_folder, global_dsf, grid_lines, overlay_text, split_triangles, with_uv,
                         write_dsf)
from .ortho_sources import Cancelled, Source, TileStore
from .ortho_tex import SIZE, Tone, near_land, shore_alpha

Log = Callable[[str], None]
Progress = Callable[[int, int], None]
WORKERS = max(2, min(4, (os.cpu_count() or 4) // 2))         # Threads, wenn das Programm selbst rechnet
AHEAD = 3                       # so viele Texturen werden geladen, während andere schon gerechnet werden
MANIFEST = "airportbuilder_ortho.json"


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

def signature(src: Source, tones: list[Tone]) -> str:
    return hashlib.sha1(repr((src.key, [p.key for p in src.parts], tones) if src.parts else (src.key, tones)).encode()).hexdigest()[:12]


def read_manifest(folder: Path) -> dict:
    """Vermerk über die fertigen Texturen eines Pakets, leer ohne lesbaren Vermerk."""
    try:
        d = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and isinstance(d.get("textures"), dict) else {}


def write_manifest(folder: Path, done: dict) -> None:
    (folder / MANIFEST).write_text(json.dumps(done, indent=1), encoding="utf-8")


def fresh_manifest(signature: str) -> dict:
    return {"signature": signature, "generator": f"Airportbuilder {__version__}", "textures": {}}


def build_textures(folder: Path, tile: Tile, cells: list[Cell], src: Source, store: TileStore, lands: list[np.ndarray],
                   tones: list[Tone], stop: threading.Event, progress: Progress, log: Log = lambda m: None,
                   processes: int | None = None) -> tuple[dict[Cell, np.ndarray], list[Cell]]:
    """Alle Texturen erzeugen. Vorhandene bleiben: nach einem Abbruch geht es dort weiter.

    Threads laden, eigene Prozesse rechnen (processes: höchstens so viele).
    Liefert die Deckkraft der Küstentexturen und die Texturen, denen auf Land Bilder fehlen."""
    tex = folder / "textures"
    tex.mkdir(parents=True, exist_ok=True)
    done = read_manifest(folder)
    sig = signature(src, tones)
    if done.get("signature") != sig:                # andere Quelle oder Farben: alles neu
        done = fresh_manifest(sig)
    lock = threading.Lock()
    ready = {c for c in cells if (name := texture_name(c, src)) in done["textures"] and (tex / f"{name}.dds").is_file()}
    count = min(ortho_encode.workers(), processes or 8, len(cells) - len(ready))
    encoders = ortho_encode.Encoders(count, log)
    pace = ortho_fetch.pace_for(store, src)

    def one(cell: Cell) -> tuple[Cell, np.ndarray | None, float]:
        if stop.is_set():
            raise Cancelled
        name = texture_name(cell, src)
        if cell in ready:
            old = done["textures"][name]
            alpha = shore_alpha(cell, lands)
            if alpha is not None and old.get("hidden"):     # Deckkraft hing vom Bild ab
                alpha = np.load(tex / f"{name}.npy")
            return cell, alpha, old["missing"]
        land = near_land(cell, lands)
        for careful in (False, True):
            parts = ortho_fetch.load(store, src, cell, stop, pace, SIZE, careful)
            got = encoders.run(ortho_encode.CellJob(str(tex / f"{name}.dds"), cell, tile, tones, SIZE, parts, land), stop)
            if not got.holes:
                break
            ortho_fetch.keep(store, src, parts)             # Landesgrenze: die übrigen Teile der Quelle ergänzen
        if got.lost:                                        # Ausfall trifft Land
            raise RuntimeError(got.lost)
        with lock:
            done["textures"][name] = {"missing": got.missing, "hidden": got.hidden}
        return cell, got.alpha, got.missing

    alphas: dict[Cell, np.ndarray] = {}
    gaps: list[Cell] = []
    # einige Threads mehr als Prozesse: Während die einen rechnen lassen, laden die anderen schon die nächste Textur
    pool = ThreadPoolExecutor(encoders.count + AHEAD if encoders.count else WORKERS, thread_name_prefix="textur")
    try:
        for i, f in enumerate(as_completed([pool.submit(one, c) for c in cells]), 1):
            cell, alpha, missing = f.result()
            if alpha is not None:
                alphas[cell] = alpha
            if missing > 0.02:
                gaps.append(cell)
            progress(i, len(cells))
        if stop.is_set():                           # Abbruch, als die letzte Textur gerade fertig wurde
            raise Cancelled
    except BaseException:
        stop.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        try:
            write_manifest(folder, done)
        finally:
            encoders.close(stop.is_set())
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

def build_overlay(root: Path, tile: Tile, tool: Path, cache: Path, log: Log, folder: Path) -> Path | None:
    """Straßen, Wälder und Autogen der Standardkachel als Overlay, das über den Orthos liegt."""
    src = global_dsf(root, tile)
    if src is None:
        log(f"Overlay {tile_name(tile)}: X-Planes Standardszenerie für diese Kachel ist nicht installiert.")
        return None
    text = dsf_text_folder(tool, src, cache)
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


def free_cache(cache: Path, tile: Tile) -> int:
    """Einzelbilder und entpacktes Gelände dieser Kachel löschen, sobald sie in X-Plane liegt. Liefert die freigegebenen Bytes.

    Ein Bild gehört zu der Kachel, in der seine Mitte liegt: Die Nachbarn behalten ihre."""
    lat, lon = tile
    freed = 0

    def drop(f: Path) -> None:
        nonlocal freed
        try:
            size = f.stat().st_size
            f.unlink()
            freed += size
        except OSError:                                     # Windows: wird gerade gelesen, bleibt eben liegen
            pass

    for level in (Path(cache) / "ortho_kacheln").glob("*/*"):
        if not level.name.isdigit():
            continue
        z = int(level.name)
        x0, y0 = tile_xy(lat + 1, lon, z)
        x1, y1 = tile_xy(lat, lon + 1, z)
        for x in range(math.ceil(x0 - .5), math.ceil(x1 - .5)):
            column = level / str(x)
            if not column.is_dir():
                continue
            for f in list(column.iterdir()):
                y = f.name.partition(".")[0]
                if y.isdigit() and f.suffix != ".neu" and y0 <= int(y) + .5 < y1:       # .neu schreibt gerade ein anderer Thread
                    drop(f)
            try:
                column.rmdir()                              # nur wenn sie leer ist
            except OSError:
                pass
    for folder in (Path(cache) / "dsf").glob(f"{tile_name(tile)}_*"):
        drop(folder / "fertig")                             # zuerst: ein halb gelöschter Ordner darf nicht als fertig gelten
        for f in [f for f in folder.rglob("*") if f.is_file()]:
            drop(f)
        shutil.rmtree(folder, ignore_errors=True)
    return freed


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
