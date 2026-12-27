"""Abbrechen und Laufzeitgrenze für Anfragen, die lange dauern können (Deepdive, Prüfen, Bäume).

Die Oberfläche gibt der Anfrage eine Kennung mit. Langsame Schleifen rufen step() auf: Das meldet Fortschritt und bricht ab,
sobald der Nutzer es will. Bleibt der Fortschritt aus, bricht die Oberfläche nach LIMIT_S von selbst ab."""

from __future__ import annotations

import contextlib
import threading
import time
from typing import Iterator

LIMIT_S = 120
_jobs: dict[str, "Work"] = {}
_here = threading.local()


class Cancelled(ValueError):
    def __init__(self) -> None:
        super().__init__("Abgebrochen. Es wurde nichts geändert.")


class Work:
    def __init__(self) -> None:
        self.stop, self.seen, self.what = threading.Event(), time.monotonic(), ""


@contextlib.contextmanager
def running(ident: str) -> Iterator[None]:
    """Eine Anfrage dieses Threads. Ohne Kennung lässt sie sich nicht abbrechen."""
    if not ident:
        yield
        return
    _jobs[ident] = _here.work = Work()
    try:
        yield
    finally:
        _here.work = None
        _jobs.pop(ident, None)


def step(what: str = "") -> None:
    """Fortschritt melden. Wirft Cancelled, wenn abgebrochen wurde."""
    w = getattr(_here, "work", None)
    if w is None:
        return
    if w.stop.is_set():
        raise Cancelled
    w.seen, w.what = time.monotonic(), what or w.what


def api_state(st, body: dict) -> dict:
    w = _jobs.get(str(body.get("job")))
    return {"idle": round(time.monotonic() - w.seen, 1) if w else 0, "step": w.what if w else "", "limit": LIMIT_S}


def api_stop(st, body: dict) -> dict:
    if w := _jobs.get(str(body.get("job"))):
        w.stop.set()
    return {}


ROUTES = {"/api/work_state": api_state, "/api/work_stop": api_stop}
