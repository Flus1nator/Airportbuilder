"""Bildquellen messen und einstufen: jede Grenze, Ausfälle, höchstens 9 Abrufe, Stern und Wahl."""
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from airportbuilder import __version__, ortho_api, ortho_rate
from airportbuilder.net import Reply
from airportbuilder.ortho_sources import Source, TileStore, Unreachable

TILE = (39, 3)
AREA = ((39.0, 3.0, 40.0, 4.0),)


def _picture() -> bytes:
    noise = np.random.default_rng(1).integers(60, 200, (256, 256, 3)).astype(np.uint8)
    out = io.BytesIO()
    Image.fromarray(noise).save(out, "JPEG")
    return out.getvalue()


PICTURE = _picture()


def source(key="AAA", **kw) -> Source:
    return Source(key, f"Quelle {key}", f"https://{key.lower()}.example/{{z}}/{{x}}/{{y}}.jpg", AREA, key, **kw)


class Store:
    """Antwortet je Quelle mit Bild, ohne Bild oder mit einem Fehler."""

    def __init__(self, answers=None) -> None:
        self.answers, self.asked = answers or {}, []
        self.raters = ThreadPoolExecutor(4)

    def paused(self, src):
        return ""

    def probe(self, src, z, x, y, timeout):
        self.asked.append((src.key, z))
        got = self.answers.get(src.key, PICTURE)
        if isinstance(got, Exception):
            raise got
        return got


def rate(store, *sources, tiles=(TILE,), zl=16, cache=None):
    places = {t: ortho_rate.grid(t) for t in tiles}
    return ortho_rate.rate(store, cache or ortho_rate.Cache(), list(sources), places, zl)


@pytest.mark.parametrize("share,full,ms,age,level", [
    (1.0, True, 299, None, "gut"), (1.0, True, 300, None, "mittel"),            # unter 300 ms
    (8 / 9, True, 100, None, "mittel"), (1.0, False, 100, None, "mittel"),     # überall, volle Auflösung
    (1.0, True, 100, 60, "gut"), (1.0, True, 100, 61, "mittel"),               # höchstens 5 Jahre
    (0.5, True, 100, None, "mittel"), (0.49, True, 100, None, "schlecht"),     # unter 50 %
    (1.0, True, 1500, None, "mittel"), (1.0, True, 1501, None, "schlecht"),    # über 1.500 ms
    (1.0, True, 100, 120, "mittel"), (1.0, True, 100, 121, "schlecht"),        # über 10 Jahre
    (0.0, True, None, None, "schlecht")])
def test_every_limit(share, full, ms, age, level):
    assert ortho_rate.level(share, full, ms, age) == level


def test_age_in_months():
    today = date(2026, 12, 26)
    assert ortho_rate.months_old("2021-12-01", today) == 60 and ortho_rate.months_old("2025", today) == 18
    assert ortho_rate.months_old("", today) is None


def test_unknown_date_does_not_count_against_a_source(monkeypatch):
    monkeypatch.setattr(ortho_rate, "capture_date", lambda *a: "")
    item, = rate(Store(), source())
    assert item["level"] == "gut" and "Aufnahmedatum unbekannt" in item["why"] and item["date"] == ""
    assert set(item) == {"key", "title", "level", "why", "ms", "zl", "date", "share"} and item["share"] == 1.0 and item["zl"] == 16


def test_coarser_source_is_only_medium():
    item, = rate(Store(), source(max_zl=15))
    assert item["level"] == "mittel" and "nur bis ZL15" in item["why"] and item["zl"] == 15


def test_a_dead_service_is_red_with_a_reason_and_does_not_hold_up_the_others():
    store = Store({"BBB": Unreachable("nicht erreichbar")})
    good, bad = rate(store, source("AAA"), source("BBB"))
    assert (good["key"], good["level"]) == ("AAA", "gut")
    assert (bad["key"], bad["level"], bad["why"], bad["ms"]) == ("BBB", "schlecht", "nicht erreichbar", None)
    assert [k for k, _ in store.asked].count("BBB") == ortho_rate.FAILS


def test_overloaded_service_is_asked_once():
    store = Store({"AAA": Unreachable("Der Dienst ist überlastet", busy=True)})
    item, = rate(store, source())
    assert item["level"] == "schlecht" and len(store.asked) == 1


@pytest.mark.parametrize("tiles", [1, 2, 6])
def test_never_more_than_nine_pictures_per_source(tiles):
    wide = Source("AAA", "Weit", "https://aaa.example/{z}/{x}/{y}", ((30.0, 0.0, 50.0, 20.0),), "a")
    store = Store()
    rate(store, wide, tiles=[(39, i) for i in range(tiles)])
    assert len(store.asked) <= 9
    empty = Source("EEE", "Zusammen", "", AREA, "e", parts=(source("BBB"), source("CCC"), source("DDD")))
    store = Store({"BBB": None, "CCC": None, "DDD": None})
    item, = rate(store, empty)
    assert len(store.asked) <= 9 and item["level"] == "schlecht"


def test_values_hold_for_a_day(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ortho_rate.time, "monotonic", lambda: now[0])
    store, cache = Store(), ortho_rate.Cache()
    rate(store, source(), cache=cache)
    n = len(store.asked)
    now[0] += ortho_rate.KEEP_S - 1
    rate(store, source(), cache=cache)
    assert len(store.asked) == n
    now[0] += 2
    rate(store, source(), cache=cache)
    assert len(store.asked) == 2 * n


def test_probe_asks_politely_and_for_one_small_picture(tmp_path):
    seen = []

    def get(url, headers, timeout):
        seen.append((url, headers))
        return Reply(429, {"Retry-After": "30"}, b"")

    store = TileStore(tmp_path)
    store.session = SimpleNamespace(get=get)
    wms = Source("WWW", "WMS", "https://wms.example/dienst", AREA, "w", layer="dop")
    with pytest.raises(Unreachable) as ex:
        store.probe(wms, 16, 10, 20, 4)
    assert ex.value.busy and ex.value.wait == 30
    url, headers = seen[0]
    assert "WIDTH=256&HEIGHT=256" in url and headers == {"User-Agent": f"Airportbuilder/{__version__}"}


def test_star_is_stored_like_the_preferred_source(monkeypatch):
    saved = []
    monkeypatch.setattr(ortho_api, "save_settings", lambda d: saved.append(dict(d)))
    st = SimpleNamespace(settings={}, orthos=SimpleNamespace(ahead=None, plan=None))
    assert ortho_api.api_ortho_star(st, {"key": "PNOA"}) == {"ortho_source": "PNOA"}
    ortho_api.api_ortho_star(st, {"key": ""})
    assert [d["ortho_source"] for d in saved] == ["PNOA", ""]
    with pytest.raises(ValueError):
        ortho_api.api_ortho_star(st, {"key": "GIBTSNICHT"})


@pytest.mark.parametrize("given,expected", [(None, "BBB"), ("", ""), ("AAA", "AAA")])
def test_choice_of_step_two_overrides_the_star(monkeypatch, given, expected):
    seen = []
    monkeypatch.setattr(ortho_api, "choose", lambda store, tile, pts, settings: seen.append(settings["ortho_source"]))
    st = SimpleNamespace(settings={"ortho_source": "BBB"}, orthos=SimpleNamespace(store=SimpleNamespace(failures=lambda *a: [])))
    tp = ortho_api.TilePlan(TILE, "neu")
    tp.cells = [SimpleNamespace(bounds=(39.1, 3.1, 39.2, 3.2))]
    ortho_api._find_source(st, tp, [], given)
    assert seen == [expected] and st.settings["ortho_source"] == "BBB"
