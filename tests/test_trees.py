"""Bäume um den Flughafen: Wälder lesen, Anflugflächen, eigene Baumflächen, kürzen und bauen."""
import re
import struct

import numpy as np
import pytest

from airportbuilder import builder, forests, trees
from airportbuilder.aptdat import extract_airport, global_apt_dat
from airportbuilder.dsfread import read_dsf
from airportbuilder.library import load_library
from airportbuilder.project import Project

from .dsf_fixture import fake_dsftool, make_pack, make_xplane, text_to_dsf

NEEDLE, BROAD = "lib/g8/needle_tmp_wet.for", "lib/g8/broad_tmp_wet.for"
FOR = """A
800
FOREST

TEXTURE {tex}
SCALE_X 1024
SCALE_Y 1024
SPACING 20 20
RANDOM 5 5
TREE 0 0 100 200 50 40 10 {low} 2 0 {note}
TREE 0 0 100 200 50 60 15 {high} 2 0 {note}
"""
# Wald im Anflug auf 32R (südöstlich der Bahn) und weit weg
WOOD = [(7.160, 50.825), (7.200, 50.825), (7.200, 50.850), (7.160, 50.850)]
FIELD = [(7.170, 50.835), (7.176, 50.835), (7.176, 50.839), (7.170, 50.839)]


def poly(index, ring, param=255):
    return (f"BEGIN_POLYGON {index} {param} 2\nBEGIN_WINDING\n" + "".join(f"POLYGON_POINT {x} {y}\n" for x, y in ring) + "END_WINDING\nEND_POLYGON\n")


def dsf(defs, body, overlay=False, extra=""):
    return text_to_dsf(("PROPERTY sim/overlay 1\n" if overlay else "") + extra
                       + "PROPERTY sim/west 7\nPROPERTY sim/east 8\nPROPERTY sim/north 51\nPROPERTY sim/south 50\n"
                       + "".join(f"POLYGON_DEF {d}\n" for d in defs) + body)


@pytest.fixture
def xp(tmp_path):
    root = make_xplane(tmp_path)
    lib = root / "Resources" / "default scenery" / "waelder"
    lib.mkdir()
    (lib / "library.txt").write_text(f"A\n800\nLIBRARY\n\nEXPORT {NEEDLE} nadel.for\nEXPORT {BROAD} laub.for\n")
    (lib / "nadel.for").write_text(FOR.format(tex="nadel.png", low=20, high=30, note="pine"))
    (lib / "laub.for").write_text(FOR.format(tex="laub.png", low=12, high=20, note="oak"))
    (lib / "nadel.dds").write_bytes(b"DDS nadel")                   # X-Plane nimmt die DDS statt der PNG
    (lib / "laub.png").write_bytes(b"PNG laub")
    mesh = root / "Global Scenery" / "X-Plane 12 Global Scenery" / "Earth nav data" / "+50+000"
    mesh.mkdir(parents=True)
    (mesh / "+50+007.dsf").write_bytes(dsf([NEEDLE], poly(0, WOOD) + poly(0, [(7.9, 50.1), (7.95, 50.1), (7.95, 50.15)])))
    return root


def airport(root):
    return extract_airport(global_apt_dat(root), "EDXX")


def plan(root, raw=None, **kw):
    p = Project("EDXX", trees=raw or {}, **kw)
    lib = load_library(root)
    prep = builder.prepare(p, root, lib, airport(root))
    return builder.tree_plan(p, prep, root, lib, airport(root))


def shown(root, raw=None, **kw):
    d = trees.preview(plan(root, raw, **kw), raw)
    return d, np.array(d["trees"]).reshape(-1, 4)


def area(**kw):
    return {"id": "a", "name": "Fläche 1", "ring": FIELD, "kind": "leaf", "density": 100, "max_h": 8, **kw}


def in_field(pl, t):
    x0, y0 = pl.plane.m([FIELD[0]])[0]
    x1, y1 = pl.plane.m([FIELD[2]])[0]
    return (t[:, 0] > x0) & (t[:, 0] < x1) & (-t[:, 1] > y0) & (-t[:, 1] < y1)


# ------------------------------------------------------------------ Lesen

