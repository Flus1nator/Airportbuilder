"""Reiter „Tools“: Pakete schalten, ordnen und zusammenführen, dazu der Deepdive in ein einzelnes Paket.

Jede Bearbeitung wird erst als Änderung vorbereitet. X-Plane ändert sich beim Import, zurücknehmen lässt sie sich unter „Änderungen“."""

from __future__ import annotations

import math
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from . import changes, changes_api, custompack, landmark_groups, landmark_import, landmark_pack, landmarks, landmarks_api, links, pack_check, pack_collect, pack_edit, pack_groups, pack_items, scenery_ini, work
from .dsf import find_dsftool, tile_name, tile_of
from .geo import distance_m
from .ortho_plan import OVERLAY_PACK
from .pack_items import PackInfo, PackItem

if TYPE_CHECKING:
    from .server import AppState

SAME_M = 5.0                    # näher beieinander: dieselbe Stelle
MATCH_M = 250.0                 # so weit darf ein Objekt in einer neuen Fassung des Pakets verrückt sein
_ROW = re.compile(r"^(SCENERY_PACK|SCENERY_PACK_DISABLED)\s+(.+)$")


# ------------------------------------------------------------------ Liste der Pakete

def _rows(root: Path, lines: list[str] | None = None) -> list[dict]:
    """Oben Ordner, die noch nicht in der scenery_packs.ini stehen (dort trägt X-Plane sie ein), dann deren Einträge der Reihe nach."""
    out, seen = [], set()
    lines = scenery_ini.read(root) if lines is None else lines
    for n, x in enumerate(lines):
        m = _ROW.match(x.strip())
        if not m:
            continue
        path, star = m[2].strip(), m[2].startswith("*")
        folder = None if star else scenery_ini._folder(root, path)
        name = "Globale Airports" if star else folder.name
        out.append({"key": path, "name": name, "on": m[1] == "SCENERY_PACK", "folder": "" if star else str(folder), "at": n,
                    "missing": not star and not folder.is_dir(), "listed": True, "fixed": star})
        if folder:
            seen.add(str(folder).lower())
    try:
        new = [d for d in sorted((root / "Custom Scenery").iterdir()) if d.is_dir() and pack_items.nav(d) and str(d).lower() not in seen]
    except OSError:
        new = []
    fresh = []
    for d in new:
        if d.name.lower() != "global airports":
            fresh.append({"key": scenery_ini.entry(root, d).split(" ", 1)[1], "name": d.name, "on": True, "folder": str(d), "at": -1, "missing": False,
                          "listed": False, "fixed": False})
    return fresh + out


def _type(row: dict, root: Path) -> str:
    if row["fixed"]:
        return "airport"
    if row["missing"]:
        return "fehlt"
    p = Path(row["folder"])
    if p.name.lower() == landmarks.PACK.lower():
        return "set"
    if pack_items.LOCKED.match(p.name):
        return "mesh"
    try:
        return pack_items.kind(p)
    except OSError:
        return "leer"


def api_packs(st: "AppState", body: dict) -> dict:
    return {"packs": [{**r, "kind": _type(r, st.root)} for r in _rows(st.root)], "file": str(scenery_ini.ini_path(st.root))}


def _switched(root: Path, on: Iterable[str], off: Iterable[str], moves: Iterable[dict]) -> tuple[list[str], list[str]]:
    """(Zeilen vorher, Zeilen nachher). Alles, was nicht genannt ist, bleibt Zeichen für Zeichen."""
    before, moves = scenery_ini.read(root), list(moves)
    after = list(before)
    if not any(_ROW.match(x.strip()) for x in after):
        raise ValueError("Es gibt noch keine scenery_packs.ini. Bitte X-Plane einmal starten.")
    rows = {r["key"]: r for r in _rows(root)}
    word = {**dict.fromkeys(on, "SCENERY_PACK"), **dict.fromkeys(off, "SCENERY_PACK_DISABLED")}
    if unknown := [k for k in (*word, *(m[k] for m in moves for k in ("key", "before") if m.get(k))) if k not in rows]:
        raise ValueError(f"„{unknown[0]}“ steht nicht mehr in der Liste. Bitte neu laden.")

    named = {*word, *(m[k] for m in moves for k in ("key", "before") if m.get(k))}
    top = next(i for i, x in enumerate(after) if _ROW.match(x.strip()))
    after[top:top] = [f"SCENERY_PACK {k}" for k, r in rows.items() if k in named and not r["listed"]]      # in der gezeigten Reihenfolge

    def places(key: str) -> list[int]:
        return [i for i, x in enumerate(after) if (m := _ROW.match(x.strip())) and m[2].strip() == key]

    for key, w in word.items():
        if rows[key]["fixed"]:
            raise ValueError("Die globalen Airports gehören zu X-Plane und bleiben eingeschaltet.")
        for n in places(key):                   # steht ein Paket doppelt in der Liste, gilt der Schalter für jede Zeile
            if not after[n].strip().startswith(w + " "):
                after[n] = f"{w} {key}"
    for m in moves:
        n = places(m["key"])[0]
        line = after.pop(n)
        if m.get("before") and m["before"] != m["key"]:
            to = places(m["before"])[0]
        elif m.get("before"):
            to = n
        else:
            to = max((i for i, x in enumerate(after) if _ROW.match(x.strip())), default=len(after) - 1) + 1
        after.insert(to, line)
    return before, after


