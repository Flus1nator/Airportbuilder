"""Kleiner DSF-Schreiber (Ersatz für DSFTool --text2dsf) und eine X-Plane-Attrappe für Tests."""
import hashlib
import struct
from pathlib import Path

from .fixtures import APT_DAT

TILE = (50, 7)


def _atom(name, data):
    return name.encode()[::-1] + struct.pack("<I", len(data) + 8) + data


def _strings(items):
    return b"".join(s.encode() + b"\0" for s in items)


def _plane(vals, enc):
    if enc & 1:
        vals = [(v - p) & 0xFFFF for v, p in zip(vals, [0] + vals[:-1])]
    if not enc & 2:
        return bytes([enc]) + struct.pack(f"<{len(vals)}H", *vals)
    out, i = b"", 0
    while i < len(vals):
        n = 1
        while i + n < len(vals) and vals[i + n] == vals[i] and n < 127:
            n += 1
        out += bytes([0x80 | n]) + struct.pack("<H", vals[i]) if n > 1 else b"\x01" + struct.pack("<H", vals[i])
        i += n
    return bytes([enc]) + out


def text_to_dsf(text, enc=3):
    """DSFTool-Text (Objekte, Polygone, Filter) in eine Binär-DSF wandeln."""
    props, objs, polys = [], [], []
    pools, cmds = {}, b""         # Tiefe/Art -> Punkte
    order = []

    def pool(kind, depth):
        if (kind, depth) not in pools:
            pools[kind, depth] = []
            order.append((kind, depth))
        return order.index((kind, depth)), pools[kind, depth]

    poly = None
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] == "PROPERTY":
            props += [t[1], " ".join(t[2:])]
        elif t[0] == "OBJECT_DEF":
            objs.append(line.split(None, 1)[1])
        elif t[0] == "POLYGON_DEF":
            polys.append(line.split(None, 1)[1])
        elif t[0] == "FILTER":
            cmds += struct.pack("<BBHi", 32, 6, 1, int(t[1]))
        elif t[0] in ("OBJECT", "OBJECT_AGL", "OBJECT_MSL"):
            v = [float(x) for x in t[2:]]
            if len(v) == 4:
                v = [v[0], v[1], v[3], v[2]]
                cmds += struct.pack("<BBHi", 32, 6, 2, int(t[0] == "OBJECT_AGL"))
            i, pts = pool("obj", len(v))
            pts.append(v)
            cmds += struct.pack("<BHBBBH", 1, i, 3, int(t[1]), 7, len(pts) - 1)
        elif t[0] == "BEGIN_POLYGON":
            poly = (int(t[1]), int(t[2]), [])
        elif t[0] == "BEGIN_WINDING":
            poly[2].append([])
        elif t[0] == "POLYGON_POINT":
            poly[2][-1].append([float(x) for x in t[1:]])
        elif t[0] == "END_POLYGON":
            i, pts = pool("poly", len(poly[2][0][0]))
            bounds = [len(pts)]
            for w in poly[2]:
                pts += w
                bounds.append(len(pts))
            cmds += struct.pack("<BHBB", 1, i, 3, poly[0])
            if len(poly[2]) == 1:
                cmds += struct.pack("<BHHH", 13, poly[1], *bounds)
            else:
                cmds += struct.pack(f"<BHB{len(bounds)}H", 15, poly[1], len(poly[2]), *bounds)
    geo_pool, geo_scal = b"", b""
    for kind, depth in order:
        pts = pools[kind, depth]
        spec = [(1.0, TILE[1]), (1.0, TILE[0])]
        if kind == "obj":
            spec += [(360.0, 0.0), (1000.0, 0.0)]
        else:
            spec += {2: [], 3: [(0, 0)], 4: [(1.0, TILE[1]), (1.0, TILE[0])], 5: [(0, 0), (1.0, TILE[1]), (1.0, TILE[0])]}[depth]
        data = struct.pack("<IB", len(pts), depth)
        for p in range(depth):
            sc, off = spec[p]
            data += _plane([round((v[p] - off) / sc * 65535) if sc else int(v[p]) for v in pts], enc)
        geo_pool += _atom("POOL", data)
        geo_scal += _atom("SCAL", b"".join(struct.pack("<ff", *spec[p]) for p in range(depth)))
    body = (b"XPLNEDSF" + struct.pack("<i", 1)
            + _atom("HEAD", _atom("PROP", _strings(props)))
            + _atom("DEFN", _atom("TERT", b"") + _atom("OBJT", _strings(objs)) + _atom("POLY", _strings(polys))
                    + _atom("NETW", b""))
            + _atom("GEOD", geo_pool + geo_scal) + _atom("CMDS", cmds))
    return body + hashlib.md5(body).digest()


