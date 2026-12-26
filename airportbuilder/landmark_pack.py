"""Alle importierten Landmarken stehen in X-Plane in einem einzigen Paket, egal aus wie vielen Änderungen sie stammen.

Jede Änderung behält ihre eigene Fassung im Arbeitsordner oder im Backup. Beim Importieren und Rückgängigmachen wird
das gemeinsame Paket aus allen importierten Änderungen neu geschrieben; dieselbe Landmarke gilt in der neuesten Fassung."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from . import __version__, landmarks, links, scenery_ini

if TYPE_CHECKING:
    from .changes import Change

Log = Callable[[str], None]


def folder(root: Path) -> Path:
    return Path(root) / "Custom Scenery" / landmarks.PACK


def home(settings: dict, root: Path, change: "Change") -> Path:
    """Ordner für die eigene Fassung einer Änderung; Pakete aus 0.10 haben keinen Arbeitsordner."""
    from . import changes
    return (Path(change["folder"]) if change.get("folder") else changes.work_dir(settings, root) / "Landmarken_alt") / "pakete"


def _free(folder: Path) -> None:
    """Früh merken, dass X-Plane noch Dateien offen hat: Umbenennen und gleich zurück."""
    probe = folder.with_name(folder.name + ".probe")
    try:
        folder.rename(probe)
    except PermissionError as ex:
        raise ValueError(f"„{folder.name}“ ist in Benutzung. Bitte X-Plane beenden und noch einmal versuchen.") from ex
    probe.rename(folder)


def _recover(out: Path) -> None:
    """Reste eines Absturzes: Fehlt das Paket, kommt die beiseitegelegte Fassung zurück, sonst ist sie überholt."""
    from . import changes
    changes.remove(out.with_name(out.name + changes.PART))
    for suffix in (changes.PROBE, changes.TRASH):
        aside = out.with_name(out.name + suffix)
        if not aside.is_dir():
            continue
        if not out.exists() and (aside / landmarks.MARKER).is_file():
            aside.rename(out)
        else:
            changes.remove(aside)


def entries_of(change: "Change") -> list[dict] | None:
    """Landmarken dieser Änderung, None wenn sich Pakete älterer Versionen nicht mehr nachbauen lassen."""
    known = {e["id"]: e for e in landmarks.entries()} | {e["id"]: e for e in change.get("landmarks") or []}
    out = []
    for it in change["groups"]["landmarks"]["items"]:
        ids = it.get("ids") or landmarks.pack_ids(Path(it["where"]))
        if not ids or any(i not in known for i in ids):
            return None
        out += [known[i] for i in ids]
    return out


def _active(root: Path) -> list["Change"]:
    from . import changes
    own = [c for c in changes.all_changes() if c.get("root") and Path(c["root"]) == Path(root)
           and c["groups"].get("landmarks", {}).get("state") == changes.ACTIVE]
    return sorted(own, key=lambda c: c.get("imported", {}).get("landmarks", 0))


def rebuildable(root: Path) -> set[str]:
    """Kennungen in X-Plane, die ein neuer Import aktualisieren kann statt sie doppelt hinzustellen."""
    return {e["id"] for c in _active(root) for e in entries_of(c) or []}


def current(root: Path) -> dict[str, dict]:
    """Alle Landmarken, die zum gemeinsamen Paket gehören, auch im Reiter „Tools“ abgeschaltete. Neueste Fassung."""
    known = {e["id"]: e for e in landmarks.entries()}
    out = {i: known[i] for i in landmarks.pack_ids(folder(root)) if i in known}
    for c in _active(root):
        out.update({e["id"]: e for e in entries_of(c) or []})
    return out


def groups(root: Path, change: "Change | None" = None, on: bool = True) -> list[dict]:
    """Gruppen des gemeinsamen Pakets. Je Landmarke gilt die neueste Änderung, eine leere Gruppe fällt weg.
    Was der Reiter „Tools“ herausgelöst hat („alone“), gehört zu keiner."""
    alone = {i for i, x in landmarks.load_state()["edits"].items() if x.get("alone")}
    out: dict[str, dict] = {}
    own = [c for c in _active(root) if change is None or c["id"] != change["id"]] + ([change] if change is not None and on else [])
    for c in own:
        mine = {e["id"] for e in entries_of(c) or []}
        for g in out.values():
            g["members"] = [i for i in g["members"] if i not in mine]
        for g in c.get("landmark_groups") or []:
            members = [i for i in g["members"] if i in mine and i not in alone]
            have = out.setdefault(g["id"], {"id": g["id"], "name": g["name"], "members": []})
            have["name"] = g["name"]
            have["members"] += [i for i in members if i not in have["members"]]
    return [g for g in out.values() if len(g["members"]) > 1]


def refresh(settings: dict, root: Path, log: Log = print) -> None:
    """Gemeinsames Paket nach einer Bearbeitung im Reiter „Tools“ neu schreiben."""
    own = _active(root)
    if not own:
        raise ValueError("In X-Plane steht noch kein Landmarken-Set vom Airportbuilder.")
    rebuild(settings, root, own[-1], True, log)


def rebuild(settings: dict, root: Path, change: "Change", on: bool, log: Log = print) -> None:
    """Gemeinsames Paket neu schreiben, mit (on) oder ohne die Landmarken dieser Änderung."""
    from . import changes
    _recover(folder(root))
    shutil.rmtree(changes.work_dir(settings, root) / "_landmarken_neu", ignore_errors=True)
    others = [c for c in _active(root) if c["id"] != change["id"]]
    items: dict[str, dict] = {}
    old: list["Change"] = []                    # Änderungen aus 0.10 und 0.11 mit eigenem Ordner in Custom Scenery
    for c in others:
        found = entries_of(c)
        separate = any(i["kind"] == "pack" for i in c["groups"]["landmarks"]["items"])
        if found is None:
            if any(links.same(Path(i["where"]), folder(root)) for i in c["groups"]["landmarks"]["items"]):
                raise ValueError(f"Die Landmarken aus „{c['title']}“ lassen sich nicht zusammenführen, weil ihre Daten fehlen. "
                                 "Bitte diese Änderung zuerst rückgängig machen.")
            continue
        if separate:
            old.append(c)
        items.update({e["id"]: e for e in found})
    if on:
        items.update({e["id"]: e for e in entries_of(change) or []})
    out = folder(root)
    if out.exists():
        if not (out / landmarks.MARKER).is_file():
            raise ValueError(f"„{out}“ stammt nicht vom Airportbuilder und bleibt unverändert.")
        # steht dort etwas ohne Protokoll (Einstellungen neu angelegt), darf es nicht verschwinden
        mine = set(items) | {e["id"] for e in entries_of(change) or []}
        known = {e["id"]: e for e in landmarks.entries()}
        lost = [i for i in landmarks.pack_ids(out) if i not in mine]
        if any(i not in known for i in lost):
            raise ValueError(f"In „{out.name}“ stehen Landmarken, zu denen es kein Protokoll mehr gibt. Bitte den Ordner zuerst selbst sichern oder entfernen.")
        items.update({i: known[i] for i in lost})
    work = changes.work_dir(settings, root)
    new = work / "_landmarken_neu" / landmarks.PACK
    try:
        if items:
            new.parent.mkdir(parents=True, exist_ok=True)
            landmarks.build_pack(root, list(items.values()), new, Path(settings["dsftool"]) if settings.get("dsftool") else None, log,
                                 landmarks.load_state()["edits"], groups(root, change, on))
            (new / changes.MARK).write_text(json.dumps({"change": "gemeinsam", "title": "Landmarken", "group": "landmarks",
                                                        "version": __version__}), encoding="utf-8")
        for p in {out, *(Path(i["where"]) for c in old for i in c["groups"]["landmarks"]["items"])}:
            if p.is_dir():
                _free(p)
        for c in old:
            _own_copy(settings, root, c, log)
        if out.exists():
            trash = out.with_name(out.name + ".wird_geloescht")
            out.rename(trash)
        else:
            trash = None
        try:
            if items:
                changes.Mover().move(new, out)
        except BaseException:
            if trash:
                trash.rename(out)
            raise
        if trash:
            changes.remove(trash)
        if items:
            scenery_ini.register(root, [out], "top")
        else:
            scenery_ini.unregister(root, [out])
    finally:
        shutil.rmtree(new.parent, ignore_errors=True)


def _own_copy(settings: dict, root: Path, c: "Change", log: Log) -> None:
    """Paket einer älteren Version aus Custom Scenery nehmen und als eigene Fassung der Änderung aufheben."""
    from . import changes
    g = c["groups"]["landmarks"]
    keep = home(settings, root, c)
    c["landmarks"] = entries_of(c)
    for n, it in enumerate(g["items"]):
        src = Path(it["where"])
        ids = landmarks.pack_ids(src)
        if src.is_dir():
            dst = keep / (it["name"] if n == 0 else f"{it['name']}_{n}")
            if src != dst:                      # nach einem Abbruch liegt es schon dort
                if dst.exists():
                    changes.remove(dst)
                changes._go(c, it, dst, changes.Mover())
            scenery_ini.unregister(root, [src])
            it.update(where=str(dst), name=dst.name)
            log(f"„{src.name}“ geht im gemeinsamen Paket „{landmarks.PACK}“ auf")
        it.update(kind="shared", ids=ids, target=str(folder(root)))
    c.save()