def _busy(st: "AppState") -> None:
    t = getattr(st, "task", None)
    if t is not None and not t.finished:
        raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")


def _tool(st: "AppState") -> Path:
    tool = find_dsftool(st.settings.get("dsftool") or None, st.root)
    if tool is None:
        raise ValueError("Dafür wird DSFTool gebraucht (Einstellungen: Ordner mit DSFTool und DDSTool).")
    return tool


def _prepared(st: "AppState", title: str, fill) -> dict:
    """Neue Änderung mit fill(change) füllen. Scheitert das, bleibt nichts davon liegen."""
    c = changes.new(st.settings, st.root, title)
    try:
        notes = fill(c) or []
        work.step()                             # abgebrochen: nichts davon bleibt liegen
    except BaseException:
        changes.discard(c)
        raise
    return {"change": changes_api.view(c), "notes": notes}


def api_list(st: "AppState", body: dict) -> dict:
    """{on: [Schlüssel], off: [...], moves: [{key, before}]} als eine Änderung vorbereiten. before leer: ans Ende."""
    _busy(st)
    on, off, moves = [str(k) for k in body.get("on") or []], [str(k) for k in body.get("off") or []], list(body.get("moves") or [])
    before, after = _switched(st.root, on, off, moves)
    if before == after:
        raise ValueError("An der Liste wurde nichts geändert.")
    parts = [f"{len(x)} {w}" for x, w in ((on, "eingeschaltet"), (off, "ausgeschaltet"), (moves, "verschoben")) if x]
    names = {r["key"]: r["name"] for r in _rows(st.root)}
    only = [*on, *off, *(m["key"] for m in moves)]
    title = f"{names[only[0]]} {parts[0].split(' ', 1)[1]}" if len(only) == 1 else "Pakete: " + ", ".join(parts)
    return _prepared(st, title, lambda c: changes.set_packs(c, before, after, [], count=", ".join(parts)))


# ------------------------------------------------------------------ Zusammenführen

def _read_sources(st: "AppState", sources: Iterable[str]) -> list[PackInfo]:
    out, seen = [], set()
    for s in sources:
        info = pack_items.read(s, st)
        if info.own:
            raise ValueError("Dein eigenes Landmarken-Set ist das Ziel und keine Quelle.")
        if (key := str(info.folder.resolve()).lower()) in seen:
            raise ValueError(f"„{info.title}“ steht zweimal in der Auswahl.")
        if pack_items.kind(info.folder) in ("airport", "library"):      # ausgeschaltet fehlten Pisten oder fremde Objekte
            raise ValueError(pack_items.locked(info.folder))
        seen.add(key)
        out.append(info)
    if not out:
        raise ValueError("Es ist kein Paket ausgewählt.")
    return out


def _off(st: "AppState", infos: list[PackInfo]) -> tuple[list[str], list[str]]:
    """Quellen, die in dieser X-Plane-Installation eingeschaltet sind, sollen danach aus sein: Sonst steht alles doppelt."""
    lines = scenery_ini.read(st.root)
    keys = [r["key"] for r in _rows(st.root) if r["folder"] and (r["on"]) and any(links.same(Path(r["folder"]), i.folder) for i in infos)]
    return _switched(st.root, [], keys, []) if keys else (lines, lines)


Places = list[tuple[str, float, float]]


def _new_ones(info: PackInfo, have: set[str], places: Places) -> tuple[list[PackItem], int]:
    """Was im eigenen Set (have: Kennungen, places: Namen und Stellen) noch fehlt, und die Zahl der schon vorhandenen."""
    out = []
    for i in info.items:
        if not i.on or i.landmark in have or landmark_import.ident(info, i) in have:
            continue
        if any(n == i.name.strip().lower() and distance_m((lon, lat), (i.lon, i.lat)) < SAME_M for n, lon, lat in places):
            continue
        out.append(i)
    return out, sum(i.on for i in info.items) - len(out)


