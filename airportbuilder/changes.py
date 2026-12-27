"""Änderungsprotokoll: Szenerie erst erzeugen, dann importieren, später rückgängig machen oder sichern.

Alles Erzeugte landet zuerst in einem Arbeitsordner außerhalb von Custom Scenery. Jede Änderung hat eine
Protokolldatei (JSON) neben den Einstellungen und besteht aus Gruppen (Orthos, Overlays, Landmarken, ...), die sich
einzeln importieren, zurücknehmen, sichern und löschen lassen. Gelöscht wird nur, was das Protokoll als eigenes
Paket ausweist und was im Ordner selbst die Markierung trägt."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import __version__, custompack, links, safefile, scenery_ini
from .settings import settings_path

Log = Callable[[str], None]
MARK = "airportbuilder_paket.json"
LABELS = {"airport": "Airport", "orthos": "Orthos", "overlays": "Overlays (Straßen, Wälder, Autogen)",
          "landmarks": "Landmarken", "flightplan": "Flugplan", "packs": "Pakete"}
PLACE = {"airport": "top", "landmarks": "top", "packs": "top", "overlays": "overlay", "orthos": "ortho"}
# Zustand einer Gruppe
OPEN, READY, ACTIVE, SAVED, GONE = "unfertig", "erzeugt", "importiert", "backup", "geloescht"
STATES = (OPEN, READY, ACTIVE, SAVED, GONE)   # jeder Status, den die Oberfläche beschriften muss
LEGACY = "alt"
_OLD_MARKS = ("airportbuilder_ortho.json", "airportbuilder_landmarken.json", "airportbuilder_report.json",
              "README_Airportbuilder.txt")
PART, AWAY, TRASH, PROBE = ".teil", ".wird_verschoben", ".wird_geloescht", ".probe"
NEW = ".airportbuilder_neu"
_TEMP = (PART, AWAY, TRASH, PROBE)      # Namen, die es nur während einer Aufgabe oder nach einem Absturz gibt
_lock = threading.RLock()


# ------------------------------------------------------------------ Ordner

def log_dir() -> Path:
    return settings_path().parent / "aenderungen"


def work_dir(settings: dict, root: Path) -> Path:
    """Arbeitsordner für Erzeugtes. Voreinstellung auf dem Laufwerk von X-Plane: das Importieren ist dann nur ein Verschieben."""
    p = str(settings.get("work_dir") or "").strip()
    return Path(p) if p else Path(root) / "Output" / "Airportbuilder"


def backup_dir(settings: dict) -> Path | None:
    """Backup-Ordner oder None, wenn keiner eingetragen oder das Backup ausgeschaltet ist."""
    p = str(settings.get("backup_dir") or "").strip()
    return Path(p) if p and settings.get("backup_on", True) else None


def check_folders(settings: dict) -> None:
    """Arbeits- und Backup-Ordner dürfen nicht in Custom Scenery liegen: X-Plane würde alles darin laden."""
    root = settings.get("xplane_root")
    for key, what in (("work_dir", "Arbeitsordner"), ("backup_dir", "Backup-Ordner")):
        p = str(settings.get(key) or "").strip()
        if not p:
            continue
        if not Path(p).is_absolute():
            raise ValueError(f"{what}: bitte einen vollständigen Pfad angeben.")
        if root and _inside(Path(p), Path(root) / "Custom Scenery"):
            raise ValueError(f"Der {what} darf nicht in „Custom Scenery“ liegen, X-Plane würde ihn als Szenerie laden.")


def _inside(p: Path, parent: Path) -> bool:
    a, b = os.path.normcase(os.path.abspath(p)), os.path.normcase(os.path.abspath(parent))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def slug(text: str) -> str:
    """Name als Ordnerteil: ohne Zeichen, die Windows oder X-Plane stören."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", text).strip(" .")
    return re.sub(r"\s+", "_", t)[:60] or "Aenderung"


# ------------------------------------------------------------------ Protokoll

