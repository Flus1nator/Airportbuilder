"""Oberfläche für Änderungen am Simulator: Übersicht, Importieren, Rückgängig machen, Backup, Szenerie-Check."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from . import changes, scenery_ini

if TYPE_CHECKING:
    from .server import AppState


class Task:
    """Eine laufende Aufgabe an Dateien von X-Plane. Es läuft immer nur eine."""

    def __init__(self, step: str) -> None:
        self.step, self.done, self.total, self.error, self.finished = step, 0, 0, "", False
        self.notes: list[str] = []

    def add(self, n: int) -> None:
        self.done += n

    def to_json(self) -> dict:
        return {"step": self.step, "done": self.done, "total": self.total, "error": self.error, "finished": self.finished,
                "notes": self.notes}


_lock = threading.Lock()


def start(st: "AppState", step: str, work: Callable[[Task], None]) -> dict:
    with _lock:
        t = getattr(st, "task", None)
        if t is not None and not t.finished:
            raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")
        st.log_lines.clear()
        task = st.task = Task(step)

    def run() -> None:
        from .server import error_text, log_error
        try:
            work(task)
        except Exception as ex:  # noqa: BLE001
            if not isinstance(ex, ValueError):
                log_error(step)
            task.error = error_text(ex)
            st.log(f"FEHLER: {task.error}")
        finally:
            task.finished = True

    threading.Thread(target=run, daemon=True, name="aenderung").start()
    return task.to_json()


BROKEN = "Der Import brach ab. Bitte noch einmal importieren oder rückgängig machen."


def view(c: changes.Change) -> dict:
    return {"id": c["id"], "title": c["title"], "created": c["created"], "events": c.get("events", [])[-12:],
            "folder": c.get("folder", ""), "icao": c.get("icao", ""),
            "archived": c.get("archived", ""), "region": changes.region(c),
            "types": [changes.LABELS[k] for k in changes.LABELS if k in c["groups"]],
            "groups": [{"key": k, "label": changes.LABELS[k], "state": g["state"], "size": g["size"], "count": g["count"],
                        "note": BROKEN if g["state"] != changes.ACTIVE and any(i.get("begun") for i in g["items"]) else g.get("note", ""), "places": sorted({str(Path(i["target"] if i["kind"] == "shared" and g["state"] == changes.ACTIVE else i["where"]).parent)
                                                          for i in g["items"]}),
                        "names": [i["name"] for i in g["items"]]}
                       for k in changes.LABELS if (g := c["groups"].get(k))]}


def api_list(st: "AppState", body: dict) -> dict:
    changes.finish_merges()
    changes.adopt_old(st.settings, st.root)
    running = st.orthos.job.change if st.orthos.job and not st.orthos.job.finished else ""
    back = changes.backup_dir(st.settings)
    return {"changes": [{**view(c), "running": c["id"] == running} for c in changes.all_changes() if c["groups"]],
            "log_dir": str(changes.log_dir()), "backup": str(back) if back else "",
            "backup_set": bool(str(st.settings.get("backup_dir") or "").strip())}


def _load(st: "AppState", body: dict) -> changes.Change:
    c = changes.load(str(body["id"]))
    job = st.orthos.job
    if job is not None and not job.finished and job.change == c["id"]:
        raise ValueError("Diese Änderung wird gerade noch erzeugt.")
    if c.get("root") and Path(c["root"]) != st.root:
        raise ValueError(f"Diese Änderung gehört zu einer anderen X-Plane-Installation: {c['root']}")
    return c


def _groups(c: changes.Change, body: dict) -> list[str]:
    names = [g for g in body.get("groups") or [] if g in c["groups"]]
    if not names:
        raise ValueError("Es ist keine Gruppe ausgewählt.")
    return names


def api_import(st: "AppState", body: dict) -> dict:
    c = _load(st, body)
    names = _groups(c, body)
    _conflicts(st, c, names)
    from . import ortho_api

    def work(t: Task) -> None:
        t.total = sum(c["groups"][g]["size"] for g in names)
        t.notes = changes.import_groups(c, names, st.settings, st.root, st.log, changes.Mover(t.add))
        ortho_api.free_after_import(st, c, names)
        if not all(i["kind"] == "ini" for g in names for i in c["groups"].get(g, {"items": []})["items"]):     # eine selbst gewählte Reihenfolge gilt
            tidy_ini(st)
    return start(st, f"„{c['title']}“ importieren", work)


def tidy_ini(st: "AppState") -> None:
    """Nach dem Import die scenery_packs.ini aufräumen, als eigene Änderung. Klappt das nicht, bleibt der Import trotzdem gültig."""
    c = None
    try:
        before, after, what = scenery_ini.tidied(st.root)
        if before == after:
            return
        c = changes.new(st.settings, st.root, "scenery_packs.ini aufgeräumt")
        changes.set_packs(c, before, after, [], count=what)
        changes.import_groups(c, ["packs"], st.settings, st.root, lambda m: None)
        st.log(f"scenery_packs.ini aufgeräumt: {what}. Unter „Änderungen“ lässt sich das zurücknehmen.")
    except (OSError, ValueError) as ex:
        if c is not None:
            changes.discard(c)
        st.log(f"Die scenery_packs.ini ließ sich nicht aufräumen: {ex}")


def _conflicts(st: "AppState", c: changes.Change, names: list[str]) -> None:
    """Nichts importieren, was in X-Plane schon steht: es würde doppelt gezeigt."""
    from . import landmark_pack, landmarks
    from .ortho_plan import scenery_packs
    if "landmarks" in names:
        have = landmarks.installed(st.root)
        for known in landmark_pack.rebuildable(st.root):         # wird in dem gemeinsamen Paket aktualisiert
            have.pop(known, None)
        titles = {e["id"]: e["name"] for e in landmarks.entries()}
        for it in c["groups"]["landmarks"]["items"]:
            both = [i for i in landmarks.pack_ids(Path(it["where"])) if i in have]
            if both:
                raise ValueError(f"Schon in X-Plane (Paket „{have[both[0]]}“): {', '.join(titles.get(i, i) for i in both[:4])}. "
                                 "Bitte dort zuerst rückgängig machen oder hier abwählen.")
    if "overlays" in names:
        gone = {x for i in c["groups"].get("packs", {}).get("items", []) for x in i.get("lines") or []}       # schaltet diese Änderung selbst aus
        active = [p for p in scenery_packs(st.root) if "overlay" in p.name.lower() and not any(p.name.lower() in x.lower() for x in gone)]
        for it in c["groups"]["overlays"]["items"]:
            for f in (Path(it["where"]) / "Earth nav data").glob("*/*.dsf"):
                hit = next((p for p in active if (p / f.relative_to(it["where"])).is_file()), None)
                if hit:
                    raise ValueError(f"„{hit.name}“ enthält für {f.stem} schon ein Overlay, Straßen und Wälder stünden doppelt. "
                                     "Bitte die Overlays abwählen.")


def api_undo(st: "AppState", body: dict) -> dict:
    c = _load(st, body)
    names, mode = _groups(c, body), str(body["mode"])

    def work(t: Task) -> None:
        t.total = sum(c["groups"][g]["size"] for g in names if g in c["groups"])
        changes.undo_groups(c, names, mode, st.settings, st.root, st.log, changes.Mover(t.add))
    return start(st, f"„{c['title']}“ " + ("ins Backup verschieben" if mode == "backup" else "löschen"), work)


def api_archive(st: "AppState", body: dict) -> dict:
    t = getattr(st, "task", None)
    if t is not None and not t.finished:
        raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")
    ids = [_load(st, {"id": i})["id"] for i in body.get("ids") or []]     # nichts Laufendes, nur diese Installation
    return changes.archive(ids, str(body.get("mode") or ""))


def api_unarchive(st: "AppState", body: dict) -> dict:
    changes.unarchive([str(i) for i in body.get("ids") or []])
    return {}


def api_status(st: "AppState", body: dict) -> dict:
    t = getattr(st, "task", None)
    return t.to_json() if t else {"finished": True, "error": "", "notes": [], "done": 0, "total": 0, "step": ""}


def api_rename(st: "AppState", body: dict) -> dict:
    c = _load(st, body)
    title = str(body.get("title") or "").strip()[:80]
    if not title:
        raise ValueError("Bitte einen Namen eingeben.")
    c["title"] = title
    c.save()
    return view(c)


def api_forget(st: "AppState", body: dict) -> dict:
    changes.forget(_load(st, body))
    return {}


def api_ini_check(st: "AppState", body: dict) -> dict:
    d = scenery_ini.check(st.root)
    return {"problems": d["problems"], "count": len(d["rows"]), "file": str(scenery_ini.ini_path(st.root))}


def api_ini_fix(st: "AppState", body: dict) -> dict:
    t = getattr(st, "task", None)
    if t is not None and not t.finished:
        raise ValueError(f"Es läuft noch: {t.step}. Bitte kurz warten.")
    return {"order": scenery_ini.repair(st.root, {str(x) for x in body.get("skip") or []})}


ROUTES = {"/api/changes": api_list, "/api/changes/import": api_import, "/api/changes/undo": api_undo,
          "/api/changes/status": api_status, "/api/changes/rename": api_rename, "/api/changes/forget": api_forget,
          "/api/changes/archive": api_archive, "/api/changes/unarchive": api_unarchive,
          "/api/scenery/check": api_ini_check, "/api/scenery/fix": api_ini_fix}
