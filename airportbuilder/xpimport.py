"""Fertige X-Plane-Szenerien (Ordner oder ZIP) in die eigene Bibliothek und in das Airport-Projekt übernehmen.

Gelesen werden die Overlay-DSF des Pakets und die Modelle daraus. Eigene Modelle des Pakets landen samt Texturen
in der Bibliothek, Library-Objekte als Verweis. Die Quelle bleibt unverändert."""

from __future__ import annotations

import base64
import hashlib
import math
import shutil
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from . import userlib
from .base import BaseItem, _describe, _pretty, _rect, Assets, dims_text
from .dsfread import DsfError, DsfItem, read_dsf
from .geo import centroid, oriented_dims, to_local
from .imports import replacement_category
from .library_api import Model, _copy_into, _new_item, building_from_item, ui_item
from .models import is_object
from .project import Project
from .replace import covered

if TYPE_CHECKING:
    from .server import AppState

NAV = "earth nav data"
KEEP = {".obj", ".fac", ".agp", ".png", ".dds", ".jpg", ".jpeg", ".bmp", ".dsf", ".txt"}
MAX_FILES, MAX_BYTES, MAX_UPLOAD = 40_000, 6_000_000_000, 400_000_000
NEAR_M = 8000.0                 # weiter vom Airport weg: nicht vorausgewählt
MAX_PLACED = 3000


# ------------------------------------------------------------------ Quelle öffnen

