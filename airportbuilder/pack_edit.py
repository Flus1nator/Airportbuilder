"""Szeneriepakete zusammenführen und einzelne Platzierungen eines fremden Pakets schalten oder verschieben.

Geschrieben wird nie direkt in ein Paket: merge() legt ein neues an, rewrite() eine Nebenkopie der geänderten Dateien.
Beides kommt über „Änderungen“ nach X-Plane und lässt sich zurücknehmen."""

from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Iterable

from . import custompack, landmarks, pack_items
from . import work as work_steps
from .dsf import Tile, compile_dsf, decompile_dsf, item_lines, tile_name, tile_of, tile_relpath
from .dsfread import DsfItem
from .geo import offset_point, to_local

Log = Callable[[str], None]
Moved = dict[str, tuple[float, float, float]]           # {key: (Länge, Breite, Kurs)}
SOURCES = "quellen"
SAME_M = 5.0                                            # gleiches Modell, näher beieinander: doppelt
_OBJECT = ("OBJECT", "OBJECT_AGL", "OBJECT_MSL")
_SKIP = {pack_items.BACKUP, custompack.BACKUP}


@dataclass
class MergeReport:
    items: int = 0
    doubled: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ Zusammenführen

def _names(packs: list[Path], titles: dict[Path, str] | None = None) -> dict[Path, str]:
    """Eindeutige Ordnernamen, auch wenn zwei Quellen gleich heißen (Windows unterscheidet keine Großschreibung)."""
    out, used = {}, set()
    for p in packs:
        base = re.sub(r"[^\w .()+-]", "_", (titles or {}).get(p) or p.name).strip(" .") or "Paket"
        name, n = base, 1
        while name.lower() in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name.lower())
        out[p] = name
    return out


def _text(tool: Path, data: bytes, work: Path) -> str:
    work.mkdir(parents=True, exist_ok=True)
    (work / "alt.dsf").write_bytes(data)
    return decompile_dsf(tool, work / "alt.dsf", work / "alt.txt")


class _Joined:
    """Text einer Kachel, in den mehrere DSF nacheinander geschrieben werden."""

    def __init__(self, tile: Tile) -> None:
        self.tile, self.exclude, self.body = tile, [], []
        self.defs: dict[str, list[str]] = {"OBJECT_DEF": [], "POLYGON_DEF": []}
        self.agl = False

    def index(self, table: str, path: str) -> int:
        d = self.defs[table]
        if path not in d:
            d.append(path)
        return d.index(path)

    def text(self) -> str:
        lat, lon = self.tile
        out = ["I", "800 written by Airportbuilder", "DSF2TEXT", "", "PROPERTY sim/planet earth", "PROPERTY sim/overlay 1",
               "PROPERTY sim/require_object 1/0", "PROPERTY sim/require_facade 6/0"]
        if any(p.lower().endswith(".agp") for p in self.defs["OBJECT_DEF"]):
            out.append("PROPERTY sim/require_agpoint 1/0")
        out += ["PROPERTY sim/creation_agent Airportbuilder", *dict.fromkeys(self.exclude),
                f"PROPERTY sim/west {lon}", f"PROPERTY sim/east {lon + 1}", f"PROPERTY sim/north {lat + 1}", f"PROPERTY sim/south {lat}", ""]
        for table in ("OBJECT_DEF", "POLYGON_DEF"):
            out += [f"{table} {p}" for p in self.defs[table]]
        return "\n".join([*out, "", *self.body]) + "\n"


