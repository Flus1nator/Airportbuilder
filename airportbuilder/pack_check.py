"""Deepdive: Pakete nach wählbaren Regeln prüfen und Funde reparieren.

Geprüft werden fehlende und beschädigte Dateien, doppelte Objekte im Paket und Objekte anderer Pakete an derselben Stelle.
Eine Reparatur wird wie jede Bearbeitung erst als Änderung vorbereitet."""

from __future__ import annotations

import math
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from . import changes, landmark_pack, links, pack_groups, pack_items, scenery_ini, userlib, work
from .base import Assets, _find_file
from .dsf import tile_name
from .geo import distance_m
from .pack_items import PackInfo, PackItem

if TYPE_CHECKING:
    from .server import AppState

RULES = ("doppelt", "defekt", "texturen", "mehrfach", "kollision", "orthos")
SAME_M = 5.0                    # gleiches Modell, näher beieinander: dasselbe Bauwerk
NEAR_M = 80.0                   # weiter auseinander stoßen auch große Gebäude nicht zusammen
BIG_DSF = 40_000_000            # Autogen für ganz Europa: Vergleich dauert zu lange
CELL = 1e-3
_FREE = {"Bäume und Pflanzen", "Lampen und Masten", "Fahrzeuge und Schiffe", "Zäune und Mauern"}      # dürfen neben und in anderem stehen
_IMAGE = (b"\x89PNG", b"DDS ", b"BM", b"\xff\xd8")


# ------------------------------------------------------------------ Dateien

def _texture(f: Path, name: str) -> Path | None:
    t = f.parent / name
    return next((p for p in (t, t.with_suffix(".dds"), t.with_suffix(".png")) if p.is_file()), None) or _find_file(f.parent, name)


def _textures(f: Path) -> list[str]:
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    return [t[1].strip().replace("\\", "/") for t in (x.split(None, 1) for x in lines) if len(t) == 2 and t[0] in ("TEXTURE", "TEXTURE_LIT")]


def _broken(f: Path) -> bool:
    """Kein lesbarer Kopf: abgebrochener Download oder falsche Datei."""
    with open(f, "rb") as h:
        words = h.read(400).split()
    kind = {".obj": b"OBJ", ".fac": b"FACADE", ".agp": b"AG_POINT"}.get(f.suffix.lower())
    return kind is not None and kind not in words[:4]


def state_of(assets: Assets, path: str) -> tuple[str, str]:
    """(Regel, Befund) oder zwei leere Texte."""
    f = assets.resolve(path)
    if f is None:
        return "defekt", "Modell fehlt"
    try:
        if _broken(f):
            return "defekt", "Modell defekt"
        for name in _textures(f):
            t = _texture(f, name)
            if t is None:
                return "texturen", "Textur fehlt"
            with open(t, "rb") as h:
                if not h.read(4).startswith(_IMAGE):
                    return "texturen", "Textur defekt"
    except OSError:
        return "defekt", "Modell nicht lesbar"
    return "", ""


def _models(e: dict) -> list[str]:
    """Modelle einer eigenen Landmarke. Berechnete Körper (ohne item und raw) entstehen beim Bauen und fehlen nie."""
    if e.get("raw"):
        return [r["path"] for r in e["raw"]]
    try:
        return [userlib.load_item(e["item"])["obj"]] if e.get("item") else []
    except ValueError:
        return ["(fehlt)"]


# ------------------------------------------------------------------ Gleiche Stelle

@dataclass
class _Spot:
    info: PackInfo
    item: PackItem
    lon: float
    lat: float


