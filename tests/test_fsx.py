"""FSX-Modelle (MDLX): lesen, umwandeln, verständlich ablehnen."""

import io
import struct

import pytest

from airportbuilder import fsx
from airportbuilder.msfs import MeshPart, import_msfs, obj8_text, read_package

from .fsx_fixture import (BLUE, CHILD, FSX_GUID, IDENT, PARENT, RED, bgl, box, dds, extended_bmp,
                          make_fsx_package, material, mdlx, part)
from .msfs_fixture import LIB_GUID, _placement, make_package

LAT, LON = 50.86, 7.14
OLD = "FS2004- und FS2002-Modelle lassen sich nicht übernehmen."


def _range(parts, axis):
    values = [v[axis] for p in parts for t in p.tris for v in t]
    return min(values), max(values)


def _pixel(data, xy):
    from PIL import Image
    return Image.open(io.BytesIO(data)).convert("RGB").getpixel(xy)


# ------------------------------------------------------------------ Geometrie

def test_box_below_moved_parent():
    # Kind: (x + 10, y + 2, z). Danach Elternknoten: (z + 100, y, 50 - x)
    blob = mdlx(matrices=(PARENT, CHILD), amap=((1, 0), (1, 1)), nodes=((1, -1, 0), (-1, -1, 1)),
                levels={100: [part(node=1)]})
    parts, hints = fsx.parts(blob)
    assert hints == [] and len(parts) == 1 and len(parts[0].tris) == 12
    assert _range(parts, 0) == pytest.approx((100, 102))
    assert _range(parts, 1) == pytest.approx((2, 5))
    assert _range(parts, 2) == pytest.approx((36, 40))
    # Normale (1, 0, 0) dreht mit; v' = 1 - v
    assert parts[0].tris[0][0][3:] == pytest.approx((0.5, 0.75, 0, 0, -1))


def test_sibling_has_same_parent():
    # Knoten 2 ist Geschwister von 1, beide hängen an 0
    move = IDENT[:12] + (7, 0, 0, 1)
    blob = mdlx(matrices=(move, IDENT), amap=((1, 0), (1, 1)),
                nodes=((1, -1, 0), (-1, 2, 1), (-1, -1, 1)), levels={100: [part(node=2)]})
    assert _range(fsx.parts(blob)[0], 0) == pytest.approx((7, 11))


def test_normal_with_uneven_scale_and_mirror():
    # x dreifach und gespiegelt: Normale (1, 1, 0) wird zu (-1/3, 1, 0), auf Länge 1 gebracht
    verts = [(*v[:3], 1, 1, 0, 0, 0) for v in box()[0]]
    blob = mdlx(matrices=((-3, 0, 0, 0) + IDENT[4:],), mesh=(verts, box()[1]))
    normal = fsx.parts(blob)[0][0].tris[0][0][5:]
    assert normal == pytest.approx((-0.316228, 0.948683, 0))


def test_highest_level_wins():
    for order in ((20, 100), (100, 20)):
        levels = {n: [part(length=36 if n == 100 else 6)] for n in order}
        parts, _ = fsx.parts(mdlx(levels=levels))
        assert sum(len(p.tris) for p in parts) == 12


def test_indices_count_from_first_vertex_of_part():
    verts, idx = box()
    far = [(v[0] + 50, *v[1:]) for v in verts]
    blob = mdlx(mesh=(verts + far, idx), levels={100: [part(first=8)]})
    assert _range(fsx.parts(blob)[0], 0) == (50, 54)


def test_fan_and_strip():
    mesh = (box()[0], [0, 1, 2, 3, 4])
    fan, _ = fsx.parts(mdlx(mesh=mesh, levels={100: [part(kind=2, length=5)]}))
    strip, _ = fsx.parts(mdlx(mesh=mesh, levels={100: [part(kind=3, length=5)]}))
    points = [v[:3] for v in box()[0]]

    def corners(parts):
        return [tuple(points.index(v[:3]) for v in t) for t in parts[0].tris]
    assert corners(fan) == [(0, 1, 2), (0, 2, 3), (0, 3, 4)]
    assert corners(strip) == [(0, 1, 2), (2, 1, 3), (2, 3, 4)]


def test_moving_parts_stay_at_rest_and_are_named():
    blob = mdlx(matrices=(IDENT, CHILD), amap=((1, 0), (2, 1)), nodes=((1, -1, 0), (-1, -1, 1)),
                levels={100: [part(node=0), part(node=1)]})
    parts, hints = fsx.parts(blob)
    assert hints == ["Bewegte Teile stehen in Ruhelage: Knoten 1."]
    assert _range(parts, 0) == pytest.approx((0, 14)) and _range(parts, 1) == pytest.approx((0, 5))


# ------------------------------------------------------------------ Material