def merge(packs: list[Path], out: Path, tool: Path, log: Log = print, titles: dict[Path, str] | None = None) -> MergeReport:
    """titles: Namen der Quellen, wenn der Ordner anders heißt (entpacktes ZIP). Mehrere Overlay-Pakete zu einem. Jede Quelle liegt vollständig unter quellen/<Name>, so bleibt jeder Texturpfad gültig."""
    packs = [Path(p) for p in packs]
    if len({str(p.resolve()) for p in packs}) != len(packs):
        raise ValueError("Dasselbe Paket steht zweimal in der Auswahl.")
    if not packs:
        raise ValueError("Es ist kein Paket ausgewählt.")
    for p in packs:
        if why := pack_items.locked(p):
            raise ValueError(why)
    titles = {Path(p): t for p, t in (titles or {}).items()}
    report, names = MergeReport(), _names(packs, titles)
    known = {e["id"]: e for e in landmarks.entries()}
    tiles: dict[Tile, _Joined] = {}
    seen: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    sources = Counter(_tile(f) for p in packs for f in pack_items.dsf_files(p).values())
    tmp = out.with_name(out.name + ".neu")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with tempfile.TemporaryDirectory() as td:
            for n, pack in enumerate(packs):
                log(f"{pack.name} wird gelesen …")
                home = f"{SOURCES}/{names[pack]}"
                nav = pack_items.nav(pack)
                shutil.copytree(pack, tmp / home, ignore=lambda d, files, top=pack, nav=nav: [
                    f for f in files if Path(d) == top and (f in _SKIP or f == nav.name or f in ("airportbuilder_paket.json", landmarks.MARKER))])
                roads, digests = 0, {}
                before = {cell: list(at) for cell, at in seen.items()}     # doppelt heißt: steht schon aus einer anderen Quelle da
                for m, (rel, f) in enumerate(pack_items.dsf_files(pack).items()):
                    data = pack_items.unpacked(f.read_bytes(), f.name)
                    tile = _tile(f)
                    text = _text(tool, data, Path(td) / f"{n}_{m}")
                    if sources[tile] == 1 and not _own_files(text, pack):       # nichts zu verbinden: samt Straßen und Leitungen übernehmen
                        to = tmp / tile_relpath(tile)
                        to.parent.mkdir(parents=True, exist_ok=True)
                        to.write_bytes(data)
                        report.items += sum(x.startswith(("OBJECT ", "OBJECT_AGL ", "OBJECT_MSL ", "BEGIN_POLYGON ", "BEGIN_SEGMENT ")) for x in text.splitlines())
                        continue
                    joined = tiles.setdefault(tile, _Joined(tile))
                    roads += _join(joined, text, pack, home, digests, before, seen, known, report)
                if roads:
                    report.notes.append(f"{pack.name}: Straßen, Leitungen und Gelände lassen sich nicht zusammenführen und fehlen im neuen Paket.")
            for tile, joined in sorted(tiles.items()):
                txt = Path(td) / f"{tile_name(tile)}.txt"
                txt.write_text(joined.text(), encoding="utf-8", errors="surrogateescape", newline="\n")
                compile_dsf(tool, txt, tmp / tile_relpath(tile))
        if not report.items:
            raise ValueError("In den Paketen stehen keine Objekte.")
        (tmp / "LIESMICH.txt").write_text(
            "Zusammengeführt mit Airportbuilder aus:\n" + "".join(f"- {names[p]}\n" for p in packs)
            + f"\nJede Quelle liegt vollständig unter „{SOURCES}“. Dort stehen auch ihre Lizenz und ihre Hinweise.\n", encoding="utf-8")
        shutil.rmtree(out, ignore_errors=True)
        tmp.rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if len(packs) > 1 and any(j.exclude for j in tiles.values()):
        report.notes.append("Ausschlusszonen gelten weiter für Pakete weiter unten in der Liste, aber nicht mehr zwischen den zusammengeführten Paketen.")
    if report.doubled:
        report.notes.append(f"{len(report.doubled)} doppelte Landmarken stehen nur einmal im neuen Paket.")
    log(f"Fertig: {report.items} Objekte aus {len(packs)} Paketen")
    return report


def _own_files(text: str, pack: Path) -> bool:
    """Verweist die DSF auf Dateien im Paket? Dann müssen ihre Pfade mit umziehen."""
    return any(pack_items.local_file(pack, x.split(None, 1)[1].strip()) for x in text.splitlines()
               if x.startswith(("OBJECT_DEF ", "POLYGON_DEF ", "NETWORK_DEF ", "TERRAIN_DEF ")) and len(x.split(None, 1)) > 1)


def _tile(f: Path) -> Tile:
    m = re.fullmatch(r"([+-]\d{2})([+-]\d{3})", f.stem)
    if not m:
        raise ValueError(f"„{f.name}“ hat keinen gültigen Kachelnamen.")
    return int(m[1]), int(m[2])


