"""Orthos ohne Browser: Kachel ansehen, prüfen, erzeugen, abbrechen, fortsetzen und was dabei schiefgehen kann."""
import threading

import numpy as np
import pytest

from airportbuilder import changes, changes_api, ortho_api, ortho_build, ortho_sources, route_api, server, settings

from .e2e.fakenet import FakeNet, settle
from .e2e.world import install_tools, make_root, quiet_catalog


@pytest.fixture
def net(monkeypatch):
    n = FakeNet.install(monkeypatch)
    n.job_running = lambda: False
    yield n
    n.release()
    assert not n.leaks, f"Nicht nachgebildete Adressen: {n.leaks}"


@pytest.fixture
def st(tmp_path, monkeypatch, net):
    for name, sub in (("HOME", ""), ("USERPROFILE", ""), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (tmp_path / "heim" / sub).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(tmp_path / "heim" / sub))
    install_tools(monkeypatch, tmp_path / "programm" / "tools")
    monkeypatch.setattr(settings, "broken_file", None)
    quiet_catalog(monkeypatch)
    settings.save_settings({"xplane_root": str(make_root(tmp_path, net.marks)), "ortho_ahead": False})    # eigene Tests in test_ortho_speed.py
    s = server.AppState()
    yield s
    net.release()
    if s.orthos.job:
        s.orthos.job.stop.set()
    _wait(s)
    settle(s)


def _wait(st):
    for t in threading.enumerate():
        if t.name == "orthos":
            t.join(30)
            assert not t.is_alive()


def _plan(st, *tiles, zl=14):
    return ortho_api.api_tile_plan(st, {"tiles": [{"tile": t, "zl": zl, "all": True} for t in tiles]})


def _look(st, *tiles):
    return ortho_api.api_tile_look(st, {"tiles": list(tiles)})["tiles"]


def _down(monkeypatch):
    calls = []

    def fetch(self, url, *_):
        calls.append(url)
        self.failed += 1
        raise RuntimeError("Luftbilddienst nicht erreichbar")

    monkeypatch.setattr(ortho_sources.TileStore, "_fetch", fetch)
    return calls


# ------------------------------------------------------------------ Kachel ansehen

def test_look_reports_terrain_and_source(st):
    got = _look(st, "+39+002", "+38+003", "+30+003")
    assert [(t["tile"], t["terrain"], t["checked"]) for t in got] == [("+39+002", True, True), ("+38+003", False, True), ("+30+003", True, True)]
    assert "PNOA" in got[0]["source"] and got[1]["source"] is None and got[2]["source"] is None


def test_look_takes_six_tiles_and_refuses_seven(st):
    names = [f"+39{lon:+04d}" for lon in range(7)]
    assert [t["tile"] for t in _look(st, *names[:6])] == names[:6]
    with pytest.raises(ValueError, match="höchstens sechs"):
        _look(st, *names)


def test_look_with_an_empty_list(st, net):
    assert _look(st) == [] and net.calls == []


@pytest.mark.parametrize("name", ["", "Mallorca", "39+002", "+95+002", "+39+200"])
def test_look_refuses_unknown_names(st, name):
    with pytest.raises(ValueError, match="Unbekannte Kachel"):
        _look(st, name)


def test_outage_is_not_reported_as_no_imagery(st, monkeypatch):
    calls = _down(monkeypatch)
    got, = _look(st, "+39+002")
    assert got["source"] is None and got["checked"] is False
    assert len(calls) == 1                                  # der ausgefallene Dienst wird nicht 25-mal gefragt


def test_failed_service_is_left_alone_for_a_while(monkeypatch, tmp_path):
    """Sonst wartet bei einem Ausfall jede der vielen Bildkacheln rund 15 Sekunden, die Erzeugung steht stundenlang."""
    calls = _down(monkeypatch)
    pnoa, store = next(s for s in ortho_sources.SOURCES if s.key == "PNOA"), ortho_sources.TileStore(tmp_path)
    for x in range(20):
        with pytest.raises(RuntimeError, match="nicht erreichbar"):
            store.get(pnoa, 14, x, 0)
    assert len(calls) == 1
    monkeypatch.setattr(ortho_sources, "PAUSE_S", -1)
    store._down.clear()
    for x in range(2):
        with pytest.raises(RuntimeError):
            store.get(pnoa, 14, x, 0)
    assert len(calls) == 3                                  # nach der Pause wird wieder gefragt