class Change(dict):
    """Eine Änderung. groups: {Gruppe: {state, items, size, count, note}}"""

    @property
    def path(self) -> Path:
        return log_dir() / f"{self['id']}.json"

    def save(self) -> None:
        with _lock:
            safefile.write_json(self.path, self, indent=1)

    def event(self, text: str) -> None:
        self.setdefault("events", []).append({"time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "text": text})

    @property
    def folder(self) -> Path:
        return Path(self["folder"])


def load(ident: str) -> Change:
    if not re.fullmatch(r"[\w-]+", ident):
        raise ValueError("Diese Änderung gibt es nicht.")
    try:
        data, broken = safefile.read_json(log_dir() / f"{ident}.json")
    except OSError as ex:
        raise ValueError("Diese Änderung gibt es nicht (mehr).") from ex
    if broken:
        raise ValueError(f"Der Eintrag zu dieser Änderung war beschädigt. Er liegt jetzt als {broken.name} daneben.")
    if data is None:
        raise ValueError("Diese Änderung gibt es nicht (mehr).")
    return Change(data)


def all_changes() -> list[Change]:
    out: list[Change] = []
    for f in sorted(log_dir().glob("*.json"), reverse=True):
        try:
            c = Change(json.loads(f.read_text(encoding="utf-8")))
            if isinstance(c.get("groups"), dict) and c.get("id") == f.stem:
                out.append(c)
        except (OSError, ValueError, TypeError):
            continue
    gone = {i for c in out for i in c.get("absorbs", [])}      # schon in einem anderen Eintrag aufgegangen
    out.sort(key=lambda c: c["id"] == LEGACY)                  # Neueste zuerst; das Sammelprotokoll der alten Pakete ist das älteste
    return [c for c in out if c["id"] not in gone]


def new(settings: dict, root: Path, title: str) -> Change:
    with _lock:
        now = datetime.now()
        ident = f"{now:%Y%m%d-%H%M%S}"
        n = 2
        while (log_dir() / f"{ident}.json").exists():
            ident = f"{now:%Y%m%d-%H%M%S}-{n}"
            n += 1
        title = title.strip()[:80] or "Änderung"
        day = f"{now:%Y-%m-%d}"
        title = base = title if day in title or f"{now:%Y%m%d}" in title else f"{title}_{day}"
        used, n = {x["title"] for x in all_changes()}, 2
        while title in used:                    # am selben Tag noch einmal: fortlaufend nummerieren
            title, n = f"{base} ({n})", n + 1
        c = Change(id=ident, title=title, created=f"{now:%Y-%m-%d %H:%M}",
                   version=__version__, root=str(root), groups={}, events=[])
        c["folder"] = str(work_dir(settings, root) / f"{slug(c['title'])}_{ident}")
        c.save()
        return c


def folder_size(p: Path) -> int:
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def free_name(name: str, settings: dict, root: Path) -> str:
    """Paketname, den es weder in X-Plane noch in einer anderen Änderung gibt: X, X_2, X_3 ..."""
    used = {i["name"].lower() for c in all_changes() for g in c["groups"].values() if g["state"] != GONE for i in g["items"]}
    places = [Path(root) / "Custom Scenery"] + ([Path(d)] if (d := str(settings.get("ortho_dir") or "").strip()) else [])
    n, cand = 1, name
    while cand.lower() in used or any((d / cand).exists() for d in places):
        n += 1
        cand = f"{name}_{n}"
    return cand


def mark(pack: Path, change: Change, group: str) -> None:
    (pack / MARK).write_text(json.dumps({"change": change["id"], "title": change["title"], "group": group,
                                         "version": __version__}, ensure_ascii=False), encoding="utf-8")


def set_group(change: Change, group: str, packs: list[Path], count: str = "", state: str = READY, note: str = "",
              **extra: Any) -> None:
    """Fertig erzeugte Pakete einer Gruppe ins Protokoll aufnehmen."""
    items, old = [], {i["name"]: i for i in change["groups"].get(group, {}).get("items", [])}
    for p in packs:
        mark(p, change, group)
        items.append({**old.get(p.name, {}), "kind": "pack", "name": p.name, "where": str(p), "size": folder_size(p), **extra})
    change["groups"][group] = {"state": state, "items": items, "size": sum(i["size"] for i in items),
                               "count": count, "note": note}
    if state == READY:
        change.event(f"{LABELS[group]} erzeugt" + (f": {count}" if count else ""))
    change.save()


def _want(new: Path, before: dict[str, str]) -> dict[str, str]:
    """Prüfsummen der vorbereiteten Dateien, "" = soll im Paket wegfallen. Fehlt später eine, fällt das vor dem Import auf."""
    return {rel: _sha(new / rel) if (new / rel).is_file() else "" for rel in before}


def set_merge(change: Change, group: str, new: Path, pack: Path, count: str = "", switch_off: Path | None = None) -> None:
    """Geänderte Dateien für ein vorhandenes Paket eines anderen Herstellers aufnehmen."""
    before = custompack.differences(pack, new)
    if not before:
        raise ValueError("Am vorhandenen Paket gibt es nichts zu ändern.")
    size = folder_size(new)
    change["groups"][group] = {"state": READY, "size": size, "count": count, "note": f"Ändert das Paket „{pack.name}“.", "items": [
        {"kind": "merge", "name": pack.name, "where": str(new), "target": str(pack), "size": size, "before": before,
         "want": _want(new, before), "switch_off": str(switch_off) if switch_off else ""}]}
    change.event(f"{LABELS[group]} erzeugt" + (f": {count}" if count else ""))
    change.save()


def set_packs(change: Change, ini_before: list[str], ini_after: list[str], merges: list[tuple[Path, Path]],
              packs: list[Path] = (), count: str = "", replace: bool = False) -> None:
    """Arbeit am Bestand („Tools“): Einträge der scenery_packs.ini, geänderte Dateien fremder Pakete (neue Fassung, Paket)
    und neue, zusammengeführte Pakete (replace: an die Stelle eines gleichnamigen). Eingesetzt wird erst beim Import."""
    from . import pack_edit
    items: list[dict] = []
    for p in packs:
        mark(p, change, "packs")
        items.append({"kind": "pack", "name": p.name, "where": str(p), "size": folder_size(p), **({"replace": True} if replace else {})})
    for new, pack in merges:
        before = pack_edit.differences(pack, new)
        if before:
            items.append({"kind": "merge", "name": pack.name, "where": str(new), "target": str(pack), "size": folder_size(new),
                          "before": before, "want": _want(new, before), "switch_off": ""})
    if ini_before != ini_after:
        f = change.folder / "scenery_packs.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"before": ini_before, "after": ini_after}, indent=1), encoding="utf-8")   # auch Pfade, die kein UTF-8 sind
        items.append({"kind": "ini", "name": f.name, "where": str(f), "size": f.stat().st_size, "lines": scenery_ini.touched(ini_before, ini_after),
                      "saved": f.read_text(encoding="utf-8")})
    if not items:
        raise ValueError("Es gibt nichts zu ändern.")
    change["groups"]["packs"] = {"state": READY, "items": items, "size": sum(i["size"] for i in items), "count": count, "note": ""}
    change.event("Änderung an Paketen vorbereitet" + (f": {count}" if count else ""))
    change.save()


def set_edits(change: Change, before: dict[str, dict | None], after: dict[str, dict | None], names: dict[str, str], count: str) -> None:
    """Bearbeitung des eigenen Landmarken-Sets ({Kennung: Eintrag in landmarks.load_state()["edits"]}, None = keiner)."""
    f = change.folder / "landmarken.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"before": before, "after": after}, indent=1), encoding="utf-8")
    change["groups"]["packs"] = {"state": READY, "size": f.stat().st_size, "count": count, "note": ", ".join(names.get(i, i) for i in list(after)[:6]), "items": [
        {"kind": "edits", "name": f.name, "where": str(f), "size": f.stat().st_size, "lines": [f"lm:{i}" for i in after], "saved": f.read_text(encoding="utf-8")}]}
    change.event("Bearbeitung des Landmarken-Sets vorbereitet" + (f": {count}" if count else ""))
    change.save()


def _before_after(it: dict) -> dict:
    """Vorher und nachher einer Bearbeitung. Fehlt die Datei im Arbeitsordner, gilt die Abschrift im Protokoll."""
    f = Path(it["where"])
    if not f.is_file() and not it.get("saved"):
        raise ValueError(f"„{f}“ fehlt. Ohne diese Datei lässt sich die Änderung nicht zurücknehmen. Ist das Laufwerk angeschlossen?")
    return json.loads(f.read_text(encoding="utf-8") if f.is_file() else it["saved"])


def _edits(it: dict, settings: dict, root: Path, on: bool, log: Log) -> None:
    """Bearbeitung einsetzen oder zurücknehmen und das gemeinsame Paket neu schreiben. Gelingt das nicht, gilt der Stand davor."""
    from . import landmark_pack, landmarks
    d = _before_after(it)
    old, new = (d["before"], d["after"]) if on else (d["after"], d["before"])
    state = landmarks.load_state()
    was = dict(state["edits"])
    for i, want in new.items():
        if (state["edits"].get(i) or None) not in (old.get(i), want):
            if on:
                raise ValueError("Das Landmarken-Set wurde seither anders bearbeitet. Bitte die Bearbeitung neu vorbereiten.")
            continue                                        # inzwischen anders bearbeitet: das Neuere bleibt
        state["edits"].pop(i, None)
        if want:
            state["edits"][i] = want
    landmarks.save_state(state)
    if not on and not landmark_pack.folder(root).is_dir():
        return                                              # das Set steht nicht mehr in X-Plane
    try:
        landmark_pack.refresh(settings, root, log)
    except BaseException:
        state["edits"] = was
        landmarks.save_state(state)
        raise


def _ini(it: dict, root: Path, on: bool) -> None:
    """Eigene Änderungen an der scenery_packs.ini einsetzen oder zurücknehmen. Fremde Zeilen bleiben, wie sie sind."""
    d = _before_after(it)
    old, new = (d["before"], d["after"]) if on else (d["after"], d["before"])
    now = scenery_ini.read(root)
    lines = scenery_ini.patch(now, old, new)
    if lines != now:
        scenery_ini.write(root, lines)


def settle_packs(root: Path, log: Log = print, settings: dict | None = None) -> None:
    """Beim Start: ein Eingriff in fremde Pakete, den ein Absturz unterbrach, geht vollständig zurück."""
    from . import landmark_pack
    try:
        landmark_pack.recover(landmark_pack.folder(root))
    except OSError as ex:
        log(f"Das Landmarken-Set ließ sich noch nicht wiederherstellen: {ex}")
    for c in all_changes():
        g = c["groups"].get("packs")
        if not g or g["state"] not in (READY, SAVED) or not c.get("root") or Path(c["root"]) != Path(root):
            continue
        for it in reversed(g["items"]):
            if not it.get("begun"):
                continue
            try:
                if it["kind"] == "merge" and it.get("replaced"):
                    if not _merge_out(it, log):
                        remove(Path(it["replaced"]), quiet=True)
                        it.pop("replaced")
                elif it["kind"] in ("ini", "edits") and _later_lines(c, set(it.get("lines") or [])):
                    pass                        # dieselben Einträge hat inzwischen eine importierte Änderung gesetzt: sie gilt
                elif it["kind"] == "ini":
                    _ini(it, root, False)
                elif it["kind"] == "edits" and settings is not None:
                    _edits(it, settings, root, False, log)
                else:
                    continue                    # ganze Pakete richtet der nächste Import oder das Rückgängigmachen
                it.pop("begun", None)
                it["done"] = False
                c.save()
                log(f"Ein unterbrochener Eingriff in „{it['name']}“ wurde zurückgenommen.")
            except (OSError, ValueError, KeyError) as ex:
                log(f"„{it['name']}“ ließ sich noch nicht zurücksetzen: {ex}")


def set_file(change: Change, group: str, f: Path, target: Path) -> None:
    """Einzelne Datei (Flugplan) aufnehmen."""
    size = f.stat().st_size
    change["groups"][group] = {"state": READY, "size": size, "count": f.name, "note": "", "items": [
        {"kind": "file", "name": f.name, "where": str(f), "target": str(target), "size": size, "sha": _sha(f)}]}
    change.save()


def partial(change: Change) -> bool:
    """Ein Import brach ab und hat schon etwas in X-Plane ersetzt."""
    return any(i.get("replaced") or i.get("relink") or i.get("begun") for g in change["groups"].values() for i in g["items"])


def discard(change: Change) -> None:
    """Eine nie importierte Änderung samt Arbeitsordner entfernen."""
    if any(g["state"] not in (READY, OPEN) for g in change["groups"].values()):
        raise ValueError("Diese Änderung ist schon in X-Plane oder im Backup.")
    if partial(change):
        raise ValueError("Diese Änderung wurde nur teilweise importiert. Bitte zuerst rückgängig machen.")
    if change.get("folder") and change.folder.name.endswith(change["id"]):
        remove(change.folder, quiet=True)
    change.path.unlink(missing_ok=True)


# ------------------------------------------------------------------ Pakete aus Versionen vor 0.11.0

def _is_old(d: Path) -> bool:
    """Paket einer älteren Version? Ihr Overlay-Paket hatte noch keine Kennzeichnung, nur den festen Namen."""
    return d.name == "yAirportbuilder_Overlays" or any((d / m).is_file() for m in _OLD_MARKS)


def _legacy(settings: dict, root: Path, known: set[str]) -> Change | None:
    groups: dict[str, list[Path]] = {}
    places = [Path(root) / "Custom Scenery"] + ([Path(d)] if (d := str(settings.get("ortho_dir") or "").strip()) else [])
    for place in places:
        try:
            dirs = sorted(d for d in place.iterdir() if d.is_dir())
        except OSError:
            continue
        for d in dirs:
            if os.path.normcase(str(d)) in known or links.is_link(d) or d.name.endswith(_TEMP) or not _is_old(d):
                continue
            n = d.name
            key = ("orthos" if (d / "airportbuilder_ortho.json").is_file() or n.startswith("zAirportbuilder_Ortho_") else "overlays" if n.startswith("yAirportbuilder_Overlays")
                   else "landmarks" if (d / "airportbuilder_landmarken.json").is_file()
                   else "airport" if re.search(r"airportbuilder_\w+$", n, re.I) else None)
            if key:
                groups.setdefault(key, []).append(d)
    if not groups:
        return None
    c = Change(id=LEGACY, title="Vor Version 0.11.0 erzeugt", created="", version="", root=str(root), folder="", events=[], groups={})
    for key, dirs in groups.items():
        items = [{"kind": "pack", "name": d.name, "where": str(d), "target": str(d), "size": folder_size(d), "old": True} for d in dirs]
        c["groups"][key] = {"state": ACTIVE, "items": items, "size": sum(i["size"] for i in items),
                            "count": ", ".join(d.name for d in dirs[:3]) + (" …" if len(dirs) > 3 else ""), "note": ""}
    return c


def adopt_old(settings: dict, root: Path) -> None:
    """Pakete älterer Versionen einmalig in ein eigenes Protokoll aufnehmen."""
    with _lock:
        changes = all_changes()
        known = {os.path.normcase(i[k]) for c in changes for g in c["groups"].values() if g["state"] != GONE
                 for i in g["items"] for k in ("where", "target") if i.get(k)}
        found = _legacy(settings, root, known)
        if found is None:
            return
        old = next((c for c in changes if c["id"] == LEGACY), None)
        if old:
            for key, g in found["groups"].items():
                have = old["groups"].get(key)
                if have is None or have["state"] == GONE:
                    old["groups"][key] = g
                elif have["state"] == ACTIVE:
                    have["items"] += g["items"]
                    have["size"] += g["size"]
            found = old
        found.save()


# ------------------------------------------------------------------ Dateien bewegen

def _beside(p: Path, suffix: str) -> Path:
    return p.with_name(p.name + suffix)


def _finish_move(src: Path, dst: Path) -> None:
    """Reste eines abgebrochenen Umzugs beseitigen. Steht das Ziel, ist die Kopie vollständig, sonst kommt das Original zurück."""
    away = _beside(src, AWAY)
    if not os.path.lexists(dst):
        remove(_beside(dst, PART))
    if os.path.lexists(away):
        if os.path.lexists(dst):
            remove(away)
        elif not os.path.lexists(src):
            os.rename(away, src)


def _settle_item(change: Change, it: dict) -> bool:
    before = dict(it)
    where = Path(it["where"])
    probe = _beside(where, PROBE)
    if it["kind"] == "pack" and not os.path.lexists(where) and _is_data_of(probe, change, it):
        os.rename(probe, where)
    if goes := it.get("goes"):
        _finish_move(where, Path(goes))
        if not os.path.lexists(where) and os.path.lexists(goes):
            it["where"] = goes
        del it["goes"]
    if trash := it.get("trash"):
        remove(Path(trash))
        del it["trash"]
    if it["kind"] != "merge" and it.get("replaced"):
        old, dst = Path(it["replaced"]), Path(it["target"])
        _finish_move(dst, old)
        _finish_move(old, dst)
    return it != before


def _settle(change: Change, root: Path) -> None:
    """Nach einem Abbruch oder Absturz: Protokoll und Festplatte wieder in Einklang bringen.

    Jeder Umzug steht im Protokoll, bevor er beginnt („goes“, „replaced“, „trash“). Was davon geschehen ist, zeigt die Festplatte."""
    scenery_ini.tidy(root)
    if any([_settle_item(change, it) for g in change["groups"].values() for it in g["items"]]):
        change.save()


def _go(change: Change, it: dict, dst: Path, mover: Mover) -> None:
    """Das Eigene eines Eintrags umziehen lassen."""
    it["goes"] = str(dst)
    change.save()
    mover.move(Path(it["where"]), dst)
    it["where"] = str(dst)
    del it["goes"]
    change.save()


def _in_use(name: str) -> ValueError:
    return ValueError(f"„{name}“ ist in Benutzung. Bitte X-Plane beenden und noch einmal versuchen.")


def _check_free(folders: list[Path]) -> None:
    """Vorher merken, dass X-Plane noch Dateien offen hat: umbenennen und gleich zurück."""
    for p in folders:
        if p.is_dir() and not links.is_link(p):
            try:
                os.rename(p, _beside(p, PROBE))
            except PermissionError as ex:
                raise _in_use(p.name) from ex
            os.rename(_beside(p, PROBE), p)


def same_disk(a: Path, b: Path) -> bool:
    return os.stat(a).st_dev == os.stat(b).st_dev


class Mover:
    """Verschiebt Ordner, auch zwischen Laufwerken, und meldet den Fortschritt in Byte."""

    def __init__(self, progress: Callable[[int], None] = lambda n: None) -> None:
        self.progress = progress

    def move(self, src: Path, dst: Path) -> None:
        src, dst = Path(src), Path(dst)
        if dst.exists():
            raise ValueError(f"„{dst}“ gibt es schon, dort wird nichts überschrieben.")
        dst.parent.mkdir(parents=True, exist_ok=True)
        size = folder_size(src)
        if same_disk(src, dst.parent):
            try:
                os.rename(src, dst)
                self.progress(size)
                return
            except PermissionError as ex:
                raise _in_use(src.name) from ex
        free = shutil.disk_usage(dst.parent).free
        if size * 1.02 > free:
            raise ValueError(f"Auf dem Ziellaufwerk ist zu wenig Platz: gebraucht werden {size / 1e9:.1f} GB, frei sind {free / 1e9:.1f} GB.")
        part, away = _beside(dst, PART), _beside(src, AWAY)
        try:
            os.rename(src, away)                    # klappt unter Windows nur, wenn kein Programm eine Datei offen hat
        except PermissionError as ex:
            raise _in_use(src.name) from ex
        try:
            remove(part)
            self._copy(away, part)
            os.rename(part, dst)
        except BaseException:
            remove(part, quiet=True)
            os.rename(away, src)
            raise
        remove(away)

    def _copy(self, src: Path, dst: Path) -> None:
        if src.is_file():
            shutil.copy2(src, dst)
            self.progress(src.stat().st_size)
            return
        dst.mkdir(parents=True)
        for f in sorted(src.rglob("*")):
            t = dst / f.relative_to(src)
            if f.is_dir():
                t.mkdir(parents=True, exist_ok=True)
                continue
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, t)
            if t.stat().st_size != f.stat().st_size:
                raise OSError(f"{f.name} wurde nicht vollständig kopiert")
            self.progress(f.stat().st_size)


def remove(p: Path, quiet: bool = False) -> None:
    p = Path(p)
    if links.is_link(p) and p.is_dir():
        links.drop(p)
    elif p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p, ignore_errors=quiet)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _check_ours(item: dict, change: Change) -> Path:
    """Nur eigene Pakete anfassen: Name wie im Protokoll, kein Verweis, Markierung im Ordner."""
    p = Path(item["where"])
    if p.name != item["name"] or links.is_link(p):
        raise ValueError(f"„{p}“ ist nicht der protokollierte Ordner und bleibt unverändert.")
    if item["kind"] == "file":
        if _sha(p) != item["sha"]:
            raise ValueError(f"„{p.name}“ wurde seither geändert (zum Beispiel im FMS gespeichert) und bleibt unverändert.")
        return p
    try:
        ok = json.loads((p / MARK).read_text(encoding="utf-8")).get("change") in {change["id"], item.get("mark", change["id"])}
    except (OSError, ValueError, AttributeError):
        ok = bool(item.get("old")) and _is_old(p)
    if not ok:
        raise ValueError(f"„{p}“ trägt keine Markierung vom Airportbuilder und bleibt unverändert.")
    return p