def _join(to: _Joined, text: str, pack: Path, home: str, digests: dict[str, str], before: dict, seen: dict, known: dict,
          report: MergeReport) -> int:
    """Eine DSF anhängen. Liefert die Zahl der Teile, die sich nicht übernehmen lassen."""
    from .base import _pretty
    defs: dict[str, list[tuple[str, str]]] = {"OBJECT_DEF": [], "POLYGON_DEF": []}      # (neuer Pfad, Kennung des Inhalts)
    lost, block, skip = 0, None, ""
    for line in text.splitlines():
        t = line.split()
        k = t[0] if t else ""
        if skip:
            skip = "" if k == skip else skip
        elif block is not None:
            block.append(line)
            if k == "END_POLYGON":
                head = block[0].split()
                path, digest = defs["POLYGON_DEF"][int(head[1])]
                first = next((x.split() for x in block if x.startswith("POLYGON_POINT")), None)
                if first and not (path.lower().endswith(".fac") and _double(digest, float(first[1]), float(first[2]), before, seen)):
                    to.body += [f"BEGIN_POLYGON {to.index('POLYGON_DEF', path)} {' '.join(head[2:])}", *block[1:]]
                    report.items += 1
                elif first:
                    report.doubled.append(_pretty(path))
                block = None
        elif k in defs:
            path = line.split(None, 1)[1].strip()
            real = pack_items.local_file(pack, path)
            new = f"{home}/{real.relative_to(pack).as_posix()}" if real else path
            if real and new not in digests:
                digests[new] = pack_items.sha(real.read_bytes())
            defs[k].append((new, digests.get(new, path)))
        elif k == "PROPERTY" and len(t) > 2 and t[1].startswith("sim/exclude_"):
            to.exclude.append(line.strip())
        elif k in _OBJECT:
            path, digest = defs["OBJECT_DEF"][int(t[1])]
            if _double(digest, float(t[2]), float(t[3]), before, seen):
                report.doubled.append(pack_items.shown_name(DsfItem("obj", path), known)[0])
                continue
            to.body.append(f"{k} {to.index('OBJECT_DEF', path)} {' '.join(t[2:])}")
            report.items += 1
        elif k == "BEGIN_POLYGON":
            block = [line]
        elif k.startswith("BEGIN_"):                    # Straßen (SEGMENT) und Gelände (PATCH)
            lost, skip = lost + 1, "END_" + k[6:]
    return lost


def _double(digest: str, lon: float, lat: float, before: dict, seen: dict) -> bool:
    step = 5e-5                                         # Raster von gut 5 m, damit große Pakete nicht jedes Paar vergleichen
    wide = step / max(.02, math.cos(math.radians(math.floor(lat) + .5)))
    y, x = math.floor(lat / step), math.floor(lon / wide)
    if any(math.hypot(*to_local([(lon, lat)], at)[0]) < SAME_M for dy in (-1, 0, 1) for dx in (-1, 0, 1) for at in before.get((digest, y + dy, x + dx), ())):
        return True
    seen[digest, y, x].append((lon, lat))
    return False


# ------------------------------------------------------------------ Einzelne Objekte als eigenes Paket

_TEXTS = {".obj", ".agp", ".fac", ".str", ".ags", ".agb", ".lin", ".pol", ".for"}
_DATA = {"VT", "IDX", "IDX10", "VLINE", "VLIGHT", "TRIS"}


def needed(pack: Path, paths: list[str]) -> set[Path]:
    """Diese Dateien des Pakets und alles, worauf sie verweisen: Texturen und angehängte Modelle."""
    out: set[Path] = set()
    todo = [f for p in paths if (f := pack_items.local_file(pack, p))]
    while todo:
        f = todo.pop()
        if f in out:
            continue
        out.add(f)
        if f.suffix.lower() not in _TEXTS:
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            t = line.split()
            if len(t) < 2 or t[0] in _DATA:
                continue
            for name in {line.strip().split(None, 1)[1], *(x for x in t[1:] if "." in x or "/" in x)}:
                name = name.replace("\\", "/")
                if "." not in name or re.fullmatch(r"[-+0-9.eE]+", name) or name.startswith("/") or ":" in name:
                    continue
                stem = name.rsplit(".", 1)[0]
                for want in (name, stem + ".dds", stem + ".png"):           # X-Plane nimmt auch die andere Endung
                    for base in (f.parent, pack):
                        try:
                            hit = (base / want).resolve()
                            if hit.is_file() and hit.is_relative_to(pack.resolve()):
                                todo.append(pack / hit.relative_to(pack.resolve()))
                        except (OSError, ValueError):
                            continue
    return out