def test_small_island_between_the_samples_is_found(st, monkeypatch):
    seen = []

    class Island:                                           # ein Dreieck Land nahe der Ecke, fern aller Stichproben
        land = np.array([[[2.01, 39.01, 0, 0, 0], [2.02, 39.01, 0, 0, 0], [2.01, 39.02, 0, 0, 0]]])

    def get(store, src, z, x, y):
        seen.append((x, y))
        from .e2e.fakenet import PICTURE
        return PICTURE if (x, y) == tuple(int(v) for v in ortho_api.tile_xy(39 + .04 / 3, 2 + .04 / 3, 14)) else None

    monkeypatch.setattr(ortho_api, "load_mesh", lambda *a: Island())
    monkeypatch.setattr(ortho_sources.TileStore, "get", get)
    got, = _look(st, "+39+002")
    assert "PNOA" in got["source"] and len(seen) > 25


# ------------------------------------------------------------------ Prüfen und Erzeugen

def test_plan_build_cancel_and_resume(st, net):
    plan = _plan(st, "+39+003")
    assert plan["tiles"][0]["state"] == "neu" and plan["total"]["textures"] > 0
    net.job_running = lambda: (j := st.orthos.job) is not None and not j.finished
    net.hold_imagery()
    ortho_api.api_build(st, {"version": plan["version"]})
    with pytest.raises(ValueError, match="Es werden bereits Orthos erzeugt"):
        ortho_api.api_build(st, {"version": plan["version"]})           # zweiter Auftrag, während der erste läuft
    ortho_api.api_cancel(st, {})
    net.release()
    _wait(st)
    first = ortho_api.api_status(st, {})
    assert first["finished"] and first["error"] == "abgebrochen"
    plan = _plan(st, "+39+003")
    ortho_api.api_build(st, {"version": plan["version"]})
    _wait(st)
    done = ortho_api.api_status(st, {})
    assert done["error"] == "" and done["result"]["change"] == first["change"]      # dieselbe Änderung wird fortgesetzt
    assert [c["id"] for c in changes.all_changes()] == [first["change"]]


def test_outdated_plan_is_refused(st):
    _plan(st, "+39+003")
    with pytest.raises(ValueError, match="nicht mehr aktuell"):
        ortho_api.api_build(st, {"version": "alt"})


def test_too_little_space(st, monkeypatch):
    plan = _plan(st, "+39+003")
    monkeypatch.setattr(ortho_build, "free_mb", lambda folder: 0)
    with pytest.raises(ValueError, match="Zu wenig Speicherplatz"):
        ortho_api.api_build(st, {"version": plan["version"]})
    assert st.orthos.job is None and changes.all_changes() == []


def test_source_fails_while_building(st, monkeypatch):
    plan = _plan(st, "+39+003", zl=16)                      # feiner als beim Prüfen: die Bilder müssen neu geladen werden
    _down(monkeypatch)
    ortho_api.api_build(st, {"version": plan["version"]})
    _wait(st)
    job = ortho_api.api_status(st, {})
    assert job["finished"] and "nicht erreichbar" in job["error"]
    assert changes.all_changes()[0]["groups"]["orthos"]["state"] == changes.OPEN


# ------------------------------------------------------------------ Route und Vorschau

ROUTE = {"name": "Insel", "points": [{"lat": 39.5, "lon": 2.5, "name": "A", "airport": False}, {"lat": 39.5, "lon": 2.53, "name": "B", "airport": False}]}