def test_alpha_and_night_texture():
    blob = mdlx(textures=("glas.bmp", "nacht_lm.dds", "zaun.bmp"),
                materials=[material(0, 1, blend=True), material(2, alpha_test=True), material(2)],
                levels={100: [part(material=k) for k in range(3)]})
    glass, fence, wall = fsx.parts(blob)[0]
    assert (glass.texture, glass.lit, glass.blend, glass.opaque) == ("glas.bmp", "nacht_lm.dds", True, False)
    assert (fence.texture, fence.lit, fence.blend, fence.opaque) == ("zaun.bmp", None, False, False)
    assert (wall.texture, wall.blend, wall.opaque) == ("zaun.bmp", False, True)
    assert "ATTR_no_blend" not in obj8_text(glass, 1.0, "a.png", None)
    assert "ATTR_no_blend 0.5\n" in obj8_text(fence, 1.0, "a.png", None)
    assert "ATTR_no_blend 0\n" in obj8_text(wall, 1.0, "a.png", None)


def test_texture_number_without_switch_is_ignored():
    p = fsx.parts(mdlx(materials=[material()]))[0][0]
    assert p.texture is None and p.lit is None


def test_msfs_parts_keep_alpha_test():
    tri = ((0, 0, 0, 0, 0), (1, 0, 0, 0, 0), (0, 1, 0, 0, 0))
    assert "ATTR_no_blend 0.5\n" in obj8_text(MeshPart("a.png", None, False, [tri]), 1.0, "a.png", None)


# ------------------------------------------------------------------ Texturen

def test_extended_bmp_with_dxt1():
    data = fsx.upright_texture(extended_bmp(first=RED, second=BLUE))
    assert _pixel(data, (0, 0)) == (0, 0, 255) and _pixel(data, (0, 7)) == (255, 0, 0)


def test_dds_is_turned_upright():
    data = fsx.upright_texture(dds(first=RED, second=BLUE))
    assert _pixel(data, (0, 0)) == (0, 0, 255) and _pixel(data, (0, 7)) == (255, 0, 0)


def test_plain_images_stay_unchanged():
    from PIL import Image
    for kind in ("BMP", "PNG"):
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), (1, 2, 3)).save(buf, kind)
        assert fsx.upright_texture(buf.getvalue()) == buf.getvalue()


def test_cut_extended_bmp_is_reported():
    with pytest.raises(ValueError, match="unvollständig"):
        fsx.upright_texture(extended_bmp()[:-4])


# ------------------------------------------------------------------ Ablehnen

@pytest.mark.parametrize("kind", [b"MDL9", b"MDL8"])
def test_old_models_are_refused(tmp_path, kind):
    blob = mdlx(kind=kind)
    assert not fsx.is_mdlx(blob)
    with pytest.raises(ValueError) as e:
        fsx.parts(blob)
    assert str(e.value) == OLD
    with pytest.raises(ValueError) as e:
        import_msfs(make_fsx_package(tmp_path, LAT, LON, model=blob), tmp_path / "out", log=lambda m: None)
    assert str(e.value) == OLD


def _old_bgl():
    d = bytearray(400)
    struct.pack_into("<I", d, 58, 128)
    return bytes(d)


def test_fs2002_file_is_refused_not_called_encrypted(tmp_path):
    (tmp_path / "alt" / "scenery").mkdir(parents=True)
    (tmp_path / "alt" / "scenery" / "alt.bgl").write_bytes(_old_bgl())
    with pytest.raises(ValueError) as e:
        import_msfs(tmp_path / "alt", tmp_path / "out", log=lambda m: None)
    assert str(e.value) == OLD


def test_old_file_next_to_fsx_model_is_only_named(tmp_path):
    pkg = make_fsx_package(tmp_path, LAT, LON)
    (pkg / "scenery" / "ausschluss.bgl").write_bytes(_old_bgl())
    s = import_msfs(pkg, tmp_path / "out", log=lambda m: None, enhance=False)["summary"]
    assert s["converted"] == 1 and len(s["models_old"]) == 1
    assert any(n.startswith(OLD) and "ausschluss.bgl" in n for n in s["notes"])


def test_every_cut_gives_a_message():
    blob = mdlx()
    for size in range(len(blob)):
        with pytest.raises(ValueError):
            fsx.parts(blob[:size])


def test_wrong_references_give_a_message():
    for bad in (part(node=9), part(material=9), part(buffer=9), part(count=9), part(count=3), part(length=99)):
        with pytest.raises(ValueError, match="beschädigt"):
            fsx.parts(mdlx(levels={100: [bad]}))
    # Knoten, die im Kreis aufeinander zeigen
    with pytest.raises(ValueError, match="beschädigt"):
        fsx.parts(mdlx(nodes=((1, -1, 0), (0, -1, 0))))


def test_one_broken_part_does_not_cost_the_model():
    parts, hints = fsx.parts(mdlx(levels={100: [part(), part(node=9)]}))
    assert len(parts[0].tris) == 12 and hints == ["Beschädigte Teile ausgelassen: 1."]