def _source_merges(st: "AppState", c: changes.Change, infos: list[PackInfo], notes: list[str]) -> tuple[list[PackInfo], list[tuple[Path, Path]]]:
    """Quellen mit Wäldern, Linien, Bodenflächen oder Straßen bleiben an, nur ihre übernommenen Objekte gehen aus.
    Liefert die Quellen, die ganz ausgeschaltet werden, und die geänderten Pakete."""
    whole, merges = [], []
    for info in infos:
        if not info.rest:
            whole.append(info)
        elif not links.same(info.folder.parent, st.root / "Custom Scenery"):
            notes.append(f"{info.title}: Wälder, Linien, Bodenflächen und Straßen lassen sich nicht übernehmen und fehlen in deinem Set.")
        elif why := _why_locked(info.folder):
            whole.append(info)
            notes.append(f"{info.title}: Wälder, Linien, Bodenflächen und Straßen fehlen danach in X-Plane, weil das ganze Paket ausgeschaltet wird. {why}")
        else:
            new = c.folder / "quellen" / info.folder.name
            new.parent.mkdir(parents=True, exist_ok=True)
            moved = {i.key: (i.lon, i.lat, i.heading) for i in info.items if not _at_home(info, i.key, (i.lon, i.lat, i.heading))}
            if pack_edit.rewrite(info.folder, new, {i.key for i in info.items}, moved, _tool(st)):
                merges.append((new, info.folder))
            notes.append(f"{info.title} bleibt eingeschaltet, weil es auch Wälder, Linien, Bodenflächen oder Straßen enthält. Nur seine Objekte gehen aus.")
    return whole, merges


def _into_set(st: "AppState", infos: list[PackInfo]) -> dict:
    _tool(st)                                   # fehlt es, soll das vor dem Kopieren auffallen
    before = landmarks.load_state()
    current = landmark_pack.current(st.root)
    have = set(current)
    places = [(e["name"].strip().lower(), x["lon"], x["lat"]) for e in current.values() for x in [landmarks.edited(e, before["edits"])]]
    try:
        ids, notes, double = [], [], 0
        for info in infos:
            want, known = _new_ones(info, have, places)
            double += known
            if not want:
                continue
            taken = landmark_import.take(st, info, [i.key for i in want])
            ids += [e["id"] for e in taken]
            have |= {e["id"] for e in taken}
            places += [(e["name"].strip().lower(), e["lon"], e["lat"]) for e in taken]
            single = len({(i.path, round(i.lon, 6), round(i.lat, 6), round(i.heading % 360, 2)) for i in want})
            if len(taken) < single:
                notes.append(f"{info.title}: {single - len(taken)} Objekte fehlen, weil ihre Modelldatei nicht im Paket liegt.")
            made = {landmark_import.ident(info, i): i for i in want}
            state = landmarks.load_state()
            for g, name in info.groups.items():
                members = [e for e in taken if e["id"] in made and made[e["id"]].group == g]
                if len(members) > 1:
                    landmark_groups.store(state, landmark_groups.make(name, members))
            landmarks.save_state(state)
        if double:
            notes.append(f"{double} Landmarken stehen schon in deinem Set und wurden nicht noch einmal übernommen.")
        if not ids:
            raise ValueError("Alles aus diesen Paketen steht schon in deinem Landmarken-Set.")
        title = f"{infos[0].title} ins Landmarken-Set" if len(infos) == 1 else f"{len(infos)} Pakete ins Landmarken-Set"
        built = landmarks_api.api_build(st, {"ids": list(dict.fromkeys(ids)), "title": title})
        notes += built["skipped"]
        c = changes.load(built["change"])
        try:
            whole, merges = _source_merges(st, c, infos, notes)
            old, new = _off(st, whole)
            if old != new or merges:
                changes.set_packs(c, old, new, merges, count="Quellen ausgeschaltet")
        except BaseException:
            changes.discard(c)
            raise
        state = landmarks.load_state()          # steht jetzt in der Änderung
        state["made"] = {k: v for k, v in state["made"].items() if k not in ids}
        landmark_groups.release(state, ids)
        landmarks.save_state(state)
    except BaseException:
        landmarks.save_state(before)
        raise
    return {"change": changes_api.view(c), "notes": notes}


def _new_name(st: "AppState", body: dict) -> str:
    """Geprüfter Name für ein neues Paket."""
    name = re.sub(r"[^\w .()+-]", "_", str(body.get("name") or "")).strip(" .")[:60]
    if not name:
        raise ValueError("Bitte einen Namen für das neue Paket eingeben.")
    if pack_items.LOCKED.match(name) or name.lower().startswith(landmarks.PACK.lower()):
        raise ValueError(f"„{name}“ ist für andere Pakete reserviert. Bitte einen anderen Namen wählen.")
    if (st.root / "Custom Scenery" / name).exists():
        raise ValueError(f"In Custom Scenery gibt es schon einen Ordner „{name}“.")
    return name


_OVERLAYS = re.compile(rf"^{OVERLAY_PACK}(_\d+)?$", re.IGNORECASE)