def extract(pack: Path, items: list[DsfItem], out: Path, tool: Path) -> None:
    """Neues Paket nur aus diesen Platzierungen, mit ihren Modellen, Texturen und den Ausschlusszonen an ihrer Stelle."""
    pack, tiles = Path(pack), {}
    for it in items:
        tiles.setdefault(tile_of(it.lon, it.lat), []).append(it)
    zones: list[str] = []
    for f in pack_items.dsf_files(pack).values():
        if _tile(f) not in tiles:
            continue
        for k, v in pack_items.parse(f.read_bytes(), f.name).properties:
            box = re.split(r"[/ ]+", v.strip()) if k.startswith("sim/exclude_") else []
            if len(box) == 4:
                w, s, e, n = map(float, box)
                if any(w <= it.lon <= e and s <= it.lat <= n for it in items):
                    zones.append(f"PROPERTY {k} {v}")
    tmp = out.with_name(out.name + ".neu")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with tempfile.TemporaryDirectory() as td:
            for tile, its in sorted(tiles.items()):
                joined = _Joined(tile)
                joined.exclude = zones
                for it in its:
                    joined.body += item_lines(it, joined.index("OBJECT_DEF" if it.kind == "obj" else "POLYGON_DEF", it.path))
                txt = Path(td) / f"{tile_name(tile)}.txt"
                txt.write_text(joined.text(), encoding="utf-8", errors="surrogateescape", newline="\n")
                compile_dsf(tool, txt, tmp / tile_relpath(tile))
        notes = [f for f in pack.iterdir() if f.is_file() and re.search(r"licen[sc]e|lizenz|readme|liesmich|credits", f.name, re.IGNORECASE)]
        for f in {*needed(pack, [it.path for it in items]), *notes}:
            to = tmp / f.relative_to(pack)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
        shutil.rmtree(out, ignore_errors=True)
        tmp.rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ Schalten und verschieben

def shifted(it: DsfItem, to: tuple[float, float, float]) -> DsfItem:
    """Platzierung an neuer Stelle. Polygone drehen sich um ihren ersten Punkt, ihr Kurs beginnt bei 0."""
    lon, lat, heading = to
    if it.kind == "obj":
        return replace(it, lon=lon, lat=lat, heading=heading % 360)
    a, origin = math.radians(heading - it.heading), (it.lon, it.lat)
    c, s = math.cos(a), math.sin(a)

    def turn(x: float, y: float) -> tuple[float, float]:
        e, n = to_local([(x, y)], origin)[0]
        return offset_point((lon, lat), e * c + n * s, n * c - e * s)

    windings = []
    for w in it.windings:
        pts = []
        for p in w:
            if len(p) >= 4:                             # gebogene Kanten: die letzten zwei Werte sind ein Steuerpunkt
                pts.append((*turn(p[0], p[1]), *p[2:-2], *turn(p[-2], p[-1])))
            else:
                pts.append((*turn(p[0], p[1]), *p[2:]))
        windings.append(pts)
    return replace(it, lon=lon, lat=lat, windings=windings)


def change_text(text: str, drop: list[DsfItem], add: list[DsfItem]) -> tuple[str, list[DsfItem]]:
    """DSFTool-Text ändern: drop entfernen, add anhängen. Liefert (Text, nicht gefundene Elemente aus drop)."""
    want: dict[tuple[str, str], list[DsfItem]] = defaultdict(list)
    for it in drop:
        want[it.kind, it.path].append(it)
    defs: dict[str, list[str]] = {"obj": [], "poly": []}
    out: list[str] = []
    block: list[str] | None = None
    last_def, has_filter = 0, False

    def match(kind: str, idx: str, lon: float, lat: float) -> bool:
        cands = want.get((kind, defs[kind][int(idx)])) or []
        for it in cands:
            if abs(it.lon - lon) < 2e-6 and abs(it.lat - lat) < 2e-6:
                cands.remove(it)
                return True
        return False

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
        elif k == "FILTER":
            has_filter = True
        elif k in _OBJECT and match("obj", t[1], float(t[2]), float(t[3])):
            continue
        out.append(line)
        if k.endswith("_DEF") or k == "PROPERTY":
            last_def = len(out)
    new_defs, filt = [], None
    for it in add:
        if it.path not in defs[it.kind]:
            defs[it.kind].append(it.path)
            new_defs.append(f"{'OBJECT' if it.kind == 'obj' else 'POLYGON'}_DEF {it.path}")
        if has_filter and it.filter != filt:
            filt = it.filter
            out.append(f"FILTER {filt}")
        out += item_lines(it, defs[it.kind].index(it.path))
    out[last_def:last_def] = new_defs
    return "\n".join(out) + "\n", [it for rest in want.values() for it in rest]