# ------------------------------------------------------------------ Importieren

def _target(item: dict, group: str, settings: dict, root: Path) -> Path:
    if item.get("target"):
        return Path(item["target"])
    ext = str(settings.get("ortho_dir") or "").strip()
    base = Path(ext) if ext and group in ("orthos", "overlays") else Path(root) / "Custom Scenery"
    return base / item["name"]


def drop_links(root: Path, folder: Path) -> list[Path]:
    """Verknüpfungen auf einen Ordner entfernen, bevor er selbst umzieht oder gelöscht wird."""
    found = links.to(root, folder)
    for link in found:
        links.drop(link)
    return found


def _finish_links(root: Path, folder: Path, dropped: list[Path], moved: bool) -> None:
    """Nach dem Umzug die Einträge austragen; ist er gescheitert, die Verknüpfungen wieder anlegen."""
    for link in dropped:
        if not moved and not os.path.lexists(link):
            links.make(folder, link)
        elif moved and not os.path.lexists(link):
            scenery_ini.unregister(root, [link])


def _apart(change: Change, it: dict) -> bool:
    """Haben beide Änderungen im selben Paket verschiedene Dateien (Kacheln der gemeinsamen Overlays)?"""
    mine = [i for g in change["groups"].values() for i in g["items"] if os.path.normcase(i.get("target") or "") == os.path.normcase(it["target"])]
    return it["kind"] == "merge" and all(i["kind"] == "merge" and not set(i["before"]) & set(it["before"]) for i in mine)