def api_overlays(st: "AppState", body: dict) -> dict:
    """Alle eigenen Overlays in das eine Paket yAirportbuilder_Overlays zusammenlegen, Datei für Datei und damit samt Straßen."""
    _busy(st)
    main = st.root / "Custom Scenery" / OVERLAY_PACK
    rows = [r for r in _rows(st.root) if r["folder"] and _OVERLAYS.match(r["name"]) and not r["missing"] and not links.same(Path(r["folder"]), main)]
    if not (rows := [r for r in rows if r["on"]]):
        raise ValueError(f"Es gibt nur ein Paket mit eigenen Overlays („{OVERLAY_PACK}“). Zusammenzulegen ist nichts.")

    def fill(c: changes.Change) -> list[str]:
        out, notes, there = c.folder / "pakete" / OVERLAY_PACK, [], pack_items.dsf_files(main) if main.is_dir() else {}
        have = {Path(rel).name for rel in there}
        for r in rows:
            for rel, f in pack_items.dsf_files(Path(r["folder"])).items():
                if f.name in have:
                    notes.append(f"{f.stem} steht schon im gemeinsamen Paket. Die Fassung aus „{r['name']}“ bleibt dort liegen.")
                    continue
                work.step(f"{r['name']}: {f.stem}")
                have.add(f.name)
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, out / rel)
        n = len(list(out.rglob("*.dsf"))) if out.is_dir() else 0
        old, new = _switched(st.root, [], [r["key"] for r in rows], [])
        changes.set_packs(c, old, new, [], count=f"{len(rows)} Pakete ausgeschaltet")
        if n:
            changes.set_group(c, "overlays", [out], f"{n} Kacheln")
        return notes
    return _prepared(st, "Overlays zusammenlegen", fill)


def api_merge(st: "AppState", body: dict) -> dict:
    """{sources, target: "set" | "neu", name}. Die Quellen werden ausgeschaltet, nie gelöscht."""
    _busy(st)
    st.log_lines.clear()
    if (names := [Path(str(s)).name for s in body.get("sources") or []]) and all(_OVERLAYS.match(n) for n in names):
        return api_overlays(st, {})
    infos = _read_sources(st, [str(s) for s in body.get("sources") or []])
    if body.get("target") != "neu":
        return _into_set(st, infos)
    if len(infos) < 2:
        raise ValueError("Für ein neues Paket bitte mindestens zwei Pakete auswählen.")
    name = _new_name(st, body)

    def fill(c: changes.Change) -> list[str]:
        out = c.folder / "pakete" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        report = pack_edit.merge([i.folder for i in infos], out, _tool(st), st.log, {i.folder: i.title for i in infos})
        old, new = _off(st, infos)
        changes.set_packs(c, old, new, [], [out], count=f"{report.items} Objekte aus {len(infos)} Paketen")
        return report.notes
    return _prepared(st, name, fill)


# ------------------------------------------------------------------ Deepdive: ansehen und prüfen

def _tree(st: "AppState", info: PackInfo) -> dict:
    """Region (Kachel) > Gruppe > Landmarke. Die Oberfläche baut den Baum aus tile und group."""
    mine = pack_groups.assign(info)                     # im Deepdive gebildete Gruppen gehen vor
    group = {i.key: mine[i.key][0] if i.key in mine else i.group for i in info.items}
    names = {**info.groups, **dict(mine.values())}
    used = set(group.values())
    kinds: dict[tuple[str, str], str] = {}
    for i in info.items:
        kinds.setdefault((i.path, i.name), "")
    kinds = {k: pack_groups.kind_of("" if info.own else k[0], k[1]) for k in kinds}
    edits = landmarks.load_state()["edits"] if info.own else {}
    own = landmark_pack.current(st.root) if info.own else {}
    items = [{"key": i.key, "name": i.name, "path": "" if info.own else i.path, "lat": i.lat, "lon": i.lon, "heading": i.heading,
              "tile": tile_name(i.tile), "group": group[i.key], "kind": kinds[i.path, i.name], "on": i.on, "home": _home(info, i, own, edits)} for i in info.items]
    return {"title": info.title, "folder": str(info.folder), "own": info.own, "items": items, "notes": info.notes,
            "groups": [{"id": k, "name": v} for k, v in names.items() if k in used],
            "area": pack_groups.area_of(info.folder, info.own, "" if info.own else pack_items.kind(info.folder)), "partial": info.partial,
            "installed": not info.own and links.same(info.folder.parent, st.root / "Custom Scenery"),
            "locked": "" if info.own else _why_locked(info.folder)}


def _home(info: PackInfo, i: PackItem, own: dict[str, dict], edits: dict[str, dict]) -> dict | None:
    """Ursprüngliche Stelle, wenn der Eintrag verschoben ist."""
    if info.own:
        if "lat" not in (edits.get(i.key) or {}):
            return None
        lat, lon, heading = own[i.key]["lat"], own[i.key]["lon"], float(own[i.key].get("heading") or 0)
    else:
        it = pack_items.placement(info, i.key)
        lat, lon, heading = it.lat, it.lon, it.heading
    return None if (lat, lon, heading) == (i.lat, i.lon, i.heading) else {"lat": lat, "lon": lon, "heading": heading}


def _why_locked(pack: Path) -> str:
    try:
        pack_items.writable(pack)
    except ValueError as ex:
        return str(ex)
    return ""