def test_reader_finds_only_woods_in_the_area(xp):
    path = next((xp / "Global Scenery" / "X-Plane 12 Global Scenery").rglob("*.dsf"))
    w = forests.read_woods(path, (50.8, 7.1, 50.9, 7.3))
    assert not w.overlay and [x.path for x in w.items] == [NEEDLE]
    assert w.items[0].windings[0] == [pytest.approx(p, abs=1e-4) for p in WOOD]


def test_reader_agrees_with_the_full_reader(xp):
    """Die Standard-Szenerie enthält auch Objekte, Facades, Filter und einen Wald mit Loch."""
    path = xp / "Global Scenery" / "Global Airports" / "Earth nav data" / "+50+000" / "+50+007.dsf"
    full = [i for i in read_dsf(path).items if i.path.endswith(".for")]
    got = forests.read_woods(path, (50, 7, 51, 8)).items
    assert [(g.path, g.param, g.airport, len(g.windings)) for g in got] == [(i.path, i.param, "EDXX", len(i.windings)) for i in full]
    assert got[0].windings[1] == [pytest.approx(p[:2]) for p in full[0].windings[1]]


def test_damaged_file_is_reported_and_skipped(xp):
    path = next((xp / "Global Scenery" / "X-Plane 12 Global Scenery").rglob("*.dsf"))
    path.write_bytes(path.read_bytes()[:200])
    said = []
    assert trees.existing(xp, "EDXX", (50.8, 7.1, 50.9, 7.3), None, None, said.append) == []
    assert "nicht lesbar" in said[0]


def test_forest_file(xp):
    lib = forests.ForestLibrary(xp)
    i = lib.info(NEEDLE)
    assert (i.spacing, i.top, i.look) == ((20, 20), 30, "needle")
    assert lib.choose("leaf") == BROAD and lib.choose("needle") == NEEDLE and lib.choose("bush") is None


def test_library_with_seasons(tmp_path):
    """So liefern X-Plane 12 und simHeaven ihre Wälder aus: je Jahreszeit eine Datei, Ordner mit Leerzeichen."""
    d = tmp_path / "Resources" / "default scenery" / "lib"
    for season in ("win", "sum"):
        (d / "1200 forests" / season).mkdir(parents=True)
        (d / "1200 forests" / season / "coni.for").write_text(FOR.format(tex="x.png", low=5, high=25 if season == "sum" else 9, note=""))
    (d / "library.txt").write_text("A\n800\nLIBRARY\nPUBLIC\nEXPORT_SEASON win lib/g8/coni_tmp.for 1200 forests/win/coni.for\n"
                                   "EXPORT_SEASON sum lib/g8/coni_tmp.for 1200 forests/sum/coni.for\n")
    lib = forests.ForestLibrary(tmp_path)
    assert lib.choose("needle") == "lib/g8/coni_tmp.for" and lib.info("lib/g8/coni_tmp.for").top == 25


@pytest.mark.parametrize("name, look", [("lib/g8/broad_tmp_sdry.for", "leaf"), ("lib/g8/coni_sp_tmp_sdry.for", "needle"),
                                        ("lib/g8/shrb_tmp_sdry.for", "bush"), ("lib/g8/mixed_tmp_sdry.for", "mixed")])
def test_x_plane_names_tell_the_growth(name, look):
    assert forests.look_of(name) == look


def test_overlay_exclusion_hides_the_woods_below(xp):
    d = xp / "Custom Scenery" / "Overlay" / "Earth nav data" / "+50+000"
    d.mkdir(parents=True)
    (d / "+50+007.dsf").write_bytes(dsf([], "", True, "PROPERTY sim/exclude_for 7.1/50.8/7.3/50.85\n"))
    assert shown(xp)[0]["count"] == 0


def test_own_earlier_package_does_not_count(xp):
    d = xp / "Custom Scenery" / "Airportbuilder_EDXX" / "Earth nav data" / "+50+000"
    d.mkdir(parents=True)
    (d / "+50+007.dsf").write_bytes(dsf([BROAD], poly(0, FIELD), True, "PROPERTY sim/exclude_for 7.1/50.8/7.3/50.9\n"))
    d, t = shown(xp)
    assert d["count"] and not (t[:, 3].astype(int) & 3 == forests.LEAF).any()


