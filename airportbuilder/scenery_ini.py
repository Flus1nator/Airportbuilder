"""scenery_packs.ini: Pakete ein- und austragen, Reihenfolge prüfen und richten."""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path

KEEP_BACKUPS = 8
_MESH = re.compile(r"ortho|mesh|terrain|^z", re.IGNORECASE)
_WORD = re.compile(r"^(SCENERY_PACK(?:_DISABLED)?)\s+(.*)$")
EMPTY = "I\n1000 Version\nSCENERY\n\n"


def ini_path(root: Path) -> Path:
    return Path(root) / "Custom Scenery" / "scenery_packs.ini"


def _tmp(root: Path) -> Path:
    return ini_path(root).with_name("scenery_packs.airportbuilder_neu")


def tidy(root: Path) -> None:
    """Halb geschriebene Fassung entfernen, die ein Absturz liegen ließ."""
    _tmp(root).unlink(missing_ok=True)


def read(root: Path) -> list[str]:
    try:
        raw = ini_path(root).read_bytes()
    except FileNotFoundError:                       # jeder andere Fehler darf nicht wie eine leere Liste aussehen
        return EMPTY.splitlines()
    lines = [x.removesuffix("\r") for x in raw.decode("utf-8", "surrogateescape").split("\n")]
    return lines if lines[-1] else lines[:-1]


def _joined(ini: Path, lines: list[str]) -> bytes:
    """Zeilen mit den Zeilenenden der vorhandenen Datei. Fremde Zeilen sollen bleiben, wie sie sind."""
    raw = ini.read_bytes().decode("utf-8", "surrogateescape") if ini.is_file() else ""
    usual, ends = "\r\n" if "\r\n" in raw else "\n", {}
    for x in raw.split("\n")[:-1]:
        text = x.removesuffix("\r")
        ends.setdefault(text, []).append("\r\n" if text != x else "\n")
    out = [x + (ends[x].pop(0) if ends.get(x) else usual) for x in lines]
    if out and raw and not raw.endswith("\n"):
        out[-1] = lines[-1]
    return "".join(out).encode("utf-8", "surrogateescape")


def write(root: Path, lines: list[str]) -> None:
    ini = ini_path(root)
    data = _joined(ini, lines)
    if ini.is_file():
        shutil.copy2(ini, ini.with_name(f"scenery_packs.airportbuilder_{datetime.now():%Y%m%d_%H%M%S_%f}.bak"))
        for old in sorted(ini.parent.glob("scenery_packs.airportbuilder_*.bak"))[:-KEEP_BACKUPS]:
            old.unlink(missing_ok=True)
    tmp = _tmp(root)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ini)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def entry(root: Path, folder: Path) -> str:
    try:
        return f"SCENERY_PACK {(Path(folder).parent.resolve() / Path(folder).name).relative_to(Path(root).resolve()).as_posix()}/"
    except ValueError:                              # anderes Laufwerk: voller Pfad, wie ihn X-Plane schreibt
        return f"SCENERY_PACK {folder}/"


def _name(line: str) -> str:
    m = _WORD.match(line.strip())
    return re.split(r"[/\\]", m[2].strip().rstrip("/\\"))[-1] if m else ""


def _end(lines: list[str]) -> int:
    n = len(lines)
    while n and not lines[n - 1].strip():
        n -= 1
    return n


def register(root: Path, packs: list[Path], place: str) -> bool:
    """place: "top" (Airports, Landmarken), "ortho" (vor die Geländepakete ganz unten), "overlay" (direkt über den Orthos)."""
    lines = read(root)
    want = [entry(root, p) for p in packs]
    if {x.strip() for x in lines}.issuperset(want):
        return False
    off = {x.replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1): x for x in want}
    lines = [off.get(x.strip(), x) for x in lines]          # ausgeschaltete behalten ihren Platz
    want = [x for x in want if x not in {y.strip() for y in lines}]
    at = _end(lines)
    for i, x in enumerate(lines):
        if not x.startswith("SCENERY_PACK"):
            continue
        name = _name(x)
        if place == "top" or (_MESH.search(name) and "overlay" not in name.lower() and "airports" not in name.lower()):
            at = i
            break
    lines[at:at] = want
    write(root, lines)
    return True


