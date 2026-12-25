"""Vorhandene Ortho-Kacheln: finden (aktiv, inaktiv, im Backup), ein- und ausschalten, mit anderer Detailstufe planen."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, changes_api, links, scenery_ini
from .dsf import Tile, tile_name, tile_relpath
from .imagery import ORTHO_NAME
from .ortho_grid import MAX_ZL, MIN_ZL, TILES, Cell, cells_in
from .ortho_plan import OVERLAY_PACK, LandMask, existing_overlay, own_pack, scenery_packs

if TYPE_CHECKING:
    from .server import AppState

STATES = ("aktiv", "verdeckt", "inaktiv", "backup", "erzeugt")   # jeder Status, den die Oberfläche beschriften muss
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


def _marked(folder: Path) -> str:
    try:
        return str(json.loads((folder / changes.MARK).read_text(encoding="utf-8")).get("change") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def inventory(settings: dict, root: Path) -> list[dict]:
    """Alle Ortho-Kacheln. state: aktiv | verdeckt | inaktiv | backup | erzeugt. linked: liegt nur als Verknüpfung in X-Plane."""
    known: dict[str, list[tuple[changes.Change, dict]]] = {}
    stored = []
    for c in changes.all_changes():
        g = c["groups"].get("orthos")
        if not g or g["state"] in (changes.GONE, changes.OPEN) or c.get("root") != str(root):
            continue
        for it in g["items"]:
            known.setdefault(os.path.normcase(it["where"]), []).append((c, g))
            if g["state"] in (changes.SAVED, changes.READY):
                stored.append((Path(it["where"]), "backup" if g["state"] == changes.SAVED else "erzeugt"))
    here = [(p, "aktiv" if on else "inaktiv") for p, on in _lines(root)]
    linked = {os.path.normcase(str(p)): links.target(p) for p, _ in here if links.is_link(p)}
    behind = {os.path.normcase(os.path.realpath(t)) for t in linked.values()}
    packs = here + [x for x in stored if os.path.normcase(os.path.realpath(x[0])) not in behind]
    have = {os.path.normcase(str(p)) for p, _ in packs} | behind
    back = str(settings.get("backup_dir") or "").strip()
    if back:                                    # auch selbst weggelegte Kacheln, z. B. von Ortho4XP
        for pat in ("*/textures", "*/*/textures"):
            for t in sorted(Path(back).glob(pat)):
                if not have & {os.path.normcase(str(t.parent)), os.path.normcase(os.path.realpath(t.parent))}:
                    packs.append((t.parent, "backup"))
    out, top = [], {}
    for p, state in packs:
        real = linked.get(os.path.normcase(str(p)))
        for name, zl in content(p).items():
            owners = known.get(os.path.normcase(str(real or p)), [])
            mark = _marked(p) if len(owners) > 1 else ""        # gleicher Ordnername in zwei Änderungen: die Markierung entscheidet
            c, g = next((x for x in owners if x[0]["id"] == mark), owners[0] if owners else (None, None))
            st = state
            if state == "aktiv" and top.setdefault(name, p) != p:
                st = "verdeckt"
            lat, lon = parse_tile(name)
            out.append({"tile": name, "bounds": [[lat, lon], [lat + 1, lon + 1]], "pack": p.name, "folder": str(p), "state": st,
                        "own": own_pack(p), "zl": {str(k): v for k, v in zl.items()},
                        "linked": str(real) if real else "", "inside": changes._inside(p, Path(root) / "Custom Scenery"),
                        "change": c["id"] if c else "", "title": c["title"] if c else "",
                        "siblings": len(g["items"]) if g else 1})
    return out


def _overlay_packs(root: Path) -> list[Path]:
    return [p for p, on in _lines(root) if on and "overlay" in p.name.lower()]


def own_overlay(p: Path) -> bool:
    return p.name.startswith(OVERLAY_PACK)


def sync_overlays(root: Path, tiles: set[str]) -> list[str]:
    """Eigene Overlays der Kacheln an- oder abschalten: Ohne Orthos stünden Straßen und Wälder doppelt."""
    active = {t for p, on in _lines(root) if on for t in content(p)}
    notes = []
    for name in sorted(tiles):
        rel = tile_relpath(parse_tile(name))
        for p in _overlay_packs(root):
            on, off = p / rel, (p / rel).with_name(rel.name + OFF)
            if not own_overlay(p):
                if name not in active and on.is_file():
                    notes.append(f"{name}: „{p.name}“ legt weiter Straßen und Wälder über die Kachel, sie stehen dort jetzt doppelt. "
                                 "Dieses Paket stammt nicht vom Airportbuilder und bleibt unverändert.")
            elif name in active and off.is_file() and not on.is_file():
                off.rename(on)
            elif name not in active and on.is_file():
                on.replace(off)
    return notes


def _find(settings: dict, root: Path, folder: str) -> list[dict]:
    hit = [t for t in inventory(settings, root) if os.path.normcase(t["folder"]) == os.path.normcase(folder)]
    if not hit:
        raise ValueError("Diese Kachel gibt es nicht mehr.")
    return hit


def switch(settings: dict, root: Path, folder: str, on: bool) -> list[str]:
    """Eine Kachel, die X-Plane schon kennt, in der scenery_packs.ini ein- oder ausschalten. Die Dateien bleiben, wo sie sind."""
    hit = _find(settings, root, folder)
    if hit[0]["state"] in ("backup", "erzeugt"):
        raise ValueError("Diese Kachel liegt nicht in X-Plane. Sie lässt sich verknüpfen oder verschieben.")
    if hit[0]["linked"] and not on:
        return unlink(settings, root, folder)
    scenery_ini.switch(root, Path(folder), on)
    return sync_overlays(root, {t["tile"] for t in hit})


def link(settings: dict, root: Path, folder: str) -> list[str]:
    """Kachel aus dem Backup einbinden, ohne sie zu bewegen: Verknüpfung in Custom Scenery und Eintrag in der Liste."""
    hit = _find(settings, root, folder)
    if hit[0]["state"] != "backup":
        raise ValueError("Verknüpfen geht nur mit Orthos aus dem Backup.")
    src = Path(folder)
    made = [_link(root, src, "ortho")]
    try:
        tiles = {t["tile"] for t in hit}
        c = next((c for c in changes.all_changes() if c["id"] == hit[0]["change"]), None)
        over = c["groups"].get("overlays") if c else None
        if over and over["state"] == changes.SAVED:         # Straßen und Wälder dieser Änderung liegen auch im Backup
            packs = scenery_packs(root)
            for it in over["items"]:
                p = Path(it["where"])
                mine = {f.name.split(".")[0] for f in (p / "Earth nav data").glob("*/*.dsf*")}
                if p.is_dir() and not links.to(root, p) and mine & tiles \
                        and all(existing_overlay(packs, parse_tile(t)) is None for t in mine & tiles):
                    made.append(_link(root, p, "overlay"))
                    tiles |= mine
        return sync_overlays(root, tiles)
    except BaseException:
        for m in made:
            scenery_ini.unregister(root, [m])
            links.drop(m)
        raise


def _link(root: Path, src: Path, place: str) -> Path:
    cs = Path(root) / "Custom Scenery"
    dst, n = cs / src.name, 2
    while os.path.lexists(dst):                 # dort liegt schon eine andere Fassung dieser Kachel
        dst, n = cs / f"{src.name}_{n}", n + 1
    links.make(src, dst)
    try:
        scenery_ini.register(root, [dst], place)
    except BaseException:
        links.drop(dst)
        raise
    return dst


def unlink(settings: dict, root: Path, folder: str) -> list[str]:
    """Verknüpfung und Eintrag entfernen. Die Orthos bleiben im Backup."""
    hit, p = _find(settings, root, folder), Path(folder)
    scenery_ini.unregister(root, [p])
    links.drop(p)
    notes = sync_overlays(root, {t["tile"] for t in hit})
    for o in _overlay_packs(root):              # verknüpfte Overlays, die zu keiner aktiven Kachel mehr gehören
        if links.is_link(o) and own_overlay(o) and links.target(o).is_dir() and not any((o / "Earth nav data").glob("*/*.dsf")):
            scenery_ini.unregister(root, [o])
            links.drop(o)
    return notes


def move_in(settings: dict, root: Path, folder: str, mover: changes.Mover) -> list[str]:
    """Kachel ohne eigenes Protokoll (z. B. von Ortho4XP) aus dem Backup nach Custom Scenery verschieben."""
    hit, src = _find(settings, root, folder), Path(folder)
    if hit[0]["state"] != "backup" or hit[0]["change"]:
        raise ValueError("Diese Kachel wird über ihre Änderung importiert.")
    dst = Path(root) / "Custom Scenery" / src.name
    if os.path.lexists(dst):
        raise ValueError(f"In Custom Scenery gibt es schon einen Ordner „{src.name}“. Bitte ihn zuerst ins Backup verschieben oder die Kachel verknüpfen.")
    mover.move(src, dst)
    scenery_ini.register(root, [dst], "ortho")
    return sync_overlays(root, {t["tile"] for t in hit})


def move_out(settings: dict, root: Path, folder: str, mover: changes.Mover) -> list[str]:
    """Kachel ohne eigenes Protokoll ins Backup verschieben und austragen."""
    hit, src, back = _find(settings, root, folder), Path(folder), changes.backup_dir(settings)
    if back is None:
        raise ValueError("Es ist kein Backup-Verzeichnis eingerichtet oder das Backup ist ausgeschaltet (Einstellungen).")
    if hit[0]["change"] or hit[0]["linked"] or not hit[0]["inside"]:
        raise ValueError("Diese Kachel lässt sich hier nicht verschieben.")
    mover.move(src, back / src.name)
    scenery_ini.unregister(root, [src])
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


def _idle(st: "AppState") -> None:
    t = getattr(st, "task", None)
    if t is not None and not t.finished:
        raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")


def api_switch(st: "AppState", body: dict) -> dict:
    """mode: "" (nur ein- oder ausschalten) oder "link" (aus dem Backup verknüpfen)."""
    _idle(st)
    on, notes = bool(body["on"]), []
    for folder in body["folders"]:
        if on and body.get("mode") == "link":
            notes += link(st.settings, st.root, str(folder))
            st.log(f"{Path(str(folder)).name} verknüpft, die Orthos bleiben im Backup")
        else:
            notes += switch(st.settings, st.root, str(folder), on)
            st.log(f"{Path(str(folder)).name} " + ("eingeschaltet" if on else "ausgeschaltet"))
    return {**api_tiles(st, {}), "notes": sorted(set(notes))}


def api_move(st: "AppState", body: dict) -> dict:
    """Kachel ohne eigenes Protokoll verschieben: nach X-Plane (on) oder ins Backup."""
    folder, on = str(body["folder"]), bool(body["on"])
    _find(st.settings, st.root, folder)

    def work(t: changes_api.Task) -> None:
        t.total = changes.folder_size(Path(folder))
        t.notes = (move_in if on else move_out)(st.settings, st.root, folder, changes.Mover(t.add))
        st.log(f"{Path(folder).name} " + ("nach X-Plane" if on else "ins Backup") + " verschoben")
    return changes_api.start(st, "Orthos verschieben", work)


ROUTES = {"/api/tiles": api_tiles, "/api/tiles/switch": api_switch, "/api/tiles/move": api_move}