class _Places:
    """Mitte und Halbmesser der Objekte mehrerer Pakete. Modelle werden erst gemessen, wenn zwei Objekte nahe beieinander stehen."""

    def __init__(self, st: "AppState", own: dict[str, dict]) -> None:
        self.st, self.own, self.assets, self.radii = st, own, {}, {}

    def ring(self, info: PackInfo, i: PackItem) -> list[tuple[float, float]]:
        if info.own:
            return [tuple(q[:2]) for z in self.own[i.key].get("zones") or [] if isinstance(z, (list, tuple)) for q in z if isinstance(q, (list, tuple)) and len(q) >= 2]
        w = pack_items.placement(info, i.key).windings
        return [(q[0], q[1]) for q in w[0]] if w else []

    def radius(self, info: PackInfo, i: PackItem) -> float:
        if i.path.lower().endswith(".fac") or info.own:
            ring = self.ring(info, i)
            if len(ring) > 2:
                return max(distance_m((i.lon, i.lat), q) for q in ring) / 2
            return 8.0
        k = (str(info.folder), i.path)
        if k not in self.radii:
            a = self.assets.setdefault(k[0], Assets(self.st.root, self.st.library(), info.folder))
            f = a.resolve(i.path)
            d = a.obj_dims(f) if f and f.suffix.lower() == ".obj" else None
            self.radii[k] = (d[1] - d[0] + d[3] - d[2]) / 4 if d else 0.0
        return self.radii[k]


def _cell(i: PackItem) -> tuple[int, int]:
    return math.floor(i.lat / CELL), math.floor(i.lon / CELL)


def _grid(items: list[PackItem]) -> dict[tuple[int, int], list[PackItem]]:
    out: dict[tuple[int, int], list[PackItem]] = defaultdict(list)
    for i in items:
        out[_cell(i)].append(i)
    return out


def _around(grid: dict, i: PackItem) -> Iterator[PackItem]:
    y, x = _cell(i)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            yield from grid.get((y + dy, x + dx), ())


def _zones(info: PackInfo, names: set[str]) -> dict[str, list[tuple[float, ...]]]:
    """Ausschlusszonen des Pakets: {"obj" oder "fac": [(West, Süd, Ost, Nord)]}. Darunter liegende Pakete zeigen dort nichts."""
    out: dict[str, list[tuple[float, ...]]] = {"obj": [], "fac": []}
    for f in pack_items.dsf_files(info.folder).values():
        if f.name not in names or f.stat().st_size > BIG_DSF:
            continue
        for k, v in pack_items.parse(f.read_bytes(), f.name).properties:
            kind = k.removeprefix("sim/exclude_")
            box = v.replace("/", " ").split()
            if kind in out and len(box) == 4:
                out[kind].append(tuple(map(float, box)))
    return out


def _hidden_by(zones: dict, i: PackItem) -> bool:
    kind = "fac" if i.path.lower().endswith(".fac") else "obj"
    return any(w <= i.lon <= e and s <= i.lat <= n for w, s, e, n in zones[kind])


def _others(st: "AppState", info: PackInfo, names: set[str], notes: list[str]) -> list[tuple[PackInfo, bool]]:
    """Andere eingeschaltete Pakete mit Objekten in diesen Kacheln: [(Paket, steht es weiter oben?)]"""
    from .packtools_api import _rows, _type
    out, above, skipped = [], True, []
    for r in _rows(st.root):
        if r["fixed"] or r["missing"]:
            continue
        folder = Path(r["folder"])
        if links.same(folder, info.folder):
            above = False
            continue
        kind = _type(r, st.root)
        if not r["on"] or kind not in ("set", "overlay", "airport"):
            continue
        files = [f for f in pack_items.dsf_files(folder).values() if f.name in names]
        if not files and kind != "set":
            continue
        if kind != "set" and any(f.stat().st_size > BIG_DSF for f in files):
            skipped.append(r["name"])
            continue
        try:
            out.append((pack_items.read(folder, st, only=names), above))
        except (OSError, ValueError) as ex:
            if isinstance(ex, work.Cancelled):
                raise
            skipped.append(r["name"])
    if skipped:
        notes.append("Nicht verglichen, weil zu groß oder nicht lesbar: " + ", ".join(skipped))
    return out


