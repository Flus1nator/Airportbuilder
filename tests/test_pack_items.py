"""Fremde Pakete lesen: Einträge, Namen, Schalter, Sperren, ZIP."""
import lzma
import struct
import zipfile

import pytest

from airportbuilder import landmarks, links, pack_edit, pack_items

from .dsf_fixture import APT_DAT, text_to_dsf
from .pack_fixture import HEAD, REL, one_tower, overlay, state, three


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def zipped(folder, target):
    with zipfile.ZipFile(target, "w") as z:
        for f in folder.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(folder.parent).as_posix())
    return target


def packed(data: bytes) -> bytes:
    """DSF als 7z mit einer LZMA2-Datei, wie X-Plane sie ausliefert."""
    raw = lzma.compress(data, format=lzma.FORMAT_RAW, filters=[{"id": lzma.FILTER_LZMA2, "dict_size": 1 << 20}])

    def num(n):
        return b"\xff" + struct.pack("<Q", n)

    head = (b"\x01\x04" + b"\x06" + num(0) + num(1) + b"\x09" + num(len(raw)) + b"\x00"
            + b"\x07\x0b" + num(1) + b"\x00" + num(1) + b"\x21\x21" + num(1) + bytes([16]) + b"\x0c" + num(len(data)) + b"\x00" + b"\x00\x00")
    return b"7z\xbc\xaf\x27\x1c\x00\x04" + b"\0" * 4 + struct.pack("<QQI", len(raw), len(head), 0) + raw + head


def test_items_have_name_place_and_key(st, tmp_path):
    info = pack_items.read(three(tmp_path), st)
    assert [(i.key, i.path, i.on, i.tile) for i in info.items] == [
        ("+50+007.dsf:0", "objects/turm.obj", True, (50, 7)), ("+50+007.dsf:1", "lib/airport/buildings/office_1.obj", True, (50, 7)),
        ("+50+007.dsf:2", "objects/halle.fac", True, (50, 7))]
    assert info.items[0].lon == pytest.approx(7.2, abs=2e-5) and info.items[0].heading == pytest.approx(90, abs=.01)
    assert (info.title, info.own) == ("Region_West", False)


def test_zip_brings_every_file_and_keeps_the_title(st, tmp_path):
    p = one_tower(tmp_path, "Turmpaket")
    (p / "objects" / "turm.pol").write_text("x")            # der gewöhnliche Import lässt solche Dateien weg
    info = pack_items.read(zipped(p, tmp_path / "Turm Nord.zip"), st)
    assert (info.folder / "objects" / "turm.pol").is_file() and len(info.items) == 1


def test_zip_with_paths_outside_is_refused(st, tmp_path):
    f = tmp_path / "boese.zip"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("../draussen.obj", "x")
    with pytest.raises(ValueError, match="unzulässige Pfade"):
        pack_items.read(f, st)
    assert not (tmp_path / "draussen.obj").exists()


def test_packed_dsf_is_read(st, tmp_path):
    p = one_tower(tmp_path, "Gepackt")
    (p / REL).write_bytes(packed((p / REL).read_bytes()))
    assert [i.path for i in pack_items.read(p, st).items] == ["objects/turm.obj"]


def test_broken_dsf_is_a_note_and_not_a_crash(st, tmp_path):
    p = one_tower(tmp_path, "Halb")
    f = p / "Earth nav data" / "+50+000" / "+50+008.dsf"
    f.write_bytes((p / REL).read_bytes()[:60])
    info = pack_items.read(p, st)
    assert len(info.items) == 1 and any("+50+008.dsf" in n for n in info.notes)


def test_switched_off_items_keep_their_key(st, tmp_path):
    p, new = three(tmp_path), tmp_path / "neu"
    pack_edit.rewrite(p, new, {"+50+007.dsf:0"}, {"+50+007.dsf:1": (7.31, 50.31, 45)}, st.tool)
    for f in new.rglob("*"):
        if f.is_file():
            (p / f.relative_to(new)).parent.mkdir(parents=True, exist_ok=True)
            (p / f.relative_to(new)).write_bytes(f.read_bytes())
    items = pack_items.read(p, st).items
    assert [(i.key, i.on) for i in items] == [("+50+007.dsf:0", False), ("+50+007.dsf:1", True), ("+50+007.dsf:2", True)]
    assert (items[1].lon, items[1].lat, items[1].heading) == (7.31, 50.31, 45)