def _join_overlays(change: Change, it: dict, dst: Path, root: Path) -> None:
    """Overlays liegen alle in einem Paket. Der Import setzt nur die Kacheln dieser Änderung ein, die Rücknahme nimmt nur sie heraus."""
    src = Path(it["where"])
    if it.get("begun") or it["name"] != dst.name or links.same(src, dst):
        return
    if it["kind"] == "pack":
        _check_ours(it, change)
    for f in src.glob("Earth nav data/*/*.dsf.inaktiv"):
        f.replace(f.with_suffix(""))
    tiles = sorted(f.relative_to(src).as_posix() for f in src.glob("Earth nav data/*/*.dsf"))
    before = {rel: _sha(dst / rel) if (dst / rel).is_file() else "" for rel in tiles}
    it.update(kind="merge", target=str(dst), before=before, want=_want(src, before), switch_off="", overlay=True)
    change.save()


def _drop_overlays(it: dict, root: Path, log: Log) -> None:
    """Nach der Rücknahme: abgeschaltete Fassungen dieser Kacheln und ein leeres Paket aufräumen."""
    pack = Path(it["target"])
    for rel, sha in (it.get("after") or {}).items():
        off = pack / (rel + ".inaktiv")
        if not it["before"].get(rel) and off.is_file() and _sha(off) == sha:
            off.unlink()
    if not any(pack.glob("Earth nav data/*/*.dsf*")) and all(f.name == MARK for f in pack.rglob("*") if f.is_file()):
        if scenery_ini.unregister(root, [pack]):
            log("Aus der scenery_packs.ini ausgetragen")
        if pack.is_dir():
            remove(pack)


def _later(change: Change, targets: set[str]) -> str | None:
    """Titel einer später importierten Änderung am selben Ziel: die muss zuerst zurück."""
    me = change.get("imported", {})
    for c in all_changes():
        if c["id"] == change["id"]:
            continue
        for key, g in c["groups"].items():
            broken = any(i.get("begun") for i in g["items"])        # brach mittendrin ab und hat schon etwas ersetzt
            if (g["state"] == ACTIVE or broken) and any(os.path.normcase(i.get("target") or "") in targets and not _apart(change, i) for i in g["items"]):
                if broken or c.get("imported", {}).get(key, 0) > max(me.values(), default=0):
                    return c["title"]
    return None


# Ins Set übernommene Pakete: Die Quellen gehen aus, wenn ihre Landmarken dazukommen, und umgekehrt
_PAIR = (("landmarks", "packs"), ("packs", "landmarks"), ("overlays", "packs"), ("packs", "overlays"))


def _later_lines(change: Change, lines: set[str]) -> str | None:
    """Titel einer später importierten Änderung an denselben Zeilen der scenery_packs.ini."""
    mine = change.get("imported", {}).get("packs", 0)
    return next((c["title"] for c in all_changes() if c["id"] != change["id"] and c.get("root") == change.get("root")
                 and c["groups"].get("packs", {}).get("state") == ACTIVE and c.get("imported", {}).get("packs", 0) > mine
                 and any(lines & set(i.get("lines") or []) for i in c["groups"]["packs"]["items"])), None)


def edited_by(pack: Path) -> str | None:
    """Titel einer importierten Bearbeitung aus dem Reiter „Tools“, die in diesem Paket steckt."""
    me = os.path.normcase(str(pack))
    return next((c["title"] for c in all_changes() if c["groups"].get("packs", {}).get("state") == ACTIVE
                 and any(i["kind"] == "merge" and os.path.normcase(i.get("target") or "") == me for i in c["groups"]["packs"]["items"])), None)


def import_groups(change: Change, groups: list[str], settings: dict, root: Path, log: Log = print,
                  mover: Mover | None = None) -> list[str]:
    """Erzeugte (oder gesicherte) Gruppen nach X-Plane bringen und eintragen."""
    mover = mover or Mover()
    notes: list[str] = []
    from . import landmark_pack
    names = [g for g in LABELS if g in groups and g in change["groups"]]
    _settle(change, root)
    for key in names:
        if change["groups"][key]["state"] not in (READY, SAVED):
            raise ValueError(f"{LABELS[key]}: hier gibt es nichts zu importieren.")
    if "overlays" in names and "orthos" not in names:
        need = change["groups"].get("orthos")
        if need and need["state"] != ACTIVE:
            raise ValueError("Die Overlays gehören zu den Orthos dieser Änderung. Ohne Orthos stünden Straßen und Wälder doppelt. "
                             "Bitte beides zusammen importieren.")
    if any(k in names and o not in names and change["groups"].get(o, {}).get("state") in (READY, SAVED) for k, o in _PAIR):
        raise ValueError(f"{'Die Overlays' if 'overlays' in change['groups'] else 'Die Landmarken'} und das Ausschalten ihrer Quellen gehören zusammen, sonst steht alles doppelt. Bitte beides zusammen importieren.")
    for key in names:
        g = change["groups"][key]
        for it in g["items"]:
            if it.get("target") and it.get("done"):
                continue                                    # nach einem Abbruch schon erledigt
            if key == "overlays":
                _join_overlays(change, it, _target(it, key, settings, root), root)
            if it["kind"] == "merge":
                notes += _merge_in(change, it, log)
            elif it["kind"] in ("ini", "edits"):
                it["begun"] = True
                change.save()
                try:
                    if it["kind"] == "ini":
                        _ini(it, root, True)
                    else:
                        _edits(it, settings, root, True, log)
                except BaseException:                       # beide lassen dann alles, wie es war: später gibt es nichts zurückzunehmen
                    it.pop("begun")
                    change.save()
                    raise
            elif it["kind"] == "shared":                    # die eigene Fassung bleibt, das gemeinsame Paket wird neu geschrieben
                _check_ours(it, change)
                home = landmark_pack.home(settings, root, change) / it["name"]
                if g["state"] == SAVED and Path(it["where"]) != home:
                    _go(change, it, home, mover)
                it["target"], it["begun"] = str(landmark_pack.folder(root)), True
                change.save()
                landmark_pack.rebuild(settings, root, change, True, log)
            else:
                _pack_in(change, it, _target(it, key, settings, root), root, mover)
            it["done"] = True
            change.save()
            log(f"Importiert: {it['name']}")
        if key in PLACE:
            packs = [Path(i["where"]) for i in g["items"] if i["kind"] == "pack"]
            if packs and scenery_ini.register(root, packs, PLACE[key]):
                log("In die scenery_packs.ini eingetragen (die vorige Fassung liegt als .bak daneben)")
            for it in g["items"]:
                if key == "packs" and it.get("was_off"):    # eine neue Fassung bleibt aus, wenn die alte aus war
                    scenery_ini.switch(root, Path(it["where"]), False)
        for it in g["items"]:                   # ersetzte Orthos ausschalten, damit nur die neuen gelten
            off = it.setdefault("disabled", [])
            for d in it.get("replaces_ortho", []):
                if Path(d).is_dir() and os.path.normcase(d) != os.path.normcase(it["where"]) and not scenery_ini.disabled(root, Path(d)):
                    off.append(d)
                    change.save()
                    scenery_ini.switch(root, Path(d), False)
        if key == "overlays":
            packs = [Path(i["target"]) for i in g["items"] if i["kind"] == "merge"]
            if packs and scenery_ini.register(root, packs, PLACE[key]):
                log("In die scenery_packs.ini eingetragen (die vorige Fassung liegt als .bak daneben)")
        for it in g["items"]:
            it.pop("begun", None)
        g["state"] = ACTIVE
        change.setdefault("imported", {})[key] = time.time()
        change.event(f"{LABELS[key]} in X-Plane importiert")
        change.save()
    _tidy(change)
    return notes


