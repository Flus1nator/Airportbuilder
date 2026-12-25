import json
import math
import urllib.request
from pathlib import Path

import pytest

from airportbuilder import nrw
from airportbuilder.aptdat import extract_airport
from airportbuilder.geo import signed_area_m2
from airportbuilder.imagery import ORTHO_NAME, OrthoTexture, find_textures, texture_paths
from airportbuilder.layout import apply_edits, parse_layout, suggest_lighting
from airportbuilder.project import Project, _from_lod2, load_project, save_project
from airportbuilder.utm import ll_to_utm, utm_to_ll

from .fixtures import APT_DAT, LIBRARY_TXT, OVERPASS

DATA = Path(__file__).parent / "data"

APT_LAYOUT = """I
1200 Test

1      300 0 0 EDZZ Layouttest
1302 datum_lat 51.778
1302 datum_lon 7.288
100 30.00 1 0 0.25 0 0 1 06 51.7760 7.2800 0 0 2 0 0 0 24 51.7800 7.2960 0 0 2 0 0 0
110 1 0.25 0.00 Vorfeld
111 51.7770 7.2850
112 51.7772 7.2860 51.7774 7.2858
111 51.7772 7.2870
113 51.7768 7.2870
120 Mittellinie
111 51.7765 7.2840 51 102
115 51.7765 7.2850
19 51.7790 7.2850 1 WS
21 51.7761 7.2810 2 66.00 3.00 06 PAPI-4L
20 51.7766 7.2845 0 0 2 {@Y}A
1201 51.7765 7.2840 both 0 A_start
1201 51.7765 7.2850 both 1 A_end
1202 0 1 twoway taxiway A
1300 51.7771 7.2862 90.0 tie_down props Stand 1
"""


@pytest.fixture
def layout_airport(tmp_path):
    p = tmp_path / "apt.dat"
    p.write_text(APT_LAYOUT + "\n99\n")
    return extract_airport(p, "EDZZ")


def test_utm_roundtrip():
    e, n = ll_to_utm(51.778, 7.288)
    assert 381893 < e < 381895 and 5737733 < n < 5737734.5
    lat, lon = utm_to_ll(e, n)
    assert abs(lat - 51.778) < 1e-7 and abs(lon - 7.288) < 1e-7


def test_nrw_tiles_and_parse():
    tiles = nrw.tiles_for_bbox(51.7755, 7.2795, 51.7821, 7.2973)
    assert set(tiles) == {(381, 5737), (382, 5737), (381, 5738), (382, 5738)}
    assert nrw.tile_filename(381, 5737) == "LoD2_32_381_5737_1_NW.gml"
    blds = nrw.parse_citygml(DATA / "lod2_sample.gml")
    ids = [b.gml_id for b in blds]
    assert ids == ["DENW51AL1000B7tg", "HALLE/P1", "DACH"]
    b0 = blds[0]
    assert b0.measured_height == pytest.approx(5.191) and b0.eave_height == pytest.approx(5.191, abs=0.01)
    lon, lat = b0.ground_rings[0][0]
    assert 51.77 < lat < 51.79 and 7.27 < lon < 7.30
    assert blds[1].part and blds[1].function == "31001_2400" and blds[1].eave_height == pytest.approx(6.0)


def test_nrw_function_mapping():
    assert nrw.category_for_function("31001_2431") == "terminal"
    assert nrw.category_for_function("31001_2463") == "small"
    assert nrw.category_for_function("31001_1000") == "residential"
    assert nrw.category_for_function("51009_1610") is None
    assert nrw.category_for_function("31001_2400") == "generic"


def test_lod2_to_project_buildings():
    blds = nrw.parse_citygml(DATA / "lod2_sample.gml")
    small = _from_lod2(blds[0], 0)[0]          # 16 x 15 m Flachdach -> Zweckbau, gemessene Höhe
    assert small.source == "nrw" and small.height_m == pytest.approx(5.2) and small.height_source == "nrw-gemessen"
    hall = _from_lod2(blds[1], 1)[0]           # 40 x 25 m Satteldach -> Hangar mit Traufhöhe
    assert hall.category == "hangar" and hall.height_m == pytest.approx(6.0) and hall.height_source == "nrw-traufe"
    assert signed_area_m2([tuple(p) for p in hall.ring]) == pytest.approx(1000, rel=0.02)
    assert _from_lod2(blds[2], 2) == []        # Überdachung wird nicht gebaut


def test_parse_layout(layout_airport):
    lay = parse_layout(layout_airport)
    kinds = [f["properties"]["kind"] for f in lay["features"]["features"]]
    for k in ("runway", "pavement", "line", "windsock", "light", "sign", "taxi_edge", "start"):
        assert k in kinds, k
    rw = lay["runways"][0]
    assert rw["name"] == "06/24" and 1150 < rw["length"] < 1300 and rw["edge_lights"] == 0
    pav = next(f for f in lay["features"]["features"] if f["properties"]["kind"] == "pavement")
    assert len(pav["geometry"]["coordinates"][0]) > 5   # Bezier gesampelt
    line = next(f for f in lay["features"]["features"] if f["properties"]["kind"] == "line")
    assert line["properties"]["lit"] is True
    edge = next(f for f in lay["features"]["features"] if f["properties"]["kind"] == "taxi_edge")
    assert edge["properties"]["name"] == "A"