def _placed(it: DsfItem, key: str, off: set[str], moved: Moved) -> DsfItem | None:
    return None if key in off else shifted(it, moved[key]) if key in moved else it


def rewrite(pack: Path, out: Path, off: set[str], moved: Moved, tool: Path, deleted: Iterable[str] = ()) -> list[Path]:
    """Nebenkopie der Dateien, die sich ändern, nach out schreiben (samt Sicherung). off und moved gelten vollständig für das
    ganze Paket. Liefert die DSF, die sich ändern. Die Originale gehen nie verloren, das Paket selbst bleibt unberührt.
    deleted: Teil von off, der im Deepdive nicht mehr gezeigt wird."""
    pack, deleted = Path(pack), set(deleted)
    pack_items.writable(pack)
    files = pack_items.dsf_files(pack)
    by_name = {rel.rsplit("/", 1)[-1]: rel for rel in files}
    todo: dict[str, tuple[set[str], Moved]] = {rel: (set(), {}) for rel in files}
    for key in {*off, *moved}:
        rel = by_name.get(key.rpartition(":")[0])
        if rel is None:
            raise ValueError("Einen Eintrag gibt es in diesem Paket nicht mehr. Bitte das Paket neu öffnen.")
        if key in off:
            todo[rel][0].add(key)
        if key in moved:
            todo[rel][1][key] = tuple(float(v) for v in moved[key])
    before = pack_items.load_state(pack)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if (pack / pack_items.BACKUP).is_dir():
        shutil.copytree(pack / pack_items.BACKUP, out / pack_items.BACKUP)
    state, changed, swap = dict(before), [], None
    with tempfile.TemporaryDirectory() as td:
        for n, (rel, (gone, places)) in enumerate(todo.items()):
            if not gone and not places and rel not in before:
                continue                                    # nichts zu tun: große Pakete nicht ganz lesen
            work_steps.step(rel.rsplit("/", 1)[-1])
            f, dead = files[rel], sorted(gone & deleted)
            data, had = pack_items.original(pack, rel)
            was = (set(had.get("off") or {}), {k: tuple(v) for k, v in (had.get("moved") or {}).items()})
            if rel in state and not had:                # vom Hersteller erneuert: die alte Sicherung ist überholt
                state.pop(rel)
                (out / pack_items.BACKUP / rel).unlink(missing_ok=True)
            if (gone, places) == was and dead == sorted(had.get("deleted") or []):
                continue
            if pack_items.added_by_airport(pack, rel, pack_items.sha(f.read_bytes())):
                raise ValueError(f"Die Kachel {f.stem} hat der Reiter „Flughafen“ in diesem Paket angelegt. Bitte ihre Gebäude dort ändern.")
            dsf = pack_items.parse(data, f.name)
            if not dsf.overlay:
                raise ValueError(f"{f.name} enthält Gelände und bleibt unverändert.")
            items = dsf.items
            tile = _tile(f)
            for k in {*gone, *places}:
                if int(k.rpartition(":")[2]) >= len(items):
                    raise ValueError("Einen Eintrag gibt es in diesem Paket nicht mehr. Bitte das Paket neu öffnen.")
            for k, (lon, lat, _) in places.items():
                if k not in gone and tile_of(lon, lat) != tile:
                    raise ValueError("Ein Objekt lässt sich nicht über die Grenze seiner Kachel (1 × 1 Grad) verschieben.")
            work = Path(td) / str(n)
            now = f.read_bytes()
            layered = pack_items.swapped(pack, rel, pack_items.sha(now))
            new = data if not gone and not places else _fresh(tool, data, items, f.name, gone, places, work / "neu")
            entry = {"sha": pack_items.sha(new), "off": {k: True for k in sorted(gone)}, "moved": {k: list(v) for k, v in sorted(places.items())},
                     **({"deleted": dead} if dead else {})}
            if layered:
                # Im Reiter „Flughafen“ wurden hier Gebäude getauscht. Dessen Original ist unsere Fassung darunter, die
                # sichtbare Datei bekommt nur den Unterschied, damit der Tausch erhalten bleibt.
                swap = swap if swap is not None else dict(custompack._state(pack))
                (out / custompack.BACKUP / rel).parent.mkdir(parents=True, exist_ok=True)
                (out / custompack.BACKUP / rel).write_bytes(new)
                top, stay = _on_top(tool, now, items, f.name, was, (gone, places), had.get("off") or {}, work / "oben")
                entry["under"], entry["sha"], entry["off"] = entry["sha"], pack_items.sha(top), stay
                swap[rel] = entry["sha"]
                new = top
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(new)
            changed.append(Path(rel))
            saved = out / pack_items.BACKUP / rel
            if gone or places:
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(data)
                state[rel] = entry
            else:
                state.pop(rel, None)
                saved.unlink(missing_ok=True)
    if swap is not None:
        (out / custompack.BACKUP / "state.json").write_text(json.dumps(swap, indent=1), encoding="utf-8")
    if state:
        (out / pack_items.BACKUP).mkdir(parents=True, exist_ok=True)
        (out / pack_items.BACKUP / "state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")
    else:
        shutil.rmtree(out / pack_items.BACKUP, ignore_errors=True)
    return changed