def _pack_in(change: Change, it: dict, dst: Path, root: Path, mover: Mover) -> None:
    """Eigenes Paket an seinen Platz bringen. Was dort liegt, wird aufgehoben. Scheitert es, steht alles wieder wie vorher."""
    src = _check_ours(it, change)
    if src == dst:                                          # vor einem Absturz schon angekommen
        return
    replace, fresh = bool(it.get("replace")), "target" not in it
    dropped = [d for d in drop_links(root, src) if d != dst]
    if replace and os.path.lexists(dst) and "was_off" not in it:
        it["was_off"], it["unlisted"] = scenery_ini.disabled(root, dst), not scenery_ini.listed(root, dst)
    if not os.path.lexists(dst) and "stale" not in it and not it.get("begun") and scenery_ini.listed(root, dst):
        it["stale"] = "off" if scenery_ini.disabled(root, dst) else "on"       # Eintrag eines Ordners, den es nicht mehr gibt
    it["target"], it["begun"] = str(dst), True
    change.save()
    try:
        if links.is_link(dst) and replace:                  # Verknüpfung ins Backup: nur sie weicht, nicht der Ordner dahinter
            it["relink"] = str(links.target(dst))
            change.save()
            links.drop(dst)
        elif replace and dst.exists() and not (it.get("replaced") and os.path.lexists(it["replaced"])):
            old = change.folder / "ersetzt" / it["name"]
            remove(old)
            it["replaced"] = str(old)
            change.save()
            mover.move(dst, old)
        _go(change, it, dst, mover)
    except BaseException:
        _settle_item(change, it)
        if Path(it["where"]) != dst:
            if it.get("replaced") and os.path.lexists(it["replaced"]):
                mover.move(Path(it["replaced"]), dst)
            if it.get("relink") and not os.path.lexists(dst):
                links.make(Path(it["relink"]), dst)
            _finish_links(root, src, dropped, False)
            for k in ("replaced", "relink", "was_off", "unlisted", "stale", "begun", *(["target"] if fresh else [])):
                it.pop(k, None)
        change.save()
        raise
    _finish_links(root, src, dropped, True)


def _put(src: Path, f: Path) -> None:
    """Datei in einem Schritt austauschen, es steht nie eine halbe da."""
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = _beside(f, NEW)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, f)
    except PermissionError as ex:
        tmp.unlink(missing_ok=True)
        raise _in_use(f.name) from ex


def _merge_in(change: Change, it: dict, log: Log) -> list[str]:
    """Geänderte Dateien in ein vorhandenes Paket einsetzen; die Originale bleiben im Arbeitsordner der Änderung."""
    src, pack = Path(it["where"]), Path(it["target"])
    keep = change.folder / "ersetzt" / it["name"]
    if not pack.is_dir() and not it.get("overlay"):
        raise ValueError(f"Das Paket „{pack.name}“ gibt es nicht mehr.")
    if it.get("replaced"):                                  # ein früherer Versuch brach ab: erst zurück auf Anfang
        _merge_out(it, log)
    if not src.is_dir() or any((_sha(src / rel) if (src / rel).is_file() else "") != want for rel, want in it.get("want", {}).items()):
        raise ValueError(f"Die vorbereiteten Dateien für „{pack.name}“ fehlen oder sind beschädigt ({src}). Das Paket bleibt unverändert.")
    for rel, want in it["before"].items():
        f = pack / rel
        if (f.is_file() and _sha(f)) != (want or False):
            raise ValueError(f"„{pack.name}“ hat sich seit dem Erzeugen geändert ({rel}). Bitte die Szenerie neu erzeugen.")
    for rel, want in it["before"].items():
        if want:
            (keep / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pack / rel, keep / rel)
            if _sha(keep / rel) != want:
                raise OSError(f"{rel} ließ sich nicht sichern")
    # Alles, was zum Zurücknehmen nötig ist, steht im Protokoll, bevor sich am Paket etwas ändert.
    it["replaced"], it["begun"] = str(keep), True
    it["after"] = {rel: _sha(src / rel) for rel in it["before"] if (src / rel).is_file()}
    it["dirs"] = sorted({d.relative_to(pack).as_posix() for rel in it["after"] for d in (pack / rel).parents
                         if d != pack and pack in d.parents and not d.exists()})
    own = Path(it["switch_off"]) if it.get("switch_off") else None
    if own and (own / "Earth nav data").is_dir():
        it["switched"] = True
    change.save()
    try:
        if it.get("overlay") and not (pack.is_dir() and any(pack.iterdir())):
            pack.mkdir(parents=True, exist_ok=True)
            (pack / MARK).write_text(json.dumps({"change": "gemeinsam", "title": "Overlays", "group": "overlays", "version": __version__}), encoding="utf-8")
        for rel in it["before"]:
            if rel in it["after"]:
                _put(src / rel, pack / rel)
            else:
                (pack / rel).unlink(missing_ok=True)
        if own and custompack.switch_own_package(own, False):
            return [f"Das eigene Paket „{own.name}“ wurde abgeschaltet, damit nichts doppelt steht."]
        return []
    except BaseException:
        if not _merge_out(it, log):
            if it.get("overlay") and pack.is_dir() and not any(f.is_file() and f.name != MARK for f in pack.rglob("*")):
                remove(pack, quiet=True)
            remove(keep, quiet=True)
            for k in ("replaced", "begun"):
                del it[k]
            change.save()
        raise


def _merge_out(it: dict, log: Log) -> list[str]:
    """Paket zurücksetzen, auch wenn nur ein Teil eingesetzt war. Liefert Dateien, die seither jemand geändert hat."""
    from . import pack_items
    pack, keep, after, kept = Path(it["target"]), Path(it["replaced"]), it.get("after") or {}, []
    if not pack.is_dir():
        log(f"Das Paket „{pack.name}“ gibt es nicht mehr. Die ursprünglichen Dateien bleiben in der Sicherung.")
        it.pop("switched", None)
        return [rel for rel, was in it["before"].items() if was]
    aside = pack_items.BACKUP + "/"                         # Sicherung und Stand des Reiters „Tools“ gehören zu den DSF: zuletzt
    for rel, was in sorted(it["before"].items(), key=lambda x: x[0].startswith(aside)):
        f = pack / rel
        _beside(f, NEW).unlink(missing_ok=True)
        now = _sha(f) if f.is_file() else ""
        if now == was:
            continue
        if rel.startswith(aside) and any(k.lower().endswith(".dsf") for k in kept):
            continue                                        # sonst gälte unsere gebliebene Fassung als Original
        if now and now != after.get(rel):
            log(f"{pack.name}: {rel} wurde seither geändert und bleibt, wie es ist.")
            kept.append(rel)
        elif was:
            _put(keep / rel, f)
        else:
            f.unlink()
    dirs = it.get("dirs")
    if dirs is None:                                        # Protokoll aus 0.13.0 und davor
        dirs = {d.relative_to(pack).as_posix() for rel, was in it["before"].items() if not was for d in (pack / rel).parents if pack in d.parents}
    for d in sorted((pack / d for d in dirs), key=lambda d: -len(d.parts)):     # leere Ordner, die nur dafür da waren
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    if it.get("switched"):
        own = Path(it["switch_off"])
        if (own / custompack.OFF).is_dir() and not (own / "Earth nav data").exists():
            (own / custompack.OFF).rename(own / "Earth nav data")
        del it["switched"]
    return kept


# ------------------------------------------------------------------ Rückgängig machen, sichern, löschen

