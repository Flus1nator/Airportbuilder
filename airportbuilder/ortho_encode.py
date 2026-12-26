"""Eine Textur in einem eigenen Prozess zusammensetzen und als DDS schreiben.

Threads bremsen sich beim Rechnen gegenseitig aus, Prozesse nicht. Auftrag und Ergebnis enthalten nur einfache Daten,
denn beide wandern zwischen den Prozessen."""

from __future__ import annotations

import io
import multiprocessing
import os
import threading
from concurrent.futures import CancelledError, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from .dsf import Tile
from .ortho_fetch import CellParts
from .ortho_grid import Cell
from .ortho_sources import Cancelled, _empty, blank
from .ortho_tex import Tone, apply_tones, hide_missing, missing_share, shore_alpha, write_dds

START_S = 90                    # so lange darf der erste Rechenprozess zum Starten brauchen (Virenscanner)
LOST_LAND = .002                # fehlt nach einem Ausfall mehr Land, ist die Textur unbrauchbar


@dataclass
class CellJob:
    out: str                                # Zieldatei (.dds), eine Deckkraft kommt als .npy daneben
    cell: Cell
    tile: Tile
    tones: list[Tone]
    size: int
    parts: CellParts
    land: np.ndarray                        # Landdreiecke in der Nähe (ortho_tex.near_land)


@dataclass
class CellDone:
    missing: float = 0.0                    # Anteil der Landfläche ohne Bild
    hidden: bool = False                    # die Deckkraft hing vom Bild ab und liegt als .npy daneben
    alpha: np.ndarray | None = None         # Deckkraft an der Küste
    holes: bool = False                     # der eine Teil der Quelle hat Lücken: nichts geschrieben
    lost: str = ""                          # ein Ausfall des Dienstes trifft Land: nichts geschrieben


def encode(job: CellJob) -> CellDone:
    """Auspacken, zusammensetzen, Farben, Küste, DDS."""
    im = _picture(job.parts)
    if im is None:
        return CellDone(holes=True)
    if im.width != job.size:
        im = im.resize((job.size, job.size), Image.LANCZOS)
    im = apply_tones(im, job.cell.bounds, job.tile, job.tones)
    alpha = shore_alpha(job.cell, [job.land])
    done = CellDone(missing_share(im, alpha))
    if job.parts.lost and done.missing > LOST_LAND:         # nicht als Lücke festschreiben
        done.lost = job.parts.lost
        return done
    out = Path(job.out)
    if alpha is not None:
        shown = hide_missing(im, alpha)
        if shown is not alpha:
            np.save(out.with_suffix(".npy"), shown)
            done.hidden, alpha = True, shown
    write_dds(out, im, alpha)
    done.alpha = alpha
    return done


def _picture(parts: CellParts) -> Image.Image | None:
    """Das ganze Bild, Fehlendes bleibt schwarz. None, wenn der einzige Teil einer Quelle Lücken hat."""
    strict = bool(parts.part)
    if strict and not parts.complete:
        return None
    out = Image.new("RGB", (parts.n * 256, parts.n * 256))
    for dx, dy, k, data in parts.pieces:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.size != (k * 256, k * 256):
            im = im.resize((k * 256, k * 256))
        for i in range(k * k):
            col, row = i % k * 256, i // k * 256
            one = im if k == 1 else im.crop((col, row, col + 256, row + 256))
            if strict and (blank(one) or _empty(one).any()):
                return None
            if k == 1 or not blank(one):                    # außerhalb des Gebiets malt ein WMS-Dienst weiße Flächen
                out.paste(one, (dx * 256 + col, dy * 256 + row))
    return out


# ------------------------------------------------------------------ Prozesse

def workers() -> int:
    """Rechenprozesse wie bei „Gebäude aus Fotos“: ein Kern bleibt für Programm und Oberfläche frei. 0: keine."""
    return 0 if os.environ.get("AIRPORTBUILDER_SERIAL") else max(1, min(8, (os.cpu_count() or 2) - 1))


def _start_worker() -> None:
    import cv2
    cv2.setNumThreads(1)
    threading.Thread(target=_follow_parent, daemon=True).start()


def _follow_parent() -> None:
    """Endet das Programm ohne Abschied, gehen seine Rechenprozesse mit. Sonst sperrten sie unter Windows die exe für das Update."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


class Encoders:
    """Rechenprozesse eines Auftrags. Starten sie nicht, rechnet das Programm selbst."""

    def __init__(self, count: int, log: Callable[[str], None]) -> None:
        self.count = 0
        self._pool: ProcessPoolExecutor | None = None
        if count < 1:
            return
        try:
            # „spawn“ überall: fork verträgt sich nicht mit dem laufenden Webserver
            self._pool = ProcessPoolExecutor(count, multiprocessing.get_context("spawn"), _start_worker)
            self._pool.submit(os.getpid).result(START_S)
            self.count = count
        except Exception as ex:  # noqa: BLE001              gesperrt, zu wenig Speicher, Virenscanner …
            self.close(True)
            log(f"Rechenprozesse lassen sich nicht starten ({type(ex).__name__}). Die Texturen entstehen im Programm selbst, das dauert länger.")

    def run(self, job: CellJob, stop: threading.Event) -> CellDone:
        if self._pool is None:
            return encode(job)
        try:
            f = self._pool.submit(encode, job)
            while not wait([f], timeout=.25).done:
                if stop.is_set():
                    raise Cancelled
            return f.result()
        except (BrokenProcessPool, CancelledError) as ex:
            if stop.is_set():
                raise Cancelled from ex
            raise RuntimeError("Ein Rechenprozess wurde unerwartet beendet, vielleicht fehlte Arbeitsspeicher. "
                               "Fertige Texturen bleiben, beim nächsten Start geht es dort weiter.") from ex

    def processes(self) -> list:
        return list((getattr(self._pool, "_processes", None) or {}).values())

    def close(self, now: bool = False) -> None:
        """Prozesse beenden und auf ihr Ende warten. now: mitten in der Arbeit, eine angefangene .part-Datei stört nicht."""
        pool, procs = self._pool, self.processes()
        self._pool = None
        if pool is None:
            return
        pool.shutdown(wait=False, cancel_futures=True)
        if now:
            for p in procs:
                p.terminate()
        for p in procs:
            p.join(10)