def test_route_plan_quality_and_preview(st):
    plan = ortho_api.api_plan(st, {"route": ROUTE, "options": {"vfr": True, "max_zl": 16, "corridor_m": 2000}})
    tile, = [t for t in plan["tiles"] if t["id"] == "+39+002"]
    assert tile["state"] == "neu" and "PNOA" in tile["source"] and plan["length_nm"] == 1.4
    lower = ortho_api.api_quality(st, {"version": plan["version"], "zl": 14})
    assert lower["quality"] == 14 and lower["total"]["textures"] <= plan["total"]["textures"]
    with pytest.raises(ValueError, match="nicht mehr aktuell"):
        ortho_api.api_quality(st, {"version": "alt", "zl": 14})
    zl, x, y = 14, *(int(v) for v in ortho_api.tile_xy(39.5, 2.5, 14))
    body, kind = ortho_api.get(st, "/api/route/tile", {"z": [str(zl)], "x": [str(x)], "y": [str(y)]})
    assert kind in ("image/jpeg", "image/webp") and len(body) > 100
    assert ortho_api.get(st, "/api/route/tile", {"z": ["x"]}) is None
    view = ortho_api.api_view(st, {"lat": 39.5, "lon": 2.5, "points": [[39.5, 2.5]]})
    patch = view["patches"][0]
    assert len(patch["h"]) == patch["n"] ** 2 and len(view["ground"]) == 1
    cell = f"{patch['zl']}", f"{patch['x']}", f"{patch['y']}"
    data, kind = ortho_api.get(st, "/api/route/texture", dict(zip(("z", "x", "y"), ([v] for v in cell))))
    assert kind in ("image/jpeg", "image/webp") and len(data) > 100


def _build(st, planned, **more):
    plan = ortho_api.api_plan(st, {"route": planned, "options": {"vfr": True, "max_zl": 14, "corridor_m": 2000}, "renew": ["+39+002"]})
    ortho_api.api_build(st, {"version": plan["version"], **more})
    _wait(st)
    done = ortho_api.api_status(st, {})
    assert done["error"] == ""
    return changes.load(done["result"]["change"]), done["result"]["warnings"]


def _import(st, c):
    changes.import_groups(c, list(c["groups"]), st.settings, st.root, st.log)


def test_route_brings_its_flight_plan(st):
    folder = st.root / "Output" / "FMS plans"
    c, warnings = _build(st, ROUTE, route={**ROUTE, "cruise_ft": 3500})
    assert c["groups"]["flightplan"]["state"] == "erzeugt" and not warnings and not list(folder.glob("*.fms"))
    _import(st, c)
    f, = folder.glob("*.fms")
    assert f.name.startswith("APB_") and "3500.000000 39.500000 2.530000" in f.read_text()
    changes.undo_groups(c, list(c["groups"]), "delete", st.settings, st.root, st.log)
    assert not f.exists()


def test_newer_route_can_replace_the_older_entry(st):
    """Zwei Routen über dieselbe Kachel: Der Archiveintrag lässt sich überschreiben, beide Flugpläne bleiben."""
    a, _ = _build(st, ROUTE, route=ROUTE)
    _import(st, a)
    changes.archive([a["id"]], "new")
    other = {**ROUTE, "points": [ROUTE["points"][0], {**ROUTE["points"][1], "lat": 39.51}]}
    b, _ = _build(st, other, route=other)
    _import(st, b)
    changes.archive([b["id"]], "replace")
    merged = changes.load(b["id"])
    assert len(merged["groups"]["flightplan"]["items"]) == 2
    changes.undo_groups(merged, list(merged["groups"]), "delete", st.settings, st.root, st.log)
    assert not list((st.root / "Output" / "FMS plans").glob("*.fms"))


def test_orthos_survive_a_plan_that_cannot_be_written(st, monkeypatch):
    def fail(*a, **k):
        raise OSError(28, "Platte voll")
    monkeypatch.setattr(route_api, "_put_plan", fail)
    c, warnings = _build(st, ROUTE, route=ROUTE)
    assert c["groups"]["orthos"]["state"] == "erzeugt" and "flightplan" not in c["groups"] and "Flugplan" in warnings[0]


def test_tiles_and_a_single_airport_have_no_flight_plan(st):
    c, _ = _build(st, ROUTE)
    assert "flightplan" not in c["groups"]
    around = ortho_api.api_airport(st, {"icao": "LEXX"})
    c, warnings = _build(st, around, route=around)
    assert "flightplan" not in c["groups"] and not warnings