def _open(st: "AppState", source: str, prefer: str = "", **part) -> PackInfo:
    """part: area, only oder limit, siehe pack_items.read."""
    if not source.strip():
        raise ValueError("Bitte ein Paket auswählen.")
    return pack_items.read(source, st, prefer, **part)


def api_around(st: "AppState", body: dict) -> dict:
    """Eingeschaltete Pakete, die im Kartenausschnitt eine Kachel haben."""
    area, out = pack_items.area_of(body.get("area")), []
    if area is None:
        raise ValueError("Der Kartenausschnitt fehlt.")
    for r in _rows(st.root):
        if not r["on"] or r["fixed"] or r["missing"] or _type(r, st.root) not in ("set", "overlay", "airport"):
            continue
        work.step(r["name"])
        if _type(r, st.root) == "set" or pack_items.in_area(Path(r["folder"]), area):
            out.append({"folder": r["folder"], "name": r["name"]})
    return {"packs": out}


def api_open(st: "AppState", body: dict) -> dict:
    source = str(body.get("source") or "")
    if source.strip() and (packs := pack_items.choices(source, st)):
        return {"packs": packs}
    area = pack_items.area_of(body.get("area"))
    try:
        info = _open(st, source, area=area, limit=True)
    except pack_items.TooBig as ex:                     # die Oberfläche fragt nach dem Kartenausschnitt
        return {"big": str(ex)}
    if not info.items:
        if area:
            raise ValueError(f"Im Kartenausschnitt stehen keine Objekte aus „{info.title}“.")
        raise ValueError(f"In „{info.title}“ stehen keine einzelnen Objekte.")
    return _tree(st, info)


# ------------------------------------------------------------------ Deepdive: anwenden

def _wanted(info: PackInfo, body: dict) -> tuple[set[str], dict[str, tuple[float, float, float]], set[str]]:
    """(alles, was aus sein soll, neue Lagen als (Länge, Breite, Kurs), was gelöscht wird)"""
    was = {i.key for i in info.items if not i.on} if info.own else pack_items.standing(info.folder)[0]
    hidden = set() if info.own else pack_items.standing(info.folder)[2]
    deleted = {str(k) for k in body.get("deleted") or []}
    off = {str(k) for k in body.get("off") or []}
    if "on" in body:
        off |= was - {str(k) for k in body["on"]}
    off |= deleted | hidden
    moved = {}
    for k, v in (body.get("moved") or {}).items():
        lat, lon, heading = (float(v[n]) for n in ("lat", "lon", "heading"))
        if not all(map(math.isfinite, (lat, lon, heading))) or not (-85 <= lat <= 85 and -180 <= lon < 180):
            raise ValueError("Diese Stelle ist ungültig.")
        moved[str(k)] = (lon, lat, heading % 360)
    keys = {i.key for i in info.items} | was | hidden
    if unknown := [k for k in (*off, *moved) if k not in keys]:
        raise ValueError(f"Den Eintrag {unknown[0]} gibt es in diesem Paket nicht mehr. Bitte das Paket neu öffnen.")
    return off, moved, deleted


def _summary(was: set[str], off: set[str], moved: dict, singles: int = 0, deleted: int = 0) -> str:
    parts = [(deleted, "gelöscht"), (len(off - was), "aus"), (len(was - off) - deleted if deleted else len(was - off), "wieder an"), (len(moved), "verschoben"), (singles, "herausgelöst")]
    return ", ".join(f"{n} {w}" for n, w in parts if n > 0)


def _own_edits(st: "AppState", info: PackInfo, body: dict) -> tuple[dict, dict, str]:
    """(Einträge vorher, nachher, Zusammenfassung) für das eigene Landmarken-Set."""
    off, moved, deleted = _wanted(info, body)
    edits, before, after = landmarks.load_state()["edits"], {}, {}
    own = landmark_pack.current(st.root) if moved else {}
    single: set[str] = set()
    for s in body.get("split") or []:
        g = next((g for g in landmark_pack.groups(st.root) if g["id"] == s.get("group")), None)
        if g is None:
            raise ValueError("Die Gruppe gibt es nicht (mehr).")
        single |= set(landmark_groups.split(g, None if s.get("take") is None else [str(i) for i in s["take"]])[1])
    for i in info.items:
        old = edits.get(i.key) or {}
        new = {k: v for k, v in old.items() if k != "off"}
        if i.key in off:
            new["off"] = True
        if i.key in deleted:
            new["deleted"] = True
        if i.key in moved:
            lon, lat, heading = moved[i.key]
            e = own[i.key]
            new |= {"lat": lat, "lon": lon, "heading": heading, "from": [e["lat"], e["lon"], float(e.get("heading") or 0)]}
        if i.key in single:
            new["alone"] = True
        if new != old:
            before[i.key], after[i.key] = old or None, new or None
    if after and all((after.get(i.key, edits.get(i.key)) or {}).get("off") for i in info.items):
        raise ValueError("Alle Landmarken wären aus. Schalte dafür das ganze Paket in Schritt 2 aus.")
    return before, after, _summary({i.key for i in info.items if not i.on}, off, {k: 1 for k in moved if k in after}, len(single), len(deleted))


