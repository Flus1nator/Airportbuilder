"""FSX-Modelle (RIFF/MDLX) lesen, wie sie in den BGL-Dateien von FSX- und Prepar3D-Szenerien stecken.

Aufbau (alles Little Endian): Abschnitte aus vier Zeichen, u32 Länge und Daten. Unter ``MDLD`` liegen
Texturnamen (TEXT), Materialien (MATE), Indizes (INDE), Eckpunkte (VERB > VERT), Matrizen (TRAN),
Knoten (SCEN, über AMAP mit TRAN verbunden) und die Detailstufen (LODT > LODE > PART).

Das Koordinatensystem ist dasselbe wie bei MSFS (x Osten, y oben, z Norden, linkshändig). Die Teile
laufen deshalb durch dieselbe Ausgabe wie die glTF-Modelle in ``msfs.py``.
"""

from __future__ import annotations

import io
import math
import struct
from typing import Iterator

from .msfs import MeshPart, _apply, _mat_mul

OLD_FORMAT = "FS2004- und FS2002-Modelle lassen sich nicht übernehmen."
TRUNCATED = "Das Modell ist beschädigt oder unvollständig."

# Regel v' = 1 - v für die Texturkoordinate, bezogen auf ein aufrecht stehendes Bild.
# Noch nicht an einer echten FSX-Szenerie geprüft: Stehen dort alle Texturen kopf, hier umschalten.
FLIP_V = True
# FSX legt DDS-Bilder kopfstehend ab (unterste Zeile zuerst, wie bei BMP). Stehen nur DDS-Texturen
# kopf, BMP-Texturen aber richtig, hier umschalten.
DDS_UPSIDE_DOWN = True

# Schalter 1 im Material
MAT_DIFFUSE = 0x2
MAT_EMISSIVE = 0x80
MAT_ALPHA_TEST = 0x400000
# Zielfaktor beim Mischen: 1 = null, also deckend
BLEND_ZERO = 1

NODE_ANIMATED = 2                               # Art in AMAP
TRI_LIST, TRI_FAN, TRI_STRIP = 1, 2, 3          # Art in PART

_VERT = struct.Struct("<8f")
_PART = struct.Struct("<9I")
_MATE = struct.Struct("<9I16f3I2f")
_IDENT = (1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0)


def is_mdlx(blob: bytes) -> bool:
    return blob[:4] == b"RIFF" and blob[8:12] == b"MDLX"


def is_old_model(blob: bytes) -> bool:
    """Modell aus FS2004 (MDL9) oder älter."""
    return len(blob) >= 12 and blob[:4] == b"RIFF" and blob[8:11] == b"MDL" and blob[8:12] != b"MDLX"


def is_old_bgl(d: bytes) -> bool:
    """BGL im alten Aufbau (bis FS2002): Kopf mit 128 Bytes und festen Zeigern auf die Abschnitte."""
    if len(d) <= 128:
        return False
    offs = [struct.unpack_from("<I", d, p)[0] for p in (42, 46, 54, 58, 102, 114)]
    return any(offs) and all(o == 0 or 128 <= o < len(d) for o in offs)


