"""Orthos schneller erzeugen: offene Verbindungen, Tempo je Dienst, Rechenprozesse und Vorarbeiten. Alles auf dem eigenen Rechner."""
import io
import json
import threading
import time
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from airportbuilder import net as web
from airportbuilder import ortho_ahead, ortho_api, ortho_build, ortho_encode, ortho_fetch, ortho_sources, ortho_tex, settings
from airportbuilder.ortho_fetch import Pace, load
from airportbuilder.ortho_grid import Cell, cell_at
from airportbuilder.ortho_sources import Cancelled, Source, TileStore

from .bench_ortho import ground
from .e2e.fakenet import no_proxy_env
from .test_ortho_api import _plan, _wait, net, st  # noqa: F401
from .tile_server import TileServer, client_context

TILE = (51, 7)
CELL = cell_at(51.5, 7.5, 16)
HEAD = {"User-Agent": "Airportbuilder/Test"}


def _serve(monkeypatch, **how):
    no_proxy_env(monkeypatch)
    return TileServer(**how)


@pytest.fixture
def server(monkeypatch):
    s = _serve(monkeypatch)
    yield s
    s.close()


@pytest.fixture
def tls_server(monkeypatch):
    s = _serve(monkeypatch, tls=True)
    ctx = client_context()
    monkeypatch.setattr(web, "ssl_context", lambda: ctx)
    yield s
    s.close()


@pytest.fixture
def store(tmp_path):
    return TileStore(tmp_path / "ortho_kacheln")


def _files(store):
    return sorted(p for p in store.folder.rglob("*") if p.is_file())


# ------------------------------------------------------------------ Verbindungen

def test_connections_are_reused(tls_server, store):
    got = load(store, tls_server.source(), CELL, threading.Event(), Pace())
    assert len(got.pieces) == 256 and got.complete and tls_server.requests == 256
    assert tls_server.connections <= 24


def test_closed_connection_is_opened_again(server):
    server.drop = True
    s = web.Session()
    assert [s.get(f"{server.url}/T/14/{x}/1.jpg", HEAD, 10).status for x in range(4)] == [200] * 4
    assert server.connections == 4


def test_redirect_and_error_codes_are_answers(server):
    s = web.Session()
    assert s.get(f"{server.url}/weiter/T/14/1/1.jpg", HEAD, 10).data[:2] == b"\xff\xd8"
    server.answer = lambda path, n: 404
    assert s.get(f"{server.url}/T/14/1/1.jpg", HEAD, 10).status == 404
    assert server.connections == 1
    with pytest.raises(OSError):
        s.get("file:///etc/passwd", HEAD, 10)


def test_system_proxy_is_used(server, monkeypatch):
    monkeypatch.setenv("http_proxy", f"http://nutzer:wort@127.0.0.1:{server.server_address[1]}")
    assert web.Session().get("http://bilder.example/T/14/1/2.jpg?a=1", HEAD, 10).status == 200
    assert server.paths == ["http://bilder.example/T/14/1/2.jpg?a=1"]


# ------------------------------------------------------------------ Bilder einer Textur