def test_route_without_points_or_too_long(st):
    with pytest.raises(ValueError, match="keine Wegpunkte"):
        ortho_api.api_plan(st, {"route": {"name": "leer", "points": []}})
    far = {"name": "weit", "points": [{"lat": 39.5, "lon": 2.5, "name": "A", "airport": False}, {"lat": 60, "lon": 40, "name": "B", "airport": False}]}
    with pytest.raises(ValueError, match="länger als 1600 NM"):
        ortho_api.api_plan(st, {"route": far})


def test_route_from_an_airport(st):
    got = ortho_api.api_airport(st, {"icao": "LEXX"})
    assert got["name"] == "Umgebung LEXX" and len(got["points"]) == 1


def test_status_without_a_job(st):
    assert ortho_api.api_status(st, {}) == {"finished": True, "result": None, "error": ""}


# ------------------------------------------------------------------ Umfang und Aufräumen

def test_all_sizes_come_from_the_same_numbers(st):
    plan = _plan(st, "+39+002", "+39+003")
    now = next(q for q in plan["qualities"] if q["zl"] == 14)
    assert (now["disk_mb"], now["download_mb"]) == (plan["total"]["disk_mb"], plan["total"]["download_mb"])
    tp = st.orthos.plan.tiles[39, 2]
    assert set(tp.cells) == tp.coast & set(tp.cells)        # die Insel ist kleiner als eine Textur der Stufe 14: überall Küste
    fine = tp.choices[19]
    assert any(c not in tp.coast for c in fine) and any(c in tp.coast for c in fine)


def _pictures(st, tile):
    x, y = (int(v) for v in ortho_api.tile_xy(tile[0] + .5, tile[1] + .5, 14))
    return st.orthos.store.path(st.orthos.plan.tiles[tile].source, 14, x, y)


def _wait_import(st, change, groups):
    changes_api.api_import(st, {"id": change["id"], "groups": groups})
    for t in threading.enumerate():
        if t.name == "aenderung":
            t.join(30)
    return changes_api.api_status(st, {})


def test_import_frees_the_downloads_of_this_tile_only(st):
    plan = _plan(st, "+39+002")
    ortho_api.api_build(st, {"version": plan["version"]})
    _wait(st)
    c = changes.load(ortho_api.api_status(st, {})["result"]["change"])
    mine = _pictures(st, (39, 2))
    st.orthos.store._keep(mine, b"x")
    _plan(st, "+39+003")
    other = _pictures(st, (39, 3))
    st.orthos.store._keep(other, b"x")
    assert _wait_import(st, c, ["orthos"])["error"] == ""
    assert not mine.exists() and other.exists()
    assert [d.name[:7] for d in (st.orthos.cache / "dsf").iterdir()] == ["+39+003"]


def test_same_plan_can_be_built_again_after_the_cache_is_empty(st):
    plan = _plan(st, "+39+002")
    ortho_build.free_cache(st.orthos.cache, (39, 2))
    ortho_api.api_build(st, {"version": plan["version"]})
    _wait(st)
    assert ortho_api.api_status(st, {})["error"] == ""


def test_failed_import_keeps_the_downloads(st, monkeypatch):
    plan = _plan(st, "+39+002")
    ortho_api.api_build(st, {"version": plan["version"]})
    _wait(st)
    c = changes.load(ortho_api.api_status(st, {})["result"]["change"])
    st.orthos.store._keep(_pictures(st, (39, 2)), b"x")
    before = sorted(p for p in st.orthos.cache.rglob("*") if p.is_file())

    def broken(*a, **k):
        raise OSError(28, "Platte voll")
    monkeypatch.setattr(changes, "_pack_in", broken)
    assert _wait_import(st, c, ["orthos"])["error"]
    assert ortho_api.free_after_import(st, changes.load(c["id"]), ["orthos"]) == 0      # erst, wenn die Kachel wirklich in X-Plane liegt
    assert sorted(p for p in st.orthos.cache.rglob("*") if p.is_file()) == before
