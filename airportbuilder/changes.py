"""Änderungsprotokoll: Szenerie erst erzeugen, dann importieren, später rückgängig machen oder sichern.

Alles Erzeugte landet zuerst in einem Arbeitsordner außerhalb von Custom Scenery. Jede Änderung hat eine
Protokolldatei (JSON) neben den Einstellungen und besteht aus Gruppen (Orthos, Overlays, Landmarken, ...), die sich
einzeln importieren, zurücknehmen, sichern und löschen lassen. Gelöscht wird nur, was das Protokoll als eigenes
Paket ausweist und was im Ordner selbst die Markierung trägt."""

from __future__ import annotations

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

from . import __version__, custompack, links, scenery_ini
from .settings import settings_path

Log = Callable[[str], None]
MARK = "airportbuilder_paket.json"
LABELS = {"airport": "Airport", "orthos": "Orthos", "overlays": "Overlays (Straßen, Wälder, Autogen)",
          "landmarks": "Landmarken", "flightplan": "Flugplan"}
PLACE = {"airport": "top", "landmarks": "top", "overlays": "overlay", "orthos": "ortho"}
# Zustand einer Gruppe
OPEN, READY, ACTIVE, SAVED, GONE = "unfertig", "erzeugt", "importiert", "backup", "geloescht"
LEGACY = "alt"
_OLD_MARKS = ("airportbuilder_ortho.json", "airportbuilder_landmarken.json", "airportbuilder_report.json",
              "README_Airportbuilder.txt")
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
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".neu")
            tmp.write_text(json.dumps(self, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def event(self, text: str) -> None:
        self.setdefault("events", []).append({"time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "text": text})

    @property
    def folder(self) -> Path:
        return Path(self["folder"])


def load(ident: str) -> Change:
    if not re.fullmatch(r"[\w-]+", ident):
        raise ValueError("Diese Änderung gibt es nicht.")
    try:
        return Change(json.loads((log_dir() / f"{ident}.json").read_text(encoding="utf-8")))
    except (OSError, ValueError) as ex:
        raise ValueError("Diese Änderung gibt es nicht (mehr).") from ex


def all_changes() -> list[Change]:
    out = []
    for f in sorted(log_dir().glob("*.json"), reverse=True):
        try:
            c = Change(json.loads(f.read_text(encoding="utf-8")))
            if isinstance(c.get("groups"), dict) and c.get("id") == f.stem:
                out.append(c)
        except (OSError, ValueError, TypeError):
            continue
    return out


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
        title = base = title if day in title else f"{title}_{day}"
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


def set_merge(change: Change, group: str, new: Path, pack: Path, count: str = "", switch_off: Path | None = None) -> None:
    """Geänderte Dateien für ein vorhandenes Paket eines anderen Herstellers aufnehmen."""
    before = custompack.differences(pack, new)
    if not before:
        raise ValueError("Am vorhandenen Paket gibt es nichts zu ändern.")
    size = folder_size(new)
    change["groups"][group] = {"state": READY, "size": size, "count": count, "note": f"Ändert das Paket „{pack.name}“.", "items": [
        {"kind": "merge", "name": pack.name, "where": str(new), "target": str(pack), "size": size, "before": before,
         "switch_off": str(switch_off) if switch_off else ""}]}
    change.event(f"{LABELS[group]} erzeugt" + (f": {count}" if count else ""))
    change.save()


def set_file(change: Change, group: str, f: Path, target: Path) -> None:
    """Einzelne Datei (Flugplan) aufnehmen."""
    size = f.stat().st_size
    change["groups"][group] = {"state": READY, "size": size, "count": f.name, "note": "", "items": [
        {"kind": "file", "name": f.name, "where": str(f), "target": str(target), "size": size, "sha": _sha(f)}]}
    change.save()


def partial(change: Change) -> bool:
    """Ein Import brach ab und hat schon etwas in X-Plane ersetzt."""
    return any(i.get("replaced") or i.get("relink") for g in change["groups"].values() for i in g["items"])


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
            if os.path.normcase(str(d)) in known or links.is_link(d) or not _is_old(d):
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
        if os.stat(src).st_dev == os.stat(dst.parent).st_dev:
            try:
                os.rename(src, dst)
                self.progress(size)
                return
            except PermissionError as ex:
                raise ValueError(f"„{src.name}“ ist in Benutzung. Bitte X-Plane beenden und noch einmal versuchen.") from ex
        free = shutil.disk_usage(dst.parent).free
        if size * 1.02 > free:
            raise ValueError(f"Auf dem Ziellaufwerk ist zu wenig Platz: gebraucht werden {size / 1e9:.1f} GB, frei sind {free / 1e9:.1f} GB.")
        part, away = dst.with_name(dst.name + ".teil"), src.with_name(src.name + ".wird_verschoben")
        try:
            os.rename(src, away)                    # klappt unter Windows nur, wenn kein Programm eine Datei offen hat
        except PermissionError as ex:
            raise ValueError(f"„{src.name}“ ist in Benutzung. Bitte X-Plane beenden und noch einmal versuchen.") from ex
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
        ok = json.loads((p / MARK).read_text(encoding="utf-8")).get("change") == change["id"]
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


def _later(change: Change, targets: set[str]) -> str | None:
    """Titel einer später importierten Änderung am selben Ziel: die muss zuerst zurück."""
    me = change.get("imported", {})
    for c in all_changes():
        if c["id"] == change["id"]:
            continue
        for key, g in c["groups"].items():
            if g["state"] == ACTIVE and any(os.path.normcase(i.get("target") or "") in targets for i in g["items"]):
                if c.get("imported", {}).get(key, 0) > max(me.values(), default=0):
                    return c["title"]
    return None


def import_groups(change: Change, groups: list[str], settings: dict, root: Path, log: Log = print,
                  mover: Mover | None = None) -> list[str]:
    """Erzeugte (oder gesicherte) Gruppen nach X-Plane bringen und eintragen."""
    mover = mover or Mover()
    notes: list[str] = []
    from . import landmark_pack
    names = [g for g in LABELS if g in groups and g in change["groups"]]
    for key in names:
        if change["groups"][key]["state"] not in (READY, SAVED):
            raise ValueError(f"{LABELS[key]}: hier gibt es nichts zu importieren.")
    if "overlays" in names and "orthos" not in names:
        need = change["groups"].get("orthos")
        if need and need["state"] != ACTIVE:
            raise ValueError("Die Overlays gehören zu den Orthos dieser Änderung. Ohne Orthos stünden Straßen und Wälder doppelt. "
                             "Bitte beides zusammen importieren.")
    for key in names:
        g = change["groups"][key]
        for it in g["items"]:
            if it.get("target") and it.get("done"):
                continue                                    # nach einem Abbruch schon erledigt
            if it["kind"] == "merge":
                notes += _merge_in(change, it)
            elif it["kind"] == "shared":                    # die eigene Fassung bleibt, das gemeinsame Paket wird neu geschrieben
                src = _check_ours(it, change)
                home = landmark_pack.home(settings, root, change) / it["name"]
                if g["state"] == SAVED and src != home:
                    mover.move(src, home)
                    it["where"] = str(home)
                    change.save()
                landmark_pack.rebuild(settings, root, change, True, log)
                it["target"] = str(landmark_pack.folder(root))
            else:
                src, dst = _check_ours(it, change), _target(it, key, settings, root)
                dropped = [d for d in drop_links(root, src) if d != dst]
                if it.get("replace") and os.path.lexists(dst):
                    it["was_off"] = scenery_ini.disabled(root, dst)
                if links.is_link(dst) and it.get("replace"):    # Verknüpfung ins Backup: nur sie weicht, nicht der Ordner dahinter
                    it["relink"] = str(links.target(dst))
                    links.drop(dst)
                    change.save()
                if dst.exists() and it.get("replace"):
                    old = change.folder / "ersetzt" / it["name"]
                    remove(old)
                    mover.move(dst, old)
                    it["replaced"] = str(old)
                    change.save()
                try:
                    mover.move(src, dst)
                except BaseException:
                    _finish_links(root, src, dropped, False)
                    if it.get("replaced"):
                        mover.move(Path(it["replaced"]), dst)
                        del it["replaced"]
                        change.save()
                    if it.get("relink"):
                        links.make(Path(it.pop("relink")), dst)
                        change.save()
                    raise
                it["where"], it["target"] = str(dst), str(dst)
                _finish_links(root, src, dropped, True)
            it["done"] = True
            change.save()
            log(f"Importiert: {it['name']}")
        if key in PLACE:
            packs = [Path(i["where"]) for i in g["items"] if i["kind"] == "pack"]
            if packs and scenery_ini.register(root, packs, PLACE[key]):
                log("In die scenery_packs.ini eingetragen (die vorige Fassung liegt als .bak daneben)")
        for it in g["items"]:                   # ersetzte Orthos ausschalten, damit nur die neuen gelten
            it["disabled"] = [d for d in it.get("replaces_ortho", [])
                              if Path(d).is_dir() and os.path.normcase(d) != os.path.normcase(it["where"]) and scenery_ini.switch(root, Path(d), False)]
        if key == "overlays":
            for it in g["items"]:
                for f in Path(it["where"]).glob("Earth nav data/*/*.dsf.inaktiv"):
                    f.replace(f.with_suffix(""))
        g["state"] = ACTIVE
        change.setdefault("imported", {})[key] = time.time()
        change.event(f"{LABELS[key]} in X-Plane importiert")
        change.save()
    _tidy(change)
    return notes


def _merge_in(change: Change, it: dict) -> list[str]:
    """Geänderte Dateien in ein vorhandenes Paket einsetzen; die Originale bleiben im Arbeitsordner der Änderung."""
    src, pack = Path(it["where"]), Path(it["target"])
    keep = change.folder / "ersetzt" / it["name"]
    if not pack.is_dir():
        raise ValueError(f"Das Paket „{pack.name}“ gibt es nicht mehr.")
    for rel, want in it["before"].items():
        f = pack / rel
        if (f.is_file() and _sha(f)) != (want or False):
            raise ValueError(f"„{pack.name}“ hat sich seit dem Erzeugen geändert ({rel}). Bitte die Szenerie neu erzeugen.")
    saved = {}
    for rel in it["before"]:
        if (pack / rel).is_file():
            (keep / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pack / rel, keep / rel)
            saved[rel] = True
    it["saved"], it["replaced"] = saved, str(keep)
    change.save()
    after = {}
    for rel in it["before"]:
        if (src / rel).is_file():
            (pack / rel).parent.mkdir(parents=True, exist_ok=True)
            tmp = (pack / rel).with_name((pack / rel).name + ".neu")
            shutil.copy2(src / rel, tmp)
            os.replace(tmp, pack / rel)
            after[rel] = _sha(pack / rel)
        elif (pack / rel).is_file():
            (pack / rel).unlink()
    it["after"] = after
    own = it.get("switch_off")
    if own and custompack.switch_own_package(Path(own), False):
        it["switched"] = True
        return [f"Das eigene Paket „{Path(own).name}“ wurde abgeschaltet, damit nichts doppelt steht."]
    return []


def _merge_out(it: dict, log: Log) -> None:
    pack, keep = Path(it["target"]), Path(it["replaced"])
    for rel in it["before"]:
        f, now = pack / rel, it["after"].get(rel)
        if f.is_file() and _sha(f) != now:
            log(f"{pack.name}: {rel} wurde seither geändert und bleibt, wie es ist.")
            continue
        if it["saved"].get(rel):
            f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(keep / rel, f)
        elif f.is_file():
            f.unlink()
            for d in f.parents:                             # leere Ordner, die nur dafür da waren
                if d == pack or any(d.iterdir()):
                    break
                d.rmdir()
    if it.pop("switched", False):
        own = Path(it["switch_off"])
        if (own / custompack.OFF).is_dir() and not (own / "Earth nav data").exists():
            (own / custompack.OFF).rename(own / "Earth nav data")


# ------------------------------------------------------------------ Rückgängig machen, sichern, löschen

def _take_out(change: Change, it: dict, g: dict, mode: str, dest: Path | None, root: Path, log: Log, mover: Mover) -> None:
    """Das Eigene eines Eintrags sichern oder löschen."""
    p = Path(it["where"])
    if it["kind"] == "merge":
        if g["state"] == ACTIVE and it.get("done"):
            _merge_out(it, log)
        if mode == "backup":
            mover.move(p, dest / it["name"])
            it["where"] = str(dest / it["name"])
        elif p.exists():
            remove(p)
        return
    if not p.exists():
        log(f"{it['name']} ist nicht mehr da, der Eintrag wird bereinigt.")
        return
    _check_ours(it, change)
    dropped = drop_links(root, p) if g["state"] == SAVED else []
    try:
        if mode == "backup":
            mover.move(p, dest / it["name"])
            it["where"] = str(dest / it["name"])
            log(f"Ins Backup verschoben: {it['name']}")
            return
        trash = p.with_name(p.name + ".wird_geloescht")
        try:
            os.rename(p, trash)                             # scheitert, solange X-Plane Dateien offen hat
        except PermissionError as ex:
            raise ValueError(f"„{p.name}“ ist in Benutzung. Bitte X-Plane beenden und noch einmal versuchen.") from ex
    except BaseException:
        _finish_links(root, p, dropped, False)
        raise
    _finish_links(root, p, dropped, True)
    remove(trash)
    mover.progress(it.get("size", 0))
    log(f"Gelöscht: {it['name']}")


def _put_back(change: Change, it: dict, key: str, root: Path, log: Log, mover: Mover) -> None:
    """Was der Import ersetzt hatte, kommt zurück. Das Protokoll vergisst es erst, wenn es wieder an seinem Platz ist."""
    old, relink, off = it.get("replaced"), it.get("relink"), it.get("was_off", False)
    if it["kind"] == "merge":
        if old:
            remove(Path(old), quiet=True)
            del it["replaced"]
        return
    dst = Path(it["target"]) if it.get("target") else None
    back = []
    if old and Path(old).exists():
        mover.move(Path(old), dst)
        log(f"Vorherige Fassung wiederhergestellt: {it['name']}")
        back.append(dst)
    if relink and not os.path.lexists(dst):
        if Path(relink).is_dir():
            links.make(Path(relink), dst)
            back.append(dst)
        else:
            log(f"Die frühere Verknüpfung auf „{relink}“ ließ sich nicht wiederherstellen: Der Ordner ist nicht erreichbar.")
    for k in ("replaced", "relink", "was_off"):
        it.pop(k, None)
    if back:
        scenery_ini.register(root, back, PLACE[key])
        if off:
            scenery_ini.switch(root, dst, False)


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
        if any(change["groups"][g]["state"] in (SAVED, OPEN) for g in names):
            raise ValueError("Unfertige oder schon gesicherte Gruppen lassen sich nicht ins Backup verschieben.")
        dest = dest / f"{slug(change['title'])}_{change['id']}"
    over = change["groups"].get("overlays")
    if "orthos" in names and change["groups"]["orthos"]["state"] == ACTIVE and over and over["state"] == ACTIVE and "overlays" not in names:
        raise ValueError("Ohne die Orthos stünden Straßen und Wälder doppelt. Bitte die Overlays mit auswählen.")
    targets = {os.path.normcase(i["target"]) for g in names if change["groups"][g]["state"] == ACTIVE
               for i in change["groups"][g]["items"] if i.get("target") and (i.get("replaced") or i["kind"] == "merge" or i.get("replace"))}
    if targets and (title := _later(change, targets)):
        raise ValueError(f"„{title}“ baut darauf auf. Bitte zuerst diese spätere Änderung rückgängig machen.")

    for key in names:
        g = change["groups"][key]
        active = g["state"] == ACTIVE
        packs = [Path(i["where"]) for i in g["items"] if i["kind"] == "pack"]
        if active and any(i["kind"] == "shared" for i in g["items"]):
            landmark_pack.rebuild(settings, root, change, False, log)
        for it in g["items"]:
            if not it.get("away"):                          # nach einem Abbruch nicht noch einmal
                _take_out(change, it, g, mode, dest, root, log, mover)
                it["away"] = True
                change.save()
            _put_back(change, it, key, root, log, mover)
            it["done"] = False
            change.save()
        if active and key in PLACE:
            gone = [p for p in packs if not os.path.lexists(p)]
            if gone and scenery_ini.unregister(root, gone):
                log("Aus der scenery_packs.ini ausgetragen")
        if active:
            for it in g["items"]:
                for d in it.pop("disabled", []):
                    if Path(d).is_dir() and scenery_ini.switch(root, Path(d), True):
                        log(f"Wieder eingeschaltet: {Path(d).name}")
        for it in g["items"]:
            it.pop("away", None)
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
    if change.get("folder"):
        _rmdir_empty(change.folder)


def forget(change: Change) -> None:
    """Protokoll entfernen, wenn von der Änderung nichts mehr übrig ist."""
    if any(g["state"] != GONE for g in change["groups"].values()):
        raise ValueError("Von dieser Änderung ist noch etwas vorhanden. Bitte zuerst alles löschen.")
    _tidy(change)
    change.path.unlink(missing_ok=True)
