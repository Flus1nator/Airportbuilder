"""DSF-Dateien direkt lesen (ohne DSFTool): Objekte und Polygone einer Overlay-Szenerie.

Unterstützt auch 7z-komprimierte DSF, wie X-Plane sie ausliefert. Gelände, Straßen und Raster
werden übersprungen, sie spielen für Gebäude keine Rolle.
Format: https://developer.x-plane.com/article/dsf-file-format-specification/"""

from __future__ import annotations

import lzma
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .work import step

MAGIC = b"XPLNEDSF"
MAGIC_7Z = b"7z\xbc\xaf\x27\x1c"


class DsfError(ValueError):
    pass


@dataclass
class DsfItem:
    """Ein Objekt (kind "obj") oder Polygon (kind "poly": Facade, Wald, Linie …)."""
    kind: str
    path: str                             # Pfad aus der Definitionstabelle (Library oder Paket)
    lon: float = 0.0
    lat: float = 0.0
    heading: float = 0.0
    elevation: float | None = None        # nur bei eigener Höhe
    agl: bool = False                     # Höhe über Grund (sonst über Meer)
    param: int = 0                        # Polygon: bei Facades die Höhe in m
    windings: list[list[tuple[float, ...]]] = field(default_factory=list)
    filter: int = -1                      # Index in Dsf.airports, -1 = gehört zu keinem Airport


@dataclass
class Dsf:
    properties: list[tuple[str, str]] = field(default_factory=list)
    items: list[DsfItem] = field(default_factory=list)

    @property
    def airports(self) -> list[str]:
        return [v for k, v in self.properties if k == "sim/filter/aptid"]

    @property
    def overlay(self) -> bool:
        return any(k == "sim/overlay" and v.strip() == "1" for k, v in self.properties)


# ------------------------------------------------------------------ 7z (nur was für DSF nötig ist)