def dsf_to_text(data):
    """Gegenstück zu DSFTool --dsf2text, auf Grundlage des eigenen Lesers."""
    from airportbuilder.dsf import item_lines
    from airportbuilder.dsfread import parse_dsf
    d = parse_dsf(data)
    out = ["I", "800 Test", "DSF2TEXT", ""] + [f"PROPERTY {k} {v}" for k, v in d.properties]
    names = {"obj": [], "poly": []}
    for it in d.items:
        if it.path not in names[it.kind]:
            names[it.kind].append(it.path)
    out += [f"OBJECT_DEF {p}" for p in names["obj"]] + [f"POLYGON_DEF {p}" for p in names["poly"]]
    filt = -1
    for it in d.items:
        if it.filter != filt:
            filt = it.filter
            out.append(f"FILTER {filt}")
        out += item_lines(it, names[it.kind].index(it.path))
    return "\n".join(out) + "\n"


def fake_dsftool(monkeypatch):
    """DSFTool durch die beiden Funktionen oben ersetzen."""
    from airportbuilder import builder, custompack

    def comp(tool, txt, out, cwd=None):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(text_to_dsf(Path(txt).read_text(encoding="utf-8")))
        return ""

    def decomp(tool, src, txt):
        return dsf_to_text(Path(src).read_bytes())

    monkeypatch.setattr(builder, "find_dsftool", lambda *a: Path("DSFTool"))
    monkeypatch.setattr(builder, "compile_dsf", comp)
    monkeypatch.setattr(custompack, "compile_dsf", comp)
    monkeypatch.setattr(custompack, "decompile_dsf", decomp)


def box_obj(w, d, h):
    """Quader als OBJ8, w = Ost-West, d = Nord-Süd."""
    c = [(x, y, z) for y in (0, h) for x, z in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]
    idx = [4, 7, 6, 4, 6, 5]
    for i in range(4):
        j = (i + 1) % 4
        idx += [i, i + 4, j + 4, i, j + 4, j]
    return ("A\n800\nOBJ\n\nTEXTURE none.png\n" + f"POINT_COUNTS 8 0 0 {len(idx)}\n"
            + "".join(f"VT {x} {y} {z} 0 1 0 0 0\n" for x, y, z in c)
            + "".join(f"IDX {i}\n" for i in idx) + f"TRIS 0 {len(idx)}\n")


HANGAR_AGP = """A
1000
AG_POINT

TEXTURE none.png
TEXTURE_SCALE 1000 1000
TEXTURE_WIDTH 100
HIDE_TILES
OBJECT hangar.obj
OBJECT tree_1.obj
TILE 0 0 1000 1000
ROTATION 1
ANCHOR_PT 500 500
OBJ_GRADED 600 500 0 0
OBJ_DELTA 500 900 0 1.5 1
"""

FLAT_FAC = """A
1000
FACADE

SHADER_WALL
TEXTURE none.png
RING 1
FLOOR eins
ROOF_HEIGHT 6
SEGMENT 0
MESH 0 0 0 4 6
VERTEX 0 0 0 1 0 0 0 0
VERTEX 0 0 -4 1 0 0 1 0
VERTEX 0 6 -4 1 0 0 1 1
VERTEX 0 6 0 1 0 0 0 1
IDX 0 1 2 0 2 3
SEGMENT 1
MESH 0 0 0 4 6
VERTEX 0 0 0 1 0 0 0 0
VERTEX 0 0 -4 1 0 0 1 0
VERTEX 0.5 6 -4 1 0 0 1 1
IDX 0 1 2
WALL 0 1000
SPELLING 0
WALL 0 1000
SPELLING 1
"""

LIB = """A
800
LIBRARY

EXPORT lib/airport/Common_Elements/Hangars/Gray.agp objects/hangar.agp
EXPORT lib/airport/buildings/utility/flat_building_01.fac facades/flat.fac
EXPORT lib/airport/buildings/office_1.obj objects/office.obj
EXPORT lib/airport/vehicles/truck_1.obj objects/truck.obj
EXPORT lib/airport/hangars/flat/parts/hangar_door_01.fac facades/flat.fac
"""