def _across(st: "AppState", info: PackInfo, rules: set[str], own: dict, found: dict, pairs: dict, notes: list[str]) -> None:
    """Dasselbe Bauwerk oder ein anderes an derselben Stelle in anderen Paketen."""
    names = {tile_name(i.tile) + ".dsf" for i in info.items if i.on}
    grid = _grid([i for i in info.items if i.on])
    cells = {(y + dy, x + dx) for y, x in grid for dy in (-1, 0, 1) for dx in (-1, 0, 1)}
    places, mine = _Places(st, own or landmark_pack.current(st.root)), _zones(info, names)
    for other, above in _others(st, info, names, notes):
        theirs = _zones(other, names)
        for n, b in enumerate(other.items):
            if not n & 0xFFF:
                work.step(other.title)
            if not b.on or _cell(b) not in cells or (not above and _hidden_by(mine, b)):
                continue
            for a in _around(grid, b):
                if a.key in pairs or (d := distance_m((a.lon, a.lat), (b.lon, b.lat))) > NEAR_M or (above and _hidden_by(theirs, a)):
                    continue
                same = d < SAME_M and (a.name.strip().lower() == b.name.strip().lower() or Path(a.path).name.lower() == Path(b.path).name.lower())
                if same and "mehrfach" in rules:
                    label = "in mehreren Paketen"
                elif same or "kollision" not in rules or {pack_groups.kind_of(a.path, a.name), pack_groups.kind_of(b.path, b.name)} & _FREE:
                    continue
                else:
                    ra, rb = places.radius(info, a), places.radius(other, b)
                    if min(ra, rb) < 3 or d > .7 * (ra + rb):
                        continue
                    label = "Kollision"
                found.setdefault(a.key, label)
                pairs[a.key] = {"source": str(other.folder), "title": other.title, "key": b.key, "name": b.name, "own": other.own, "lat": b.lat, "lon": b.lon,
                                "heading": b.heading, "label": label, "m": round(d, 1)}


def api_check(st: "AppState", body: dict) -> dict:
    """{source, rules, area}: Ändert nichts. Liefert {items: {Schlüssel: Befund}, pairs: {Schlüssel: Gegenstück}, notes, fix}."""
    from .packtools_api import _open
    rules = set(RULES) if body.get("rules") is None else {str(r) for r in body["rules"]} & set(RULES)
    if not rules:
        raise ValueError("Bitte mindestens eine Prüfregel ankreuzen.")
    info = _open(st, str(body.get("source") or ""), area=pack_items.area_of(body.get("area")))
    found: dict[str, str] = {}
    pairs: dict[str, dict] = {}
    notes: list[str] = []
    own = landmark_pack.current(st.root) if info.own else {}
    if rules & {"defekt", "texturen"}:
        files: dict[str, tuple[str, str]] = {}
        assets = Assets(st.root, st.library(), info.folder)
        for i in info.items:
            for path in _models(own[i.key]) if info.own else [i.path]:
                if path not in files:
                    work.step("Modelle")
                    files[path] = state_of(assets, path)
                if files[path][0] in rules:
                    found.setdefault(i.key, files[path][1])
    if "doppelt" in rules:
        grid = _grid(info.items)
        for a in info.items:
            twin = next((b for b in _around(grid, a) if b is not a and b.on and b.name == a.name and distance_m((a.lon, a.lat), (b.lon, b.lat)) < 1.0), None) if a.on else None
            if twin and a.key not in found:
                found[a.key] = "doppelt"
                pairs[a.key] = {"source": str(info.folder), "title": info.title, "key": twin.key, "name": twin.name, "own": info.own, "lat": twin.lat, "lon": twin.lon,
                                "heading": twin.heading, "label": "doppelt", "m": round(distance_m((a.lon, a.lat), (twin.lon, twin.lat)), 1)}
    if rules & {"mehrfach", "kollision"}:
        _across(st, info, rules, own, found, pairs, notes)
    hidden = under_mesh(st.root, info.folder) if "orthos" in rules else {}
    for i in info.items:
        if tile_name(i.tile) in hidden:
            found.setdefault(i.key, "unter Orthos")
    tiles = {tile_name(i.tile) for i in info.items}
    notes += [f"{tile}: „{by}“ steht in der scenery_packs.ini weiter oben und verdeckt dieses Paket." for tile, by in sorted(hidden.items()) if tile in tiles]
    return {"items": found, "pairs": pairs, "notes": notes}


def under_mesh(root: Path, pack: Path) -> dict[str, str]:
    """{Kachel: Geländepaket}, das vor diesem Paket geladen wird."""
    from .packtools_api import _rows
    out: dict[str, str] = {}
    for r in _rows(root):
        if r["fixed"] or r["missing"]:
            continue
        p = Path(r["folder"])
        if links.same(p, pack):
            return out
        if r["on"]:
            for t in scenery_ini.classify(p)[1]:
                out.setdefault(t, p.name)
    return {}                                   # steht nicht in der Liste: keine Aussage