def switch(root: Path, pack: Path, on: bool, place: str = "ortho") -> bool:
    """Eintrag ein- oder ausschalten; ein fehlender kommt an den Platz place (wie bei register). Liefert, ob sich etwas geändert hat."""
    lines = read(root)
    names = {entry(root, pack), f"SCENERY_PACK {pack}/"}
    names |= {f"SCENERY_PACK {str(pack).replace(chr(92), '/')}/"}
    offs = {x.replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1) for x in names}
    for i, x in enumerate(lines):
        if x.strip() in names:
            if on:
                return False
            lines[i] = x.strip().replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1)
            break
        if x.strip() in offs:
            if not on:
                return False
            lines[i] = x.strip().replace("SCENERY_PACK_DISABLED ", "SCENERY_PACK ", 1)
            break
    else:
        if on:
            return register(root, [pack], place)
        register(root, [pack], place)
        return switch(root, pack, False, place)
    write(root, lines)
    return True


def listed(root: Path, pack: Path) -> bool:
    on = {entry(root, pack), f"SCENERY_PACK {pack}/"}
    return disabled(root, pack) or any(x.strip() in on for x in read(root))


def disabled(root: Path, pack: Path) -> bool:
    off = {x.replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1) for x in (entry(root, pack), f"SCENERY_PACK {pack}/")}
    return any(x.strip() in off for x in read(root))


def unregister(root: Path, packs: list[Path]) -> bool:
    lines = read(root)
    gone = {w for p in packs for w in (entry(root, p), f"SCENERY_PACK {p}/")}
    gone |= {x.replace("SCENERY_PACK ", "SCENERY_PACK_DISABLED ", 1) for x in gone}
    left = [x for x in lines if x.strip() not in gone]
    if len(left) == len(lines):
        return False
    write(root, left)
    return True


# ------------------------------------------------------------------ Eine Bearbeitung einsetzen und zurücknehmen

def _keys(lines: list[str]) -> list[tuple[str, int]]:
    """Kennung je Zeile, unabhängig von ein oder aus. Doppelte und fremde Zeilen werden durchgezählt."""
    seen: dict[str, int] = {}
    out = []
    for x in lines:
        m = _WORD.match(x.strip())
        k = "pack|" + os.path.normcase(m[2].replace("\\", "/").rstrip("/")).lower() if m else "zeile|" + x.strip()
        seen[k] = seen.get(k, 0) + 1
        out.append((k, seen[k]))
    return out


def _still(a: list, b: list) -> set:
    """Kennungen, die in beiden Listen in derselben Folge stehen (längste gemeinsame Folge)."""
    from difflib import SequenceMatcher
    m = SequenceMatcher(None, a, b, autojunk=False)
    return {k for i, _, n in m.get_matching_blocks() for k in a[i:i + n]}


def touched(old: list[str], new: list[str]) -> list[str]:
    """Kennungen der Zeilen, die eine Bearbeitung schaltet, ergänzt, entfernt oder verschiebt."""
    ko, kn = _keys(old), _keys(new)
    was, will, calm = dict(zip(ko, old)), dict(zip(kn, new)), _still(ko, kn)
    return sorted({f"{k[0]}#{k[1]}" for k in {*ko, *kn} if k not in calm or was[k] != will[k]})


def patch(now: list[str], old: list[str], new: list[str]) -> list[str]:
    """Den Unterschied von old nach new auf now anwenden. Zeilen, die inzwischen jemand anderes geändert hat, bleiben.

    Mit vertauschten Listen nimmt das eine Bearbeitung zurück."""
    if now == old:
        return list(new)
    ko, kn, kc = _keys(old), _keys(new), _keys(now)
    was, will, line = dict(zip(ko, old)), dict(zip(kn, new)), dict(zip(kc, now))
    calm = _still(ko, kn)
    order = list(kc)
    for k in kn:
        if k in was and k in line and line[k].strip() == was[k].strip() and will[k] != was[k]:
            line[k] = will[k]                               # ein- oder ausgeschaltet
    for k in ko:
        if k not in will and k in line and line[k].strip() == was[k].strip():
            order.remove(k)                                 # entfernt
    for i, k in enumerate(kn):
        if k in calm or (k in was and k not in line):       # nicht verschoben, oder inzwischen von jemand anderem entfernt
            continue
        if k in order:
            order.remove(k)
        line.setdefault(k, will[k])
        at = next((order.index(p) + 1 for p in reversed(kn[:i]) if p in order), 0)
        order.insert(at, k)
    return [line[k] for k in order]


# ------------------------------------------------------------------ Szenerie-Check