def _foreign_edits(st: "AppState", info: PackInfo, body: dict, c: changes.Change) -> tuple[Path | None, str]:
    """Nebenkopie der geänderten Dateien eines fremden Pakets. Ohne Unterschied None."""
    if body.get("split"):
        raise ValueError("Aufteilen geht nur bei Gruppen in deinem eigenen Landmarken-Set.")
    if not links.same(info.folder.parent, st.root / "Custom Scenery"):
        raise ValueError("Bearbeiten lässt sich nur ein Paket in „Custom Scenery“. Dieses hier zuerst mit Schritt 3 übernehmen.")
    off, moved, deleted = _wanted(info, body)
    was, places, gone = pack_items.standing(info.folder)
    moved = {k: v for k, v in {**places, **moved}.items() if not _at_home(info, k, v)}      # frühere Verschiebungen bleiben
    new = c.folder / "pakete" / info.folder.name
    new.parent.mkdir(parents=True, exist_ok=True)
    changed = pack_edit.rewrite(info.folder, new, off, moved, _tool(st), gone | deleted)
    return new if changed else None, _summary(was - gone, off - gone - deleted, moved, 0, len(deleted))


def _touched(body: dict) -> set[str]:
    """Dateinamen der DSF, von denen eine Bearbeitung handelt."""
    keys = [*(body.get("off") or []), *(body.get("on") or []), *(body.get("moved") or {}), *(body.get("deleted") or []), *(body.get("keys") or [])]
    return {str(k).rpartition(":")[0] for k in keys}


def api_apply(st: "AppState", body: dict) -> dict:
    """{source, on, off, moved, deleted, split} für ein Paket, {packs: [...]} für mehrere in einer Änderung.
    Ohne on ist off vollständig, sonst nennen beide nur, was sich ändert. moved nennt nur, was neu verschoben wird."""
    _busy(st)
    st.log_lines.clear()
    parts = body.get("packs") or [body]
    infos = [_open(st, str(b.get("source") or ""), only=_touched(b) if "on" in b else None) for b in parts]
    title = f"{'Landmarken-Set' if infos[0].own else infos[0].title} bearbeitet" if len(infos) == 1 else f"{len(infos)} Pakete bearbeitet"

    def fill(c: changes.Change) -> list[str]:
        merges, own, counts = [], None, []
        for info, b in zip(infos, parts):
            if info.own:
                own = _own_edits(st, info, b)
                counts += [own[2]] if own[1] else []
            else:
                new, count = _foreign_edits(st, info, b, c)
                if new:
                    merges.append((new, info.folder))
                    counts.append(count)
        if not merges and not (own and own[1]):
            raise ValueError("Es wurde nichts geändert.")
        count = counts[0] if len(counts) == 1 else f"{len(counts)} Pakete"
        if merges:
            changes.set_packs(c, [], [], merges, count=count)
        if own and own[1]:
            _add_edits(c, own[0], own[1], {i.key: i.name for i in next(x for x in infos if x.own).items}, count)
        return []
    return _prepared(st, title, fill)


def _add_edits(c: changes.Change, before: dict, after: dict, names: dict[str, str], count: str) -> None:
    """Bearbeitung des eigenen Sets zu den Paketen derselben Änderung nehmen."""
    rest = dict(c["groups"].get("packs") or {})
    changes.set_edits(c, before, after, names, count)
    if rest:
        both = c["groups"]["packs"]
        both["items"], both["size"] = [*rest["items"], *both["items"]], rest["size"] + both["size"]
        c.save()


def api_extract(st: "AppState", body: dict) -> dict:
    """{source, keys, name}: Die gewählten Objekte als eigenes Paket anlegen und hier ausschalten, zusammen eine Änderung."""
    _busy(st)
    st.log_lines.clear()
    info, name, tool = _open(st, str(body.get("source") or ""), only=_touched(body)), _new_name(st, body), _tool(st)
    want = list(dict.fromkeys(str(k) for k in body.get("keys") or []))
    by = {i.key: i for i in info.items}
    if not want or any(k not in by for k in want):
        raise ValueError("Diese Auswahl gibt es in dem Paket nicht mehr. Bitte das Paket neu öffnen.")
    count, title = f"{len(want)} Objekt{'e' if len(want) > 1 else ''} aus {info.title}", f"{name} extrahiert"
    if info.own:
        return _prepared(st, title, lambda c: _extract_own(st, c, info, want, name, count))

    def fill(c: changes.Change) -> list[str]:
        out = c.folder / "pakete" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        pack_edit.extract(info.folder, [pack_edit.shifted(pack_items.placement(info, k), (by[k].lon, by[k].lat, by[k].heading)) for k in want], out, tool)
        merges, notes = [], []
        if not links.same(info.folder.parent, st.root / "Custom Scenery"):
            notes.append(f"„{info.title}“ liegt nicht in „Custom Scenery“ und bleibt unverändert.")
        elif why := _why_locked(info.folder):
            notes.append(f"Im Paket „{info.title}“ bleiben die Objekte eingeschaltet und stehen damit doppelt. {why}")
        else:
            merges += _out_of_source(c, info, want, tool)
        changes.set_packs(c, [], [], merges, [out], count=count)
        return notes
    return _prepared(st, title, fill)


