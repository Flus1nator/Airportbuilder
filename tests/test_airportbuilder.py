from pathlib import Path

import pytest

from airportbuilder.aptdat import extract_airport, write_apt_dat
from airportbuilder.buildings import categorize, estimate_height, from_osm, parse_length_m
from airportbuilder.builder import BuildOptions, build
from airportbuilder.dsf import dsf_text, group_by_tile, tile_relpath
from airportbuilder.geo import clean_ring, signed_area_m2
from airportbuilder.library import FacadeLibrary, load_library, parse_library_txt
from airportbuilder.osm import OsmFeature, join_rings, parse_overpass

from .fixtures import APT_DAT, LIBRARY_TXT, OVERPASS


@pytest.fixture
def xplane(tmp_path: Path) -> Path:
    root = tmp_path / "X-Plane 12"
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    apt.parent.mkdir(parents=True)
    apt.write_text(APT_DAT, encoding="utf-8")
    lib = root / "Resources" / "default scenery" / "airport scenery" / "library.txt"
    lib.parent.mkdir(parents=True)
    lib.write_text(LIBRARY_TXT, encoding="utf-8")
    return root


def test_extract_airport(xplane):
    apt = extract_airport(xplane / "Global Scenery/Global Airports/Earth nav data/apt.dat", "edxx")
    assert apt.icao == "EDXX" and apt.name == "Testflugplatz" and apt.elevation_ft == 300
    assert apt.version_line.startswith("1200")
    assert all("EDYY" not in l for l in apt.lines)
    assert apt.metadata["datum_lat"] == "50.865000"
    assert apt.counts() == {"runways": 1, "taxiway_polygons": 1, "parking": 1, "lights_signs": 1}
    pts = apt.coordinates()
    assert (50.88, 7.12) in pts and (50.85, 7.16) in pts and (50.862, 7.143) in pts
    assert apt.reference_point() == (50.865, 7.142)


def test_extract_missing(xplane):
    assert extract_airport(xplane / "Global Scenery/Global Airports/Earth nav data/apt.dat", "XXXX") is None


def test_write_apt_dat_roundtrip(xplane, tmp_path):
    src = xplane / "Global Scenery/Global Airports/Earth nav data/apt.dat"
    apt = extract_airport(src, "EDXX")
    out = tmp_path / "out" / "apt.dat"
    write_apt_dat(apt, out)
    text = out.read_text()
    assert text.startswith("I\n1200 ") and text.rstrip().endswith("99")
    again = extract_airport(out, "EDXX")
    assert again.lines == apt.lines


def test_parse_length():
    assert parse_length_m("12") == 12
    assert parse_length_m("12,5 m") == 12.5
    assert parse_length_m("40 ft") == pytest.approx(12.192)
    assert parse_length_m("abc") is None


def test_categorize_and_height():
    assert categorize({"aeroway": "terminal", "building": "yes"}) == "terminal"
    assert categorize({"building": "hangar"}) == "hangar"
    assert categorize({"building": "garage"}) == "small"
    assert categorize({"building": "yes"}) == "generic"
    assert estimate_height({"height": "20"}, "generic", 100) == (20, "osm-height")
    h, src = estimate_height({"building:levels": "3"}, "terminal", 100)
    assert src == "osm-levels" and h == pytest.approx(3 * 3.2 + 0.5)
    h, src = estimate_height({}, "hangar", 80 * 80)
    assert src == "schaetzung" and 7 <= h <= 28


def test_clean_ring_ccw():
    cw = [(0.0, 0.0), (0.0, 0.001), (0.0005, 0.001), (0.001, 0.001), (0.001, 0.0), (0.0, 0.0)]
    ring = clean_ring(cw)
    assert len(ring) == 4  # Schlusspunkt und kollinearer Punkt entfernt
    assert signed_area_m2(ring) > 0


def test_join_rings():
    a = [(0, 0), (1, 0), (1, 1)]
    b = [(1, 1), (0, 1), (0, 0)]
    rings = join_rings([a, b])
    assert len(rings) == 1 and rings[0][0] == rings[0][-1] and len(rings[0]) == 5


def test_parse_overpass():
    blds, aero = parse_overpass(OVERPASS)
    assert len(aero) == 1
    ids = {b.osm_id for b in blds}
    assert {"w10", "w11", "w12", "w13", "r20_0"} == ids


def test_from_osm_skips_roof():
    f = OsmFeature("w1", {"building": "roof"}, [(0, 0), (0.001, 0), (0.001, 0.001), (0, 0)])
    assert from_osm(f) is None


def test_library(tmp_path, xplane):
    lib = load_library(xplane)
    assert all(f.endswith(".fac") for f in lib.facades)
    assert not any("fence" in f or "bridge" in f for f in lib.building_facades())
    assert "Levels_01" in lib.choose("terminal", "w1")
    assert "hangar" in lib.choose("hangar", "w2")
    assert "Levels_01" in lib.choose("terminal", "w1", 20.0)
    assert lib.choose("industrial", "w3") is not None  # Fallback
    assert FacadeLibrary().choose("terminal", 1) is None