TITLES = ("Airports und Landmarken", "Globale Airports", "Bibliotheken", "Szenerie über dem Gelände", "Overlays", "Orthos und Gelände")


def _folder(root: Path, path: str) -> Path:
    if "\\" in path or ":" in path[:3]:
        return Path(path.rstrip("/\\"))
    p = Path(path.rstrip("/"))
    return p if p.is_absolute() else Path(root) / p


def _tiles(folder: Path) -> list[Path]:
    try:
        return sorted((folder / "Earth nav data").glob("*/*.dsf"))
    except OSError:
        return []


def classify(folder: Path) -> tuple[int, set[str]]:
    """(Rang in der Reihenfolge, Geländekacheln). Ränge wie TITLES."""
    from .dsfread import DsfError
    from .ortho_plan import dsf_properties
    name = folder.name.lower()
    dsfs = _tiles(folder)
    if name.startswith("b_airportbuilder_landmarken"):
        return 0, set()
    if (folder / "Earth nav data" / "apt.dat").is_file():
        return 0, set()
    if not dsfs:
        return (2, set()) if (folder / "library.txt").is_file() else (3, set())
    mesh = False
    for f in dsfs[:2]:                      # ein Paket ist entweder Gelände oder Overlay
        try:
            mesh = mesh or dsf_properties(f).get("sim/overlay", "").strip() != "1"
        except (OSError, DsfError, ValueError):
            pass
    if mesh:
        return 5, {f.stem for f in dsfs}
    return (4 if "overlay" in name and re.match(r"[yz]", name) else 3), set()


def check(root: Path) -> dict:
    """Reihenfolge, doppelte, fehlende und nicht eingetragene Pakete finden. Ändert nichts."""
    lines = read(root)
    head = [x for x in lines if not _WORD.match(x.strip())]
    problems: list[dict] = []
    seen: dict[str, int] = {}
    rows = []                               # (Zeile, Rang, Name, aktiv)
    twice: list[tuple[str, tuple]] = []     # (Zeile davor, doppelter Eintrag)
    ground: dict[str, str] = {}
    hidden: dict[str, list[str]] = {}
    for x in lines:
        m = _WORD.match(x.strip())
        if not m:
            continue
        word, path = m.groups()
        active = word == "SCENERY_PACK"
        if path.startswith("*"):
            rows.append((x.strip(), 1, path, active))
            continue
        key = os.path.normcase(path.replace("\\", "/").rstrip("/")).lower()
        folder = _folder(root, path)
        if key in seen:
            problems.append({"kind": "doppelt", "pack": folder.name, "text": "steht mehrfach in der Liste", "fix": "Der zweite Eintrag wird entfernt."})
            twice.append((rows[-1][0], (x.strip(), -1, folder.name, active)))
            continue
        seen[key] = 1
        if not folder.is_dir():
            away = not folder.parent.is_dir()       # auch der Ordner darüber fehlt: vielleicht ist nur das Laufwerk nicht angeschlossen
            problems.append({"kind": "fehlt", "pack": _name(x), "text": f"Ordner nicht gefunden: {path}", "away": away,
                             "fix": "Vielleicht ist nur das Laufwerk nicht angeschlossen. Mit Haken wird der Eintrag entfernt." if away
                             else "Der Eintrag wird entfernt."})
            rows.append((x.strip(), -1, folder.name, active))
            continue
        rank, tiles = classify(folder)
        if active:
            for t in tiles:
                if t in ground:
                    hidden.setdefault(folder.name, []).append(t)
                else:
                    ground[t] = folder.name
        rows.append((x.strip(), rank, folder.name, active))
    for name, tiles in hidden.items():
        by = sorted({ground[t] for t in tiles})
        problems.append({"kind": "verdeckt", "pack": name, "fix": "",
                         "text": f"{len(tiles)} Geländekachel{'n' if len(tiles) != 1 else ''} ({', '.join(sorted(tiles)[:4])}{' …' if len(tiles) > 4 else ''}) "
                                 f"{'werden' if len(tiles) != 1 else 'wird'} von {', '.join(by)} verdeckt. X-Plane zeigt je Kachel nur das oberste Gelände."})
    try:
        new = [d for d in sorted((Path(root) / "Custom Scenery").iterdir()) if d.is_dir() and (d / "Earth nav data").is_dir()
               and os.path.normcase(d.relative_to(root).as_posix()).lower() not in seen and d.name.lower() != "global airports"]
    except OSError:
        new = []
    problems += _misplaced(rows)            # Bibliotheken dürfen überall stehen, fehlende Ordner bleiben an ihrem Platz
    for d in new:
        problems.append({"kind": "neu", "pack": d.name, "text": "liegt in Custom Scenery, steht aber noch nicht in der Liste",
                         "fix": "Der Eintrag wird an der passenden Stelle ergänzt."})
        rows.append((entry(root, d), classify(d)[0], d.name, True))
    return {"problems": problems, "rows": rows, "head": head, "twice": twice}


