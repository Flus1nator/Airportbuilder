"""Region untersuchen: Orthos, Landmarken und Airports im Rahmen."""
import json

import pytest

from airportbuilder import airports, changes, landmarks_api, region
from airportbuilder.dsf import tile_name

from .test_v06 import _state, xp  # noqa: F401 (Fixture)
from .test_v11 import root, settings, tile_pack  # noqa: F401 (Fixtures)


def tips(rows, do):
    return [t["action"]["tiles"] for t in rows if t.get("action", {}).get("do") == do]


def test_tiles_only_touched_at_the_edge_do_not_count():
    assert region.tiles_in((39.2, 2.3, 40.02, 3.5)) == [(39, 2), (39, 3)]
    assert region.tiles_in((39.5, 2.99, 39.52, 3.01)) == [(39, 2), (39, 3)]        # kleiner Rahmen genau auf der Grenze
    assert region.tiles_in((-0.5, -0.5, 0.5, 0.5)) == [(-1, -1), (-1, 0), (0, -1), (0, 0)]


@pytest.fixture
def mesh(monkeypatch):
    """Gelände gibt es überall außer in +38+002."""
    monkeypatch.setattr(region, "global_dsf", lambda r, t: None if t == (38, 2) else r / "x.dsf")


def test_every_tile_gets_the_fitting_suggestion(root, settings, mesh):  # noqa: F811
    cs = root / "Custom Scenery"
    tile_pack(cs, "zOrtho4XP_+39+002", (39, 2), [14, 15])
    tile_pack(cs, "zOrtho4XP_+39+003", (39, 3), [17])
    (cs / "scenery_packs.ini").write_text("I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/zOrtho4XP_+39+002/\n"
                                          "SCENERY_PACK_DISABLED Custom Scenery/zOrtho4XP_+39+003/\n")
    rows, found = region.look_at_orthos(settings, root, (38.0, 2.0, 41.0, 4.0))
    state = {r["tile"]: (r["state"], r["zl"]) for r in rows}
    assert state["+39+002"] == ("aktiv", 15) and state["+39+003"] == ("inaktiv", 17) and state["+40+002"][0] == "fehlt"
    assert (rows[-1]["tile"], rows[-1]["why"]) == ("+38+002", region.NO_TERRAIN)     # kein Gelände: hinten, mit Grund
    assert [r["tile"] for r in rows if r["why"]] == ["+38+002"]
    assert tips(found, "tiles") == [["+39+003"], ["+39+002"]]                       # einschalten, Detailstufe erhöhen
    assert tips(found, "plan") == [["+38+003", "+40+002", "+40+003"]]
    assert tips(found, "overlays") == [["+39+002"]]


def test_no_offer_where_no_free_imagery_exists(root, settings, mesh):  # noqa: F811
    _, found = region.look_at_orthos(settings, root, (60.0, 20.0, 61.0, 21.0))
    assert [t["kind"] for t in found] == ["info"] and tile_name((60, 20)) in found[0]["text"]


def test_airports_in_the_frame(root, tmp_path, monkeypatch):  # noqa: F811
    def ap(i, cls, lat, has3d=False, closed=False):
        return {"id": i, "icao": i, "name": f"Platz {i}", "lat": lat, "lon": 3.0, "cls": cls, "has3d": has3d, "closed": closed}
    index = [ap("AAAA", "airline", 39.5), ap("BBBB", "airline", 39.6, True), ap("CCCC", "ga", 39.7), ap("DDDD", "heli", 39.5),
             ap("EEEE", "airline", 45.0), ap("FFFF", "airline", 39.5, closed=True), ap("GGGG", "light", 39.4)]
    monkeypatch.setattr(airports, "load_index", lambda *a: {a["id"]: a for a in index})
    monkeypatch.setattr(airports, "installed_packs", lambda r: {"CCCC": ["eins", "zwei"], "GGGG": ["drei"]})
    monkeypatch.setattr(region, "custom_packs", lambda r, i: [{"name": n, "enabled": n != "drei"} for n in ("eins", "zwei", "drei")])
    rows, more, found = region.look_at_airports(root, tmp_path, (39.0, 2.0, 40.0, 4.0), print)
    assert {r["id"]: r["state"] for r in rows} == {"AAAA": "leer", "BBBB": "3d", "CCCC": "custom", "GGGG": "aus"} and more == 0
    assert [t["title"][:4] for t in found] == ["AAAA", "CCCC", "GGGG"]