def test_parse_library_ratio(tmp_path):
    p = tmp_path / "library.txt"
    p.write_text("EXPORT_RATIO 0.5 lib/a/b.fac x.fac\nEXPORT lib/a/c.obj c.obj\n")
    assert parse_library_txt(p) == ["lib/a/b.fac"]


def test_tile_paths():
    assert str(tile_relpath((50, 7)).as_posix()) == "Earth nav data/+50+000/+50+007.dsf"
    assert str(tile_relpath((-34, -58)).as_posix()) == "Earth nav data/-40-060/-34-058.dsf"


def test_dsf_text():
    b = from_osm(OsmFeature("w1", {"building": "hangar"}, [(7.1, 50.1), (7.101, 50.1), (7.101, 50.101), (7.1, 50.101), (7.1, 50.1)]))
    b.facade = "lib/airport/buildings/hangar_steel_01.fac"
    tiles, crossing = group_by_tile([b])
    assert not crossing and list(tiles) == [(50, 7)]
    txt = dsf_text((50, 7), [b], (50.0, 7.0, 50.2, 7.2))
    assert "PROPERTY sim/west 7" in txt and "PROPERTY sim/north 51" in txt
    assert "PROPERTY sim/exclude_obj 7.000000/50.000000/7.200000/50.200000" in txt
    assert "POLYGON_DEF lib/airport/buildings/hangar_steel_01.fac" in txt
    assert f"BEGIN_POLYGON 0 {round(b.height_m)} 2" in txt
    assert txt.startswith("I\n800 ")
    assert txt.count("POLYGON_POINT") == 4


def test_build_end_to_end(xplane, tmp_path):
    out = tmp_path / "pkg"
    res = build(BuildOptions(xplane_root=xplane, icao="EDXX", output_dir=out, overpass_data=OVERPASS,
                                  use_nrw=False), log=lambda m: None)
    assert (out / "Earth nav data" / "apt.dat").is_file()
    ids = {b.osm_id for b in res.buildings}
    assert "osm:w13" not in ids  # außerhalb der Flughafengrenze
    assert "osm:w12" not in ids  # Dach
    assert {"osm:w10", "osm:w11", "osm:r20_0"} <= ids
    assert all(b.facade for b in res.buildings)
    assert len(res.dsf_text_files) == 1
    assert (out / "airportbuilder_report.json").is_file()
    assert not res.compiled  # kein DSFTool im Test


def test_sized_hangar_and_tower_object():
    from airportbuilder.library import FacadeLibrary
    lib = FacadeLibrary(
        facades=[f"lib/airport/hangars/gabled/uni_{w}m/green_1.fac" for w in (12, 16, 20, 24, 30)]
        + ["lib/airport/buildings/utility/garage/5m/a.fac", "lib/airport/buildings/utility/garage/8m/b.fac",
           "lib/airport/hangars/door/Uni/blue_1.fac"],
        objects=["lib/airport/European_Airports/towers/Germany_8m.obj",
                 "lib/airport/European_Airports/towers/Germany_16m.obj"],
    )
    assert "uni_24m" in lib.choose("hangar", "a", 25)
    assert "uni_20m" in lib.choose("hangar", "a", 20.5)
    assert "uni_12m" in lib.choose("hangar", "a", 9)
    assert "garage/5m" in lib.choose("small", "a", 5.5)
    assert all("door" not in f for f in lib.building_facades())
    assert lib.choose_object("tower", 10, "a").endswith("Germany_8m.obj")
    assert lib.choose_object("tower", 20, "a").endswith("Germany_16m.obj")


def test_refine_generic_buildings():
    def rect(w, h):
        dx, dy = w / 69000.0, h / 111320.0  # grob Meter -> Grad bei ~51.8° N
        return [(7.0, 51.8), (7.0 + dx, 51.8), (7.0 + dx, 51.8 + dy), (7.0, 51.8 + dy), (7.0, 51.8)]
    hall = from_osm(OsmFeature("w1", {"building": "yes"}, rect(40, 20)))
    assert hall.category == "hangar" and 18 < hall.width_m < 22 and 5 <= hall.height_m <= 8
    shed = from_osm(OsmFeature("w2", {"building": "yes"}, rect(10, 6)))
    assert shed.category == "small"
    club = from_osm(OsmFeature("w3", {"building": "yes", "name": "Vereinsheim"}, rect(30, 9)))
    assert club.category == "commercial"
    tower = from_osm(OsmFeature("w4", {"building": "yes", "name": "Tower Borkenberge"}, rect(9, 8)))
    assert tower.category == "tower"


def test_dsf_object_for_tower():
    tower = from_osm(OsmFeature("w4", {"building": "yes", "name": "Tower"},
                                [(7.1, 50.1), (7.1001, 50.1), (7.1001, 50.1001), (7.1, 50.1001), (7.1, 50.1)]))
    tower.obj = "lib/airport/European_Airports/towers/Germany_8m.obj"
    txt = dsf_text((50, 7), [tower])
    assert "OBJECT_DEF lib/airport/European_Airports/towers/Germany_8m.obj" in txt
    assert any(l.startswith("OBJECT 0 7.10005") for l in txt.splitlines())
    assert "BEGIN_POLYGON" not in txt
