"""Vorarbeiten: Texturen schon laden und rechnen, während der Nutzer noch die Vorschau ansieht.

Sie liegen in <Arbeitsordner>/_vorab, je Kachel im selben Aufbau wie ein fertiges Paket. Beim Erzeugen ziehen sie um, aber
nur, wenn Kacheln, Bildquelle und Farben genau dieselben sind. So entsteht nie eine Kachel aus zwei Quellen."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__, changes, ortho_build, ortho_encode
from .dsf import tile_name
from .ortho_plan import PACK_PREFIX

if TYPE_CHECKING:
    from .ortho_api import Plan, TilePlan
    from .server import AppState

FOLDER = "_vorab"
STAMP = "vorab.json"
MIN_FREE_MB = 5000              # darunter bleibt der Platz dem Nutzer
END_S = 30                      # so lange darf das Anhalten höchstens dauern


class _Stop(threading.Event):
    """Hält auch an, sobald das Programm endet."""

    def __init__(self, quit_event: threading.Event | None) -> None:
        super().__init__()
        self._quit = quit_event

    def is_set(self) -> bool:
        return super().is_set() or (self._quit is not None and self._quit.is_set())


class Ahead:
    """Ein Lauf im Hintergrund, höchstens einer gleichzeitig."""

    def __init__(self, st: "AppState", plan: "Plan", folder: Path) -> None:
        self.plan, self.folder = plan, folder
        self.key, self.choice = key(st, plan), _choice(st)
        self.done, self.total = 0, sum(len(t.cells) for t in _todo(plan))
        self.stop = _Stop(getattr(st, "quit_event", None))
        self.thread = threading.Thread(target=self._run, args=(st,), daemon=True, name="vorab")

    def _run(self, st: "AppState") -> None:
        try:
            if _stamp(self.folder) != self.key:
                shutil.rmtree(self.folder, ignore_errors=True)
                if self.folder.exists():                    # unter Windows noch gesperrt: nichts Altes mit Neuem mischen
                    return
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / STAMP).write_text(json.dumps({"key": self.key}), encoding="utf-8")
            start = 0

            def progress(done: int, _: int) -> None:
                self.done = start + done
                if ortho_build.free_mb(self.folder) < MIN_FREE_MB or _choice(st) != self.choice:
                    self.stop.set()

            for tp in _todo(self.plan):
                ortho_build.build_textures(self.folder / tile_name(tp.tile), tp.tile, tp.cells, tp.source, st.orthos.store,
                                           self.plan.lands(tp.tile), tp.tones, self.stop, progress,
                                           processes=max(1, ortho_encode.workers() // 2))      # die Vorschau soll flüssig bleiben
                start += len(tp.cells)
        except ortho_build.Cancelled:
            pass
        except Exception as ex:  # noqa: BLE001             beim Erzeugen kommt derselbe Fehler noch einmal, dann als Meldung
            from .server import error_text, log_error
            if not isinstance(ex, (OSError, RuntimeError)):
                log_error("Vorarbeiten")
            st.log(f"Das Laden während der Vorschau endet vorzeitig: {error_text(ex)}")


def _todo(plan: "Plan") -> list["TilePlan"]:
    return [t for t in plan.tiles.values() if t.state == "neu" and t.cells and t.source is not None]


def _choice(st: "AppState") -> str:
    """Bildquellen in den Einstellungen. Ändern sie sich, gilt der Plan bald nicht mehr."""
    return repr([st.settings.get(k) for k in ("ortho_source", "ortho_sources", "ortho_providers")])


def _folder(st: "AppState") -> Path:
    return changes.work_dir(st.settings, st.root) / FOLDER


def key(st: "AppState", plan: "Plan") -> str:
    """Kennung für alles, was das Aussehen einer Textur bestimmt. Die Detailstufe steht schon in ihrem Namen."""
    new = sorted((t.tile, repr(t.source), repr(t.tones)) for t in _todo(plan))
    ground = sorted(k for k, t in plan.tiles.items() if t.mesh is not None)     # die Küste reicht in die Nachbarkacheln
    return hashlib.sha1(repr((__version__, str(st.root), new, ground)).encode()).hexdigest()


def _stamp(folder: Path) -> str:
    try:
        return str(json.loads((folder / STAMP).read_text(encoding="utf-8"))["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def wanted(st: "AppState") -> bool:
    return bool(st.settings.get("ortho_ahead", True))


def start(st: "AppState", plan: "Plan") -> bool:
    """Für diesen Plan vorarbeiten. Ein früherer Lauf endet vorher, seine Texturen bleiben, wenn sie passen."""
    o = st.orthos
    with o.ahead_lock:
        if not _halt(st) or not wanted(st) or not _todo(plan) or (o.job is not None and not o.job.finished):
            return False
        folder = _folder(st)
        if ortho_build.free_mb(folder) < MIN_FREE_MB:
            st.log("Zu wenig freier Speicherplatz, um schon während der Vorschau zu laden.")
            return False
        o.ahead = Ahead(st, plan, folder)
        o.ahead.thread.start()
        return True


def stop(st: "AppState", version: str = "") -> bool:
    """Anhalten und auf das Ende warten. version: nur, wenn gerade für diesen Plan gearbeitet wird."""
    with st.orthos.ahead_lock:
        return _halt(st, version)


def _halt(st: "AppState", version: str = "") -> bool:
    run = st.orthos.ahead
    if run is None or not run.thread.is_alive():
        return True
    if version and run.plan.version != version:
        return False
    run.stop.set()
    run.thread.join(END_S)
    return not run.thread.is_alive()


def discard(st: "AppState") -> None:
    """Anhalten und alles Vorgearbeitete löschen."""
    if stop(st):
        shutil.rmtree(_folder(st), ignore_errors=True)


def adopt(st: "AppState", plan: "Plan", folder: Path) -> int:
    """Fertige Texturen in die Pakete unter folder verschieben. Liefert ihre Anzahl, der Rest wird gelöscht."""
    with st.orthos.ahead_lock:
        run = st.orthos.ahead
        if not _halt(st):
            return 0
        st.orthos.ahead = None
        here = run.folder if run is not None else _folder(st)           # der Arbeitsordner kann inzwischen gewechselt haben
        if not here.is_dir():
            return 0
        n = 0
        if _stamp(here) == key(st, plan):
            for tp in _todo(plan):
                n += _take(tp, here / tile_name(tp.tile), Path(folder) / (PACK_PREFIX + tile_name(tp.tile)))
        shutil.rmtree(here, ignore_errors=True)
        return n


def _take(tp: "TilePlan", here: Path, there: Path) -> int:
    ready = ortho_build.read_manifest(here)
    sig = ortho_build.signature(tp.source, tp.tones)
    if ready.get("signature") != sig:
        return 0
    done = ortho_build.read_manifest(there)
    if done.get("signature") != sig:
        done = ortho_build.fresh_manifest(sig)
    (there / "textures").mkdir(parents=True, exist_ok=True)
    n = 0
    for name in (ortho_build.texture_name(c, tp.source) for c in tp.cells):
        info = ready["textures"].get(name)
        if info is None or (name in done["textures"] and (there / "textures" / f"{name}.dds").is_file()):
            continue
        try:
            for kind in ([".npy"] if info["hidden"] else []) + [".dds"]:
                _move(here / "textures" / (name + kind), there / "textures" / (name + kind))
        except OSError:                                     # fehlt oder gesperrt: Diese Textur entsteht eben neu
            continue
        done["textures"][name] = info
        n += 1
    if n:
        ortho_build.write_manifest(there, done)             # erst zuletzt: Nur Vermerktes gilt als fertig
    return n


def _move(a: Path, b: Path) -> None:
    try:
        os.replace(a, b)
    except OSError:                                         # anderes Laufwerk
        part = b.with_suffix(".part")
        shutil.copyfile(a, part)
        os.replace(part, b)


def size_mb(st: "AppState") -> int:
    """Platz, den das Vorgearbeitete belegt. Beim Erzeugen zieht es um oder wird gelöscht, dieser Platz zählt also als frei."""
    total = 0
    for f in _folder(st).glob("*/textures/*"):
        try:
            total += f.stat().st_size
        except OSError:                                     # gerade umbenannt
            pass
    return total // 1_000_000


def to_json(st: "AppState") -> dict:
    run = st.orthos.ahead
    return {"on": wanted(st), "running": run is not None and run.thread.is_alive(), "done": run.done if run else 0, "total": run.total if run else 0}