# ------------------------------------------------------------------ Anflugfläche

def test_approach_surface_rises_from_the_threshold(xp):
    pl = plan(xp)
    s = next(s for s in pl.surfaces if s.name == "32R")
    at = lambda d, side=0: float(s.limit(np.array([s.x + s.ux * d + s.uy * side]), np.array([s.y + s.uy * d - s.ux * side]))[0])   # noqa: E731
    assert at(61) == pytest.approx(.025, abs=.001) and at(1060) == pytest.approx(25)
    assert np.isinf(at(30)) and np.isinf(at(3100)) and np.isinf(at(61, 80)) and at(1060, 170) == pytest.approx(25)
    assert s.ux > 0 > s.uy, "32R wird aus Südosten angeflogen"


def test_trees_through_the_surface_are_marked(xp):
    d, t = shown(xp)
    pl = plan(xp)
    lim = trees.limits(pl.surfaces, t[:, 0], -t[:, 1])
    red = (t[:, 3].astype(int) & 4) > 0
    assert d["over"] == red.sum() > 20
    assert (t[red, 2] > lim[red] - .2).all() and (t[~red, 2] <= lim[~red] + .2).all()


def test_radius_limits_the_trees_but_never_the_approach(xp):
    _, near = shown(xp, {"radius_km": 1})
    assert len(near) and (np.hypot(near[:, 0], near[:, 1]) > 1000).all(), "im Umkreis von 1 km steht kein Wald, im Anflug schon"
    _, far = shown(xp, {"radius_km": 5})
    assert len(far) > len(near)


def test_too_many_trees_are_thinned_only_outside_the_approach(xp, monkeypatch):
    full, a = shown(xp, {"radius_km": 5})
    monkeypatch.setattr(trees, "SHOWN", 500)
    thin, b = shown(xp, {"radius_km": 5})
    assert thin["thinned"] and thin["count"] < full["count"]
    assert thin["over"] == pytest.approx(full["over"], rel=.2)


# ------------------------------------------------------------------ Eigene Flächen

def test_own_area_replaces_what_x_plane_plants(xp):
    pl = plan(xp, {"areas": [area()]})
    _, t = shown(xp, {"areas": [area()]})
    mine = (t[:, 3].astype(int) & 8) > 0
    assert mine.any() and t[mine, 2].max() <= 8 and (t[mine, 3].astype(int) & 3 == forests.LEAF).all()
    field = in_field(pl, t)
    assert (field & ~mine).sum() <= 2, "dort steht nur noch der eigene Bewuchs"
    assert not (mine & ~field).any()


def test_area_without_growth_is_empty(xp):
    pl = plan(xp, {"areas": [area(kind="none")]})
    _, t = shown(xp, {"areas": [area(kind="none")]})
    assert len(t) and in_field(pl, t).sum() <= 2 and not pl.own


def test_missing_forest_type_is_said(xp):
    assert "keine Waldart" in plan(xp, {"areas": [area(kind="bush")]}).warnings[0]


def test_area_limit_and_size(xp):
    d = trees.overview(airport(xp), {"areas": [area(), area(id="b", ring=[(7.0, 50.0), (7.01, 50.0), (7.01, 50.01)])]})
    assert 0 < d["areas"]["a"]["limit"] < 60 and d["areas"]["b"]["limit"] is None
    assert d["areas"]["a"]["ha"] == pytest.approx(18.8, abs=.3)
    assert {a["name"] for a in d["approaches"]} == {"14L", "32R"}


def test_settings_repair_bad_values():
    s = trees.settings({"radius_km": 99, "areas": [{"ring": [[1, 2]]}, {"ring": [[1, 2], [2, 2], [2, 3]], "kind": "x", "density": 900, "max_h": 0}]})
    assert s["radius_km"] == 10 and [(a["kind"], a["density"], a["max_h"]) for a in s["areas"]] == [("leaf", 100, 15.0)]


# ------------------------------------------------------------------ Kürzen

