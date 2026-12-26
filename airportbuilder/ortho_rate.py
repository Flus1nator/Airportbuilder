"""Bildquellen für die Orthos messen und einstufen: gut, mittel, schlecht.

Je Quelle höchstens 9 kleine Bilder, verteilt auf die gewählten Kacheln. Quellen werden gleichzeitig gefragt,
ein ausgefallener Dienst hält die anderen nicht auf. Messwerte gelten einen Tag je Kachel und Quelle."""

from __future__ import annotations

import io
import math
import threading
import time
from dataclasses import dataclass, field
from datetime import date

from PIL import Image

from .ortho_grid import tile_xy
from .ortho_sources import Source, TileStore, Unreachable, _inside, blank, capture_date

SPOTS = 9                       # Stellen je Quelle
TIMEOUT_S = 4                   # je Bild
BUDGET_S = 10                   # je Quelle und Kachel, danach zählt das bisher Gemessene
FAILS = 2                       # so viele Fehler nacheinander: nicht weiter fragen
KEEP_S, KEEP_ERROR_S = 86400, 120       # ein Ausfall wird bald neu geprüft
FAST_MS, SLOW_MS = 300, 1500
NEW_MONTHS, OLD_MONTHS = 60, 120
LEVELS = ("gut", "mittel", "schlecht")


@dataclass
class Sample:
    """Messung einer Quelle in einer Kachel."""
    spots: int                                          # so viele Stellen waren vorgesehen
    hits: int = 0
    tried: int = 0
    times: list[float] = field(default_factory=list)    # Antwortzeiten in ms
    date: str = ""
    error: str = ""
    wait: float = 0.0                                   # so lange will der Dienst in Ruhe gelassen werden


class Cache:
    def __init__(self) -> None:
        self._data: dict[tuple, tuple[float, Sample]] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple, spots: int) -> Sample | None:
        with self._lock:
            until, sample = self._data.get(key, (0.0, None))
        return sample if sample is not None and time.monotonic() < until and sample.spots >= spots else None

    def put(self, key: tuple, sample: Sample) -> None:
        keep = max(KEEP_ERROR_S, sample.wait) if sample.error else KEEP_S
        with self._lock:
            self._data[key] = time.monotonic() + keep, sample


def grid(tile: tuple[int, int]) -> list[tuple[float, float]]:
    """9 Stellen über die Kachel, die Mitte zuerst. Ohne Gelände die beste Annahme."""
    lat, lon = tile
    at = (.5, 1 / 6, 5 / 6)
    return [(lat + a, lon + b) for a in at for b in at]