# Drei Gebäude (Halle als AGP, Facade, Objekt), dazu Lkw, Tor und Wald
DEFAULT_TEXT = """I
800
DSF2TEXT
PROPERTY sim/planet earth
PROPERTY sim/overlay 1
PROPERTY sim/filter/aptid EDYY
PROPERTY sim/filter/aptid EDXX
PROPERTY sim/west 7
PROPERTY sim/east 8
PROPERTY sim/north 51
PROPERTY sim/south 50
OBJECT_DEF lib/airport/Common_Elements/Hangars/Gray.agp
OBJECT_DEF lib/airport/buildings/office_1.obj
OBJECT_DEF lib/airport/vehicles/truck_1.obj
POLYGON_DEF lib/airport/buildings/utility/flat_building_01.fac
POLYGON_DEF lib/g8/broad_tmp_wet.for
POLYGON_DEF lib/airport/hangars/flat/parts/hangar_door_01.fac
FILTER 0
OBJECT 1 7.150000 50.870000 0
FILTER 1
OBJECT 0 7.140000 50.866000 90
OBJECT_AGL 1 7.144000 50.866000 1.500 45
OBJECT 2 7.140100 50.866000 10
OBJECT 2 7.142000 50.866000 10
BEGIN_POLYGON 0 6 3
BEGIN_WINDING
POLYGON_POINT 7.146000 50.866000 0
POLYGON_POINT 7.146400 50.866000 1
POLYGON_POINT 7.146400 50.866200 0
POLYGON_POINT 7.146000 50.866200 0
END_WINDING
END_POLYGON
BEGIN_POLYGON 2 6 2
BEGIN_WINDING
POLYGON_POINT 7.146010 50.865995
POLYGON_POINT 7.146200 50.865995
END_WINDING
END_POLYGON
BEGIN_POLYGON 1 128 2
BEGIN_WINDING
POLYGON_POINT 7.147000 50.866000
POLYGON_POINT 7.148000 50.866000
POLYGON_POINT 7.148000 50.867000
END_WINDING
BEGIN_WINDING
POLYGON_POINT 7.147500 50.866200
POLYGON_POINT 7.147800 50.866200
POLYGON_POINT 7.147800 50.866400
END_WINDING
END_POLYGON
"""


def make_xplane(tmp_path):
    root = tmp_path / "X-Plane 12"
    ga = root / "Global Scenery" / "Global Airports" / "Earth nav data"
    (ga / "+50+000").mkdir(parents=True)
    (ga / "apt.dat").write_text(APT_DAT, encoding="utf-8")
    (ga / "+50+000" / "+50+007.dsf").write_bytes(text_to_dsf(DEFAULT_TEXT))
    lib = root / "Resources" / "default scenery" / "airport"
    (lib / "objects").mkdir(parents=True)
    (lib / "facades").mkdir()
    (lib / "library.txt").write_text(LIB)
    (lib / "objects" / "hangar.agp").write_text(HANGAR_AGP)
    (lib / "objects" / "hangar.obj").write_text(box_obj(30, 20, 8))
    (lib / "objects" / "tree_1.obj").write_text(box_obj(10, 10, 12))
    (lib / "objects" / "office.obj").write_text(box_obj(20, 10, 9))
    (lib / "objects" / "truck.obj").write_text(box_obj(9, 3, 3.5))
    (lib / "facades" / "flat.fac").write_text(FLAT_FAC)
    (root / "Custom Scenery").mkdir()
    return root


def make_pack(root, name="Fremd_EDXX", version=1200):
    """Custom-Scenery-Paket mit zwei eigenen Objekten am Platz der Halle und daneben."""
    d = root / "Custom Scenery" / name
    (d / "Earth nav data" / "+50+000").mkdir(parents=True)
    (d / "objects").mkdir()
    (d / "objects" / "Halle A.obj").write_text(box_obj(30, 20, 8))
    (d / "objects" / "terminal.obj").write_text(box_obj(40, 15, 10))
    (d / "Earth nav data" / "apt.dat").write_text(APT_DAT.replace("1200 Version", f"{version} Version"), encoding="utf-8")
    (d / "Earth nav data" / "+50+000" / "+50+007.dsf").write_bytes(text_to_dsf("""PROPERTY sim/overlay 1
PROPERTY sim/west 7
PROPERTY sim/east 8
PROPERTY sim/north 51
PROPERTY sim/south 50
OBJECT_DEF objects/Halle A.obj
OBJECT_DEF objects/terminal.obj
OBJECT 0 7.140000 50.866000 0
OBJECT 1 7.144000 50.866000 0
OBJECT 1 7.900000 50.100000 0
"""))
    return d