def _take_out(change: Change, it: dict, g: dict, mode: str, dest: Path | None, settings: dict, root: Path, log: Log, mover: Mover) -> None:
    """Das Eigene eines Eintrags sichern oder löschen."""
    p = Path(it["where"])
    if it["kind"] in ("ini", "edits"):
        if g["state"] == ACTIVE or it.get("begun"):
            if it["kind"] == "ini":
                _ini(it, root, False)
            else:
                _edits(it, settings, root, False, log)
        if mode == "backup":
            if p != dest / it["name"] and p.exists():
                _go(change, it, dest / it["name"], mover)
        elif p.exists():
            remove(p)
        return
    if it["kind"] == "merge":
        if it.get("replaced"):
            it["kept"] = _merge_out(it, log)
        if mode == "backup":
            if p != dest / it["name"]:
                _go(change, it, dest / it["name"], mover)
        elif p.exists():
            remove(p)
        return
    if not p.exists():
        log(f"{it['name']} ist nicht mehr da, der Eintrag wird bereinigt.")
        return
    _check_ours(it, change)
    if mode == "backup" and p == dest / it["name"]:         # vor einem Abbruch schon angekommen
        return
    dropped = drop_links(root, p) if g["state"] == SAVED else []
    try:
        if mode == "backup":
            _go(change, it, dest / it["name"], mover)
            log(f"Ins Backup verschoben: {it['name']}")
            return
        trash = _beside(p, TRASH)
        it["trash"] = str(trash)
        change.save()
        try:
            os.rename(p, trash)                             # scheitert, solange X-Plane Dateien offen hat
        except PermissionError as ex:
            raise _in_use(p.name) from ex
    except BaseException:
        _finish_links(root, p, dropped, False)
        raise
    _finish_links(root, p, dropped, True)
    remove(trash)
    del it["trash"]
    mover.progress(it.get("size", 0))
    log(f"Gelöscht: {it['name']}")


def _put_back(change: Change, it: dict, key: str, root: Path, log: Log, mover: Mover) -> None:
    """Was der Import ersetzt hatte, kommt zurück. Das Protokoll vergisst es erst, wenn es wieder an seinem Platz ist."""
    old, relink, off = it.get("replaced"), it.get("relink"), it.get("was_off", False)
    if it["kind"] == "merge":
        if kept := it.pop("kept", []):
            log(f"Die ursprüngliche Fassung von {', '.join(kept)} liegt weiter in {old}.")
        elif old:
            remove(Path(old), quiet=True)
        it.pop("replaced", None)
        return
    dst = Path(it["target"]) if it.get("target") else None
    if old and os.path.lexists(old):
        mover.move(Path(old), dst)
        log(f"Vorherige Fassung wiederhergestellt: {it['name']}")
    if relink and not os.path.lexists(dst):
        if Path(relink).is_dir():
            links.make(Path(relink), dst)
        else:
            log(f"Die frühere Verknüpfung auf „{relink}“ ließ sich nicht wiederherstellen: Der Ordner ist nicht erreichbar.")
    if (old or relink) and os.path.lexists(dst):
        if it.get("unlisted"):
            scenery_ini.unregister(root, [dst])
        elif off:
            scenery_ini.switch(root, dst, False)
        else:
            scenery_ini.register(root, [dst], PLACE[key])
    if old and not os.path.lexists(dst):
        log(f"Die vorige Fassung von „{it['name']}“ liegt nicht mehr in {old} und fehlt jetzt in X-Plane.")
        return
    for k in ("replaced", "relink", "was_off", "unlisted"):
        it.pop(k, None)


def undo_groups(change: Change, groups: list[str], mode: str, settings: dict, root: Path, log: Log = print,
                mover: Mover | None = None) -> None:
    """mode: "backup" (in den Backup-Ordner verschieben) oder "delete" (endgültig löschen)."""
    from . import landmark_pack
    mover = mover or Mover()
    names = [g for g in LABELS if g in groups and g in change["groups"] and change["groups"][g]["state"] != GONE]
    if mode not in ("backup", "delete"):
        raise ValueError("Unbekannte Aktion.")
    dest = backup_dir(settings)
    if mode == "backup":
        if dest is None:
            raise ValueError("Es ist kein Backup-Verzeichnis eingerichtet oder das Backup ist ausgeschaltet (Einstellungen).")
        if any(change["groups"][g]["state"] in (SAVED, OPEN) and not any(i.get("begun") for i in change["groups"][g]["items"]) for g in names):
            raise ValueError("Unfertige oder schon gesicherte Gruppen lassen sich nicht ins Backup verschieben.")
        dest = dest / f"{slug(change['title'])}_{change['id']}"
    over = change["groups"].get("overlays")
    if "orthos" in names and change["groups"]["orthos"]["state"] == ACTIVE and over and over["state"] == ACTIVE and "overlays" not in names:
        raise ValueError("Ohne die Orthos stünden Straßen und Wälder doppelt. Bitte die Overlays mit auswählen.")
    if any(k in names and change["groups"][k]["state"] == ACTIVE and o not in names and change["groups"].get(o, {}).get("state") == ACTIVE for k, o in _PAIR):
        raise ValueError(f"{'Die Overlays' if 'overlays' in change['groups'] else 'Die Landmarken'} und das Ausschalten ihrer Quellen gehören zusammen. Bitte beides zusammen auswählen.")
    for i in (i for g in names for i in change["groups"][g]["items"] if i["kind"] == "pack" and i.get("replaced") and not i.get("away")):
        if i.get("target") and Path(i["where"]) == Path(i["target"]) and not os.path.lexists(i["replaced"]):
            raise ValueError(f"Die vorige Fassung von „{i['name']}“ liegt in {i['replaced']} und ist nicht erreichbar. Ist das Laufwerk angeschlossen? "
                             "Ohne sie würde das Paket ganz fehlen, deshalb bleibt alles, wie es ist.")
    targets = {os.path.normcase(i["target"]) for g in names if change["groups"][g]["state"] == ACTIVE
               for i in change["groups"][g]["items"] if i.get("target") and (i.get("replaced") or i["kind"] == "merge" or i.get("replace") or g in ("packs", "overlays"))}
    if targets and (title := _later(change, targets)):
        raise ValueError(f"„{title}“ baut darauf auf. Bitte zuerst diese spätere Änderung rückgängig machen.")
    lines = {x for g in names for i in change["groups"][g]["items"] if change["groups"][g]["state"] == ACTIVE or i.get("begun") for x in i.get("lines") or []}
    if lines and (title := _later_lines(change, lines)):
        raise ValueError(f"„{title}“ hat danach dieselben Einträge geändert. Bitte zuerst diese spätere Änderung rückgängig machen.")

    _settle(change, root)
    _check_free([Path(i["where"]) for g in names if change["groups"][g]["state"] == ACTIVE for i in change["groups"][g]["items"] if i["kind"] == "pack"])
    for key in names:
        g = change["groups"][key]
        active = g["state"] == ACTIVE or any(i.get("begun") for i in g["items"])       # auch ein abgebrochener Import
        if active and any(i["kind"] == "shared" for i in g["items"]):
            landmark_pack.rebuild(settings, root, change, False, log)
        for it in g["items"]:
            if not it.get("away") or (it["away"] == "backup" and mode == "delete"):     # nach einem Abbruch nicht noch einmal
                _take_out(change, it, g, mode, dest, settings, root, log, mover)
                it["away"] = mode
                change.save()
            if it.get("overlay") and active:
                _drop_overlays(it, root, log)
            _put_back(change, it, key, root, log, mover)
            it["done"] = False
            change.save()
        if active and key in PLACE:
            packs = {Path(i.get("target") or i["where"]): i.get("stale") for i in g["items"] if i["kind"] == "pack"}
            gone = [p for p in packs if not os.path.lexists(p)]
            for p in gone:
                if packs[p] == "off":
                    scenery_ini.switch(root, p, False)
            gone = [p for p in gone if not packs[p]]
            if gone and scenery_ini.unregister(root, gone):
                log("Aus der scenery_packs.ini ausgetragen")
        if active:
            for it in g["items"]:
                for d in it.pop("disabled", []):
                    if Path(d).is_dir() and scenery_ini.switch(root, Path(d), True):
                        log(f"Wieder eingeschaltet: {Path(d).name}")
        for it in g["items"]:
            it.pop("away", None)
            it.pop("begun", None)
            it.pop("stale", None)
        g["state"] = SAVED if mode == "backup" else GONE
        change.get("imported", {}).pop(key, None)
        change.event(f"{LABELS[key]} " + ("ins Backup verschoben" if mode == "backup" else "endgültig gelöscht"))
        change.save()
    _tidy(change)
    if dest is not None and mode == "delete":
        d = dest / f"{slug(change['title'])}_{change['id']}"
        _rmdir_empty(d)