def test_suggest_and_apply(layout_airport):
    ed = suggest_lighting(layout_airport)
    assert ed["runways"]["0"]["edge_lights"] == 2
    papis = [a for a in ed["added"] if a["code"] == 21]
    assert [p["runway"] for p in papis] == ["24"]     # 06 hat schon ein PAPI
    assert any(a["code"] == 18 for a in ed["added"])  # Beacon fehlt
    assert not any(a["code"] == 19 for a in ed["added"])  # Windsack vorhanden
    ed["runways"]["0"]["end0_approach_lights"] = 11
    ws_line = next(i for i, l in enumerate(layout_airport.lines) if l.startswith("19 "))
    ed["points"] = [{"line": ws_line, "lat": 51.7791, "lon": 7.2851}]
    new = apply_edits(layout_airport, ed)
    rwy = next(l for l in new.lines if l.startswith("100 ")).split()
    assert rwy[6] == "2" and rwy[14] == "11"
    assert any(l.startswith("19 51.77910000 7.28510000") for l in new.lines)
    assert sum(l.startswith("21 ") for l in new.lines) == 2
    assert new.lines.index(next(l for l in new.lines if l.startswith("18 "))) < new.lines.index(
        next(l for l in new.lines if l.startswith("1201")))
    assert layout_airport.lines != new.lines     # Original unverändert
    ed2 = {"points": [{"line": ws_line, "deleted": True}]}
    assert not any(l.startswith("19 ") for l in apply_edits(layout_airport, ed2).lines)


def test_ortho_naming_and_bounds(tmp_path):
    m = ORTHO_NAME.match("43424_68176_BI17.dds")
    assert m and m.group(3) == "BI" and m.group(4) == "17"
    t = OrthoTexture(Path("x.dds"), 43424, 68176, "BI", 17)
    s, w, n, e = t.bounds
    assert s < 51.778 < n and w < 7.288 < e
    root = tmp_path / "XP"
    tex = root / "Custom Scenery" / "zOrtho4XP_+51+007" / "textures"
    tex.mkdir(parents=True)
    (tex / "43424_68176_BI17.dds").write_bytes(b"")
    (tex / "1_1_BI17.dds").write_bytes(b"")
    found = find_textures(root, (51.77, 7.27, 51.79, 7.30))
    assert [f.path.name for f in found] == ["43424_68176_BI17.dds"]


def test_texture_paths(tmp_path):
    fac = tmp_path / "hangar.fac"
    fac.write_text("A\n1000\nFACADE\nTEXTURE ../tex/hangar.png\nTEXTURE_LIT x_LIT.png\n")
    (tmp_path.parent / "tex").mkdir(exist_ok=True)
    (tmp_path.parent / "tex" / "hangar.dds").write_bytes(b"x")
    assert [p.resolve() for p in texture_paths(fac)] == [(tmp_path.parent / "tex" / "hangar.dds").resolve()]


def test_project_roundtrip(tmp_path):
    p = Project(icao="EDZZ")
    from airportbuilder.project import new_manual_building
    p.buildings.append(new_manual_building([[7.0, 51.0], [7.0005, 51.0], [7.0005, 51.0003], [7.0, 51.0003]], "hangar", seq=1))
    save_project(p, tmp_path)
    q = load_project("edzz", tmp_path)
    assert q.buildings[0].category == "hangar" and q.buildings[0].height_m >= 5
    b = q.buildings[0].to_building()
    assert b.width_m == pytest.approx(33.4, abs=0.5)


def _xplane(tmp_path):
    root = tmp_path / "X-Plane 12"
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    apt.parent.mkdir(parents=True)
    apt.write_text(APT_DAT, encoding="utf-8")
    lib = root / "Resources" / "default scenery" / "airport scenery" / "library.txt"
    lib.parent.mkdir(parents=True)
    lib.write_text(LIBRARY_TXT, encoding="utf-8")
    return root


def test_server_api(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    import airportbuilder.project as proj
    monkeypatch.setattr(proj, "fetch_overpass", lambda *a, **k: OVERPASS)
    from airportbuilder.server import start_server
    srv, st, url = start_server()
    base = url.split("/?")[0]
    try:
        def call(path, body=None, token=st.token):
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(base + path, data=data, headers={"X-Token": token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())

        with pytest.raises(urllib.error.HTTPError):
            call("/api/state", token="falsch")
        with urllib.request.urlopen(url) as r:
            assert st.token in r.read().decode()
        root = _xplane(tmp_path)
        assert call("/api/settings", {"xplane_root": str(root), "use_nrw": False})["xplane_ok"]
        d = call("/api/open", {"icao": "EDXX"})
        assert d["layout"]["runways"][0]["name"] == "14L/32R"
        assert len(d["project"]["buildings"]) == 3
        f = call("/api/facades", {"category": "hangar", "ring": d["project"]["buildings"][0]["ring"]})
        assert f["auto"]
        pl = call("/api/placement", {"project": d["project"]})["items"]
        assert len(pl) == 3 and all(it["note"] for it in pl.values())
        d["project"]["buildings"][0]["height_m"] = 11
        d["project"]["layout_edits"]["added"].append({"code": 19, "lat": 50.86, "lon": 7.14})
        r = call("/api/build", {"project": d["project"]})
        assert r["buildings"] == 3 and not (root / "Custom Scenery" / "Airportbuilder_EDXX").exists()
        assert call("/api/changes/import", {"id": r["change"]["id"], "groups": ["airport"]})
        while not call("/api/changes/status", {})["finished"]:
            pass
        apt = (root / "Custom Scenery" / "Airportbuilder_EDXX" / "Earth nav data" / "apt.dat").read_text()
        assert "\n19 50.86000000 7.14000000" in apt
        # gespeichertes Projekt wird beim nächsten Öffnen verwendet
        d2 = call("/api/open", {"icao": "EDXX"})
        assert d2["project"]["buildings"][0]["height_m"] == 11
    finally:
        srv.shutdown()