# ------------------------------------------------------------------ Paket

def test_bgl_placement(tmp_path):
    pkg = read_package(make_fsx_package(tmp_path, LAT, LON, hdg=135, scale=2.5))
    assert pkg.simulator == "FSX" and pkg.models[str(FSX_GUID)].name == "Halle"
    p = pkg.placements[0]
    assert p.guid == str(FSX_GUID)
    assert p.lat == pytest.approx(LAT, abs=1e-6) and p.lon == pytest.approx(LON, abs=1e-6)
    assert p.heading == pytest.approx(135, abs=0.01) and p.scale == pytest.approx(2.5)


def test_import_writes_object_and_textures(tmp_path):
    from PIL import Image
    model = mdlx(textures=("halle.bmp", "halle_lm.bmp"), materials=[material(0, 1)])
    # Das Modell nennt .bmp, im Ordner liegt die Leuchttextur als .dds
    pkg = make_fsx_package(tmp_path, LAT, LON, model, textures={"HALLE.BMP": extended_bmp(), "halle_lm.dds": dds()})
    out, log = tmp_path / "out", []
    data = import_msfs(pkg, out, log=log.append, enhance=False)
    s, o = data["summary"], data["objects"][0]
    assert s["simulator"] == "FSX" and s["converted"] == 1 and s["textures_missing"] == []
    assert o["height_m"] == 6.0                       # 3 m hoch, Maßstab 2
    text = (out / o["objs"][0]).read_text(encoding="utf-8")
    assert "TEXTURE ../textures/halle.png\n" in text and "TEXTURE_LIT ../textures/halle_lm.png\n" in text
    first = next(line for line in text.splitlines() if line.startswith("VT")).split()
    assert first[-2:] == ["0.50000", "0.25000"]
    for name in ("halle.png", "halle_lm.png"):
        with Image.open(out / "textures" / name) as im:
            assert im.convert("RGB").getpixel((0, 7)) == (255, 0, 0)
    assert any(line.startswith("FSX-Import") for line in log)


def test_model_below_ground_is_not_turned(tmp_path):
    # Diese Form hält fix_up_axis bei MSFS-Modellen für „liegt auf der Seite“
    verts = [(v[0], v[1] - 2, v[2] - 2, *v[3:]) for v in box()[0]]
    data = import_msfs(make_fsx_package(tmp_path, LAT, LON, mdlx(mesh=(verts, box()[1])), scale=1.0),
                       tmp_path / "out", log=lambda m: None, enhance=False)
    assert data["summary"]["uprighted"] == [] and data["objects"][0]["height_m"] == 1.0


def test_missing_textures_and_library_models_are_named(tmp_path):
    log = []
    model = mdlx(textures=("halle.bmp", "nacht.bmp"), materials=[material(0, 1)])
    data = import_msfs(make_fsx_package(tmp_path, LAT, LON, model, textures={}), tmp_path / "out", log=log.append)
    s = data["summary"]
    assert s["textures_missing"] == ["halle.bmp", "nacht.bmp"] and s["library_objects_skipped"] == 2
    assert "Im Paket fehlende Texturen: 2 (halle.bmp, nacht.bmp)." in s["notes"]
    assert (f"Fehlende Modelle aus der FSX-Bibliothek: 1 ({LIB_GUID}). "
            "Betroffene Platzierungen: 2.") in s["notes"]
    assert all(n in log for n in s["notes"])


def test_broken_model_in_package_is_reported(tmp_path):
    data = import_msfs(make_fsx_package(tmp_path, LAT, LON, mdlx()[:-20]), tmp_path / "out", log=lambda m: None)
    assert data["objects"] == [] and data["summary"]["models_failed"] == ["Halle"]
    assert "Nicht lesbare Modelle: 1 (Halle). Fehlende Platzierungen: 1." in data["summary"]["notes"]


def test_cut_bgl_gives_a_message(tmp_path):
    whole = bgl({FSX_GUID: mdlx()}, [_placement(FSX_GUID, LAT, LON, 0, 1.0)])
    (tmp_path / "p" / "scenery").mkdir(parents=True)
    f = tmp_path / "p" / "scenery" / "platz.bgl"
    for size in (20, 0x38, 0x50, 0x70, 200, len(whole) - 10):
        f.write_bytes(whole[:size])
        with pytest.raises(ValueError, match="platz.bgl"):
            import_msfs(tmp_path / "p", tmp_path / "out", log=lambda m: None)


def test_msfs_package_is_still_msfs(tmp_path):
    log = []
    s = import_msfs(make_package(tmp_path, LAT, LON), tmp_path / "out", log=log.append)["summary"]
    assert s["simulator"] == "MSFS" and s["notes"] == []
    assert any(line.startswith("MSFS-Import") for line in log)