def _chunks(d: bytes, p: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """(Name, Anfang, Ende) der Abschnitte zwischen p und end."""
    while p + 8 <= end:
        size = struct.unpack_from("<I", d, p + 4)[0]
        start = p + 8
        if start + size > end:
            raise ValueError(TRUNCATED)
        yield d[p:p + 4], start, start + size
        p = start + size


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin-1").strip()


def model_name(blob: bytes) -> str:
    """Name des Modells (MDLN), leer wenn keiner lesbar ist."""
    try:
        for tag, a, b in _chunks(blob, 12, len(blob)):
            if tag == b"MDLN":
                return _text(blob[a:b])
    except ValueError:
        pass
    return ""


class _Data:
    """Inhalt von MDLD, noch ohne Bezug der Abschnitte aufeinander."""

    def __init__(self, d: bytes, start: int, end: int) -> None:
        self.textures: list[str] = []
        self.materials: list[tuple[str | None, str | None, bool, bool]] = []
        self.index: list[int] = []
        self.buffers: list[tuple[int, int]] = []             # Bereich je VERT
        self.matrices: list[tuple[float, ...]] = []
        self.amap: list[tuple[int, int]] = []
        self.nodes: list[tuple[int, int, int]] = []          # Kind, Geschwister, Nummer in AMAP
        self.levels: dict[int, list[tuple[int, ...]]] = {}
        self.blob = d
        mats: list[tuple] = []
        for tag, a, b in _chunks(d, start, end):
            if tag == b"TEXT":
                self.textures += [_text(d[p:p + 64]) for p in range(a, b - 63, 64)]
            elif tag == b"MATE":
                mats += [_MATE.unpack_from(d, p) for p in range(a, b - 119, 120)]
            elif tag == b"INDE":
                self.index += struct.unpack_from("<%dH" % ((b - a) // 2), d, a)
            elif tag == b"VERB":
                self.buffers += [(p, q) for t, p, q in _chunks(d, a, b) if t == b"VERT"]
            elif tag == b"TRAN":
                self.matrices += [struct.unpack_from("<16f", d, p) for p in range(a, b - 63, 64)]
            elif tag == b"AMAP":
                self.amap += [struct.unpack_from("<2I", d, p) for p in range(a, b - 7, 8)]
            elif tag == b"SCEN":
                for p in range(a, b - 7, 8):
                    child, peer, off, _ = struct.unpack_from("<4h", d, p)
                    self.nodes.append((child, peer, off // 8))
            elif tag == b"LODT":
                for t, p, q in _chunks(d, a, b):
                    if t == b"LODE" and q - p >= 4:
                        self._level(p, q)
        self.materials = [self._material(m) for m in mats]
        self.parents = self._parents()

    def _level(self, a: int, b: int) -> None:
        level = struct.unpack_from("<I", self.blob, a)[0]
        for tag, p, q in _chunks(self.blob, a + 4, b):
            if tag == b"PART" and q - p >= _PART.size:
                self.levels.setdefault(level, []).append(_PART.unpack_from(self.blob, p))

    def _material(self, m: tuple) -> tuple[str | None, str | None, bool, bool]:
        """(Farbtextur, Leuchttextur, durchscheinend, deckend)"""
        flags = m[0]

        def tex(bit: int, number: int) -> str | None:
            if not flags & bit or number >= len(self.textures):
                return None
            return self.textures[number].replace("\\", "/").rsplit("/", 1)[-1] or None

        blend = m[26] > BLEND_ZERO
        return (tex(MAT_DIFFUSE, m[2]), tex(MAT_EMISSIVE, m[6]), blend,
                not blend and not flags & MAT_ALPHA_TEST)

    def _parents(self) -> list[int]:
        parents = [-1] * len(self.nodes)
        for i, (child, _, _) in enumerate(self.nodes):
            while 0 <= child < len(self.nodes) and parents[child] < 0:
                parents[child] = i
                child = self.nodes[child][1]
        return parents

    def world(self, node: int) -> tuple[list[float], list[int]]:
        """Lage eines Knotens im Modell und die bewegten Knoten auf dem Weg zur Wurzel.

        FSX rechnet mit Zeilenvektoren. Zeilenweise abgelegt ist das dieselbe Reihenfolge der
        16 Zahlen wie bei glTF (Spaltenvektoren, spaltenweise), deshalb passen dessen Helfer."""
        m, moving = list(_IDENT), []
        for _ in range(len(self.nodes) + 1):
            if node == -1:
                return m, moving
            if not 0 <= node < len(self.nodes):
                break
            entry = self.nodes[node][2]
            if entry < 0:
                break
            kind, number = self.amap[entry]
            if kind == NODE_ANIMATED:
                moving.append(node)
            if number < len(self.matrices):
                m = _mat_mul(list(self.matrices[number]), m)
            elif kind != NODE_ANIMATED:
                break
            node = self.parents[node]
        raise ValueError(TRUNCATED)      # Verweis ins Leere oder Kreis

    def corners(self, number: int, first: int, count: int, m: list[float]) -> list[tuple]:
        a, b = self.buffers[number]
        a += first * _VERT.size
        if a + count * _VERT.size > b:
            raise ValueError(TRUNCATED)
        turn = _normal_matrix(m)
        out = []
        for x, y, z, nx, ny, nz, u, v in _VERT.iter_unpack(self.blob[a:a + count * _VERT.size]):
            n = [turn[0][k] * nx + turn[1][k] * ny + turn[2][k] * nz for k in range(3)]
            ln = math.sqrt(sum(c * c for c in n)) or 1.0
            corner = (*_apply(m, (x, y, z)), u, 1.0 - v if FLIP_V else v, *(c / ln for c in n))
            if not all(map(math.isfinite, corner)):
                raise ValueError(TRUNCATED)
            out.append(corner)
        return out


def _normal_matrix(m: list[float]) -> list[list[float]]:
    """Matrix für Normalen (Kofaktoren), richtig auch bei ungleichem Maßstab und Spiegelung."""
    a, b, c = m[0:3], m[4:7], m[8:11]

    def cross(p: list[float], q: list[float]) -> list[float]:
        return [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]
    rows = [cross(b, c), cross(c, a), cross(a, b)]
    if sum(x * y for x, y in zip(a, rows[0])) < 0:
        rows = [[-x for x in r] for r in rows]
    return rows


def _triangles(kind: int, idx: list[int]) -> list[tuple[int, int, int]]:
    if kind == TRI_LIST:
        return [(idx[k], idx[k + 1], idx[k + 2]) for k in range(0, len(idx) - 2, 3)]
    if kind == TRI_FAN:
        return [(idx[0], idx[k], idx[k + 1]) for k in range(1, len(idx) - 1)]
    return [(idx[k], idx[k + 1], idx[k + 2]) if k % 2 == 0 else (idx[k + 1], idx[k], idx[k + 2])
            for k in range(len(idx) - 2)]


def parts(blob: bytes) -> tuple[list[MeshPart], list[str]]:
    """Teile der höchsten Detailstufe und Hinweise. ValueError mit Meldung, wenn nichts lesbar ist."""
    if is_old_model(blob):
        raise ValueError(OLD_FORMAT)
    if not is_mdlx(blob):
        raise ValueError("Das ist kein FSX-Modell.")
    end = 8 + struct.unpack_from("<I", blob, 4)[0]
    if end > len(blob):
        raise ValueError(TRUNCATED)
    data = next((_Data(blob, a, b) for tag, a, b in _chunks(blob, 12, end) if tag == b"MDLD"), None)
    if data is None or not data.levels:
        raise ValueError("Das Modell enthält keine sichtbaren Flächen.")

    found: dict[tuple, MeshPart] = {}
    moving: set[int] = set()
    broken = unknown = 0
    for kind, node, material, buffer, first, count, start, length, _ in data.levels[max(data.levels)]:
        if kind not in (TRI_LIST, TRI_FAN, TRI_STRIP):
            unknown += 1
            continue
        try:
            key = data.materials[material]
            m, on_way = data.world(node)
            corners = data.corners(buffer, first, count, m)
            idx = data.index[start:start + length]
            if len(idx) != length:
                raise ValueError(TRUNCATED)
            # Die Indizes eines Teils zählen ab seinem ersten Eckpunkt
            tris = [(corners[i], corners[j], corners[k]) for i, j, k in _triangles(kind, idx)
                    if i != j and j != k and i != k]
        except (ValueError, IndexError, struct.error, OverflowError):
            broken += 1
            continue
        if not tris:
            continue
        moving.update(on_way)
        tex, lit, blend, opaque = key
        found.setdefault(key, MeshPart(tex, lit, blend, [], opaque=opaque, fsx=True)).tris.extend(tris)
    if not found:
        raise ValueError(TRUNCATED if broken else "Das Modell enthält keine sichtbaren Flächen.")

    hints = []
    if moving:
        hints.append("Bewegte Teile stehen in Ruhelage: Knoten " + ", ".join(map(str, sorted(moving))) + ".")
    if broken:
        hints.append(f"Beschädigte Teile ausgelassen: {broken}.")
    if unknown:
        hints.append(f"Teile mit unbekannter Flächenart ausgelassen: {unknown}.")
    return list(found.values()), hints


# ------------------------------------------------------------------ Texturen

def _dds(width: int, height: int, fourcc: bytes, data: bytes) -> bytes:
    """DXT-Daten mit einem DDS-Kopf versehen, damit Pillow sie liest."""
    return struct.pack("<4s7I44x2I4s5I5I", b"DDS ", 124, 0x81007, height, width, len(data), 0, 0,
                       32, 4, fourcc, 0, 0, 0, 0, 0, 0x1000, 0, 0, 0, 0) + data


def _flipped_png(dds: bytes) -> bytes:
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(dds)) as im:
        out = io.BytesIO()
        ImageOps.flip(im.convert("RGBA")).save(out, "PNG", compress_level=1)
    return out.getvalue()


def upright_texture(data: bytes) -> bytes:
    """FSX-Textur als Bild, das Pillow lesen kann und das aufrecht steht.

    „Extended BMP“ ist eine BMP-Datei, deren Bilddaten mit DXT gepackt sind. Gewöhnliche BMP- und
    PNG-Dateien kommen unverändert zurück."""
    if data[:4] == b"DDS ":
        return _flipped_png(data) if DDS_UPSIDE_DOWN else data
    if data[:2] != b"BM" or data[30:34] not in (b"DXT1", b"DXT3", b"DXT5"):
        return data
    offset = struct.unpack_from("<I", data, 10)[0]
    width, height = struct.unpack_from("<2i", data, 18)
    fourcc, rows = data[30:34], abs(height)
    if not 0 < width <= 16384 or not 0 < rows <= 16384:
        raise ValueError("unbekannte Bildgröße")
    size = ((width + 3) // 4) * ((rows + 3) // 4) * (8 if fourcc == b"DXT1" else 16)
    if offset + size > len(data):
        raise ValueError("Die Datei ist unvollständig")
    dds = _dds(width, rows, fourcc, data[offset:offset + size])
    # Positive Höhe: unterste Zeile zuerst
    return _flipped_png(dds) if height > 0 else dds
