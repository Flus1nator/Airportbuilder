"""Einzelne Gebäude in einem vorhandenen Custom-Scenery-Paket austauschen.

Das Paket bleibt, wie es ist; nur die betroffene DSF (Platzierungen) wird neu geschrieben: ersetzte
Gebäude fallen heraus, die erzeugten kommen dazu. Das Original liegt danach in
<Paket>/airportbuilder_backup und lässt sich jederzeit zurückholen. Jeder Bau geht wieder vom
Original aus. Aktualisiert der Nutzer das Paket selbst, gilt die neue Datei als Original."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Iterable

from . import userlib
from .base import BaseItem
from .buildings import Building
from .dsf import Tile, building_lines, compile_dsf, decompile_dsf, dsf_text, tile_relpath
from .forests import FOLDER
from .trees import add_to_text
from .dsfread import dsf_bytes

BACKUP = "airportbuilder_backup"
IMPORTS = "airportbuilder_imports"
OFF = "Earth nav data (inaktiv)"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _state(folder: Path) -> dict[str, str]:
    """{relativer DSF-Pfad: Prüfsumme der von uns geschriebenen Datei}"""
    try:
        return json.loads((folder / BACKUP / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(folder: Path, state: dict[str, str]) -> None:
    d = folder / BACKUP
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "state.json.neu"
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, d / "state.json")


def original_dsf(folder: Path, dsf: Path) -> Path:
    """Unveränderte Fassung einer DSF: die Sicherung, falls die aktuelle Datei von uns stammt."""
    rel = dsf.relative_to(folder).as_posix()
    backup = folder / BACKUP / rel
    want = _state(folder).get(rel)
    if want and backup.is_file() and dsf.is_file() and _sha(dsf) == want:
        return backup
    return dsf


def is_modified(folder: Path) -> bool:
    return bool(_state(folder))


def edit_text(text: str, drop: Iterable[BaseItem], add: list[Building], icao: str) -> tuple[str, int]:
    """DSFTool-Text ändern: Elemente aus drop entfernen, Gebäude anhängen.
    Liefert (Text, Anzahl entfernter Elemente)."""
    want: dict[tuple[str, str], list[BaseItem]] = {}
    for b in drop:
        want.setdefault((b.item.kind, b.item.path), []).append(b)
    defs: dict[str, list[str]] = {"obj": [], "poly": []}
    airports: list[str] = []
    has_filter = False
    out: list[str] = []
    removed = 0

    def match(kind: str, idx: str, lon: float, lat: float) -> bool:
        nonlocal removed
        cands = want.get((kind, defs[kind][int(idx)])) or []
        for b in cands:
            if abs(b.item.lon - lon) < 2e-6 and abs(b.item.lat - lat) < 2e-6:
                cands.remove(b)
                removed += 1
                return True
        return False

    block: list[str] | None = None
    last_def = 0
    for line in text.splitlines():
        t = line.split()
        k = t[0] if t else ""
        if block is not None:
            block.append(line)
            if k == "END_POLYGON":
                first = next((x.split() for x in block if x.startswith("POLYGON_POINT")), None)
                if first is None or not match("poly", block[0].split()[1], float(first[1]), float(first[2])):
                    out += block
                block = None
            continue
        if k == "BEGIN_POLYGON":
            block = [line]
            continue
        if k in ("OBJECT_DEF", "POLYGON_DEF"):
            defs["obj" if k == "OBJECT_DEF" else "poly"].append(line.split(None, 1)[1].strip())
        elif k == "PROPERTY" and len(t) > 2 and t[1] == "sim/filter/aptid":
            airports.append(t[2].upper())
        elif k == "FILTER":
            has_filter = True
        elif k in ("OBJECT", "OBJECT_AGL", "OBJECT_MSL") and match("obj", t[1], float(t[2]), float(t[3])):
            continue
        out.append(line)
        if k.endswith("_DEF") or k == "PROPERTY":
            last_def = len(out)
    index = {"obj": {p: i for i, p in enumerate(defs["obj"])}, "poly": {p: i for i, p in enumerate(defs["poly"])}}
    new_defs = []
    for b in add:
        for kind, path in [("obj", o) for o in (b.obj, *b.parts)] if b.obj else [("poly", b.facade)]:
            if path and path not in index[kind]:
                index[kind][path] = len(defs[kind])
                defs[kind].append(path)
                new_defs.append(f"{'OBJECT' if kind == 'obj' else 'POLYGON'}_DEF {path}")
    out[last_def:last_def] = new_defs
    if add:
        if has_filter:
            out.append(f"FILTER {airports.index(icao.upper()) if icao.upper() in airports else -1}")
        out += building_lines(add, index["obj"], index["poly"])
    return "\n".join(out) + "\n", removed


def apply(folder: Path, tool: Path, icao: str, drop: list[BaseItem], add: dict[Tile, list[Building]],
          trees: tuple[dict, list] | None = None) -> list[Path]:
    """DSF-Dateien des Pakets neu schreiben. Erst wenn alle fertig sind, werden sie ausgetauscht.
    trees: eigene Wälder je Kachel und die Bereiche, in denen X-Plane keine setzen soll."""
    drops: dict[Tile, list[BaseItem]] = {}
    for b in drop:
        drops.setdefault(b.tile, []).append(b)
    state = _state(folder)
    earlier = {rel for rel in state}
    tiles = set(drops) | set(add)
    rels = {tile_relpath(t).as_posix(): t for t in tiles}
    with tempfile.TemporaryDirectory() as td:
        ready: list[tuple[str, Path, Path | None]] = []       # (Ziel, neue Datei, Original)
        for n, (rel, tile) in enumerate(sorted(rels.items())):
            target = folder / rel
            work = Path(td) / str(n)
            work.mkdir()
            new = work / "neu.dsf"
            src = original_dsf(folder, target) if target.is_file() else None
            if src is not None and src == target and rel in state and not (folder / BACKUP / rel).is_file() \
                    and _sha(target) == state[rel]:
                src = None                                    # von uns angelegte Kachel ohne Original
            if src is None:
                text = dsf_text(tile, add.get(tile, []))
            else:
                (work / "alt.dsf").write_bytes(dsf_bytes(src))
                text = decompile_dsf(tool, work / "alt.dsf", work / "alt.txt")
                text, gone = edit_text(text, drops.get(tile, []), add.get(tile, []), icao)
                if gone != len(drops.get(tile, [])):
                    raise RuntimeError(f"{target.name}: {len(drops[tile]) - gone} Gebäude nicht wiedergefunden, "
                                       "das Paket wurde nicht verändert.")
            if trees:
                text = add_to_text(text, trees[0].get(tile, []), trees[1])
            (work / "neu.txt").write_text(text, encoding="utf-8", errors="surrogateescape", newline="\n")
            compile_dsf(tool, work / "neu.txt", new, cwd=work)
            ready.append((rel, new, src))
        for rel, new, src in ready:
            target, backup = folder / rel, folder / BACKUP / rel
            if src is not None and src == target:
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
            state[rel] = _sha(new)
            _save_state(folder, state)
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".neu")
            shutil.copyfile(new, tmp)
            os.replace(tmp, target)
        # Kacheln aus einem früheren Bau, die jetzt nichts mehr ändern: Original zurück
        for rel in earlier - set(rels):
            _restore_one(folder, rel, state)
        _save_state(folder, state)
    return [folder / rel for rel in rels]


APT = "Earth nav data/apt.dat"


def write_layout(folder: Path, make) -> None:
    """apt.dat des Pakets ersetzen: make(ursprüngliche Datei) liefert den neuen Inhalt. Das Original liegt danach in BACKUP."""
    target, state = folder / APT, _state(folder)
    src = original_dsf(folder, target)
    data = make(src)
    if src == target:
        (folder / BACKUP / APT).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, folder / BACKUP / APT)
    state[APT] = hashlib.sha256(data).hexdigest()
    target.write_bytes(data)
    _save_state(folder, state)


def shadow(folder: Path, to: Path, rels: set[str]) -> Path:
    """Nebenkopie der Dateien, die apply() anfasst. Damit lässt sich alles vorbereiten, ohne das Paket zu ändern."""
    shutil.rmtree(to, ignore_errors=True)
    to.mkdir(parents=True)
    if (folder / BACKUP).is_dir():
        shutil.copytree(folder / BACKUP, to / BACKUP)
    for rel in sorted(rels | set(_state(folder))):
        if (folder / rel).is_file():
            (to / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / rel, to / rel)
    return to


def differences(folder: Path, new: Path) -> dict[str, str]:
    """Dateien, die sich zwischen Paket und Nebenkopie unterscheiden: {Pfad: Prüfsumme im Paket, "" = neu}."""
    rels = {f.relative_to(new).as_posix() for f in new.rglob("*") if f.is_file()} | set(_state(folder))
    for sub in (BACKUP, IMPORTS, userlib.PREFIX, FOLDER):
        if (folder / sub).is_dir():
            rels |= {f.relative_to(folder).as_posix() for f in (folder / sub).rglob("*") if f.is_file()}
    out = {}
    for rel in sorted(rels):
        a = _sha(folder / rel) if (folder / rel).is_file() else ""
        b = _sha(new / rel) if (new / rel).is_file() else ""
        if a != b:
            out[rel] = a
    return out


def _restore_one(folder: Path, rel: str, state: dict[str, str]) -> None:
    target, backup = folder / rel, folder / BACKUP / rel
    want = state.pop(rel, None)
    if want and target.is_file() and _sha(target) == want:
        if backup.is_file():
            os.replace(backup, target)
        else:
            target.unlink()
    elif backup.is_file():
        backup.unlink()                     # Paket wurde inzwischen aktualisiert, Sicherung ist veraltet


def restore(folder: Path) -> bool:
    """Originalzustand des Pakets wiederherstellen."""
    state = _state(folder)
    if not state:
        return False
    for rel in list(state):
        _restore_one(folder, rel, state)
        _save_state(folder, state)
    shutil.rmtree(folder / BACKUP, ignore_errors=True)
    shutil.rmtree(folder / IMPORTS, ignore_errors=True)
    shutil.rmtree(folder / userlib.PREFIX, ignore_errors=True)
    return True


def switch_own_package(out: Path, active: bool) -> bool:
    """Eigenes Airportbuilder-Paket für X-Plane sichtbar/unsichtbar schalten.
    Beim Umbau eines Custom-Pakets stünden dessen Gebäude sonst doppelt."""
    on, off = out / "Earth nav data", out / OFF
    if active:
        shutil.rmtree(off, ignore_errors=True)
        return False
    if not on.is_dir():
        return False
    shutil.rmtree(off, ignore_errors=True)
    on.rename(off)
    return True