def _misplaced(rows: list[tuple]) -> list[dict]:
    """Kleinste Menge an Paketen, die verschoben werden muss (alles außer der längsten schon richtigen Folge)."""
    seq = [(i, r[1]) for i, r in enumerate(rows) if r[1] not in (-1, 2)]
    best: list[int] = []
    tails: list[list[int]] = []
    for i, rank in seq:
        k = next((n for n, t in enumerate(tails) if rows[t[-1]][1] > rank), len(tails))
        line = (tails[k - 1] if k else []) + [i]
        tails[k:k + 1] = [line]
        best = max(best, line, key=len)
    keep, out = set(best), []
    for i, rank in seq:
        if i in keep or rows[i][2].startswith("*"):
            continue
        out.append({"kind": "reihenfolge", "pack": rows[i][2], "rank": rank,
                    "text": f"steht an der falschen Stelle, gehört zu „{TITLES[rank]}“",
                    "fix": "Das Paket wird an die passende Stelle verschoben."})
    if not out and [r for _, r in seq] != sorted(r for _, r in seq):    # nur der Eintrag der globalen Airports sitzt falsch
        out.append({"kind": "reihenfolge", "pack": "*GLOBAL_AIRPORTS*", "rank": 1, "text": "steht an der falschen Stelle",
                    "fix": "Der Eintrag wird hinter die eigenen Airports verschoben."})
    return out


def repair(root: Path, skip: set[str]) -> list[str]:
    """Vorgeschlagene Korrekturen schreiben. skip: "Art|Paket", das unverändert bleiben soll. Liefert die neue Reihenfolge."""
    lines, names = _repaired(root, check(root), skip)
    write(root, lines)
    return names


def tidied(root: Path) -> tuple[list[str], list[str], str]:
    """(Zeilen vorher, aufgeräumt, was dabei geschieht). Ordner auf einem vielleicht nur nicht angeschlossenen Laufwerk bleiben stehen."""
    before, d = read(root), check(root)
    skip = {f"{p['kind']}|{p['pack']}" for p in d["problems"] if p.get("away")}
    todo = [p["kind"] for p in d["problems"] if p["fix"] and f"{p['kind']}|{p['pack']}" not in skip]
    if not todo or not any(_WORD.match(x.strip()) for x in before):
        return before, before, ""
    parts = [(todo.count("reihenfolge"), "verschoben"), (todo.count("doppelt"), "doppelt, entfernt"),
             (todo.count("fehlt"), "ohne Ordner, entfernt"), (todo.count("neu"), "ergänzt")]
    return before, _repaired(root, d, skip)[0], "; ".join(f"{n} {w}" for n, w in parts if n)


def _repaired(root: Path, d: dict, skip: set[str]) -> tuple[list[str], list[str]]:
    todo = {(p["kind"], p["pack"]) for p in d["problems"] if p["fix"] and f"{p['kind']}|{p['pack']}" not in skip}
    rows = [r for r in d["rows"] if ("fehlt", r[2]) not in todo]
    listed = {x.strip() for x in read(root)}
    rows = [r for r in rows if r[0] in listed or ("neu", r[2]) in todo]
    moved = [r for r in rows if ("reihenfolge", r[2]) in todo or (r[0] not in listed)]
    fixed = [r for r in rows if r not in moved]
    for r in moved:
        at = next((i for i, f in enumerate(fixed) if f[1] not in (-1, 2) and f[1] > r[1]), len(fixed))
        fixed.insert(at, r)
    for before, r in reversed(d["twice"]):              # ohne Haken bleibt auch der zweite Eintrag, wo er stand
        if ("doppelt", r[2]) not in todo:
            fixed.insert(next((i + 1 for i, f in enumerate(fixed) if f[0] == before), len(fixed)), r)
    head = list(d["head"])
    while head and not head[-1].strip():
        head.pop()
    return (head or EMPTY.splitlines()[:3]) + [""] + [r[0] for r in fixed], [r[2] for r in fixed]
