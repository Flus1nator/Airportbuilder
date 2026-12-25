"""Vorhandene Ortho-Kacheln: finden (aktiv, inaktiv, im Backup), ein- und ausschalten, mit anderer Detailstufe planen."""

from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, scenery_ini
from .dsf import Tile, tile_name, tile_relpath
from .imagery import ORTHO_NAME
from .ortho_grid import MAX_ZL, MIN_ZL, TILES, Cell, cells_in
from .ortho_plan import OVERLAY_PACK, PACK_PREFIX, LandMask

if TYPE_CHECKING:
    from .server import AppState

OFF = ".inaktiv"                                # Overlay-Kachel, deren Orthos ausgeschaltet sind
_seen: dict[str, tuple[float, dict]] = {}


def parse_tile(name: str) -> Tile:
    m = re.fullmatch(r"([+-]\d{2})([+-]\d{3})", name)
    if not m:
        raise ValueError(f"Unbekannte Kachel: {name}")
    return int(m[1]), int(m[2])


def content(folder: Path) -> dict[str, dict[int, int]]:
    """Kacheln eines Ortho-Pakets mit Detailstufen: {"+39+002": {18: 40}}. Leer, wenn es kein Ortho-Paket ist."""
    tex = folder / "textures"
    try:
        stamp = tex.stat().st_mtime
    except OSError:
        return {}
    key = os.path.normcase(str(folder))
    if key in _seen and _seen[key][0] == stamp:
        return _seen[key][1]
    names = [f.stem for f in (folder / "Earth nav data").glob("*/*.dsf")]
    zls: dict[str, Counter] = {n: Counter() for n in names}
    for f in tex.iterdir():
        m = ORTHO_NAME.match(f.name)
        if not m:
            continue
        zl = int(m[4])
        if len(names) == 1:
            zls[names[0]][zl] += 1
            continue
        s, w, n, e = Cell(zl, int(m[2]), int(m[1])).bounds
        t = tile_name((int((s + n) / 2 // 1), int((w + e) / 2 // 1)))
        if t in zls:
            zls[t][zl] += 1
    out = {n: dict(sorted(c.items())) for n, c in zls.items() if c}
    _seen[key] = (stamp, out)
    return out


def _lines(root: Path) -> list[tuple[Path, bool]]:
    out = []
    for x in scenery_ini.read(root):
        m = scenery_ini._WORD.match(x.strip())
        if m and not m[2].startswith("*"):
            out.append((scenery_ini._folder(root, m[2]), m[1] == "SCENERY_PACK"))
    listed = {os.path.normcase(str(p)) for p, _ in out}
    try:
        new = [d for d in sorted((Path(root) / "Custom Scenery").iterdir()) if d.is_dir() and os.path.normcase(str(d)) not in listed]
    except OSError:
        new = []
    return [(d, True) for d in new] + out


def inventory(settings: dict, root: Path) -> list[dict]:
    """Alle Ortho-Kacheln. state: aktiv | verdeckt | inaktiv | backup | erzeugt"""
    known: dict[str, tuple[changes.Change, dict]] = {}
    stored = []
    for c in changes.all_changes():
        g = c["groups"].get("orthos")
        if not g or g["state"] in (changes.GONE, changes.OPEN) or c.get("root") != str(root):
            continue
        for it in g["items"]:
            known[os.path.normcase(it["where"])] = (c, g)
            if g["state"] in (changes.SAVED, changes.READY):
                stored.append((Path(it["where"]), "backup" if g["state"] == changes.SAVED else "erzeugt"))
    packs = [(p, "aktiv" if on else "inaktiv") for p, on in _lines(root)] + stored
    have = {os.path.normcase(str(p)) for p, _ in packs}
    back = str(settings.get("backup_dir") or "").strip()
    if back:                                    # auch selbst weggelegte Kacheln, z. B. von Ortho4XP
        for pat in ("*/textures", "*/*/textures"):
            for t in sorted(Path(back).glob(pat)):
                if os.path.normcase(str(t.parent)) not in have:
                    packs.append((t.parent, "backup"))
    out, top = [], {}
    for p, state in packs:
        for name, zl in content(p).items():
            c, g = known.get(os.path.normcase(str(p)), (None, None))
            st = state
            if state == "aktiv" and top.setdefault(name, p) != p:
                st = "verdeckt"
            lat, lon = parse_tile(name)
            out.append({"tile": name, "bounds": [[lat, lon], [lat + 1, lon + 1]], "pack": p.name, "folder": str(p), "state": st,
                        "own": p.name.startswith(PACK_PREFIX), "zl": {str(k): v for k, v in zl.items()},
                        "change": c["id"] if c else "", "title": c["title"] if c else "",
                        "siblings": len(g["items"]) if g else 1})
    return out


def _overlay_packs(root: Path) -> list[Path]:
    return [p for p, on in _lines(root) if on and "overlay" in p.name.lower()]


def sync_overlays(root: Path, tiles: set[str]) -> list[str]:
    """Eigene Overlays der Kacheln an- oder abschalten: Ohne Orthos stünden Straßen und Wälder doppelt."""
    active = {t for p, on in _lines(root) if on for t in content(p)}
    notes = []
    for name in sorted(tiles):
        rel = tile_relpath(parse_tile(name))
        for p in _overlay_packs(root):
            on, off = p / rel, (p / rel).with_name(rel.name + OFF)
            if not p.name.startswith(OVERLAY_PACK):
                if name not in active and on.is_file():
                    notes.append(f"{name}: „{p.name}“ legt weiter Straßen und Wälder über die Kachel, sie stehen dort jetzt doppelt. "
                                 "Dieses Paket stammt nicht vom Airportbuilder und bleibt unverändert.")
            elif name in active and off.is_file() and not on.is_file():
                off.rename(on)
            elif name not in active and on.is_file():
                on.replace(off)
    return notes


def switch(settings: dict, root: Path, folder: str, on: bool) -> list[str]:
    """Eine Kachel in der scenery_packs.ini ein- oder ausschalten. Dateien der Orthos bleiben, wo sie sind."""
    hit = [t for t in inventory(settings, root) if os.path.normcase(t["folder"]) == os.path.normcase(folder)]
    if not hit:
        raise ValueError("Diese Kachel gibt es nicht mehr.")
    if hit[0]["change"] and hit[0]["state"] in ("backup", "erzeugt"):
        raise ValueError("Diese Kachel wird über ihre Änderung importiert.")
    if on and hit[0]["state"] == "backup":
        scenery_ini.register(root, [Path(folder)], "ortho")
    else:
        scenery_ini.switch(root, Path(folder), on)
    return sync_overlays(root, {t["tile"] for t in hit})


# ------------------------------------------------------------------ Aktualisieren

def _parent(c: Cell) -> Cell:
    return Cell(c.zl - 1, c.x // 2 // TILES * TILES, c.y // 2 // TILES * TILES)


def old_cells(folder: Path, tile: Tile) -> list[Cell]:
    out = []
    for f in (folder / "textures").iterdir():
        m = ORTHO_NAME.match(f.name)
        if m and (f.suffix.lower() == ".dds"):
            c = Cell(int(m[4]), int(m[2]), int(m[1]))
            s, w, n, e = c.bounds
            if n > tile[0] and s < tile[0] + 1 and e > tile[1] and w < tile[1] + 1:
                out.append(c)
    return out


def cells_for(tile: Tile, mask: LandMask, zl: int, fine: list[Cell] | None = None) -> list[Cell]:
    """Texturen der Kachel in der Stufe zl. fine: nur dort so fein, wo bisher die feinsten Texturen lagen."""
    zl = min(MAX_ZL, max(MIN_ZL, zl))
    lat, lon = tile
    levels: dict[int, set[Cell]] = {}
    if fine:
        best = max(c.zl for c in fine)
        cur = {c for c in fine if c.zl == best}
        levels[best] = cur
        for z in range(best - 1, MIN_ZL - 1, -1):
            cur = levels[z] = {_parent(c) for c in cur}

    def wanted(c: Cell) -> bool:
        if not levels:
            return True
        a = c
        while a.zl not in levels and a.zl > MIN_ZL:
            a = _parent(a)
        return a in levels.get(a.zl, ())

    out, todo = [], cells_in((lat, lon, lat + 1, lon + 1), MIN_ZL)
    while todo:
        c = todo.pop()
        if not mask.touches(c.bounds):
            continue
        if c.zl < zl and wanted(c):
            todo += c.children
        else:
            out.append(c)
    return sorted(out)


# ------------------------------------------------------------------ Oberfläche

def api_tiles(st: "AppState", body: dict) -> dict:
    changes.adopt_old(st.settings, st.root)
    return {"tiles": inventory(st.settings, st.root), "backup": bool(changes.backup_dir(st.settings))}


def api_switch(st: "AppState", body: dict) -> dict:
    t = getattr(st, "task", None)
    if t is not None and not t.finished:
        raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")
    on, notes = bool(body["on"]), []
    for folder in body["folders"]:
        notes += switch(st.settings, st.root, str(folder), on)
        st.log(f"{Path(str(folder)).name} " + ("eingeschaltet" if on else "ausgeschaltet"))
    return {**api_tiles(st, {}), "notes": sorted(set(notes))}


ROUTES = {"/api/tiles": api_tiles, "/api/tiles/switch": api_switch}
