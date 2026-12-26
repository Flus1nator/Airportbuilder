"""Orthos und Route mit Claude: Kacheln, Stufen, Quellen und Kennungen werden geprüft, gestartet wird nichts."""

from types import SimpleNamespace as NS

import pytest

from airportbuilder import claude_routes, claude_tasks, navdata, ortho_sources, route_api
from airportbuilder.route import Waypoint

AIRPORTS = {"EDLW": Waypoint(51.518, 7.612, "EDLW", 425.0, True), "EDDL": Waypoint(51.289, 6.767, "EDDL", 147.0, True)}


@pytest.fixture
def st(tmp_path, monkeypatch):
    def airport(st_, code):
        if code.strip().upper() not in AIRPORTS:
            raise ValueError(f"Den Flugplatz {code} kennt deine X-Plane-Installation nicht.")
        return AIRPORTS[code.strip().upper()]

    nav = navdata.NavData(pos={("BOMBI", "ED", 11): (51.4, 7.2)})
    monkeypatch.setattr(route_api, "_airport", airport)
    monkeypatch.setattr(navdata, "load", lambda root: nav)
    return NS(settings={}, cache_dir=tmp_path, scan={}, root=tmp_path, claude_tasks={}, log=lambda _: None, pick_folder=None)


def tiles(**kw):
    return {"name": "Ruhrgebiet", "tiles": ["+51+007"], "zl": 17, "source": "Automatisch", **kw}


def test_tiles_are_taken_over_as_given(st):
    out, notes = claude_routes.Orthos().check(st, {}, tiles())
    assert (out["tiles"], out["zl"], out["source"], notes) == (["+51+007"], 17, "", [])


@pytest.mark.parametrize("bad", [{"tiles": []}, {"tiles": ["51/7"]}, {"tiles": ["+91+007"]}, {"zl": 13}, {"zl": 20},
                                 {"tiles": [f"+51+00{i}" for i in range(7)]}, {"source": "Gibt es nicht"}])
def test_unknown_tiles_levels_and_sources_are_rejected(st, bad):
    with pytest.raises(ValueError):
        claude_routes.Orthos().check(st, {}, tiles(**bad))


def test_task_names_sources_without_addresses(st, monkeypatch):
    monkeypatch.setattr(claude_routes.ortho_tiles, "inventory", lambda settings, root: [])
    text = str(claude_routes.Orthos().context(st, {"tiles": ["+51+007"]}))
    assert "://" not in text and ortho_sources.allowed({})[0].title in text


def route(**kw):
    return {"name": "Ruhrflug", "start": "EDLW", "goal": "EDDL", "rule": "IFR", "points": [{"name": "BOMBI", "lat": 51.41, "lon": 7.21}], **kw}


def test_route_snaps_to_navigation_data(st):
    out, notes = claude_routes.Routes().check(st, {}, route())
    assert [p["name"] for p in out["points"]] == ["EDLW", "BOMBI", "EDDL"] and (out["points"][1]["lat"], out["points"][1]["kind"]) == (51.4, "fix")
    assert notes == []


@pytest.mark.parametrize("bad", [{"start": "XXXX"}, {"points": [{"name": "ZZZZZ", "lat": 51.4, "lon": 7.2}]},
                                 {"points": [{"name": "BOMBI", "lat": 40.0, "lon": 2.0}]}, {"goal": "EDLW"}, {"rule": "DCT"}])
def test_unknown_identifiers_are_rejected(st, bad):
    with pytest.raises(ValueError):
        claude_routes.Routes().check(st, {}, route(**bad))


def test_vfr_may_name_places(st):
    out, _ = claude_routes.Routes().check(st, {}, route(rule="VFR", points=[{"name": "Halterner See", "lat": 51.75, "lon": 7.2}]))
    assert out["points"][1]["name"] == "Halterner See"


def test_only_one_proposal_at_a_time(st):
    with pytest.raises(ValueError, match="nur einen"):
        claude_routes.Routes().apply(st, {}, [{}, {}])


def test_ifr_keeps_a_height_the_planner_reads_as_ifr(st):
    out, _ = claude_routes.Routes().check(st, {}, route())
    d = claude_routes.Routes().apply(st, {"alt": "5000"}, [out])
    assert d["vfr"] is False and d["cruise_ft"] == 24000.0
    assert claude_tasks.KINDS["route"].key == "route"