def _compiled(tool: Path, text: str, work: Path) -> bytes:
    (work / "neu.txt").write_text(text, encoding="utf-8", errors="surrogateescape", newline="\n")
    compile_dsf(tool, work / "neu.txt", work / "neu.dsf", cwd=work)
    return (work / "neu.dsf").read_bytes()


def _fresh(tool: Path, data: bytes, items: list[DsfItem], name: str, off: set[str], moved: Moved, work: Path) -> bytes:
    """Aus dem Original: alles Betroffene heraus, Verschobenes an neuer Stelle hinein."""
    touched = [k for k in {*off, *moved}]
    drop = [items[int(k.rpartition(":")[2])] for k in touched]
    add = [x for k, it in zip(touched, drop) if (x := _placed(it, k, off, moved)) is not None]
    text, missing = change_text(_text(tool, pack_items.unpacked(data, name), work), drop, add)
    if missing:
        raise RuntimeError(f"{name}: {len(missing)} Objekte nicht wiedergefunden, das Paket wurde nicht verändert.")
    return _compiled(tool, text, work)


def _on_top(tool: Path, now: bytes, items: list[DsfItem], name: str, was: tuple[set[str], Moved], want: tuple[set[str], Moved],
            removed: dict[str, bool], work: Path) -> tuple[bytes, dict[str, bool]]:
    """Unterschied zwischen altem und neuem Stand in die aktuelle Datei einarbeiten.

    Was der Gebäudetausch schon entfernt hatte, bleibt weg, auch wenn es hier wieder eingeschaltet wird."""
    drop, add, keys = [], [], []
    for k in sorted({*was[0], *was[1], *want[0], *want[1]}):
        it = items[int(k.rpartition(":")[2])]
        a, b = _placed(it, k, *was), _placed(it, k, *want)
        if a == b or (a is None and not removed.get(k, True)):
            continue
        if a is not None:
            drop.append(a)
        keys.append((k, a, b))
    text = _text(tool, pack_items.unpacked(now, name), work)
    _, missing = change_text(text, drop, [])
    gone = Counter(id(it) for it in missing)
    add = [b for _, a, b in keys if b is not None and not (a is not None and gone[id(a)])]
    text, _ = change_text(text, [it for it in drop if not gone[id(it)]], add)
    absent = {k for k, a, _ in keys if a is not None and gone[id(a)]}
    return _compiled(tool, text, work), {k: removed.get(k, True) and k not in absent for k in sorted(want[0])}


def differences(pack: Path, new: Path) -> dict[str, str]:
    """Dateien, die sich zwischen Paket und Nebenkopie unterscheiden: {Pfad: Prüfsumme im Paket, "" = neu}."""
    rels = {f.relative_to(new).as_posix() for f in new.rglob("*") if f.is_file()}
    if (pack / pack_items.BACKUP).is_dir():
        rels |= {f.relative_to(pack).as_posix() for f in (pack / pack_items.BACKUP).rglob("*") if f.is_file()}
    out = {}
    for rel in sorted(rels):
        a, b = (custompack._sha(d / rel) if (d / rel).is_file() else "" for d in (pack, new))
        if a != b:
            out[rel] = a
    return out