def _rmdir_empty(p: Path) -> None:
    try:
        for d in sorted((x for x in p.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
            if not any(d.iterdir()):
                d.rmdir()
        if p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    except OSError:
        pass


def _tidy(change: Change) -> None:
    for f in [change.get("folder"), *change.get("old_folders", [])]:
        if f:
            _rmdir_empty(Path(f))


def forget(change: Change) -> None:
    """Protokoll entfernen, wenn von der Änderung nichts mehr übrig ist."""
    if any(g["state"] != GONE for g in change["groups"].values()):
        raise ValueError("Von dieser Änderung ist noch etwas vorhanden. Bitte zuerst alles löschen.")
    _tidy(change)
    change.path.unlink(missing_ok=True)


# ------------------------------------------------------------------ Archiv

NEW_HINT = " Bitte „Neuen Eintrag anlegen“ wählen."
NO_REGION = "Ohne Region"
_TILE = re.compile(r"([+-]\d{2})([+-]\d{3})")
# (Name, Süd, Nord, West, Ost), geprüft wird die Kachelmitte; der erste Treffer gilt, engere Kästen stehen vorn
REGIONS = (
    ("Ibiza", 38.0, 39.9, 1.0, 2.0), ("Mallorca", 39.0, 40.0, 2.0, 4.0), ("Menorca", 39.0, 40.9, 3.0, 5.0),
    ("Kanaren", 27.0, 30.0, -19.0, -13.0), ("Hamburg", 53.4, 53.6, 9.0, 10.0),
    ("Schleswig-Holstein", 54.0, 55.1, 8.0, 11.0), ("Nordrhein-Westfalen", 50.4, 51.9, 6.0, 9.0),
    ("Niederlande", 51.0, 53.6, 3.0, 7.0), ("Belgien", 49.4, 51.4, 2.0, 6.0), ("Niedersachsen", 52.0, 54.0, 7.0, 11.0),
    ("Schweiz", 45.9, 47.6, 6.0, 10.0), ("Baden-Württemberg", 47.6, 49.9, 7.6, 10.0), ("Rheinland-Pfalz", 49.0, 50.9, 6.0, 8.0),
    ("Hessen", 49.6, 51.6, 8.0, 10.0), ("Thüringen", 50.4, 51.6, 10.0, 12.0), ("Bayern", 47.6, 50.6, 9.6, 13.6),
    ("Mecklenburg-Vorpommern", 53.0, 54.9, 11.0, 14.5), ("Brandenburg", 52.0, 53.6, 11.6, 15.0),
    ("Sachsen-Anhalt", 51.0, 53.0, 11.0, 12.0), ("Sachsen", 50.4, 51.6, 12.0, 15.0), ("Österreich", 46.4, 49.0, 9.6, 17.0),
    ("Tschechien", 48.6, 51.0, 12.0, 19.0), ("Dänemark", 54.6, 58.0, 8.0, 13.0), ("Polen", 49.0, 55.0, 14.0, 24.0),
    ("Großbritannien", 49.9, 61.0, -6.0, 1.9), ("Irland", 51.0, 56.0, -11.0, -6.0), ("Portugal", 36.5, 42.0, -10.0, -7.0),
    ("Korsika", 41.0, 43.0, 8.0, 10.0), ("Spanien", 36.0, 43.0, -10.0, 4.0), ("Frankreich", 42.0, 51.2, -5.0, 7.6),
    ("Italien", 36.0, 47.0, 7.0, 19.0), ("Kroatien", 42.0, 46.6, 13.0, 20.0), ("Griechenland", 34.0, 42.0, 19.0, 29.0),
)


def _tiles_of(change: Change) -> list[str]:
    found: list[str] = []
    for g in change["groups"].values():
        for it in g["items"]:
            if m := _TILE.search(it.get("name", "")):
                found.append(m[0])
                continue
            try:
                found += [m[0] for f in (Path(it["where"]) / "Earth nav data").glob("*/*.dsf*") if (m := _TILE.match(f.name))]
            except OSError:
                pass
    return found


def region_of(tile: str) -> str:
    m = _TILE.fullmatch(tile)
    lat, lon = int(m[1]) + .5, int(m[2]) + .5
    return next((n for n, s, no, w, o in REGIONS if s <= lat <= no and w <= lon <= o), tile)


def region(change: Change) -> str:
    """Region der Änderung. Einmal aus den Kacheln bestimmt, steht sie in der Protokolldatei."""
    if change.get("region"):
        return change["region"]
    names = [region_of(t) for t in _tiles_of(change)]
    if not names:
        return NO_REGION                                    # nicht merken: vielleicht fehlt nur das Laufwerk
    best = max(sorted(set(names)), key=names.count)
    if not finished(change):                                # kann noch neu erzeugt werden
        return best
    change["region"] = best
    with _lock:                                             # frisch lesen: eine laufende Aufgabe kann weiter sein
        try:
            fresh = load(change["id"])
            fresh["region"] = change["region"]
            fresh.save()
        except (ValueError, OSError):
            pass
    return change["region"]


def finished(change: Change) -> bool:
    return any(g["state"] in (ACTIVE, SAVED) for g in change["groups"].values())


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(p))


def _overlap(a: dict, b: dict) -> bool:
    """Betreffen zwei Gruppen dasselbe Ziel in X-Plane? Das gemeinsame Landmarkenpaket zählt nur bei gleichen Landmarken."""
    if GONE in (a["state"], b["state"]):
        return False
    for x in a["items"]:
        for y in b["items"]:
            if x.get("target") and y.get("target") and _norm(x["target"]) == _norm(y["target"]):
                if "shared" not in (x["kind"], y["kind"]) or set(x.get("ids", [])) & set(y.get("ids", [])):
                    return True
    return False


def same_target(a: Change, b: Change) -> bool:
    return a.get("root") == b.get("root") and any(_overlap(g, b["groups"][k]) for k, g in a["groups"].items() if k in b["groups"])


def _latest(change: Change) -> float:
    return max(change.get("imported", {}).values(), default=0)


def _is_data_of(folder: Path, change: Change, item: dict) -> bool:
    """Liegt in diesem Ordner das, was die Änderung selbst erzeugt hat?"""
    try:
        return json.loads((folder / MARK).read_text(encoding="utf-8")).get("change") in {change["id"], item.get("mark", change["id"])}
    except (OSError, ValueError, AttributeError):
        return bool(item.get("old")) and _is_old(folder)


def merge(new: Change, old: Change, others: list[Change]) -> Change:
    """Der neue Eintrag überschreibt den alten. Rechnet nur und ändert nichts an den Dateien.

    Das Ergebnis hat die Kennung und die Daten der neuen Änderung, den Namen der alten und kennt als „vorher“, was vor der
    alten da war. Was nur die alte betrifft, wird übernommen. Überholtes steht unter „drop“ und wird erst nach dem
    Speichern entfernt. others: alle übrigen Änderungen."""
    res, old = Change(copy.deepcopy(dict(new))), Change(copy.deepcopy(dict(old)))
    for c in (res, old):
        for g in c["groups"].values():
            if any(i.get("away") or (g["state"] != ACTIVE and (i.get("done") or i.get("replaced") or i.get("relink") or i.get("begun")))
                   for i in g["items"]):
                raise ValueError(f"„{c['title']}“ wurde nur teilweise importiert oder zurückgenommen." + NEW_HINT)
    drop: list[dict] = res.get("drop", [])
    carried: set[str] = set()
    for key, og in old["groups"].items():
        if og["state"] == GONE:
            continue
        ng = res["groups"].get(key)
        if ng is None or ng["state"] == GONE:
            res["groups"][key] = og
            for it in og["items"]:
                it["mark"] = it.get("mark", old["id"])
            if key in old.get("imported", {}):
                res.setdefault("imported", {})[key] = old["imported"][key]
            if og["state"] == ACTIVE:
                carried |= {_norm(i["target"]) for i in og["items"] if i.get("target") and not i.get("overlay")}
            continue
        mine = {_norm(i["target"]): i for i in ng["items"] if i.get("target")}
        rest = [i for i in og["items"] if not (i.get("target") and _norm(i["target"]) in mine) or key == "overlays" and _apart(res, i)]
        pairs = [(mine[_norm(i["target"])], i) for i in og["items"] if i not in rest]
        if any(i["kind"] in ("merge", "shared", "ini", "edits") for pair in pairs for i in pair):
            raise ValueError(f"{LABELS[key]}: Änderungen an gemeinsamen oder fremden Paketen lassen sich nicht zusammenführen." + NEW_HINT)
        if (og["state"] == ACTIVE and ng["state"] != ACTIVE) or (og["state"] == SAVED and ng["state"] not in (ACTIVE, SAVED)):
            raise ValueError(f"{LABELS[key]}: Der neue Stand ist nicht so weit wie der alte. Bitte ihn zuerst importieren." + " Oder „Neuen Eintrag anlegen“ wählen.")
        if rest and (og["state"] != ng["state"] or any(i["kind"] not in ("pack", "file") and not i.get("overlay") for i in rest + ng["items"])):
            raise ValueError(f"{LABELS[key]}: Alter und neuer Eintrag decken sich nur teilweise und stehen verschieden." + NEW_HINT)
        for it, was in pairs:
            _merge_item(res, old, key, it, was, ng["state"], og["state"], drop)
        if og["state"] == ACTIVE:                           # was der alte Import ausgeschaltet hatte
            extra = [d for i in og["items"] for d in i.get("disabled", [])]
            if extra:
                first = ng["items"][0]
                first["disabled"] = list(dict.fromkeys(first.get("disabled", []) + extra))
        for it in rest:
            it["mark"] = it.get("mark", old["id"])
            if og["state"] == ACTIVE and it.get("target") and not it.get("overlay"):
                carried.add(_norm(it["target"]))
        ng["items"] = ng["items"] + rest
        ng["size"] = sum(i["size"] for i in ng["items"])
    since = _latest(old)
    for m in others:                                        # baut etwas Drittes auf dem auf, was nur übernommen wird?
        if m["id"] in (new["id"], old["id"]):
            continue
        for k, g in m["groups"].items():
            if g["state"] == ACTIVE and since < m.get("imported", {}).get(k, 0) < _latest(new) \
                    and any(_norm(i["target"]) in carried for i in g["items"] if i.get("target")):
                raise ValueError(f"„{m['title']}“ baut auf dem alten Eintrag auf." + NEW_HINT)
    for k in ("icao", "landmarks", "landmark_groups"):
        if not res.get(k) and old.get(k):
            res[k] = old[k]
    res.pop("region", None)
    res["title"] = old["title"]
    res["old_folders"] = list(dict.fromkeys(f for f in [*res.get("old_folders", []), *old.get("old_folders", []), old.get("folder")] if f))
    res["absorbs"] = [*res.get("absorbs", []), old["id"]]
    res["drop"] = drop
    res["events"] = old.get("events", []) + res.get("events", [])
    res.event(f"Archiveintrag „{old['title']}“ überschrieben")
    return res


def _merge_item(res: Change, old: Change, key: str, it: dict, was: dict, state: str, old_state: str, drop: list[dict]) -> None:
    """it (neu) ersetzt was (alt) am selben Ziel."""
    mine = it.get("replaced")
    if old_state == ACTIVE:
        # Beim neuen Import lag dort das Paket der alten Änderung. Deren „vorher“ ist das eigentliche Original.
        if res.get("imported", {}).get(key, 0) < old.get("imported", {}).get(key, 0) or it.get("relink"):
            raise ValueError(f"{LABELS[key]}: „{res['title']}“ baut nicht auf dem Archiveintrag auf." + NEW_HINT)
        if mine and os.path.lexists(mine):
            if not _is_data_of(Path(mine), old, was):
                raise ValueError(f"{LABELS[key]}: Zwischen beiden Ständen liegt noch etwas anderes." + NEW_HINT)
            drop.append({"path": mine, "marks": [old["id"], was.get("mark", old["id"])], "old": bool(was.get("old"))})
        for k in ("replaced", "relink", "was_off", "unlisted", "stale"):
            it.pop(k, None)
            if k in was:
                it[k] = was[k]
    else:
        # Die alte Änderung hatte ihr Original schon zurückgelegt, die neue hat es beim Import selbst aufgehoben.
        if mine and os.path.lexists(mine) and _is_data_of(Path(mine), old, was):
            raise ValueError(f"{LABELS[key]}: Zwischen beiden Ständen liegt noch etwas anderes." + NEW_HINT)
        if it.get("relink") and _norm(it["relink"]) == _norm(was["where"]):  # Verknüpfung auf die überholte Fassung
            it.pop("relink")
            it.pop("was_off", None)
            it.pop("unlisted", None)
        if _norm(was["where"]) != _norm(it["where"]):
            drop.append({"path": was["where"], "marks": [old["id"], was.get("mark", old["id"])], "old": bool(was.get("old")),
                         "sha": was.get("sha", "")})
    if it.get("replace") or was.get("replace"):
        it["replace"] = True
    if off := list(dict.fromkeys(it.get("replaces_ortho", []) + was.get("replaces_ortho", []))):
        it["replaces_ortho"] = off


def finish_merges() -> None:
    """Nach dem Zusammenführen aufräumen; holt nach, was ein Abbruch offen ließ. Erst ist der neue Eintrag gespeichert."""
    with _lock:
        for c in all_changes():
            if not c.get("absorbs") and not c.get("drop"):
                continue
            for ident in c.get("absorbs", []):
                (log_dir() / f"{ident}.json").unlink(missing_ok=True)
            used = {_norm(i[k]) for x in all_changes() for g in x["groups"].values() if g["state"] != GONE
                    for i in g["items"] for k in ("where", "target", "replaced", "relink") if i.get(k)}
            left = []
            for d in c.get("drop", []):
                try:
                    _discard_old(d, used, Path(c["root"]))
                except OSError:
                    left.append(d)                          # in Benutzung: beim nächsten Mal
            c.pop("absorbs", None)
            c.pop("drop", None)
            if left:
                c["drop"] = left
            c.save()


def _discard_old(d: dict, used: set[str], root: Path) -> None:
    """Überholte eigene Daten entfernen. Im Zweifel bleiben sie liegen."""
    p = Path(d["path"])
    if _norm(p) in used or links.is_link(p) or not os.path.lexists(p) or links.to(root, p):
        return
    if p.is_file():
        if _sha(p) != d.get("sha"):
            return
    else:
        try:
            ours = json.loads((p / MARK).read_text(encoding="utf-8")).get("change") in d["marks"]
        except (OSError, ValueError, AttributeError):
            ours = d.get("old") and _is_old(p)
        if not ours:
            return
    remove(p)
    try:
        p.parent.rmdir()                                    # nur, wenn leer
    except OSError:
        pass


def archive(ids: list[str], mode: str = "") -> dict:
    """Ins Archiv. Steht dort schon etwas zum selben Ziel und mode ist leer, wird nichts geändert und gefragt.
    mode "new": eigener Eintrag, "replace": der Archiveintrag wird überschrieben."""
    if mode not in ("", "replace", "new"):
        raise ValueError("Unbekannte Aktion.")
    with _lock:
        finish_merges()
        todo = [c for c in (load(i) for i in dict.fromkeys(ids)) if not c.get("archived")]
        for c in todo:
            if not finished(c):
                raise ValueError(f"„{c['title']}“ ist noch nicht fertig: Ins Archiv kommt nur, was importiert oder im Backup ist.")
        todo.sort(key=_latest)
        every = all_changes()
        pool = [c for c in every if c.get("archived")]
        if mode == "":
            hits = [{"id": c["id"], "title": c["title"], "old": {"id": o["id"], "title": o["title"], "archived": o["archived"]}}
                    for c in todo for o in pool if same_target(c, o)]
            if hits:
                return {"conflicts": hits}
        now = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
        plan = []                       # erst alles rechnen: geht eines nicht, bleibt alles, wie es ist
        for c in todo:
            if mode == "replace":
                # der jüngste Stand liegt obenauf und wird zuerst zusammengeführt
                for o in sorted((o for o in pool if same_target(c, o)), key=_latest, reverse=True):
                    others = [x for x in every if x["id"] not in (c["id"], o["id"])]
                    pool = [x for x in pool if x["id"] != c["id"]]
                    c = merge(c, o, others)
                    every = [c if x["id"] == c["id"] else x for x in others]
                    pool = [x for x in pool if x["id"] != o["id"]]
                    c["archived"] = now
                    pool.append(c)          # ein zweiter Eintrag desselben Aufrufs trifft auf das Ergebnis
            c["archived"] = now
            plan.append(c)
        for c in plan:
            c.save()                    # das Protokoll kennt die Originale, bevor irgendetwas entfernt wird
            finish_merges()
        return {"archived": [c["id"] for c in plan]}


def unarchive(ids: list[str]) -> None:
    with _lock:
        for c in [load(i) for i in ids]:
            if c.pop("archived", None):
                c.save()
