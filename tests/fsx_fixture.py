"""Künstliche FSX-Modelle, -Texturen und -Pakete, Byte für Byte selbst erzeugt."""

import struct
import uuid
from pathlib import Path

from .msfs_fixture import LIB_GUID, _placement

FSX_GUID = uuid.UUID("aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb")
IDENT = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
# Elternknoten: Vierteldrehung um die Hochachse, dann 100 m nach Osten und 50 m nach Norden
PARENT = (0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 100, 0, 50, 1)
CHILD = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10, 2, 0, 1)

RED, BLUE = 0xF800, 0x001F


def chunk(tag: bytes, data: bytes) -> bytes:
    return tag + struct.pack("<I", len(data)) + data


def material(diffuse=None, emissive=None, blend=False, alpha_test=False) -> bytes:
    flags = (0x2 if diffuse is not None else 0) | (0x80 if emissive is not None else 0)
    flags |= 0x400000 if alpha_test else 0
    rec = struct.pack("<9I", flags, 0, diffuse or 0, 0, 0, 0, emissive or 0, 0, 0)
    rec += struct.pack("<16f", *[1.0] * 16)
    rec += struct.pack("<3I", 5 if blend else 2, 6 if blend else 1, 5) + struct.pack("<2f", 128.0, 1.0)
    assert len(rec) == 120
    return rec


def box() -> tuple[list[tuple], list[int]]:
    """Quader x 0..4, y 0..3, z 0..2. Normale (1, 0, 0), Texturkoordinate (0,5 | 0,25)."""
    verts = [(x, y, z, 1, 0, 0, 0.5, 0.25) for x in (0, 4) for y in (0, 3) for z in (0, 2)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return verts, [i for a, b, c, d in quads for i in (a, b, c, a, c, d)]


def part(material=0, node=0, kind=1, buffer=0, first=0, count=8, start=0, length=36) -> bytes:
    return struct.pack("<9I", kind, node, material, buffer, first, count, start, length, 0)


def mdlx(textures=("halle.bmp",), materials=None, matrices=(IDENT,), amap=((1, 0),),
         nodes=((-1, -1, 0),), levels=None, mesh=None, name="Halle", kind=b"MDLX") -> bytes:
    """levels: {Stufe: [part(), ...]}, nodes: (Kind, Geschwister, Nummer in AMAP)"""
    verts, idx = mesh or box()
    levels = levels or {100: [part()]}
    materials = materials or [material(diffuse=0)]
    lods = b"".join(chunk(b"LODE", struct.pack("<I", n) + b"".join(chunk(b"PART", p) for p in ps))
                    for n, ps in levels.items())
    data = b"".join([
        chunk(b"TEXT", b"".join(t.encode("latin-1").ljust(64, b"\0") for t in textures)),
        chunk(b"MATE", b"".join(materials)),
        chunk(b"INDE", struct.pack("<%dH" % len(idx), *idx)),
        chunk(b"VERB", chunk(b"VERT", b"".join(struct.pack("<8f", *v) for v in verts))),
        chunk(b"TRAN", b"".join(struct.pack("<16f", *m) for m in matrices)),
        chunk(b"AMAP", b"".join(struct.pack("<2I", *a) for a in amap)),
        chunk(b"SCEN", b"".join(struct.pack("<4h", c, s, 8 * a, 0) for c, s, a in nodes)),
        chunk(b"LODT", lods)])
    body = kind + chunk(b"MDLN", name.encode() + b"\0") + chunk(b"MDLD", data)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _block(color: int) -> bytes:
    return struct.pack("<HHI", color, 0, 0)          # DXT1, 4 x 4 Bildpunkte in einer Farbe


def extended_bmp(first=RED, second=BLUE) -> bytes:
    """4 x 8 Bildpunkte, DXT1 in einer BMP-Hülle; der erste Block liegt unten."""
    data = _block(first) + _block(second)
    head = struct.pack("<IiiHH4sIiiII", 40, 4, 8, 1, 16, b"DXT1", len(data), 0, 0, 0, 0)
    extra = b"FS70" + struct.pack("<4I", 20, 0, 0, 0)
    offset = 14 + len(head) + len(extra)
    return b"BM" + struct.pack("<IHHI", offset + len(data), 0, 0, offset) + head + extra + data


def dds(first=RED, second=BLUE) -> bytes:
    """4 x 8 Bildpunkte, DXT1; der erste Block ist die erste gespeicherte Zeile."""
    head = struct.pack("<7I", 124, 0x81007, 8, 4, 16, 0, 0) + bytes(44)
    head += struct.pack("<2I4s5I", 32, 4, b"DXT1", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    assert len(head) == 124
    return b"DDS " + head + _block(first) + _block(second)


def bgl(models: dict, placements: list[bytes]) -> bytes:
    """Abschnitt 0x2B mit den Modellen, danach 0x25 mit den Platzierungen."""
    table, blobs = b"", b""
    for guid, blob in models.items():
        table += guid.bytes_le + struct.pack("<II", 24 * len(models) + len(blobs), len(blob))
        blobs += blob
    first, second = table + blobs, b"".join(placements)
    header = bytearray(0x38)
    struct.pack_into("<I", header, 0, 0x19920201)
    struct.pack_into("<H", header, 4, 0x38)
    struct.pack_into("<I", header, 0x14, 2)
    sub = 0x38 + 40
    data = sub + 32
    return (bytes(header) + struct.pack("<5I", 0x2B, 0, 1, sub, 16) + struct.pack("<5I", 0x25, 0, 1, sub + 16, 16)
            + struct.pack("<4I", 0, len(models), data, len(first))
            + struct.pack("<4I", 0, len(placements), data + len(first), len(second)) + first + second)


def make_fsx_package(root: Path, lat: float, lon: float, model: bytes | None = None, hdg: float = 90.0,
                     scale: float = 2.0, textures: dict[str, bytes] | None = None) -> Path:
    """FSX-Ordner mit einem Modell, einer eigenen und zwei fremden Platzierungen."""
    pkg = root / "fsxplatz"
    (pkg / "scenery").mkdir(parents=True)
    (pkg / "texture").mkdir()
    places = [_placement(FSX_GUID, lat, lon, hdg, scale), _placement(LIB_GUID, lat, lon + 0.001, 0, 1.0),
              _placement(LIB_GUID, lat, lon + 0.002, 0, 1.0)]
    (pkg / "scenery" / "platz.bgl").write_bytes(bgl({FSX_GUID: model or mdlx()}, places))
    for name, data in (textures if textures is not None else {"halle.bmp": extended_bmp()}).items():
        (pkg / "texture" / name).write_bytes(data)
    return pkg