def test_preview_pictures_are_not_loaded_again(store, server):
    src = server.source()
    for i in range(40):
        store.get(src, 16, CELL.x + i % 16, CELL.y + i // 16)
    assert server.requests == 40
    server.requests = 0
    assert load(store, src, CELL, threading.Event(), Pace()).complete
    assert server.requests == 216


def test_generation_leaves_no_single_pictures(store, server, tmp_path, monkeypatch):
    monkeypatch.setattr(ortho_encode, "workers", lambda: 0)
    src = server.source()
    store.get(src, 16, CELL.x, CELL.y)
    before = _files(store)
    ortho_build.build_textures(tmp_path / "paket", TILE, [CELL], src, store, [ground([CELL])], [], threading.Event(), lambda *_: None)
    assert _files(store) == before and len(before) == 1


def test_blocks_of_a_wms_service_come_whole(store, server):
    got = load(store, server.wms(), CELL, threading.Event(), Pace())
    assert [p[:3] for p in got.pieces] == [(0, 0, 8), (8, 0, 8), (0, 8, 8), (8, 8, 8)] and server.requests == 4 and not _files(store)
    store.get(server.wms(), 16, CELL.x, CELL.y)             # die Vorschau legt den ersten Block in Einzelbildern ab
    server.requests = 0
    assert load(store, server.wms(), CELL, threading.Event(), Pace()).complete and server.requests == 3


def _group(*parts):
    return Source("EUR", "beide", "", parts[0].areas, "", parts=parts)


def test_one_complete_part_is_enough(store, server):
    src = _group(server.source("AAA"), server.source("BBB"))
    got = load(store, src, CELL, threading.Event(), Pace())
    assert got.part == "AAA" and got.complete and all(p.startswith("/AAA/") for p in server.paths) and not _files(store)


def test_gaps_of_one_part_are_filled_like_before(store, server, tmp_path, monkeypatch):
    monkeypatch.setattr(ortho_encode, "workers", lambda: 0)
    src = _group(server.source("AAA"), server.source("BBB"))
    server.answer = lambda path, n: 404 if path == f"/AAA/16/{CELL.x}/{CELL.y}.jpg" else 200
    _, gaps = ortho_build.build_textures(tmp_path / "paket", TILE, [CELL], src, store, [ground([CELL])], [], threading.Event(), lambda *_: None)
    assert not gaps
    kinds = [p.split("/")[1] for p in server.paths]
    assert kinds.count("BBB") == 1 and kinds.count("AAA") == 257          # nur die eine Lücke wird noch einmal gefragt


def test_white_areas_of_one_part_are_noticed(server):
    white = io.BytesIO()
    Image.new("RGB", (2048, 2048), "white").save(white, "JPEG")
    parts = ortho_fetch.CellParts(8, 16, 0, 0, [(0, 0, 8, white.getvalue())], part="AAA")
    assert ortho_encode._picture(parts) is None
    parts.part = ""
    assert ortho_encode._picture(parts).getextrema() == ((0, 0),) * 3     # wie bisher: außerhalb des Gebiets schwarz


def test_missing_detail_of_a_provider_is_enlarged(store, server):
    server.answer = lambda path, n: 404 if path.split("/")[2] == "16" else 200
    got = load(store, server.source(extern=True), CELL, threading.Event(), Pace())
    assert got.complete and server.requests == 256 + 64 and not _files(store)


@pytest.mark.parametrize("coast", [False, True])
@pytest.mark.parametrize("kind,limit", [("source", 0), ("wms", 3)])
def test_result_is_identical_to_the_old_way(store, server, kind, limit, coast):
    src = getattr(server, kind)()
    s, w, n, e = CELL.bounds
    land = ground([CELL])
    if coast:
        land = np.array([[(w - 1, s - 1, 0), ((w + e) / 2, s - 1, 0), ((w + e) / 2, n + 1, 0)], [(w - 1, s - 1, 0), ((w + e) / 2, n + 1, 0), (w - 1, n + 1, 0)]], float)
    new = np.asarray(ortho_encode._picture(load(store, src, CELL, threading.Event(), Pace()))).astype(int)
    old = np.asarray(ortho_tex.cell_image(store, src, CELL, TILE, [])).astype(int)          # der Weg von 0.14.1, heute noch für die Vorschau
    assert np.abs(new - old).max() <= limit
    a, b = ortho_tex.shore_alpha(CELL, [land]), ortho_tex.shore_alpha(CELL, [ortho_tex.near_land(CELL, [land])])
    assert (a is None and b is None) if not coast else (a == b).all()


def test_halt_does_not_wait_for_a_slow_service(store, server):
    server.delay = 5
    stop = threading.Event()
    threading.Timer(.3, stop.set).start()
    began = time.monotonic()
    with pytest.raises(Cancelled):
        load(store, server.source(), CELL, stop, Pace())
    assert time.monotonic() - began < 4


# ------------------------------------------------------------------ Tempo je Dienst

def test_service_says_slow_down():
    p = Pace(start=16)
    p.busy(None)
    assert p.width == 8
    p.busy(None)                                            # Absage auf einen gleichzeitigen Abruf
    assert p.width == 8


def test_pace_grows_after_64_answers_and_stops_at_the_limit():
    p = Pace()
    for _ in range(63):
        p.ok(30)
    assert p.width == 8
    p.ok(30)
    assert p.width == 16
    for _ in range(64 * 20):
        p.ok(30)
    assert p.width == 24


def test_pace_grows_slowly_after_a_refusal():
    p = Pace(start=16)
    p.busy(None)
    for _ in range(64):
        p.ok(30)
    assert p.width == 10


def test_pace_never_drops_below_two(monkeypatch):
    monkeypatch.setattr(ortho_fetch, "BURST_S", 0)
    p = Pace()
    for _ in range(9):
        p.busy(None)
    assert p.width == 2


def test_nobody_asks_before_retry_after():
    p, stop = Pace(), threading.Event()
    p.busy(60)
    threading.Timer(.3, stop.set).start()
    with pytest.raises(Cancelled):
        p.enter(stop)
    q = Pace()
    q.enter()                                               # ohne Bremse sofort
    q.leave()


@pytest.mark.parametrize("value,low,high", [("7", 7, 7), (None, None, None), ("Unsinn", None, None), ("-3", 0, 0), ("99999", 3600, 3600),
                                            ("Thu, 01 Jan 1970 00:00:00 GMT", 0, 0)])
def test_retry_after(value, low, high):
    got = ortho_sources.retry_after(value)
    assert got is None if low is None else low <= got <= high


def test_overloaded_service_halves_the_pace_and_recovers(store, monkeypatch):
    replies = [web.Reply(429, {"Retry-After": "0"}, b""), web.Reply(503, {}, b""), web.Reply(200, {}, _jpeg())]
    monkeypatch.setattr(store.session, "get", lambda *_: replies.pop(0))
    monkeypatch.setattr(ortho_sources.time, "sleep", lambda s: None)
    p = Pace()
    assert store._fetch("https://bilder.example/1", 30, 4, p) == _jpeg()
    assert p.width == 4 and not replies


def test_long_retry_after_is_respected(store, monkeypatch):
    calls = []
    monkeypatch.setattr(store.session, "get", lambda *_: calls.append(1) or web.Reply(429, {"Retry-After": "600"}, b""))
    src = Source("TEST", "Dienst", "https://bilder.example/{z}/{x}/{y}", (ortho_sources.WORLD,), "")
    for _ in range(3):
        with pytest.raises(RuntimeError, match="nicht erreichbar: Der Dienst ist überlastet"):
            store.get(src, 14, 1, 1)
    assert len(calls) == 1 and store._down["TEST"][0] > time.monotonic() + 500


def _jpeg():
    out = io.BytesIO()
    Image.new("RGB", (256, 256), (90, 120, 70)).save(out, "JPEG")
    return out.getvalue()


# ------------------------------------------------------------------ Rechenprozesse

CELLS = [Cell(15, CELL.x // 32 * 16 + 16 * i, CELL.y // 32 * 16) for i in range(6)]


class Watched(ortho_encode.Encoders):
    """Merkt sich die Prozesse über ihr Ende hinaus."""
    seen: list = []

    def close(self, now=False):
        Watched.seen += self.processes()
        super().close(now)


@pytest.fixture
def two_processes(monkeypatch):
    Watched.seen = []
    monkeypatch.delenv("AIRPORTBUILDER_SERIAL", raising=False)
    monkeypatch.setattr(ortho_encode, "workers", lambda: 2)
    monkeypatch.setattr(ortho_encode, "Encoders", Watched)
    monkeypatch.setattr(ortho_build, "SIZE", 256)
    yield Watched
    # Pool und Programm warten beide auf das Ende. Wer den Status nicht bekommt, sieht den Prozess noch einen Augenblick als laufend.
    end = time.monotonic() + 2
    while any(p.is_alive() for p in Watched.seen) and time.monotonic() < end:
        time.sleep(.02)
    assert Watched.seen and not any(p.is_alive() for p in Watched.seen)


def _build(tmp_path, store, src, stop, progress=lambda *_: None, log=lambda m: None, cells=None):
    cells = CELLS if cells is None else cells
    return ortho_build.build_textures(tmp_path / "paket", TILE, cells, src, store, [ground(CELLS)], [], stop, progress, log)


def _made(tmp_path):
    return sorted(p.stem for p in (tmp_path / "paket" / "textures").glob("*.dds"))


def test_processes_write_all_textures(tmp_path, store, server, two_processes):
    lines = []
    alphas, gaps = _build(tmp_path, store, server.source(), threading.Event(), log=lines.append)
    assert (alphas, gaps, lines) == ({}, [], []) and len(_made(tmp_path)) == 6
    d = json.loads((tmp_path / "paket" / ortho_build.MANIFEST).read_text(encoding="utf-8"))
    assert sorted(d["textures"]) == _made(tmp_path) and Image.open(tmp_path / "paket" / "textures" / f"{_made(tmp_path)[0]}.dds").size == (256, 256)


def test_cancel_stops_all_processes(tmp_path, store, server, two_processes):
    stop = threading.Event()

    def last_waits(path, n):                                # die letzte Textur ist beim Abbruch sicher noch unterwegs
        if int(path.split("/")[3]) >= CELLS[-1].x:
            stop.wait(20)
        return 200
    server.answer = last_waits
    with pytest.raises(Cancelled):
        _build(tmp_path, store, server.source(), stop, lambda done, _: done == 2 and stop.set())
    d = json.loads((tmp_path / "paket" / ortho_build.MANIFEST).read_text(encoding="utf-8"))
    assert 2 <= len(d["textures"]) and set(d["textures"]) <= set(_made(tmp_path))       # Fertiges bleibt


def test_cancel_at_the_last_texture_is_not_lost(tmp_path, store, server, two_processes):
    """Wurde die letzte Textur gerade noch fertig, lief die Erzeugung trotz Abbruch weiter."""
    stop = threading.Event()
    with pytest.raises(Cancelled):
        _build(tmp_path, store, server.source(), stop, lambda done, _: done == len(CELLS) and stop.set())
    d = json.loads((tmp_path / "paket" / ortho_build.MANIFEST).read_text(encoding="utf-8"))
    assert len(d["textures"]) == len(CELLS), "Fertiges bleibt"


def test_dead_process_is_reported(tmp_path, store, server, two_processes, monkeypatch):
    pools, server.delay = [], .02
    real = Watched.__init__
    monkeypatch.setattr(Watched, "__init__", lambda self, *a: (real(self, *a), pools.append(self))[0])

    def kill(done, _):
        if done == 1:
            for p in pools[0].processes():
                Watched.seen.append(p)
                p.kill()
    with pytest.raises(RuntimeError, match="Rechenprozess wurde unerwartet beendet"):
        _build(tmp_path, store, server.source(), threading.Event(), kill)
    assert _made(tmp_path)


def test_without_processes_the_program_works_alone(tmp_path, store, server, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError("gesperrt")
    lines = []
    monkeypatch.setattr(ortho_encode, "workers", lambda: 2)
    monkeypatch.setattr(ortho_encode, "ProcessPoolExecutor", refuse)
    monkeypatch.setattr(ortho_build, "SIZE", 256)
    _build(tmp_path, store, server.source(), threading.Event(), log=lines.append, cells=CELLS[:2])
    assert len(_made(tmp_path)) == 2 and "Rechenprozesse lassen sich nicht starten" in lines[0]


def test_number_of_processes(monkeypatch):
    monkeypatch.delenv("AIRPORTBUILDER_SERIAL", raising=False)
    for cores, want in ((None, 1), (1, 1), (4, 3), (32, 8)):
        monkeypatch.setattr(ortho_encode.os, "cpu_count", lambda n=cores: n)
        assert ortho_encode.workers() == want
    monkeypatch.setenv("AIRPORTBUILDER_SERIAL", "1")
    assert ortho_encode.workers() == 0


# ------------------------------------------------------------------ Vorarbeiten

def _early(st):
    return st.root / "Output" / "Airportbuilder" / "_vorab"


@pytest.fixture
def ahead(st, monkeypatch):  # noqa: F811
    """Fertig geprüfte Kachel mit eingeschaltetem Vorarbeiten; gestartet wird im Test."""
    _plan(st, "+39+003", zl=16)
    st.settings["ortho_ahead"] = True
    monkeypatch.setattr(ortho_build, "free_mb", lambda folder: 100_000)
    yield st
    ortho_ahead.stop(st)


def _work(st):  # noqa: F811
    assert ortho_ahead.start(st, st.orthos.plan)
    st.orthos.ahead.thread.join(60)
    assert not st.orthos.ahead.thread.is_alive()


def test_ahead_work_is_taken_over(ahead, net):  # noqa: F811
    plan = ahead.orthos.plan
    n = len(plan.tiles[39, 3].cells)
    assert n > 1
    _work(ahead)
    assert ortho_ahead.to_json(ahead) == {"on": True, "running": False, "done": n, "total": n}
    calls = len(net.calls)
    ortho_api.api_build(ahead, {"version": plan.version})
    _wait(ahead)
    assert ortho_api.api_status(ahead, {})["error"] == ""
    assert len(net.calls) == calls                          # nichts wird noch einmal geladen
    assert not _early(ahead).exists() and any(f"{n} Texturen waren schon" in m for m in ahead.log_lines)
    pack = ortho_api._packs_dir(ortho_api.changes.all_changes()[0]) / "zOrtho4XP_+39+003"
    assert len(list((pack / "textures").glob("*.dds"))) == n


def test_changed_source_discards_the_ahead_work(ahead, tmp_path):
    _work(ahead)
    assert list(_early(ahead).rglob("*.dds"))
    a = ahead.orthos.plan
    b = ortho_api.Plan(a.route, a.options, a.samples)
    b.tiles = {k: replace(t, source=replace(t.source, key="ANDERE")) for k, t in a.tiles.items()}
    assert ortho_ahead.stop(ahead) and ortho_ahead.adopt(ahead, b, tmp_path / "pakete") == 0
    assert not _early(ahead).exists() and not list((tmp_path / "pakete").rglob("*.dds"))


def test_second_check_keeps_finished_textures(ahead):
    _work(ahead)
    kept = {f.name: f.stat().st_mtime_ns for f in _early(ahead).rglob("*.dds")}
    _plan(ahead, "+39+003", zl=16)                          # noch einmal geprüft: nichts entsteht doppelt
    ahead.orthos.ahead.thread.join(60)
    assert {f.name: f.stat().st_mtime_ns for f in _early(ahead).rglob("*.dds")} == kept


def test_ahead_work_respects_free_space(ahead, monkeypatch):
    monkeypatch.setattr(ortho_build, "free_mb", lambda folder: 4_999)
    assert not ortho_ahead.start(ahead, ahead.orthos.plan) and not _early(ahead).exists()


def test_ahead_work_ends_when_space_runs_low(ahead, monkeypatch):
    left = iter([100_000])
    monkeypatch.setattr(ortho_build, "free_mb", lambda folder: next(left, 4_999))
    monkeypatch.setattr(ortho_build, "WORKERS", 1)
    _work(ahead)
    assert 1 <= len(list(_early(ahead).rglob("*.dds"))) < len(ahead.orthos.plan.tiles[39, 3].cells)


def test_ahead_work_counts_as_free_space(ahead, monkeypatch):
    _work(ahead)
    size = ortho_ahead.size_mb(ahead)
    monkeypatch.setattr(ortho_ahead, "size_mb", lambda st: size + 100_000)
    monkeypatch.setattr(ortho_build, "free_mb", lambda folder: 0)
    assert ortho_api._plan_json(ahead, ahead.orthos.plan)["free_mb"] == size + 100_000


def test_halt_only_for_the_plan_that_is_meant(ahead, net):  # noqa: F811
    net.job_running = lambda: True
    net.hold_imagery()
    assert ortho_ahead.start(ahead, ahead.orthos.plan)
    ortho_api.api_ahead(ahead, {"version": "ein anderer"})
    assert ortho_ahead.to_json(ahead)["running"]
    assert not ortho_api.api_ahead(ahead, {"version": ahead.orthos.plan.version})["running"]
    net.release()


def test_ahead_work_ends_with_the_program(ahead, net):  # noqa: F811
    net.job_running = lambda: True
    net.hold_imagery()
    assert ortho_ahead.start(ahead, ahead.orthos.plan)
    ahead.quit_event.set()
    ahead.orthos.ahead.thread.join(20)
    assert not ahead.orthos.ahead.thread.is_alive()
    net.release()


def test_switch_is_remembered_and_cleans_up(ahead):
    _work(ahead)
    assert ortho_api.api_ahead(ahead, {"on": False})["on"] is False
    assert not _early(ahead).exists() and settings.load_settings()["ortho_ahead"] is False
    assert not ortho_ahead.start(ahead, ahead.orthos.plan)
    assert ortho_api.api_ahead(ahead, {"on": True})["on"] is True
    ahead.orthos.ahead.thread.join(60)
    assert list(_early(ahead).rglob("*.dds"))


def test_no_ahead_work_during_a_job(ahead):
    ahead.orthos.job = ortho_api.Job()
    try:
        assert not ortho_ahead.start(ahead, ahead.orthos.plan)
    finally:
        ahead.orthos.job = None