def test_trimming_leaves_nothing_above_the_surface(xp):
    before, _ = shown(xp)
    after, t = shown(xp, {"trim": True})
    assert before["over"] > 20 and after["over"] == 0
    assert after["count"] > before["count"] * .7, "gekürzt, nicht gerodet"


def test_trimming_also_applies_to_own_areas(xp):
    after, t = shown(xp, {"trim": True, "areas": [area(max_h=40, kind="needle")]})
    assert after["over"] == 0 and ((t[:, 3].astype(int) & 8) > 0).any()


# ------------------------------------------------------------------ Geometrie

def test_subtract_keeps_area():
    w = forests.Wood("x.for", [[(7, 50), (7.01, 50), (7.01, 50.01), (7, 50.01)]])
    parts = trees.subtract(w, [(50.002, 7.002, 50.004, 7.004), (50.003, 7.003, 50.006, 7.008)])
    total = sum(abs(trees.signed_area_m2(p.windings[0])) for p in parts)
    whole = abs(trees.signed_area_m2(w.windings[0]))
    assert total / whole == pytest.approx(1 - (4 + 15 - 1) / 100, abs=.001)


# ------------------------------------------------------------------ Bauen

def built(root, raw, monkeypatch, **kw):
    fake_dsftool(monkeypatch)
    res = builder.build_project(Project("EDXX", trees=raw, **kw), root, log=lambda m: None)
    return res, res.dsf_files[0]


def test_build_writes_area_exclusions_and_shorter_forest(xp, monkeypatch):
    res, path = built(xp, {"areas": [area()]}, monkeypatch)
    d = read_dsf(path)
    boxes = [v for k, v in d.properties if k == "sim/exclude_for"]
    assert boxes and not [k for k, _ in d.properties if k == "sim/exclude_obj"]
    for v in boxes:
        w, s, e, n = map(float, v.split("/"))
        assert 7.1699 < w < e < 7.1761 and 50.8349 < s < n < 50.8391
    [wood] = d.items
    assert wood.param == 255 and wood.path.startswith("airportbuilder_trees/laub_")
    text = (res.output_dir / wood.path).read_text()
    assert [t.split()[7:9] for t in text.splitlines() if t.startswith("TREE")] == [["4.00", "4.80"], ["6.00", "8.00"]]
    tex = re.search(r"TEXTURE (\S+)", text).group(1)
    assert (res.output_dir / "airportbuilder_trees" / tex).read_bytes() == b"PNG laub"


def test_build_takes_the_dds_for_a_png(xp, monkeypatch):
    res, path = built(xp, {"trim": True}, monkeypatch)
    files = {f.suffix for f in (res.output_dir / "airportbuilder_trees").iterdir()}
    assert files == {".for", ".dds"}
    assert {i.path for i in read_dsf(path).items} > {NEEDLE} or all("airportbuilder_trees" in i.path for i in read_dsf(path).items)


def test_build_without_trees_stays_as_before(xp, monkeypatch):
    fake_dsftool(monkeypatch)
    res = builder.build_project(Project("EDXX", trees={"radius_km": 5}), xp, log=lambda m: None)
    assert not res.dsf_files and not (res.output_dir / "airportbuilder_trees").exists()


def test_build_cuts_kept_woods_of_the_default_scenery(xp, monkeypatch):
    ring = [(7.1470, 50.8659), (7.1475, 50.8659), (7.1475, 50.8671), (7.1470, 50.8671)]
    kw = {"base": {"kind": "default"}}
    _, path = built(xp, {"areas": [area(kind="none", ring=ring)]}, monkeypatch, **kw)
    woods = [i for i in read_dsf(path).items if i.path == BROAD]
    assert woods and all(p[0] > 7.14745 for i in woods for p in i.windings[0]), "das Stück in der Fläche ist weg, der Rest bleibt"
    assert [i for i in read_dsf(path).items if i.kind == "obj"], "Gebäude der Ausgangsszenerie bleiben"


def test_build_into_a_pack(xp, monkeypatch):
    pack = make_pack(xp)
    res, _ = built(xp, {"areas": [area()]}, monkeypatch, base={"kind": "custom", "pack": pack.name})
    d = read_dsf(pack / "Earth nav data" / "+50+000" / "+50+007.dsf")
    assert [k for k, _ in d.properties if k == "sim/exclude_for"]
    assert sum(i.kind == "obj" for i in d.items) == 3
    [wood] = [i for i in d.items if i.kind == "poly"]
    assert (pack / wood.path).is_file()


