"""Brücken und Gelände: Höhen einer DSF ändern, Netz verfeinern, Vorschlag von Claude prüfen und einsetzen."""
import hashlib

import numpy as np
import pytest

from airportbuilder import changes, claude_bridges, scenery_ini
from airportbuilder.dsf_heights import Terrain, _triangles, primitives

from .pack_fixture import state
from .terrain_fixture import REL, ortho_pack, tile, way

BOX = (51.53, 7.43, 51.55, 7.47)
BRIDGE = {"id": "b7", "name": "Kanalbrücke", "line": [(7.45, 51.54), (7.452, 51.54)], "length": 139, "width": 14}
REF = {"bbox": [51.5, 7.4, 51.58, 7.48]}


def area(data: bytes) -> tuple[float, float, dict]:
    """Fläche mit und ohne Vorzeichen, dazu wie oft jede Kante vorkommt."""
    t, total, plain, edges = Terrain(data, (51, 7, 52, 8)), 0.0, 0.0, {}
    for *_, kind, v in primitives(data):
        p = [(float(t._plane(i, 0)[k]), float(t._plane(i, 1)[k])) for i, k in v.tolist()]
        for tri in _triangles(kind, len(p)):
            a, b, c = (p[i] for i in tri)
            s = ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2
            total, plain = total + s, plain + abs(s)
            for q, r in ((a, b), (b, c), (c, a)):
                e = tuple(sorted((round(x, 5), round(y, 5)) for x, y in (q, r)))
                edges[e] = edges.get(e, 0) + 1
    return total, plain, edges


@pytest.mark.parametrize("raster", [False, True])
def test_heights_change_only_at_the_bridge(raster):
    data = tile(raster=raster)
    t = Terrain(data, BOX)
    assert t.at(7.45, 51.54) == pytest.approx(100, abs=.1)
    claude_bridges.refine(t, [BRIDGE])
    out = t.write(claude_bridges.shape(t, BRIDGE, 106, 108, 95))
    assert out[-16:] == hashlib.md5(out[:-16]).digest()
    new = Terrain(out, BOX)
    assert new.at(7.45, 51.54) == pytest.approx(106, abs=1) and new.at(7.452, 51.54) == pytest.approx(108, abs=1)
    assert new.at(7.451, 51.54) == pytest.approx(95, abs=1) and new.at(7.44, 51.54) == pytest.approx(100, abs=.1)


def test_finer_mesh_has_no_gaps():
    data = tile()
    t = Terrain(data, BOX)
    claude_bridges.refine(t, [BRIDGE])
    before, after = area(data), area(t.write({}))
    assert after[0] == pytest.approx(before[0], rel=1e-6) and after[1] == pytest.approx(before[1], rel=1e-6)
    border = [n for n in after[2].values() if n == 1]
    assert max(after[2].values()) == 2 and len(border) == len([n for n in before[2].values() if n == 1])


def test_unchanged_parts_stay_byte_for_byte():
    data = tile()
    assert Terrain(data, BOX).write({}) == data


def test_height_outside_the_scale_is_refused():
    t = Terrain(tile(), BOX)
    with pytest.raises(ValueError, match="außerhalb"):
        t.write({0: 900.0})


@pytest.fixture
def st(tmp_path, monkeypatch):
    s = state(tmp_path, monkeypatch)
    s.orthos = type("O", (), {"job": None})()
    monkeypatch.setattr(claude_bridges, "_ask", lambda st, query, wait=60: {"elements": [way(), way(8, "Steg", length=.0001)]})
    scenery_ini.register(s.root, [ortho_pack(s.cs)], "bottom")
    return s


def answer(**kw):
    return {"name": "Kanalbrücke", "id": "b7", "start_m": 106, "end_m": 106, "under_m": 96, "reason": "Rampen fehlen.", **kw}


def test_task_names_each_bridge_with_its_heights(st):
    text = claude_bridges.Bridges().context(st, REF)["parts"][0]["text"]
    assert text.startswith("b7: Kanalbrücke") and "Mitte 100 m" in text and "Steg" not in text         # unter 25 m


def test_without_an_ortho_tile_the_reason_is_named(st):
    (st.cs / "zOrtho4XP_+51+007" / REL).unlink()
    with pytest.raises(ValueError, match="Ortho-Paket"):
        claude_bridges.Bridges().context(st, REF)


@pytest.mark.parametrize("bad", [{"id": "b99"}, {"start_m": 140, "end_m": 140}, {"under_m": 107}, {"start_m": 98, "end_m": 120, "under_m": 95}, {"end_m": "hoch"}])
def test_wrong_proposals_are_refused(st, bad):
    with pytest.raises(ValueError):
        claude_bridges.Bridges().check(st, REF, answer(**bad))


def test_import_and_undo(st):
    f = st.cs / "zOrtho4XP_+51+007" / REL
    before, kind = f.read_bytes(), claude_bridges.Bridges()
    o, notes = kind.check(st, REF, answer())
    assert notes == [] and o["points"] > 50 and "106 m" in kind.brief(o)["text"]
    d = kind.apply(st, REF, [o])
    assert f.read_bytes() == before                                      # erst erzeugen, dann importieren
    c = changes.load(d["change"]["id"])
    changes.import_groups(c, list(c["groups"]), st.settings, st.root, st.log)
    t = Terrain(f.read_bytes(), BOX)
    assert t.at(7.45, 51.54) == pytest.approx(106, abs=1) and np.isfinite(t.height).all()
    changes.undo_groups(c, list(c["groups"]), "delete", st.settings, st.root, st.log)
    assert f.read_bytes() == before