def _out_of_source(c: changes.Change, info: PackInfo, want: Iterable[str], tool: Path) -> list[tuple[Path, Path]]:
    """Ausgelagerte Objekte in ihrem Paket ausschalten. Alles andere dort bleibt, wie es ist."""
    new = c.folder / "quellen" / info.folder.name
    new.parent.mkdir(parents=True, exist_ok=True)
    off, moved, deleted = pack_items.standing(info.folder)
    return [(new, info.folder)] if pack_edit.rewrite(info.folder, new, off | set(want), moved, tool, deleted) else []


def _extract_own(st: "AppState", c: changes.Change, info: PackInfo, want: list[str], name: str, count: str) -> list[str]:
    entries, edits = landmark_pack.current(st.root), landmarks.load_state()["edits"]
    if all(i.key in want or not i.on for i in info.items):
        raise ValueError("Das sind alle eingeschalteten Landmarken. Im Set muss mindestens eine bleiben.")
    out = c.folder / "pakete" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    shown = {k: {a: b for a, b in v.items() if a != "off"} for k, v in edits.items()}
    groups = [{**g, "members": m} for g in landmark_pack.groups(st.root) if len(m := [i for i in g["members"] if i in want]) > 1]
    landmarks.build_pack(st.root, [entries[k] for k in want], out, _tool(st), st.log, shown, groups)
    changes.set_packs(c, [], [], [], [out], count=count)
    new = dict(c["groups"]["packs"])
    if on := [k for k in want if not (edits.get(k) or {}).get("off")]:
        changes.set_edits(c, {k: edits.get(k) or None for k in on}, {k: {**(edits.get(k) or {}), "off": True} for k in on},
                          {i.key: i.name for i in info.items}, count)
        both = c["groups"]["packs"]
        both["items"], both["size"] = [*new["items"], *both["items"]], new["size"] + both["size"]
        c.save()
    return []


def _at_home(info: PackInfo, key: str, at: tuple[float, float, float]) -> bool:
    """Steht das Objekt wieder genau dort, wo es der Hersteller hingestellt hat?"""
    it = pack_items.placement(info, key)
    turn = abs((at[2] - it.heading + 180) % 360 - 180)
    return abs(at[0] - it.lon) < 1e-9 and abs(at[1] - it.lat) < 1e-9 and turn < 1e-4


# ------------------------------------------------------------------ Deepdive: neuere Fassung einspielen

def _partners(old: PackInfo, new: PackInfo) -> tuple[dict[str, PackItem], set[str]]:
    """({alter Schlüssel: Eintrag der neuen Fassung}, davon verrückte). Wer genau an seiner Stelle steht, wird zuerst zugeordnet."""
    left: dict[str, list[PackItem]] = defaultdict(list)
    for i in new.items:
        left[i.path.lower()].append(i)
    out: dict[str, PackItem] = {}
    far: set[str] = set()
    for reach in (1.0, MATCH_M):
        pairs = []
        for i in old.items:
            if i.key not in out:
                home = pack_items.placement(old, i.key)
                pairs += [(d, i.key, n) for n in left[i.path.lower()] if (d := distance_m((home.lon, home.lat), (n.lon, n.lat))) <= reach]
        gone: set[str] = set()
        for _, k, n in sorted(pairs, key=lambda p: p[0]):       # auch Unverändertes belegt seinen Partner
            if k not in out and n.key not in gone:
                out[k] = n
                gone.add(n.key)
                if reach > 1:
                    far.add(k)
        for path in left:
            left[path] = [n for n in left[path] if n.key not in gone]
    return out, far


def _carried(old: PackInfo, new: PackInfo) -> tuple[set[str], dict[str, tuple[float, float, float]], list[str], list[str]]:
    """Schalter und Verschiebungen auf die neue Fassung übertragen. Zugeordnet wird über Datei und ursprüngliche Stelle.
    Zuletzt die Namen ohne Partner und die, deren Partner etwas entfernt steht."""
    partner, far = _partners(old, new)
    off: set[str] = set()
    moved: dict[str, tuple[float, float, float]] = {}
    lost, near = [], []
    for i in old.items:
        home, n = pack_items.placement(old, i.key), partner.get(i.key)
        shift = abs(i.lon - home.lon) > 1e-9 or abs(i.lat - home.lat) > 1e-9 or abs(i.heading - home.heading) > 1e-4
        if i.on and not shift:
            continue
        if n is None:
            lost.append(i.name)
            continue
        if i.key in far:
            near.append(i.name)
        if not i.on:
            off.add(n.key)
        elif shift and tile_of(i.lon, i.lat) == n.tile:
            moved[n.key] = (i.lon, i.lat, i.heading)
        elif shift:
            lost.append(i.name)
    return off, moved, lost, near


