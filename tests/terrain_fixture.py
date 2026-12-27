"""Eine kleine Geländekachel als fertige DSF: 40 × 40 Felder um Dortmund, dazu Pools, Skalen und Befehle wie von Ortho4XP."""
import hashlib
import struct
from pathlib import Path

import numpy as np

REL = "Earth nav data/+50+000/+51+007.dsf"
WEST, SOUTH, STEP, N = 7.40, 51.50, .002, 40            # rund 140 × 220 m je Feld
SCALE = (.125, 7.375, .125, 51.5, 400.0, 0.0, 2.0, -1.0, 2.0, -1.0, 1.0, 0.0, 1.0, 0.0)


def _atom(tag: bytes, body: bytes) -> bytes:
    return tag[::-1] + struct.pack("<I", len(body) + 8) + body


def tile(height=lambda lon, lat: 100.0, raster: bool = False) -> bytes:
    """raster: Höhen stehen wie bei den eigenen Orthos im Höhenraster, die Punkte tragen -32768."""
    scale = SCALE if not raster else (*SCALE[:4], 65535.0, -32768.0, *SCALE[6:])
    side = N + 1
    lon, lat = np.meshgrid(WEST + STEP * np.arange(side), SOUTH + STEP * np.arange(side))
    high = np.array([[height(x, y) for x, y in zip(a, b)] for a, b in zip(lon, lat)])
    planes = [lon, lat, np.full_like(lon, -32768.0) if raster else high, lon * 0, lon * 0, (lon - WEST) / .1, (lat - SOUTH) / .1]
    raw = [np.rint((p - scale[2 * i + 1]) / scale[2 * i] * 65535).clip(0, 65535).astype("<u2").tobytes() for i, p in enumerate(planes)]
    pool = struct.pack("<IB", side * side, 7) + b"".join(b"\0" + r for r in raw)
    cmds = struct.pack("<BHBBBBff", 1, 0, 3, 0, 18, 1, 0.0, -1.0)
    for y in range(N):
        row = []
        for x in range(N):
            a = y * side + x
            row += [a, a + side, a + 1, a + 1, a + side, a + side + 1]          # im Uhrzeigersinn
        cmds += struct.pack(f"<BB{len(row)}H", 23, len(row), *row)
    prop = b"\0".join(x.encode() for x in ("sim/west", "7", "sim/east", "8", "sim/south", "51", "sim/north", "52", "sim/planet", "earth")) + b"\0"
    defn = b"".join(_atom(t, b) for t, b in ((b"TERT", b"terrain/x.ter\0"), (b"OBJT", b""), (b"POLY", b""), (b"NETW", b""), (b"DEMN", b"elevation\0" if raster else b"")))
    out = b"XPLNEDSF" + struct.pack("<I", 1) + _atom(b"HEAD", _atom(b"PROP", prop)) + _atom(b"DEFN", defn)
    out += _atom(b"GEOD", _atom(b"POOL", pool) + _atom(b"SCAL", struct.pack("<14f", *scale)))
    if raster:
        grid = np.array([[height(7 + x / 200, 51 + y / 200) for x in range(201)] for y in range(201)]).astype("<i2")
        out += _atom(b"DEMS", _atom(b"DEMI", struct.pack("<BBHIIff", 1, 2, 1, 201, 201, 1.0, 0.0)) + _atom(b"DEMD", grid.tobytes()))
    out += _atom(b"CMDS", cmds)
    return out + hashlib.md5(out).digest()


def ortho_pack(base: Path, name: str = "zOrtho4XP_+51+007", **kw) -> Path:
    f = base / name / REL
    f.parent.mkdir(parents=True)
    f.write_bytes(tile(**kw))
    return base / name


def way(ident: int = 7, name: str = "Kanalbrücke", at=(7.45, 51.54), length: float = .002) -> dict:
    """Brücke, wie Overpass sie mit „out geom“ liefert. Rund 140 m lang."""
    return {"type": "way", "id": ident, "tags": {"bridge": "yes", "highway": "primary", "name": name},
            "geometry": [{"lon": at[0], "lat": at[1]}, {"lon": at[0] + length, "lat": at[1]}]}