def _unzip(path: Path, cache: Path, everything: bool = False) -> Path:
    """ZIP in den Zwischenspeicher entpacken: nur Szeneriedateien (everything: alle), keine Pfade nach außen."""
    st = path.stat()
    out = cache / "szenerie" / hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}{'|alles' if everything else ''}".encode()).hexdigest()[:16]
    if (out / ".fertig").is_file():
        return out
    shutil.rmtree(out, ignore_errors=True)
    try:
        with zipfile.ZipFile(path) as z:
            infos = []
            for i in z.infolist():
                parts = PurePosixPath(i.filename.replace("\\", "/")).parts
                if i.is_dir() or not parts or (not everything and PurePosixPath(parts[-1]).suffix.lower() not in KEEP):
                    continue
                if parts[0].startswith("/") or any(p == ".." or ":" in p for p in parts):
                    raise ValueError("Die ZIP-Datei enthält unzulässige Pfade.")
                infos.append((i, parts))
            if len(infos) > MAX_FILES or sum(i.file_size for i, _ in infos) > MAX_BYTES:
                raise ValueError("Die ZIP-Datei ist zu groß. Bitte entpacken und den Ordner angeben.")
            for i, parts in infos:
                p = out.joinpath(*parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(p, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as ex:
        shutil.rmtree(out, ignore_errors=True)
        raise ValueError("Die ZIP-Datei lässt sich nicht entpacken.") from ex
    except ValueError:
        shutil.rmtree(out, ignore_errors=True)
        raise
    out.mkdir(parents=True, exist_ok=True)
    (out / ".fertig").write_text("", encoding="utf-8")
    return out


def open_source(source: str, cache: Path, everything: bool = False) -> Path:
    """everything: alle Dateien eines ZIP entpacken, zum Weitergeben des ganzen Pakets (sonst nur, was der Import liest)."""
    p = Path(source.strip().strip('"'))
    if p.is_file() and p.suffix.lower() == ".zip":
        return _unzip(p, cache, everything)
    if p.is_dir():
        return p
    raise ValueError("Pfad nicht gefunden: " + str(p))


def find_packs(folder: Path, depth: int = 3) -> list[Path]:
    """Ordner mit „Earth nav data“: das Paket selbst, ein übergeordneter Ordner oder das Paket von innen gewählt."""
    if folder.name.lower() == NAV:
        return [folder.parent]
    out, level = [], [folder]
    for _ in range(depth + 1):
        nxt = []
        for d in level:
            try:
                subs = [s for s in d.iterdir() if s.is_dir() and not s.is_symlink()]
            except OSError:
                continue
            if any(s.name.lower() == NAV for s in subs):
                out.append(d)
            else:
                nxt += subs
        level = nxt[:400]
    return sorted(out)[:20]


# ------------------------------------------------------------------ Inhalt lesen

class Group:
    """Ein Modell mit allen Stellen, an denen es steht."""

    def __init__(self, pack: Path, first: BaseItem, real: Path | None, local: bool) -> None:
        self.pack, self.first, self.real, self.local, self.items = pack, first, real, local, [first]
        self.key = hashlib.sha1(f"{pack.name}|{first.item.path}|{first.item.param if first.item.kind == 'poly' else ''}"
                                f"{'' if is_object(first.item.path) else first.key}".encode()).hexdigest()[:12]


def read_pack(st: "AppState", pack: Path) -> tuple[list[Group], list[str]]:
    lib = st.library()
    assets, groups, notes = Assets(st.root, lib, pack), {}, []
    nav = next(d for d in pack.iterdir() if d.name.lower() == NAV)
    files = sorted(p for p in nav.rglob("*") if p.suffix.lower() == ".dsf" and p.is_file())
    skipped = mesh = heights = 0
    top = pack.resolve()
    for f in files[:200]:
        try:
            dsf = read_dsf(f)
        except (OSError, DsfError) as ex:
            notes.append(f"{f.name} ist nicht lesbar: {ex}")
            continue
        if not dsf.overlay:
            mesh += 1
            continue
        for n, it in enumerate(dsf.items):
            b = BaseItem(f"{f.name}:{n}", it, (0, 0))
            if not b.visible:
                skipped += 1
                continue
            real = assets.resolve(it.path)
            local = real is not None and real.resolve().is_relative_to(top)
            try:
                _describe(b, assets)
            except Exception:  # noqa: BLE001 – ein unlesbares Modell darf nicht alles aufhalten
                b.ring = []
            if it.path.lower().endswith(".fac") and not b.building:
                skipped += 1                                # Zäune und Mauern: keine Gebäude
                continue
            heights += it.elevation is not None
            g = Group(pack, b, real, local)
            if g.key in groups:
                groups[g.key].items.append(b)
            else:
                groups[g.key] = g
    if not files:
        notes.append("Das Paket enthält keine DSF-Datei mit Gebäuden.")
    if mesh:
        notes.append("Geländedaten (Mesh) werden nicht übernommen.")
    if skipped:
        notes.append(f"{skipped} Zäune, Linien, Wälder oder Bodenflächen werden nicht übernommen.")
    if heights:
        notes.append(f"{heights} Objekte haben eine feste Höhe. Sie stehen nach dem Import auf dem Boden.")
    return list(groups.values()), notes


def loose_models(st: "AppState", folder: Path) -> list[Group]:
    """Ordner ohne „Earth nav data“: einzelne OBJ-Dateien, nur für die Bibliothek."""
    assets, out = Assets(st.root, st.library(), folder), []
    for p in sorted(folder.rglob("*.obj"))[:300]:
        b = BaseItem(p.name, DsfItem("obj", p.relative_to(folder).as_posix(), 7.0, 51.0), (0, 0))
        try:
            _describe(b, assets)
        except Exception:  # noqa: BLE001
            continue
        if b.ring:
            out.append(Group(folder, b, p, True))
    return out


def _load(st: "AppState", source: str) -> tuple[Path, list[Path], list[Group], list[str]]:
    folder = open_source(source, st.cache_dir)
    packs, groups, notes = find_packs(folder), [], []
    for p in packs:
        g, n = read_pack(st, p)
        groups += g
        notes += n
    if not packs:
        groups = loose_models(st, folder)
    return folder, packs, groups, notes


def _distance(st: "AppState", icao: str, b: BaseItem) -> float:
    lat, lon = st.airport(icao).reference_point()
    (x, y), = to_local([(b.item.lon, b.item.lat)], (lon, lat))
    return math.hypot(x, y)


# ------------------------------------------------------------------ API

def api_xp_upload(st: "AppState", body: dict) -> dict:
    """ZIP aus dem Browser in den Zwischenspeicher legen."""
    data = base64.b64decode(str(body.get("data") or "").split(",")[-1])
    if len(data) > MAX_UPLOAD:
        raise ValueError("Die ZIP-Datei ist größer als 400 MB. Bitte entpacken und den Ordnerpfad angeben.")
    folder = st.cache_dir / "szenerie"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{hashlib.sha1(data).hexdigest()[:16]}.zip"
    if not p.is_file():
        p.write_bytes(data)
    return {"path": str(p)}


def api_xp_scan(st: "AppState", body: dict) -> dict:
    """Was steckt in der Szenerie? xplane = False: kein X-Plane-Paket (dann versucht die Oberfläche den MSFS-Import)."""
    icao = str(body["icao"])
    folder, packs, groups, notes = _load(st, str(body.get("source") or ""))
    msfs = not packs and any((d / "layout.json").is_file() or (d / "manifest.json").is_file()
                             for d in [folder, *[s for s in folder.iterdir() if s.is_dir()]])
    if msfs or not (packs or groups):
        return {"xplane": False}
    rows = []
    for g in groups:
        dist = min(_distance(st, icao, b) for b in g.items) if packs else 0.0
        ok = g.real is not None
        ring = g.first.ring
        rows.append({"key": g.key, "name": g.first.name, "path": g.first.item.path, "count": len(g.items) if packs else 0,
                     "size": dims_text(ring, g.first.height) if len(ring) >= 3 else "", "local": g.local,
                     "building": g.first.building, "missing": not ok, "far": round(dist / 1000, 1) if dist > NEAR_M else 0,
                     "tick": ok and dist <= NEAR_M and (g.local or g.first.building)})
    rows.sort(key=lambda r: (not r["tick"], not r["building"], not r["local"], r["name"]))
    try:
        installed = folder.resolve().is_relative_to((st.root / "Custom Scenery").resolve())
    except OSError:
        installed = False
    return {"xplane": True, "title": ", ".join(p.name for p in packs) if packs and folder.name != ".fertig" else folder.name,
            "groups": rows, "notes": notes, "placed": bool(packs), "installed": installed}


def _digest(g: Group) -> str:
    """Kennung des Modells, damit ein zweiter Import denselben Eintrag verwendet."""
    raw = g.real.read_bytes() if g.local else g.first.item.path.encode()
    extra = "" if is_object(g.first.item.path) else f"{g.first.item.param}|{g.first.item.windings}"
    return hashlib.sha1(raw + f"|{g.pack.name}|{g.first.item.path}|{extra}".encode()).hexdigest()[:20]


def _model(g: Group, origin: str) -> Model:
    b = g.first
    path = b.item.path.replace("\\", "/")
    ring = b.ring if len(b.ring) >= 3 else _rect((b.item.lon, b.item.lat), b.item.heading, -1, 1, -1, 1)
    cat = replacement_category({"name": path, "ring": ring, "height_m": b.height})[0]
    obj = is_object(path)
    return Model(b.name or _pretty(path), cat, "", round(max(1.0, b.height), 1), path, [list(p) for p in ring],
                 b.item.heading if obj else oriented_dims(ring)[2], [], (b.item.lon, b.item.lat) if obj else None,
                 [g.real], g.local, origin)


def api_xp_import(st: "AppState", body: dict) -> dict:
    """Gewählte Modelle (keys) in die Bibliothek legen und auf Wunsch (place) an ihre Stellen setzen."""
    _, packs, groups, _ = _load(st, str(body.get("source") or ""))
    keys = set(body.get("keys") or [])
    groups = [g for g in groups if g.key in keys and g.real is not None]
    if not groups:
        raise ValueError("Es ist nichts zum Importieren ausgewählt.")
    place = bool(body.get("place")) and bool(packs)
    if place and sum(len(g.items) for g in groups) > MAX_PLACED:
        raise ValueError(f"Das sind mehr als {MAX_PLACED} Objekte. Bitte weniger auswählen.")
    project = body["project"]
    icao = Project.from_json(project).icao
    known = {i.get("source"): i for i in userlib.items() if i.get("source")}
    there = [(b.get("obj") or b.get("facade"), centroid([tuple(p) for p in b["ring"]])) for b in project["buildings"]
             if len(b["ring"]) >= 3 and not b.get("excluded")]
    items, new_items, buildings, exclude, double = [], 0, [], [], 0
    stamp = time.time_ns()
    for g in groups:
        m, source = _model(g, f"X-Plane-Szenerie {g.pack.name}"), _digest(g)
        it = known.get(source)
        if it is None:
            it = {**_new_item(m, None), "source": source}
            if packs and len(g.items) == 1:                 # steht nur einmal: gehört genau dorthin
                at = centroid([tuple(p) for p in m.ring])
                it["site"] = {"icao": icao, "lon": at[0], "lat": at[1], "heading": m.heading}
            it = _copy_into(it, m) if g.local else userlib.commit(it, None)
            new_items += 1
        items.append(ui_item(it))
        for b in g.items if place else ():
            ring = b.ring if len(b.ring) >= 3 else _rect((b.item.lon, b.item.lat), b.item.heading, -1, 1, -1, 1)
            at = centroid([tuple(p) for p in ring])
            head = b.item.heading if is_object(b.item.path) else m.heading
            new = building_from_item(it, *at, head)
            ref = new.get("obj") or new.get("facade")
            if any(r == ref and max(abs(v) for v in to_local([c], at)[0]) < .5 for r, c in there):
                double += 1
                continue
            new["id"] = f"manual:{stamp + len(buildings)}"
            if b.building:
                gone = [i for i in covered(project, new) if i not in exclude]
                exclude += gone
                new["instead"] = ["building:" + i for i in gone]
            buildings.append(new)
    userlib.register(st.library())
    return {"items": items, "new_items": new_items, "buildings": buildings, "exclude": exclude, "double": double}


ROUTES = {"/api/xp_upload": api_xp_upload, "/api/xp_scan": api_xp_scan, "/api/xp_import": api_xp_import}