def api_update(st: "AppState", body: dict) -> dict:
    """{source, newer}: Paket durch eine neuere Fassung ersetzen. Schalter und Verschiebungen bleiben."""
    _busy(st)
    st.log_lines.clear()
    old = _open(st, str(body.get("source") or ""))
    new = _open(st, str(body.get("newer") or ""), old.folder.name)
    if old.own:
        raise ValueError("Dein eigenes Set aktualisierst du im Reiter „Landmarken“.")
    if not _tree(st, old)["installed"]:
        raise ValueError("Aktualisieren lässt sich nur ein Paket in „Custom Scenery“.")
    pack_items.writable(old.folder)
    if new.own or links.same(old.folder, new.folder):
        raise ValueError("Bitte die neue Fassung als ZIP oder eigenen Ordner auswählen.")
    if custompack._state(old.folder):
        raise ValueError("In diesem Paket hat der Reiter „Flughafen“ Gebäude getauscht. Bitte dort zuerst die Originale wiederherstellen.")
    if not new.items or not {i.path.lower() for i in old.items} & {i.path.lower() for i in new.items}:
        raise ValueError(f"„{new.title}“ sieht nicht nach einer neuen Fassung von „{old.title}“ aus: Kein Modell kommt in beiden vor.")
    if pack_items.load_state(new.folder):
        raise ValueError("Die neue Fassung ist selbst schon bearbeitet. Bitte die unveränderte Fassung des Herstellers auswählen.")
    off, moved, lost, near = _carried(old, new)

    def fill(c: changes.Change) -> list[str]:
        out = c.folder / "pakete" / old.folder.name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(new.folder, out)
        if off or moved:
            side = c.folder / "neu"
            pack_edit.rewrite(out, side, off, moved, _tool(st))
            shutil.copytree(side, out, dirs_exist_ok=True)
            shutil.rmtree(side)
        changes.set_packs(c, [], [], [], [out], count="Neue Fassung", replace=True)
        notes = [f"{len(off) + len(moved)} Einstellungen übernommen."] if off or moved else []
        if near:
            notes.append(f"In der neuen Fassung etwas versetzt, bitte prüfen: {', '.join(near[:8])}{' …' if len(near) > 8 else ''}")
        return notes + ([f"In der neuen Fassung nicht gefunden, dort gilt der Stand des Herstellers: {', '.join(lost[:8])}{' …' if len(lost) > 8 else ''}"] if lost else [])
    return _prepared(st, f"{old.title} aktualisiert", fill)


# ------------------------------------------------------------------ Deepdive: einzelnes Objekt

def api_mesh(st: "AppState", body: dict) -> dict:
    """Netz eines Objekts aus einem fremden Paket, wie /api/landmarks_mesh."""
    info = _open(st, str(body.get("source") or ""), only={str(body.get("key")).rpartition(":")[0]})
    i = next((x for x in info.items if x.key == str(body.get("key"))), None)
    if i is None:
        raise ValueError("Den Eintrag gibt es in diesem Paket nicht (mehr).")
    it = pack_items.placement(info, i.key)
    f = pack_items.local_file(info.folder, it.path)
    if f:
        st.meshes.base_files[str(f)] = f
    raw = {"path": str(f) if f else it.path, "windings": it.windings, "param": it.param}
    return landmarks_api.foreign_mesh(st, {"name": i.name, "lat": it.lat, "lon": it.lon, "heading": i.heading, "height": 10.0, "source": info.title}, raw)


def api_take(st: "AppState", body: dict) -> dict:
    """Objekt eines fremden Pakets zum Bearbeiten ins eigene Set übernehmen. Im fremden Paket wird es danach ausgeschaltet."""
    _busy(st)
    info = _open(st, str(body.get("source") or ""), only={str(body.get("key") or "").rpartition(":")[0]})
    taken = landmark_import.take(st, info, [str(body.get("key") or "")])
    return {**landmarks_api.api_list(st, {}), "added": [e["id"] for e in taken]}


ROUTES = {"/api/packs": api_packs, "/api/packs_list": api_list, "/api/packs_merge": api_merge, "/api/packs_overlays": api_overlays, "/api/packs_open": api_open,
          "/api/packs_around": api_around, "/api/packs_apply": api_apply, "/api/packs_extract": api_extract, "/api/packs_update": api_update, "/api/packs_mesh": api_mesh,
          "/api/packs_take": api_take, **pack_check.ROUTES, **pack_collect.ROUTES}