def measure(store: TileStore, src: Source, points: list[tuple[float, float]], zl: int, spots: int) -> Sample:
    """An höchstens `spots` der Stellen je ein Bild holen; insgesamt nie mehr als `spots` Abrufe."""
    out = Sample(spots)
    n = min(spots, len(points))
    asked, fails, began, lead, shot = 0, 0, time.monotonic(), "", None
    for lat, lon in (points[i * len(points) // n] for i in range(n)):
        if asked >= spots or fails >= FAILS or out.wait or time.monotonic() - began > BUDGET_S:
            break
        # zusammengesetzte Quellen: der Teil, der zuletzt Bilder hatte, sonst der, in dem die Stelle am tiefsten liegt
        parts = sorted((p for p in src.parts or (src,) if p.covers(lat, lon, lat, lon)),
                       key=lambda p: (p.key != lead, -_inside(p, lat, lon)))
        done = True                                 # alle in Frage kommenden Teile gefragt
        for p in parts:
            if why := store.paused(p):
                out.error = why
                continue
            if asked >= spots or fails >= FAILS:
                done = False
                break
            z = max(min(zl, p.max_zl), p.min_zl, p.first_zl)
            x, y = tile_xy(lat, lon, z)
            asked += 1
            start = time.monotonic()
            try:
                data = store.probe(p, z, int(x), int(y), TIMEOUT_S)
            except Unreachable as ex:
                out.error, out.wait, fails = str(ex), ex.wait, fails + 1
                if ex.busy:                         # 429 und 503 bremsen sofort
                    out.wait = max(ex.wait, KEEP_ERROR_S)
                    out.tried += 1                  # die Stelle zählt als Fehlschlag, sonst bliebe die Quelle „gut“
                    break
                continue
            fails = 0
            out.times.append((time.monotonic() - start) * 1000)
            if data and not blank(Image.open(io.BytesIO(data))):
                out.hits, lead, shot = out.hits + 1, p.key, shot or (p, lat, lon)
                out.tried += 1
                break
        else:
            out.tried += 1
            continue
        if not done:
            break
    if shot:
        out.date = capture_date(shot[0], shot[1], shot[2], TIMEOUT_S)
    return out


def months_old(taken: str, today: date | None = None) -> int | None:
    """Alter der Aufnahme in Monaten; None, wenn der Dienst kein Datum nennt. Nur ein Jahr gilt als dessen Mitte."""
    year, _, rest = taken.partition("-")
    if len(year) != 4 or not year.isdigit():
        return None
    month = int(rest[:2]) if rest[:2].isdigit() else 6
    today = today or date.today()
    return today.year * 12 + today.month - (int(year) * 12 + month)


def level(share: float, full: bool, ms: float | None, age: int | None) -> str:
    if share < .5 or ms is None or ms > SLOW_MS or (age is not None and age > OLD_MONTHS):
        return "schlecht"
    if share >= 1 and full and ms < FAST_MS and (age is None or age <= NEW_MONTHS):
        return "gut"
    return "mittel"


def _why(lv: str, src: Source, zl: int, hits: int, tried: int, ms: int | None, taken: str, age: int | None, error: str) -> str:
    if not hits:
        return error or "keine Bilder"
    year = taken[:4] if age is not None else ""
    speed = f"{ms:,} ms".replace(",", ".")
    if lv == "gut":
        out = [f"Aufnahme {year}" if year else "", "volle Auflösung", speed]
    else:
        red = lv == "schlecht"
        out = [f"Bilder nur an {hits} von {tried} Stellen" if hits < (tried * .5 if red else tried) else "",
               f"nur bis ZL{src.max_zl}" if not red and src.max_zl < zl else "",
               (f"sehr langsam, {speed}" if red else f"langsamer, {speed}") if ms > SLOW_MS or (not red and ms >= FAST_MS) else "",
               f"Aufnahme von {year}" if year and age > (OLD_MONTHS if red else NEW_MONTHS) else ""]
    if not year:
        out.append("Aufnahmedatum unbekannt")
    return ", ".join(x for x in out if x)


def _item(src: Source, zl: int, samples: list[Sample]) -> dict:
    hits, tried = sum(s.hits for s in samples), sum(s.tried for s in samples)
    times = [t for s in samples for t in s.times]
    ms = round(sum(times) / len(times)) if times else None
    taken = min((s.date for s in samples if s.date), default="")       # die älteste Aufnahme zählt
    age = months_old(taken)
    share = hits / tried if tried else 0.0
    lv = level(share, src.max_zl >= zl, ms, age)
    error = next((s.error for s in samples if s.error), "")
    return {"key": src.key, "title": src.title, "level": lv, "why": _why(lv, src, zl, hits, tried, ms, taken, age, error),
            "ms": ms, "zl": min(zl, src.max_zl), "date": taken, "share": round(share, 2)}


def rate(store: TileStore, cache: Cache, sources: list[Source], places: dict[tuple[int, int], list[tuple[float, float]]],
         zl: int) -> list[dict]:
    """Einstufung aller Quellen, die eine der Kacheln abdecken. places: Stellen je Kachel, die besten zuerst."""
    wanted = [(s, [t for t in places if s.covers(t[0], t[1], t[0] + 1, t[1] + 1)]) for s in sources]
    wanted = [(s, tiles) for s, tiles in wanted if tiles]
    if not wanted:
        return []
    spots = max(1, SPOTS // max(1, len(places)))

    def one(job: tuple) -> dict:
        src, tiles = job
        samples = []
        for tile in tiles:
            key = tile, src.key, src.url, zl
            got = cache.get(key, spots)
            if got is None:
                try:
                    got = measure(store, src, places[tile], zl, spots)
                except Exception as ex:  # noqa: BLE001       eine Quelle darf die anderen nicht mitreißen
                    got = Sample(spots, error=f"nicht prüfbar ({type(ex).__name__})")
                cache.put(key, got)
            samples.append(got)
        return _item(src, zl, samples)

    extern = {s.key: s.extern for s, _ in wanted}
    return sorted(store.raters.map(one, wanted),
                  key=lambda i: (LEVELS.index(i["level"]), extern[i["key"]], math.inf if i["ms"] is None else i["ms"]))