# ------------------------------------------------------------------ Schreibweisen, die nur in fremden DSF-Dateien vorkommen

SQUARE, HOLE = [(0, 0), (60000, 0), (60000, 60000), (0, 60000)], [(20000, 20000), (40000, 20000), (40000, 40000)]


def raw_dsf(cmds: bytes, runs=False) -> bytes:
    def atom(name, body):
        return name[::-1].encode() + struct.pack("<I", len(body) + 8) + body
    pts = SQUARE + HOLE
    pool = struct.pack("<IB", len(pts), 2)
    for i in range(2):
        v = [p[i] for p in pts]
        pool += (b"\x02" + b"".join(struct.pack("<BH", 0x81, x) for x in v[:4]) + struct.pack("<B3H", 3, *v[4:])) if runs else b"\0" + struct.pack(f"<{len(v)}H", *v)
    scal = struct.pack("<4f", 1, 7, 1, 50)
    body = (atom("HEAD", atom("PROP", b"sim/overlay\x001\x00sim/filter/aptid\0EDXX\0")) + atom("DEFN", atom("POLY", b"a.fac\0w.for\0"))
            + atom("GEOD", atom("POOL", pool) + atom("SCAL", scal)) + atom("CMDS", cmds))
    return b"XPLNEDSF" + struct.pack("<I", 1) + body + b"\0" * 16


@pytest.mark.parametrize("runs", (False, True))
@pytest.mark.parametrize("define", (b"\x03\x01", b"\x04\x01\x00", b"\x05\x01\x00\x00\x00"))
@pytest.mark.parametrize("cmd, rings", [
    (struct.pack("<BHB4H", 12, 200, 4, 0, 1, 2, 3), 1), (struct.pack("<BHHH", 13, 200, 0, 4), 1),
    (struct.pack("<BHBB4HB3H", 14, 200, 2, 4, 0, 1, 2, 3, 3, 4, 5, 6), 2), (struct.pack("<BHB3H", 15, 200, 2, 0, 4, 7), 2)])
def test_every_way_to_write_a_polygon(cmd, rings, define, runs):
    """Davor eine Facade und ein Netzstück: Sie werden übersprungen, ohne dass die Befehle danach verrutschen."""
    skip = b"\x03\x00" + struct.pack("<BHBB3H", 14, 1, 1, 3, 0, 1, 2) + struct.pack("<BB2H", 23, 2, 0, 1) + struct.pack("<BB3s", 32, 3, b"abc")
    airport_filter = struct.pack("<BBHi", 32, 6, 1, 0)
    got = forests.parse_woods(raw_dsf(b"\x01\0\0" + skip + airport_filter + define + cmd, runs), (50, 7, 51, 8))
    [w] = got.items
    assert (w.path, w.param, w.airport, len(w.windings), got.overlay) == ("w.for", 200, "EDXX", rings, True)
    want = [(7 + x / 65535, 50 + y / 65535) for x, y in SQUARE]
    assert w.windings[0] == [pytest.approx(p) for p in want]


def test_unknown_command_is_an_error_not_a_guess():
    with pytest.raises(forests.DsfError, match="Unbekannter DSF-Befehl 99"):
        forests.parse_woods(raw_dsf(b"\x63"), (50, 7, 51, 8))
    with pytest.raises(forests.DsfError, match="beschädigt"):
        forests.parse_woods(raw_dsf(b"\x01\0\0\x03\x01\x0d\x01"), (50, 7, 51, 8))


def test_strange_lines_in_a_forest_file(tmp_path):
    f = tmp_path / "x.for"
    f.write_text("A\n800\nFOREST\nSPACING a b\nTREE 0 0 1 1 1 x y z 0\nTREE 0 0 100 200 50 40 4 12 2 0 oak\n")
    assert forests.read_forest(f).top == 12
    lib = forests.ForestLibrary(tmp_path)
    assert lib.info("lib/fehlt/pine.for").look == "needle", "fehlt die Datei, zählt der Name"