def test_region_still_answers_when_the_landmark_search_fails(xp, monkeypatch):  # noqa: F811
    xp_state = _state(xp)
    def fail(st, body):
        raise ValueError("OpenStreetMap antwortet nicht.")
    monkeypatch.setattr(region.landmarks_api, "api_scan", fail)
    d = region.api_region(xp_state, {"bbox": [51.0, 6.0, 52.0, 7.0]})
    assert "antwortet nicht" in d["notes"][0] and d["landmarks"]["items"] == []
    with pytest.raises(ValueError):
        region.api_region(xp_state, {"bbox": [52.0, 6.0, 51.0, 7.0]})


# ------------------------------------------------------------------ Funde der Region erzeugen

@pytest.fixture
def scanned(xp, monkeypatch):  # noqa: F811
    st = _state(xp)
    marks = {f"osm_node_{n}": {"id": f"osm_node_{n}", "name": f"Turm {n}", "group": "Türme", "lat": 39.5, "lon": 2.5, "height": 20.0, "kind": "tower",
                               "source": "OpenStreetMap", "status": "fehlt", "info": ""} for n in (1, 2)}

    def scan(state, body):
        state.scan = dict(marks)
        return {"items": list(marks.values()), "more": 0, "note": "", "km": 1}

    monkeypatch.setattr(landmarks_api, "api_scan", scan)
    monkeypatch.setattr(landmarks_api.landmarks, "with_model", lambda e: e)
    monkeypatch.setattr(landmarks_api.landmarks, "build_mesh", lambda e: None)
    monkeypatch.setattr(landmarks_api.landmarks, "build_pack", lambda root, items, out, tool, log: _pack(out, items))
    region.api_region(st, {"bbox": [39.0, 2.0, 40.0, 3.0]})
    return st


def _pack(out, items):
    out.mkdir(parents=True, exist_ok=True)
    (out / landmarks_api.landmarks.MARKER).write_text(json.dumps({"landmarks": [e["id"] for e in items]}), encoding="utf-8")


def test_finds_of_the_region_survive_another_scan(scanned):
    scanned.scan = {}                                       # „Bereich untersuchen“ im Reiter Landmarken
    assert landmarks_api._find(scanned, "osm_node_1")["name"] == "Turm 1"
    region.landmarks_api.api_scan = lambda st, body: {"items": [], "more": 0, "note": "", "km": 1}
    region.api_region(scanned, {"bbox": [39.0, 2.0, 40.0, 3.0]})
    with pytest.raises(ValueError, match="gibt es nicht"):
        landmarks_api._find(scanned, "osm_node_1")          # die neue Untersuchung hat ihn nicht mehr gefunden


def test_unknown_landmark_and_no_scan_at_all(xp):  # noqa: F811
    with pytest.raises(ValueError, match="gibt es nicht"):
        landmarks_api._find(_state(xp), "osm_node_1")


def test_landmarks_join_a_waiting_change_only(scanned):
    build = lambda i, change="": landmarks_api.api_build(scanned, {"ids": [f"osm_node_{i}"], "change": change})["change"]     # noqa: E731
    first = build(1)
    assert build(2, first) == first
    c = changes.load(first)
    c["groups"]["landmarks"]["state"] = changes.ACTIVE      # inzwischen importiert
    c.save()
    second = build(2, first)
    assert second != first
    changes.discard(changes.load(second))                   # inzwischen gelöscht
    third = changes.load(build(1, second))
    assert [e["id"] for e in third["landmarks"]] == ["osm_node_1"] and list(third["groups"]) == ["landmarks"]