class _Bytes:
    def __init__(self, data: bytes) -> None:
        self.d, self.p = data, 0

    def byte(self) -> int:
        self.p += 1
        return self.d[self.p - 1]

    def take(self, n: int) -> bytes:
        if n < 0 or self.p + n > len(self.d):
            raise DsfError("7z-Datei ist unvollständig")
        self.p += n
        return self.d[self.p - n:self.p]

    def num(self) -> int:
        first, mask, value = self.byte(), 0x80, 0
        for i in range(8):
            if not first & mask:
                return value | ((first & (mask - 1)) << (8 * i))
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def bits(self, n: int) -> list[bool]:
        raw = self.take((n + 7) // 8)
        return [bool(raw[i // 8] & (0x80 >> (i % 8))) for i in range(n)]


def _7z_streams(b: _Bytes) -> dict:
    """StreamsInfo: Lage der gepackten Daten und Kompressionsparameter des ersten Ordners."""
    r: dict = {"pos": 0, "packed": [], "coders": [], "sizes": []}
    while True:
        t = b.byte()
        if t == 0x00:
            return r
        if t == 0x06:                                   # PackInfo
            r["pos"], n = b.num(), b.num()
            while (s := b.byte()) != 0x00:
                if s == 0x09:
                    r["packed"] = [b.num() for _ in range(n)]
                elif s == 0x0A:
                    _7z_digests(b, n)
        elif t == 0x07:                                 # UnpackInfo
            if b.byte() != 0x0B or b.num() != 1 or b.byte() != 0:
                raise DsfError("7z-Datei mit mehreren Blöcken wird nicht unterstützt")
            outs = 0
            for _ in range(b.num()):
                flag = b.byte()
                cid = b.take(flag & 0x0F)
                if flag & 0x10:
                    b.num()
                    b.num()
                props = b.take(b.num()) if flag & 0x20 else b""
                r["coders"].append((cid, props))
                outs += 1
            if outs != 1:
                raise DsfError("7z-Datei mit Filterkette wird nicht unterstützt")
            while (s := b.byte()) != 0x00:
                if s == 0x0C:
                    r["sizes"] = [b.num() for _ in range(outs)]
                elif s == 0x0A:
                    _7z_digests(b, 1)
        elif t == 0x08:                                 # SubStreamsInfo: eine DSF, Rest egal
            return r
        else:
            raise DsfError("7z-Kopf nicht lesbar")


def _7z_digests(b: _Bytes, n: int) -> None:
    known = [True] * n if b.byte() else b.bits(n)
    b.take(4 * sum(known))


def _7z_unpack(data: bytes, info: dict) -> bytes:
    if not info["coders"] or not info["packed"] or not info["sizes"]:
        raise DsfError("7z-Datei ohne Daten")
    cid, props = info["coders"][0]
    start = 32 + info["pos"]
    raw = data[start:start + info["packed"][0]]
    size = info["sizes"][0]
    if cid == b"\x00":
        return raw[:size]
    if cid == b"\x03\x01\x01" and len(props) >= 5:
        d = props[0]
        filt = {"id": lzma.FILTER_LZMA1, "lc": d % 9, "lp": d // 9 % 5, "pb": d // 45,
                "dict_size": max(4096, struct.unpack("<I", props[1:5])[0])}
    elif cid == b"\x21" and props:
        d = props[0]
        filt = {"id": lzma.FILTER_LZMA2,
                "dict_size": 0xFFFFFFFF if d >= 40 else (2 | (d & 1)) << (d // 2 + 11)}
    else:
        raise DsfError("7z-Verfahren wird nicht unterstützt")
    try:
        out = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filt]).decompress(raw, size)
    except lzma.LZMAError as ex:
        raise DsfError(f"7z-Daten beschädigt: {ex}") from ex
    if len(out) != size:
        raise DsfError("7z-Daten unvollständig")
    return out


def unpack_7z(data: bytes) -> bytes:
    """Die (einzige) Datei eines 7z-Archivs entpacken."""
    off, size = struct.unpack("<QQ", data[12:28])
    head = data[32 + off:32 + off + size]
    while head[:1] == b"\x17":                          # gepackter Kopf
        b = _Bytes(head)
        b.byte()
        head = _7z_unpack(data, _7z_streams(b))
    b = _Bytes(head)
    if b.byte() != 0x01:
        raise DsfError("7z-Kopf nicht lesbar")
    t = b.byte()
    if t == 0x02:                                       # ArchiveProperties
        while b.byte() != 0:
            b.take(b.num())
        t = b.byte()
    if t != 0x04:
        raise DsfError("7z-Datei ohne Daten")
    return _7z_unpack(data, _7z_streams(b))


def dsf_bytes(path: Path) -> bytes:
    """Inhalt einer DSF, bei Bedarf entpackt."""
    data = Path(path).read_bytes()
    if data[:6] == MAGIC_7Z:
        try:
            data = unpack_7z(data)
        except (IndexError, struct.error) as ex:
            raise DsfError("7z-Kopf nicht lesbar") from ex
    if data[:8] != MAGIC:
        raise DsfError(f"{Path(path).name} ist keine DSF-Datei")
    return data


# ------------------------------------------------------------------ DSF

def _atoms(data: bytes, start: int, end: int):
    p = start
    while p + 8 <= end:
        size = struct.unpack_from("<I", data, p + 4)[0]
        if size < 8 or p + size > end:
            raise DsfError("DSF-Datei ist beschädigt")
        yield data[p:p + 4][::-1].decode("ascii", "replace"), p + 8, p + size
        p += size


def _strings(data: bytes) -> list[str]:
    parts = data.split(b"\0")
    return [s.decode("utf-8", "replace") for s in (parts[:-1] if parts[-1:] == [b""] else parts)]


def _pool(data: bytes) -> tuple[int, list[list[int]]]:
    """Punktepool: (Anzahl, je Ebene die 16-Bit-Rohwerte)."""
    count, planes = struct.unpack_from("<IB", data)
    p, out = 5, []
    for _ in range(planes):
        enc = data[p]
        p += 1
        if enc & 2:                                     # Lauflängen
            vals: list[int] = []
            while len(vals) < count:
                run = data[p]
                n = run & 0x7F
                if n == 0:
                    raise DsfError("DSF-Punktepool ist beschädigt")
                if run & 0x80:
                    vals += [struct.unpack_from("<H", data, p + 1)[0]] * n
                    p += 3
                else:
                    vals += struct.unpack_from(f"<{n}H", data, p + 1)
                    p += 1 + 2 * n
        else:
            vals = list(struct.unpack_from(f"<{count}H", data, p))
            p += 2 * count
        if enc & 1:                                     # Differenzen
            acc = 0
            for i, v in enumerate(vals):
                acc = (acc + v) & 0xFFFF
                vals[i] = acc
        out.append(vals)
    return count, out


def parse_dsf(data: bytes) -> Dsf:
    try:
        return _parse(data)
    except (struct.error, IndexError) as ex:
        raise DsfError("DSF-Datei ist beschädigt") from ex


def _parse(data: bytes) -> Dsf:
    dsf = Dsf()
    objs: list[str] = []
    polys: list[str] = []
    raw_pools: list[tuple[int, list[list[int]]]] = []
    scales: list[list[tuple[float, float]]] = []
    cmds = b""
    for name, a, e in _atoms(data, 12, len(data) - 16):
        if name == "CMDS":
            cmds = data[a:e]
        if name not in ("HEAD", "DEFN", "GEOD"):
            continue
        for sub, sa, se in _atoms(data, a, e):
            if sub == "PROP":
                s = _strings(data[sa:se])
                dsf.properties = list(zip(s[::2], s[1::2]))
            elif sub == "OBJT":
                objs = _strings(data[sa:se])
            elif sub == "POLY":
                polys = _strings(data[sa:se])
            elif sub == "POOL":
                raw_pools.append(_pool(data[sa:se]))
            elif sub == "SCAL":
                f = struct.unpack(f"<{(se - sa) // 4}f", data[sa:se])
                scales.append(list(zip(f[::2], f[1::2])))

    cache: dict[int, list[tuple[float, ...]]] = {}

    def points(i: int) -> list[tuple[float, ...]]:
        if i not in cache:
            planes = []
            for vals, (scale, off) in zip(raw_pools[i][1], scales[i]):
                planes.append([v * scale / 65535.0 + off for v in vals] if scale else [float(v) for v in vals])
            cache[i] = list(zip(*planes))
        return cache[i]

    u8, u16, u32 = struct.Struct("<B"), struct.Struct("<H"), struct.Struct("<I")
    p, end = 0, len(cmds)
    pool, definition, filt, agl = 0, 0, -1, False

    def add_objects(idx) -> None:
        pts = points(pool)
        for i in idx:
            v = pts[i]
            dsf.items.append(DsfItem("obj", objs[definition], v[0], v[1], v[2] if len(v) > 2 else 0.0,
                                     v[3] if len(v) > 3 else None, agl and len(v) > 3, filter=filt))

    def add_polygon(param: int, windings) -> None:
        pts = points(pool)
        w = [[pts[i] for i in idx] for idx in windings]
        if w and w[0]:
            dsf.items.append(DsfItem("poly", polys[definition], w[0][0][0], w[0][0][1], param=param,
                                     windings=w, filter=filt))

    turn = 0
    while p < end:
        turn += 1
        if not turn & 0x7FF:
            step()                                  # große Kacheln brauchen Sekunden: hier lässt sich abbrechen
        c = cmds[p]
        p += 1
        if c == 1:
            pool = u16.unpack_from(cmds, p)[0]
            p += 2
        elif c == 2:
            p += 4
        elif c == 3:
            definition = cmds[p]
            p += 1
        elif c == 4:
            definition = u16.unpack_from(cmds, p)[0]
            p += 2
        elif c == 5:
            definition = u32.unpack_from(cmds, p)[0]
            p += 4
        elif c == 6:
            p += 1
        elif c == 7:
            add_objects([u16.unpack_from(cmds, p)[0]])
            p += 2
        elif c == 8:
            first, last = struct.unpack_from("<HH", cmds, p)
            add_objects(range(first, last))
            p += 4
        elif c == 9:
            p += 1 + 2 * cmds[p]
        elif c == 10:
            p += 4
        elif c == 11:
            p += 1 + 4 * cmds[p]
        elif c == 12:
            param, n = struct.unpack_from("<HB", cmds, p)
            add_polygon(param, [struct.unpack_from(f"<{n}H", cmds, p + 3)])
            p += 3 + 2 * n
        elif c == 13:
            param, first, last = struct.unpack_from("<HHH", cmds, p)
            add_polygon(param, [range(first, last)])
            p += 6
        elif c == 14:
            param, n = struct.unpack_from("<HB", cmds, p)
            p += 3
            wind = []
            for _ in range(n):
                k = cmds[p]
                wind.append(struct.unpack_from(f"<{k}H", cmds, p + 1))
                p += 1 + 2 * k
            add_polygon(param, wind)
        elif c == 15:
            param, n = struct.unpack_from("<HB", cmds, p)
            b = struct.unpack_from(f"<{n + 1}H", cmds, p + 3)
            add_polygon(param, [range(x, y) for x, y in zip(b, b[1:])])
            p += 5 + 2 * n
        elif c == 16:
            pass
        elif c == 17:
            p += 1
        elif c == 18:
            p += 9
        elif c in (23, 26, 29):
            p += 1 + 2 * cmds[p]
        elif c in (24, 27, 30):
            p += 1 + 4 * cmds[p]
        elif c in (25, 28, 31):
            p += 4
        elif c in (32, 33, 34):
            st = {32: u8, 33: u16, 34: u32}[c]
            n = st.unpack_from(cmds, p)[0]
            p += st.size
            if n == 6:
                kind, value = struct.unpack_from("<Hi", cmds, p)
                if kind == 1:
                    filt = value
                elif kind == 2:
                    agl = bool(value)
            p += n
        else:
            raise DsfError(f"Unbekannter DSF-Befehl {c}")
    return dsf


def read_dsf(path: Path) -> Dsf:
    return parse_dsf(dsf_bytes(path))
