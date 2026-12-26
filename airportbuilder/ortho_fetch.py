"""Bildkacheln einer Textur laden, ohne sie einzeln abzulegen. Das Tempo richtet sich nach dem Dienst."""

from __future__ import annotations

import threading
import time
from concurrent.futures import FIRST_EXCEPTION, Executor, wait
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .ortho_grid import Cell
from .ortho_sources import BLOCK, EXTERN, PLAIN, WMS, Cancelled, Source, TileStore, _inside, block_url, enlarged, tile_url
from .ortho_tex import SIZE, level

STEP = 64                       # nach so vielen Erfolgen ohne Fehler geht es schneller
SLOW_MS = 4000                  # antwortet der Dienst im Mittel langsamer, helfen mehr Abrufe nicht
BURST_S = 1.0                   # Absagen auf gleichzeitige Abrufe zählen als eine


class Pace:
    """Wie viele Abrufe gleichzeitig laufen dürfen: steigend, bei Überlastung sofort halbiert."""

    def __init__(self, low: int = 2, start: int = 8, high: int = 24) -> None:
        self.low, self.high, self.width = low, high, start
        self._free = threading.Condition()
        self._now = self._good = 0
        self._ms: float | None = None
        self._until = 0.0                   # vorher fragt niemand mehr (Retry-After)
        self._braked = float("-inf")

    def enter(self, stop: threading.Event | None = None) -> None:
        """Auf einen Platz warten. Jedes enter braucht ein leave."""
        with self._free:
            while True:
                if stop is not None and stop.is_set():
                    raise Cancelled
                rest = self._until - time.monotonic()
                if rest <= 0 and self._now < self.width:
                    self._now += 1
                    return
                self._free.wait(min(.25, rest) if rest > 0 else .25)

    def leave(self) -> None:
        with self._free:
            self._now -= 1
            self._free.notify()

    def ok(self, ms: float) -> None:
        with self._free:
            self._ms = ms if self._ms is None else self._ms + (ms - self._ms) / 16
            self._good += 1
            if self._good >= STEP:
                self._good = 0
                if self._ms < SLOW_MS and self.width < self.high:
                    # bis zur ersten Absage zügig, danach vorsichtig
                    self.width = min(self.high, self.width + (2 if self._braked > 0 else self.width))
                    self._free.notify_all()

    def busy(self, retry_after: float | None) -> None:
        with self._free:
            now = time.monotonic()
            self._good = 0
            if now - self._braked >= BURST_S:
                self.width, self._braked = max(self.low, self.width // 2), now
            if retry_after:
                self._until = max(self._until, now + retry_after)


def pace_for(store: TileStore, src: Source) -> Pace:
    """Gelerntes Tempo dieser Quelle, gemeinsam für Vorarbeiten und Erzeugen."""
    return store.paces.setdefault(src.key, Pace())


@dataclass
class CellParts:
    """Rohe Bilder einer Textur. Stücke, die der Dienst nicht hat, fehlen."""
    n: int                                  # Kacheln je Richtung
    zl: int
    x: int
    y: int
    pieces: list[tuple[int, int, int, bytes]] = field(default_factory=list)     # Spalte, Zeile, Kacheln je Richtung, Bilddaten
    complete: bool = True                   # kein Stück fehlt
    lost: str = ""                          # Meldung, wenn ein Dienst ausgefallen ist
    part: str = ""                          # gesetzt: alles aus diesem Teil einer zusammengesetzten Quelle


def load(store: TileStore, src: Source, cell: Cell, stop: threading.Event, pace: Pace, size: int = SIZE,
         careful: bool = False) -> CellParts:
    """Alle Bilder einer Textur. Vorhandene Vorschaubilder werden gelesen, neue nicht abgelegt.

    Eine zusammengesetzte Quelle liefert zuerst nur ihr wahrscheinlichster Teil. Ob er lückenlos ist, zeigt sich beim
    Auspacken; sonst folgt ein zweiter Aufruf mit careful, der jede Bildkachel wie die Vorschau aus allen Teilen ergänzt."""
    at = level(cell, size)
    if not src.parts:
        return _direct(store, src, at, stop, pace) if _simple(src, at) else _single(store, src, at, stop)
    lead = None if careful else _lead(src, cell)
    if lead is not None and _simple(lead, at):
        got = _direct(store, lead, at, stop, pace)
        got.part = lead.key
        if got.complete and not got.lost:
            return got
        keep(store, src, got)
    return _single(store, src, at, stop)


def keep(store: TileStore, src: Source, parts: CellParts) -> None:
    """Schon Geladenes für den Weg über einzelne Bildkacheln ablegen, damit es nicht noch einmal geladen wird."""
    part = next((p for p in src.parts if p.key == parts.part), None)
    if part is None:
        return
    for dx, dy, k, data in parts.pieces:
        x, y = parts.x + dx, parts.y + dy
        if k > 1:
            store.keep_block(part, parts.zl, x, y, data)
        elif not (p := store.path(part, parts.zl, x, y)).is_file():
            store._keep(p, data)


def _simple(src: Source, at: tuple[int, int, int, int]) -> bool:
    """Direkt ladbar? Ein WMS-Dienst liefert nur ganze Blöcke und zeigt unterhalb von first_zl nichts."""
    z, _, _, n = at
    return not src.layer or (z >= src.first_zl and n % BLOCK == 0)


def _lead(src: Source, cell: Cell) -> Source | None:
    """Der Teil, der diese Textur am ehesten allein füllt."""
    s, w, n, e = cell.bounds
    lat, lon = (s + n) / 2, (w + e) / 2
    first = src.parts[0].extern             # wie in TileStore._combined: Quellen der Anbieterdatei füllen sonst nur Lücken
    return max((p for p in src.parts if p.covers(s, w, n, e)), key=lambda p: (p.extern == first, _inside(p, lat, lon)), default=None)


def _each(pool: Executor, work: Callable, spots: Iterable, stop: threading.Event) -> list:
    """work für jede Stelle, in dieser Reihenfolge. Bei einem Halt wird nicht auf laufende Abrufe gewartet."""
    jobs = [pool.submit(work, s) for s in spots]
    todo = set(jobs)
    try:
        while todo:
            if stop.is_set():
                raise Cancelled
            done, todo = wait(todo, timeout=.25, return_when=FIRST_EXCEPTION)
            for f in done:
                f.result()
    except BaseException:
        for f in jobs:
            f.cancel()
        raise
    return [f.result() for f in jobs]


def _direct(store: TileStore, src: Source, at: tuple[int, int, int, int], stop: threading.Event, pace: Pace) -> CellParts:
    z, x, y, n = at
    out = CellParts(n, z, x, y)
    lost: list[str] = []
    if not src.layer:
        spots = [(x + i % n, y + i // n) for i in range(n * n)]
        got = _tiles(store, src, z, spots, stop, pace, lost)
        out.pieces = [(px - x, py - y, 1, got[px, py]) for px, py in spots if got[px, py]]
        out.complete = len(out.pieces) == n * n
    else:
        def block(spot: tuple[int, int]) -> list[tuple[int, int, int, bytes]] | None:
            bx, by = spot
            here = _kept_block(store, src, z, bx, by)
            if here is not None:
                return [(bx - x + i % BLOCK, by - y + i // BLOCK, 1, data) for i, data in enumerate(here) if data]
            if stop.is_set():
                raise Cancelled
            try:
                data = store.request(src, block_url(src, z, bx, by), *WMS, pace, stop)
            except RuntimeError as ex:
                lost.append(str(ex))
                return None
            return [(bx - x, by - y, BLOCK, data)] if data else None

        m = n // BLOCK
        for found in _each(store.loaders, block, [(x + i % m * BLOCK, y + i // m * BLOCK) for i in range(m * m)], stop):
            out.pieces += found or []
        out.complete = sum(k * k for _, _, k, _ in out.pieces) == n * n
    out.lost = lost[0] if lost else ""
    return out


def _tiles(store: TileStore, src: Source, z: int, spots: list[tuple[int, int]], stop: threading.Event, pace: Pace,
           lost: list[str]) -> dict[tuple[int, int], bytes]:
    """Bilddaten je Kachel, leer ohne Bild. Endet die Auflösung eines Anbieters, wird die gröbere Stufe vergrößert."""
    how = EXTERN if src.extern else PLAIN

    def one(spot: tuple[int, int]) -> bytes | None:
        try:
            return store.path(src, z, *spot).read_bytes()       # leere Datei: Dienst hat dort nichts
        except OSError:
            pass
        if stop.is_set():
            raise Cancelled
        try:
            return store.request(src, tile_url(src, z, *spot), *how, pace, stop)
        except RuntimeError as ex:
            lost.append(str(ex))
            return b""

    got = dict(zip(spots, _each(store.loaders, one, spots, stop)))
    if src.extern and z > src.min_zl and (rough := [s for s in spots if got[s] is None]):
        up = _tiles(store, src, z - 1, sorted({(px // 2, py // 2) for px, py in rough}), stop, pace, lost)
        for px, py in rough:
            if data := up[px // 2, py // 2]:
                got[px, py] = enlarged(data, px, py)
    return {s: data or b"" for s, data in got.items()}


def _kept_block(store: TileStore, src: Source, z: int, bx: int, by: int) -> list[bytes] | None:
    """Die Einzelbilder eines Blocks aus der Vorschau, None, wenn eines fehlt."""
    try:
        return [store.path(src, z, bx + i % BLOCK, by + i // BLOCK).read_bytes() for i in range(BLOCK * BLOCK)]
    except OSError:
        return None


def _single(store: TileStore, src: Source, at: tuple[int, int, int, int], stop: threading.Event) -> CellParts:
    """Jede Bildkachel einzeln wie für die Vorschau, mit deren Zwischenspeicher."""
    z, x, y, n = at
    lost: list[str] = []

    def one(i: int) -> bytes | None:
        if stop.is_set():
            raise Cancelled
        try:
            return store.get(src, z, x + i % n, y + i // n)
        except RuntimeError as ex:
            lost.append(str(ex))
            return None

    got = _each(store.pool, one, range(n * n), stop)
    pieces = [(i % n, i // n, 1, data) for i, data in enumerate(got) if data]
    return CellParts(n, z, x, y, pieces, len(pieces) == n * n, lost[0] if lost else "")