def test_library_airport_mesh_and_empty_packs_have_a_reason(tmp_path):
    lib = one_tower(tmp_path, "Bibliothek")
    (lib / "library.txt").write_text("A\n800\nLIBRARY\n")
    port = one_tower(tmp_path, "Platz")
    (port / "Earth nav data" / "apt.dat").write_text(APT_DAT, encoding="utf-8")
    mesh = one_tower(tmp_path, "Gelaende")
    (mesh / REL).write_bytes(text_to_dsf(HEAD.replace("PROPERTY sim/overlay 1\n", "") + "OBJECT_DEF a.obj\nOBJECT 0 7.2 50.2 0\n"))
    (tmp_path / "Leer" / "Earth nav data").mkdir(parents=True)
    assert "bleibt ein eigenes Paket" in pack_items.locked(lib) and "library.txt" in pack_items.locked(lib)
    assert "apt.dat" in pack_items.locked(port)
    assert "Gelände" in pack_items.locked(mesh)
    assert "keine Objekte" in pack_items.locked(tmp_path / "Leer")
    assert pack_items.locked(one_tower(tmp_path, "Gut")) == ""


@pytest.mark.parametrize("name", [landmarks.PACK, "zOrtho4XP_+50+007", "yAutoOrtho_Overlays", "z_autoortho"])
def test_own_and_ortho_packs_are_locked(tmp_path, name):
    p = one_tower(tmp_path, name)
    assert pack_items.locked(p)
    with pytest.raises(ValueError):
        pack_edit.merge([p], tmp_path / "neu", tmp_path)


def test_linked_pack_is_never_written(st, tmp_path):
    real = one_tower(tmp_path / "weit weg", "Turm")
    before = (real / REL).read_bytes()
    links.make(real, st.cs / "Turm")
    with pytest.raises(ValueError, match="Verknüpfung"):
        pack_edit.rewrite(st.cs / "Turm", tmp_path / "neu", {"+50+007.dsf:0"}, {}, st.tool)
    assert (real / REL).read_bytes() == before and not (tmp_path / "neu").exists()


def test_forests_and_lines_are_counted_not_listed(st, tmp_path):
    p = overlay(tmp_path, "Wald", "OBJECT_DEF objects/turm.obj\nPOLYGON_DEF wald.for\nOBJECT 0 7.2 50.2 0\nBEGIN_POLYGON 0 255 2\nBEGIN_WINDING\n"
                "POLYGON_POINT 7.4 50.4\nPOLYGON_POINT 7.41 50.4\nPOLYGON_POINT 7.41 50.41\nEND_WINDING\nEND_POLYGON\n", {"objects/turm.obj": "x"})
    info = pack_items.read(p, st)
    assert len(info.items) == 1 and info.notes[-1].startswith("1 Wälder")


def test_groups_inside_a_pack_are_named(st, tmp_path):
    p = one_tower(tmp_path, "Gruppen")
    (p / landmarks.MARKER).write_text('{"groups": [{"id": "g1", "name": "Türme", "members": ["a"]}, "x"]}', encoding="utf-8")
    info = pack_items.read(p, st)
    assert info.groups == {"g1": "Türme"} and len(info.items) == 1


def test_sources_without_a_pack_and_terrain_are_refused(st, tmp_path):
    (tmp_path / "nichts").mkdir()
    with pytest.raises(ValueError, match="kein X-Plane-Paket"):
        pack_items.read(tmp_path / "nichts", st)
    mesh = one_tower(tmp_path, "Gelaende")
    (mesh / REL).write_bytes(text_to_dsf(HEAD.replace("PROPERTY sim/overlay 1\n", "") + "OBJECT_DEF a.obj\nOBJECT 0 7.2 50.2 0\n"))
    with pytest.raises(ValueError, match="Gelände"):
        pack_items.read(mesh, st)
    with pytest.raises(ValueError, match="Gelände"):
        pack_edit.rewrite(mesh, tmp_path / "neu", {"+50+007.dsf:0"}, {}, st.tool)


def test_placement_only_knows_entries_that_exist(st, tmp_path):
    p = three(tmp_path)
    info = pack_items.PackInfo(p, "Region_West", False)
    assert pack_items.placement(info, "+50+007.dsf:0").path == "objects/turm.obj"
    for key in ("+50+007.dsf:99", "+50+007.dsf:x", "+99+007.dsf:0"):
        with pytest.raises(ValueError, match="nicht"):
            pack_items.placement(info, key)


def test_damaged_packed_dsf_is_a_note(st, tmp_path):
    p = one_tower(tmp_path, "Kaputt")
    f = p / "Earth nav data" / "+50+000" / "+50+008.dsf"
    f.write_bytes(packed((p / REL).read_bytes())[:20])
    assert any("beschädigt" in n for n in pack_items.read(p, st).notes)