# ------------------------------------------------------------------ Reparieren

def _missing_textures(st: "AppState", info: PackInfo, new: Path) -> tuple[int, int]:
    """Fehlende Texturen, die unter gleichem Namen woanders im Paket liegen, an die richtige Stelle kopieren. (kopiert, nicht gefunden)"""
    assets, done, lost = Assets(st.root, st.library(), info.folder), 0, 0
    index: dict[str, Path] = {}
    for f in info.folder.rglob("*"):
        if f.suffix.lower() in (".png", ".dds") and pack_items.BACKUP not in f.parts and f.is_file():
            with open(f, "rb") as h:
                if h.read(4).startswith(_IMAGE):
                    index.setdefault(f.stem.lower(), f)
    for path in sorted({i.path for i in info.items}):
        f = pack_items.local_file(info.folder, path)
        if f is None or state_of(assets, path)[1] not in ("Textur fehlt", "Textur defekt"):
            continue
        for name in _textures(f):
            to = f.parent / name
            t = _texture(f, name)
            if t is not None:
                with open(t, "rb") as h:
                    if h.read(4).startswith(_IMAGE):
                        continue
                to = t
            have = index.get(Path(name).stem.lower())
            to = to.with_suffix(have.suffix) if have and t is None else to
            if have is None or ".." in name.split("/") or have.suffix.lower() != to.suffix.lower():
                lost += 1
                continue
            out = new / to.relative_to(info.folder)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(have, out)
            done += 1
    return done, lost


def api_repair(st: "AppState", body: dict) -> dict:
    """{source, textures, order, off, deleted}: ausgewählte Reparaturen als eine Änderung. order: Paket über die Orthos einordnen."""
    from .packtools_api import _add_edits, _busy, _foreign_edits, _open, _own_edits, _prepared, _rows, _switched
    _busy(st)
    st.log_lines.clear()
    info = _open(st, str(body.get("source") or ""))
    wish = {"on": [], "off": body.get("off") or [], "deleted": body.get("deleted") or []}

    def fill(c: changes.Change) -> list[str]:
        notes, parts, merges, own = [], [], [], None
        if wish["off"] or wish["deleted"]:
            if info.own:
                own = _own_edits(st, info, wish)
                parts.append(own[2])
            else:
                new, count = _foreign_edits(st, info, wish, c)
                merges += [(new, info.folder)] if new else []
                parts.append(count)
        if body.get("textures") and not info.own:
            pack_items.writable(info.folder)
            new = merges[0][0] if merges else c.folder / "pakete" / info.folder.name
            fresh = not new.exists()
            if fresh and (info.folder / pack_items.BACKUP).is_dir():        # sonst gälte der Stand der Bearbeitungen als gelöscht
                shutil.copytree(info.folder / pack_items.BACKUP, new / pack_items.BACKUP)
            done, lost = _missing_textures(st, info, new)
            if done:
                merges = merges or [(new, info.folder)]
                parts.append(f"{done} Texturen ergänzt")
            if lost:
                notes.append(f"{lost} Texturen liegen auch an keiner anderen Stelle im Paket. Dafür hilft nur eine neue Fassung vom Hersteller.")
        old = now = scenery_ini.read(st.root)
        if body.get("order"):
            rows = _rows(st.root)
            me = next((r for r in rows if r["folder"] and links.same(Path(r["folder"]), info.folder)), None)
            first = next((r for r in rows if r["folder"] and not r["missing"] and r["on"] and scenery_ini.classify(Path(r["folder"]))[1]), None)
            if me and first and rows.index(first) < rows.index(me):
                old, now = _switched(st.root, [], [], [{"key": me["key"], "before": first["key"]}])
                parts.append("über die Orthos gestellt")
        if not merges and old == now and not (own and own[1]):
            raise ValueError(" ".join(["Es gibt nichts zu reparieren.", *notes]))
        count = ", ".join(p for p in parts if p)
        if merges or old != now:
            changes.set_packs(c, old, now, merges, count=count)
        if own and own[1]:
            _add_edits(c, own[0], own[1], {i.key: i.name for i in info.items}, count)
        return notes
    return _prepared(st, f"{info.title} repariert", fill)


ROUTES = {"/api/packs_check": api_check, "/api/packs_repair": api_repair}
