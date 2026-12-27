"""0.6: Ausgangsszenerie (Standard/Custom Scenery), Austausch einzelner Gebäude, Programm-Update."""
import hashlib
import json
import lzma
import struct
import sys

import pytest

from airportbuilder import base as bs
from airportbuilder import custompack, server, update
from airportbuilder.aptdat import extract_airport, global_apt_dat
from airportbuilder.builder import build_project
from airportbuilder.dsfread import DsfError, parse_dsf, read_dsf
from airportbuilder.geo import offset_point
from airportbuilder.library import load_library
from airportbuilder.project import Project, ProjectBuilding

from .dsf_fixture import DEFAULT_TEXT, box_obj, fake_dsftool, make_pack, make_xplane, text_to_dsf

HALL, OFFICE, FLAT = (7.14, 50.866), (7.144, 50.866), (7.1462, 50.8661)


def rect(center, w, d):
    return [list(offset_point(center, x, y)) for x, y in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def pb(i, center, w=30, d=20, **kw):
    return ProjectBuilding(id=i, ring=rect(center, w, d), category="commercial", height_m=6, source=kw.pop("source", "nrw"), **kw)


@pytest.fixture
def xp(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    bs._cache.clear()
    return make_xplane(tmp_path)


def load(root, cfg):
    ap = extract_airport(global_apt_dat(root), "EDXX")
    return bs.load_base(root, ap, cfg, load_library(root))


def by_name(base):
    return {b.item.path.rsplit("/", 1)[-1] + f"@{b.item.lon:.3f}": b for b in base.items}


# ------------------------------------------------------------------ DSF lesen

@pytest.mark.parametrize("enc", [0, 1, 2, 3])
def test_dsf_reader_all_encodings(enc):
    d = parse_dsf(text_to_dsf(DEFAULT_TEXT, enc))
    assert d.airports == ["EDYY", "EDXX"] and d.overlay
    assert [i.filter for i in d.items] == [0] + [1] * 7
    agl = d.items[2]
    assert agl.agl and agl.elevation == pytest.approx(1.5, abs=0.02) and agl.heading == pytest.approx(45, abs=0.01)
    assert d.items[1].elevation is None
    forest = d.items[-1]
    assert forest.param == 128 and [len(w) for w in forest.windings] == [3, 3]
    assert [p[2] for p in d.items[5].windings[0]] == [0, 1, 0, 0]


def _seven_zip(data, lzma2=False):
    """Minimales 7z-Archiv mit einer Datei."""
    if lzma2:
        f = {"id": lzma.FILTER_LZMA2, "dict_size": 1 << 20}
        coder = b"\x21\x21\x01\x10"
    else:
        f = {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 20, "lc": 3, "lp": 0, "pb": 2}
        coder = b"\x23\x03\x01\x01\x05\x5d" + struct.pack("<I", 1 << 20)
    packed = lzma.compress(data, format=lzma.FORMAT_RAW, filters=[f])

    def num(n):
        return b"\xff" + struct.pack("<Q", n)

    head = (b"\x01\x04\x06" + num(0) + num(1) + b"\x09" + num(len(packed)) + b"\x00"
            + b"\x07\x0b" + num(1) + b"\x00" + num(1) + coder + b"\x0c" + num(len(data)) + b"\x00" + b"\x08\x00\x00\x00")
    return (b"7z\xbc\xaf\x27\x1c\x00\x04" + b"\0" * 4 + struct.pack("<QQ", len(packed), len(head)) + b"\0" * 4 + packed + head)


@pytest.mark.parametrize("lzma2", [False, True])
def test_dsf_7z(tmp_path, lzma2):
    raw = text_to_dsf(DEFAULT_TEXT)
    p = tmp_path / "a.dsf"
    p.write_bytes(_seven_zip(raw, lzma2))
    assert len(read_dsf(p).items) == 8


def test_damaged_dsf_is_reported(tmp_path):
    p = tmp_path / "a.dsf"
    for data in (b"", b"unsinn", text_to_dsf(DEFAULT_TEXT)[:300], _seven_zip(text_to_dsf(DEFAULT_TEXT))[:200]):
        p.write_bytes(data)
        with pytest.raises(DsfError):
            read_dsf(p)


# ------------------------------------------------------------------ Ausgangsszenerie

def test_default_scenery_buildings(xp):
    b = by_name(load(xp, {"kind": "default"}))
    assert len(b) == 7                                    # ohne das Objekt des Nachbarplatzes
    assert {k for k, v in b.items() if v.building} == {"Gray.agp@7.140", "office_1.obj@7.144", "flat_building_01.fac@7.146"}
    hall = b["Gray.agp@7.140"]
    assert hall.height == pytest.approx(8)                # Baum (12 m) im AGP zählt nicht
    # AGP: Halle 10 m rechts vom Anker, ROTATION 1 (rechtsherum) und Kurs 90 -> 10 m westlich
    cx = sum(p[0] for p in hall.ring) / 4
    assert cx == pytest.approx(offset_point(HALL, -10, 0)[0], abs=2e-6)


def test_custom_pack_is_preferred(xp):
    assert bs.auto_base(xp, "EDXX")["kind"] == "default"
    make_pack(xp)
    (xp / "Custom Scenery" / "Airportbuilder_EDXX" / "Earth nav data").mkdir(parents=True)
    assert bs.auto_base(xp, "EDXX") == {"kind": "custom", "pack": "Fremd_EDXX", "fill_gaps": False, "choices": {}}
    (xp / "Custom Scenery" / "scenery_packs.ini").write_text(
        "I\n1000 Version\nSCENERY\n\nSCENERY_PACK_DISABLED Custom Scenery/Fremd_EDXX/\n")
    assert bs.auto_base(xp, "EDXX")["kind"] == "default"
    assert "(deaktiviert)" in bs.sources(xp, "EDXX")[0]["title"]


def test_resolution_keeps_original_until_chosen(xp):
    base = load(xp, {"kind": "default"})
    b = by_name(base)
    hall = b["Gray.agp@7.140"].key
    gen = [x.to_building() for x in (pb("halle", offset_point(HALL, -10, 0), 20, 30), pb("luecke", (7.142, 50.868)))]
    r = bs.resolve(base, {"choices": {}}, gen)
    assert r.links[hall] == ["halle"] and r.hidden == {"halle"} and [g.osm_id for g in r.generated] == ["luecke"]
    assert not r.dropped
    assert not bs.resolve(base, {"fill_gaps": False}, gen).generated
    r = bs.resolve(base, {"choices": {hall: "alt"}}, gen)
    assert {g.osm_id for g in r.generated} == {"halle", "luecke"} and r.replaces == {"halle": [hall]}
    assert r.dropped[hall] == "alternative"
    r = bs.resolve(base, {"choices": {hall: "removed"}}, gen)
    assert r.hidden == {"halle"} and r.dropped[hall] == "entfernt"


def test_parts_go_with_their_building_and_manual_wins(xp):
    base = load(xp, {"kind": "default"})
    b = by_name(base)
    flat, door = b["flat_building_01.fac@7.146"].key, b["hangar_door_01.fac@7.146"].key
    r = bs.resolve(base, {"choices": {flat: "alt"}}, [pb("x", FLAT).to_building()])
    assert r.dropped == {flat: "alternative", door: "teil"}
    r = bs.resolve(base, {}, [pb("m", FLAT, source="manual").to_building()], {"m": "manual"})
    assert flat in r.dropped and r.generated
    # importiertes Modell an derselben Stelle: Original weicht
    r = bs.resolve(base, {}, [], {}, [rect(FLAT, 30, 20)])
    assert r.dropped[flat] == "import"


def test_build_default_with_one_exchange(xp, tmp_path, monkeypatch):
    fake_dsftool(monkeypatch)
    hall = by_name(load(xp, {"kind": "default"}))["Gray.agp@7.140"].key
    p = Project("EDXX", [pb("halle", offset_point(HALL, -10, 0), 20, 30), pb("buero", OFFICE)],
                base={"kind": "default", "choices": {hall: "alt"}})
    res = build_project(p, xp, log=lambda m: None)
    d = read_dsf(res.dsf_files[0])
    paths = [i.path.rsplit("/", 1)[-1] for i in d.items]
    assert "Gray.agp" not in paths and paths.count("office_1.obj") == 1 and "broad_tmp_wet.for" in paths
    assert paths.count("flat_building_01.fac") == 2       # Original-Facade + erzeugte Halle
    assert any(i.agl and i.elevation == pytest.approx(1.5, abs=0.02) for i in d.items)
    kept = next(i for i in d.items if i.path.endswith("flat_building_01.fac") and len(i.windings[0][0]) == 3)
    assert [q[2] for q in kept.windings[0]] == [0, 1, 0, 0]


def test_unreadable_default_stops_build(xp):
    f = xp / "Global Scenery/Global Airports/Earth nav data/+50+000/+50+007.dsf"
    f.write_bytes(b"kaputt")
    with pytest.raises(ValueError, match="nicht lesbar"):
        build_project(Project("EDXX", base={"kind": "default"}), xp, log=lambda m: None)


def test_custom_pack_exchange_and_restore(xp, monkeypatch):
    fake_dsftool(monkeypatch)
    pack = make_pack(xp)
    dsf = pack / "Earth nav data/+50+000/+50+007.dsf"
    before = dsf.read_bytes()
    own = xp / "Custom Scenery" / "Airportbuilder_EDXX"
    (own / "Earth nav data").mkdir(parents=True)
    cfg = {"kind": "custom", "pack": "Fremd_EDXX", "choices": {}}
    b = by_name(load(xp, cfg))
    assert set(b) == {"Halle A.obj@7.140", "terminal.obj@7.144"} and all(x.building for x in b.values())
    cfg["choices"] = {b["Halle A.obj@7.140"].key: "alt"}
    p = Project("EDXX", [pb("halle", HALL), pb("luecke", (7.142, 50.868))], base=cfg)

    def names():
        return sorted(i.path.rsplit("/", 1)[-1] for i in read_dsf(dsf).items)

    for _ in range(2):                                    # zweiter Bau geht wieder vom Original aus
        res = build_project(p, xp, log=lambda m: None)
        assert res.output_dir == pack
        assert names() == ["flat_building_01.fac", "terminal.obj", "terminal.obj"]
    assert not (own / "Earth nav data").exists() and (own / custompack.OFF).is_dir()
    assert len(by_name(load(xp, cfg))) == 2               # Vorschau zeigt weiter das Original
    p.base["choices"] = {}
    build_project(p, xp, log=lambda m: None)              # nichts mehr zu tun: Original zurück
    assert dsf.read_bytes() == before
    p.base["choices"] = {b["Halle A.obj@7.140"].key: "removed"}
    build_project(p, xp, log=lambda m: None)
    assert names() == ["terminal.obj", "terminal.obj"]
    assert custompack.restore(pack) and dsf.read_bytes() == before and not (pack / custompack.BACKUP).exists()


def test_updated_pack_becomes_new_original(xp, monkeypatch):
    fake_dsftool(monkeypatch)
    pack = make_pack(xp)
    dsf = pack / "Earth nav data/+50+000/+50+007.dsf"
    cfg = {"kind": "custom", "pack": "Fremd_EDXX", "choices": {}}
    key = by_name(load(xp, cfg))["Halle A.obj@7.140"].key
    cfg["choices"] = {key: "removed"}
    build_project(Project("EDXX", base=cfg), xp, log=lambda m: None)
    fresh = text_to_dsf("""PROPERTY sim/overlay 1
OBJECT_DEF objects/Halle A.obj
OBJECT 0 7.141000 50.866000 0
""")
    dsf.write_bytes(fresh)
    assert set(by_name(load(xp, cfg))) == {"Halle A.obj@7.141"}
    assert custompack.restore(pack) and dsf.read_bytes() == fresh


def test_custom_pack_needs_dsftool(xp, monkeypatch):
    from airportbuilder import builder
    monkeypatch.setattr(builder, "find_dsftool", lambda *a: None)
    pack = make_pack(xp)
    with pytest.raises(ValueError, match="DSFTool"):
        build_project(Project("EDXX", base={"kind": "custom", "pack": "Fremd_EDXX"}), xp, log=lambda m: None)
    assert not (pack / custompack.BACKUP).exists()


# ------------------------------------------------------------------ Server

def _state(xp):
    st = server.AppState()
    st.settings["xplane_root"] = str(xp)
    return st


def test_scene_and_choice(xp):
    st = _state(xp)
    p = Project("EDXX", [pb("halle", offset_point(HALL, -10, 0), 20, 30)], base={"kind": "default", "choices": {}}).to_json()
    sc = server.api_scene(st, {"project": p})
    b = {x["path"].rsplit("/", 1)[-1]: x for x in sc["base"]}
    hall = b["Gray.agp"]
    assert hall["building"] and hall["alternatives"][0]["id"] == "halle" and len(hall["parts"]) == 2
    assert not b["truck_1.obj"]["building"]
    m = hall["parts"][0]
    assert m["heading"] == 180 and m["x"] < sc["base"][0]["parts"][1]["x"] + 100
    assert st.meshes.obj_json(m["ref"], st.library())["idx"]
    assert st.meshes.obj_json("base/../../etc", st.library()) is None
    assert sc["buildings"] == [] and sc["base_info"]["buildings"] == 3
    d = server.api_base_choice(st, {"project": p, "action": "alt", "key": hall["key"]})
    assert d["select"] == "halle" and d["building"] is None
    p["base"]["choices"] = d["choices"]
    sc = server.api_scene(st, {"project": p})
    assert [x["id"] for x in sc["buildings"]] == ["halle"] and sc["base_replaces"] == {"halle": [hall["key"]]}
    d = server.api_base_choice(st, {"project": p, "action": "original", "building_id": "halle"})
    assert d["choices"] == {}
    # ohne Gegenstück: Neubau aus dem Grundriss des Originals
    d = server.api_base_choice(st, {"project": p, "action": "alt", "key": b["office_1.obj"]["key"]})
    assert d["building"]["source"] == "base" and len(d["building"]["ring"]) == 4
    p["buildings"].append(d["building"])
    p["base"]["choices"] = d["choices"]
    sc = server.api_scene(st, {"project": p})
    assert d["select"] in [x["id"] for x in sc["buildings"]]
    assert "office_1.obj" not in [x["path"].rsplit("/", 1)[-1] for x in sc["base"]]
    pl = server.api_placement(st, {"project": p})
    assert pl["base"]["exchanged"] == 2 and pl["base_hidden"] == []


def test_excluded_building_is_reused(xp):
    st = _state(xp)
    p = Project("EDXX", [pb("weg", OFFICE, excluded=True)], base={"kind": "default"}).to_json()
    key = by_name(load(xp, {"kind": "default"}))["office_1.obj@7.144"].key
    d = server.api_base_choice(st, {"project": p, "action": "alt", "key": key})
    assert d["include"] == ["weg"] and d["building"] is None


# ------------------------------------------------------------------ Geometrie

def test_type1_facade_and_bezier(tmp_path):
    from airportbuilder.mesh3d import facade_meshes, parse_facade
    f = tmp_path / "alt.fac"
    f.write_text("A\n800\nFACADE\n\nTEXTURE x.png\nRING 1\nTWO_SIDED 0\nLOD 0 5000\nTEX_SIZE 1024 1024\nROOF 512 512\n"
                 "WALL 0 200\nSCALE 20 20\nROOF_SLOPE 0\nLEFT 0 128\nCENTER 128 256\nRIGHT 256 384\n"
                 "BOTTOM 0 128\nMIDDLE 128 256\nTOP 256 384\n")
    walls, roof = facade_meshes(parse_facade(f), [[(0, 0), (20, 0), (20, 10), (0, 10)]], 10)
    assert max(walls.pos[1::3]) == pytest.approx(10) and max(roof.pos[1::3]) == pytest.approx(10)
    assert min(walls.pos[0::3]) == pytest.approx(0) and max(walls.pos[0::3]) == pytest.approx(20)
    pts, kinds = bs.flat_winding([(7, 50, 2, 7, 50.001), (7.001, 50, 1, 7.001, 49.999), (7.001, 49.99, 0, 7.001, 49.99)])
    assert len(pts) > 6 and kinds[0] == 2 and max(p[1] for p in pts) > 50.0005


def test_additive_lods_are_both_loaded(tmp_path):
    from airportbuilder.mesh3d import parse_obj8
    p = tmp_path / "a.obj"
    t = box_obj(4, 4, 4).replace("TRIS 0 30\n", "ATTR_LOD 0 300\nTRIS 0 6\nATTR_LOD 0 5000\nTRIS 6 24\nATTR_LOD 5000 9000\nTRIS 0 30\n")
    p.write_text(t)
    assert len(parse_obj8(p).idx) == 30


# ------------------------------------------------------------------ Update

def test_version_compare():
    v = update.version_tuple
    assert v("v0.10.0") > v("0.9.3") > v("0.9") and v("1.0") == v("v1.0.0")


def _release(tmp_path, monkeypatch, tag="v99.0.0", digest=None, data=b"inhalt"):
    name = f"Airportbuilder-{tag[1:]}" + ("-windows.zip" if sys.platform == "win32" else "-linux-x86_64.tar.gz")
    url = f"https://github.com/{update.REPO}/releases/download/{tag}/{name}"
    rel = {"tag_name": tag, "body": "Neu", "html_url": "https://github.com/x", "published_at": "2026-12-22T00:00:00Z",
           "assets": [{"name": name, "size": len(data), "browser_download_url": url,
                       "digest": digest or "sha256:" + hashlib.sha256(data).hexdigest()}]}
    import io
    monkeypatch.setattr(update, "_open", lambda u, timeout=0: io.BytesIO(
        json.dumps(rel).encode() if u == update.API else data))


@pytest.mark.skipif(sys.platform not in ("win32", "linux"), reason="nur Windows/Linux")
def test_update_check_and_download(tmp_path, monkeypatch):
    _release(tmp_path, monkeypatch)
    u = update.check()
    assert u["newer"] and u["latest"] == "99.0.0" and not u["can_install"]      # Quellcode: nur Link
    assert update.download(u["asset"], tmp_path / "d").read_bytes() == b"inhalt"
    _release(tmp_path, monkeypatch, digest="sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="Prüfsumme"):
        update.download(update.check()["asset"], tmp_path / "d")
    with pytest.raises(ValueError, match="Download-Adresse"):
        update.download(dict(u["asset"], browser_download_url="https://example.com/x.zip"), tmp_path / "d")
    _release(tmp_path, monkeypatch, tag="v0.1.0")
    assert not update.check()["newer"]


def _program(d, text):
    (d / "_internal").mkdir(parents=True)
    (d / "tools").mkdir()
    (d / update.exe_name()).write_text(text)
    (d / "_internal" / "lib.txt").write_text(text)
    (d / "tools" / "README.txt").write_text(text)
    return d


def test_replace_program_keeps_tools(tmp_path):
    app, new = _program(tmp_path / "app", "alt"), _program(tmp_path / "neu", "neu")
    (app / "tools" / "DSFTool.exe").write_text("dsftool")
    (app / "_internal" / "weg.txt").write_text("alt")
    (app / "notiz.txt").write_text("meins")
    update.replace_program(new, app)
    assert (app / update.exe_name()).read_text() == "neu" and (app / "_internal" / "lib.txt").read_text() == "neu"
    assert not (app / "_internal" / "weg.txt").exists() and not (app / "_alt").exists()
    assert (app / "tools" / "DSFTool.exe").read_text() == "dsftool" and (app / "notiz.txt").read_text() == "meins"


def test_replace_program_rolls_back(tmp_path, monkeypatch):
    app, new = _program(tmp_path / "app", "alt"), _program(tmp_path / "neu", "neu")

    def fail(*a, **k):
        raise OSError("Platte voll")
    monkeypatch.setattr(update.shutil, "copytree", fail)
    with pytest.raises(OSError):
        update.replace_program(new, app, timeout=0)
    assert (app / update.exe_name()).read_text() == "alt" and (app / "_internal" / "lib.txt").read_text() == "alt"


def test_wait_for_exit():
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert not update.wait_for_exit(p.pid, 0.5)
    finally:
        p.kill()
        p.wait()
    assert update.wait_for_exit(p.pid, 5)


THEIRS = """I\r
1100 Fremd\r
\r
1 200 0 0 AAAA Davor\r
100 30 1 0 0.25 0 2 1 09 40.0 7.0 0 0 3 0 0 0 27 40.0 7.01 0 0 3 0 0 0\r
1 300 0 0 EDXX Fremd\r
100 45.00 1 0 0.25 1 3 1 09 50.866 7.13 0 0 3 0 0 0 27 50.866 7.15 0 0 3 0 0 0\r
20 50.8670 7.1400 90.00 0 2 {@L}A\r
20 50.8671 7.1410 90.00 0 2 {@L}B\r
1 100 0 0 ZZZZ Dahinter\r
99\r
"""


def test_changed_sign_goes_into_the_packs_apt_dat_and_comes_back(xp, monkeypatch):
    fake_dsftool(monkeypatch)
    pack = make_pack(xp)
    apt = pack / "Earth nav data/apt.dat"
    apt.write_bytes(THEIRS.encode())
    edits = {"added": [{"code": 20, "lat": 50.8672, "lon": 7.142, "text": "{@R}06CAT{r3}", "heading": 90, "size": 2}]}
    p = Project("EDXX", base={"kind": "custom", "pack": "Fremd_EDXX", "choices": {}})
    p.layout_edits = edits
    for _ in range(2):
        res = build_project(p, xp, log=lambda m: None)
        now = apt.read_bytes().decode()
        assert now.count("{@R}06CAT{r3}") == 1 and "{@L}A" in now and "{@L}B" in now
        assert now.split("1 300 0 0 EDXX")[0] == THEIRS.split("1 300 0 0 EDXX")[0] and now.endswith("1 100 0 0 ZZZZ Dahinter\r\n99\r\n")
        assert "\n" not in now.replace("\r\n", "") and any("apt.dat" in w for w in res.warnings)
    assert custompack.restore(pack) and apt.read_bytes() == THEIRS.encode()
    build_project(p, xp, log=lambda m: None)
    p.layout_edits = {}
    build_project(p, xp, log=lambda m: None)            # Bearbeitung entfernt: Original zurück
    assert apt.read_bytes() == THEIRS.encode()


def test_edit_of_a_shared_sign_finds_it_in_the_other_layout():
    from airportbuilder import layout
    from airportbuilder.aptdat import Airport
    own = Airport("EDXX", "X", 300, ["1 300 0 0 EDXX X", "20 50.86701 7.1400 90.00 0 2 {@L}A", "20 50.9 7.2 0 0 2 {@L}Z"])
    other = Airport("EDXX", "Y", 300, ["1 300 0 0 EDXX Y", "1302 city Bonn", "20 50.8670 7.1400 90.00 0 2 {@L}A", "20 50.8671 7.1410 90.00 0 2 {@L}B"])
    new, whole = layout.transfer(own, other, {"points": [{"line": 1, "text": "{@R}{no-entry}"}]})
    assert whole == [] and "1302 city Bonn" in new.lines
    assert sum("{no-entry}" in x for x in new.lines) == 1 and any("{@L}B" in x for x in new.lines)
    new, whole = layout.transfer(own, other, {"points": [{"line": 2, "deleted": True}]})
    assert whole == ["signs"] and [x.split()[-1] for x in new.lines if x.startswith("20 ")] == ["{@L}A"]
