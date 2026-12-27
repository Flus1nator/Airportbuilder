"""Geländehöhen einer fertigen DSF lesen und gezielt ändern, ohne DSFTool und ohne den Rest der Datei anzufassen.

Geändert werden Höhen von Netzpunkten. Wo das Netz zu grob ist, teilt `refine` die Dreiecke, ohne Lücken zu lassen. Kacheln anderer Programme haben feste Höhen, die eigenen Orthos nehmen sie
aus dem Höhenraster der Datei (Kennwert -32768)."""

from __future__ import annotations

import hashlib
import struct

import numpy as np

from .dsfread import DsfError, _atoms, _pool, _strings
from .work import step

RASTER = -32768.0
_SKIP = {1: 2, 2: 4, 3: 1, 4: 2, 5: 4, 6: 1, 7: 2, 8: 4, 10: 4, 13: 6, 16: 0, 17: 1, 18: 9, 25: 4, 28: 4, 31: 4}
Box = tuple[float, float, float, float]             # Süd, West, Nord, Ost


def _primitives(cmds: bytes) -> list[tuple[int, int, int, np.ndarray]]:
    """Alle Geländebefehle: (Anfang, Ende, Art 0 Dreiecke / 1 Streifen / 2 Fächer, Punkte als [[Pool, Nummer]])."""
    out, pool, p, end, turn = [], 0, 0, len(cmds), 0
    u16 = struct.Struct("<H")

    def own(idx: np.ndarray) -> np.ndarray:
        return np.stack([np.full(len(idx), pool), idx], 1)
    while p < end:
        turn += 1
        if not turn & 0x3FFF:
            step("Gelände")
        a, c = p, cmds[p]
        p += 1
        if c == 1:
            pool = u16.unpack_from(cmds, p)[0]
        if c in _SKIP:
            if c in (25, 28, 31):
                first, last = struct.unpack_from("<2H", cmds, p)
                out.append((a, p + 4, (c - 25) // 3, own(np.arange(first, last))))
            p += _SKIP[c]
        elif c in (23, 26, 29):
            n = cmds[p]
            out.append((a, p + 1 + 2 * n, (c - 23) // 3, own(np.frombuffer(cmds, "<u2", n, p + 1).astype(int))))
            p += 1 + 2 * n
        elif c in (24, 27, 30):
            n = cmds[p]
            out.append((a, p + 1 + 4 * n, (c - 24) // 3, np.frombuffer(cmds, "<u2", 2 * n, p + 1).astype(int).reshape(-1, 2)))
            p += 1 + 4 * n
        elif c == 9:
            p += 1 + 2 * cmds[p]
        elif c == 11:
            p += 1 + 4 * cmds[p]
        elif c == 12:
            p += 3 + 2 * cmds[p + 2]
        elif c == 14:
            n = cmds[p + 2]
            p += 3
            for _ in range(n):
                p += 1 + 2 * cmds[p]
        elif c == 15:
            p += 5 + 2 * cmds[p + 2]
        elif c in (32, 33, 34):
            size = {32: 1, 33: 2, 34: 4}[c]
            p += size + int.from_bytes(cmds[p:p + size], "little")
        else:
            raise DsfError(f"Unbekannter DSF-Befehl {c}")
    return out


def primitives(data: bytes) -> list[tuple[int, int, int, np.ndarray]]:
    return next((_primitives(data[a:z]) for name, a, z in _atoms(data, 12, len(data) - 16) if name == "CMDS"), [])


def _triangles(kind: int, n: int) -> list[tuple[int, int, int]]:
    if kind == 0:
        return [(i, i + 1, i + 2) for i in range(0, n - 2, 3)]
    if kind == 1:
        return [(i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2) for i in range(n - 2)]
    return [(0, i, i + 1) for i in range(1, n - 1)]


class Terrain:
    """Netzpunkte einer Kachel in einem Ausschnitt: lon, lat, height (Meter) als Felder gleicher Länge."""

    def __init__(self, data: bytes, box: Box, parsed: list | None = None) -> None:
        """parsed: `_primitives` derselben Datei, damit sie nicht für jede Brücke neu gelesen werden."""
        self.data, s, w, n, e = data, *box
        pools: list[tuple[int, int]] = []
        scales: list[tuple[float, ...]] = []
        cmds, self.raster, names = b"", None, []
        rasters: list[tuple[tuple, bytes]] = []
        for name, a, z in _atoms(data, 12, len(data) - 16):
            if name == "CMDS":
                cmds = data[a:z]
            if name not in ("DEFN", "GEOD", "DEMS"):
                continue
            for sub, sa, sz in _atoms(data, a, z):
                if sub == "DEMN":
                    names = _strings(data[sa:sz])
                elif sub == "POOL":
                    pools.append((sa, sz))
                elif sub == "SCAL":
                    scales.append(struct.unpack(f"<{(sz - sa) // 4}f", data[sa:sz]))
                elif sub == "DEMI":
                    rasters.append((struct.unpack("<BBHIIff", data[sa:sa + 20]), b""))
                elif sub == "DEMD":
                    rasters[-1] = (rasters[-1][0], data[sa:sz])
        for title, (info, raw) in zip(names, rasters):
            if title == "elevation":
                self.raster = _raster(info, raw)
        self.cmds = cmds
        self.prims = _primitives(cmds) if parsed is None else parsed
        self.commands: dict[int, bytes] = {}                # Anfang eines Geländebefehls -> neue Befehle
        self.fresh: list[np.ndarray] = []                   # neue Netzpunkte, Werte aller Ebenen
        used = {int(i) for *_, v in self.prims for i in ((v[0, 0], v[-1, 0]) if len(v) and v[0, 0] == v[-1, 0] and (v[:, 0] == v[0, 0]).all() else set(v[:, 0].tolist()))}
        self.planes: dict[int, list[np.ndarray]] = {}
        self.scales, self.spans = scales, pools
        where, lon, lat, high = [], [], [], []
        for i in sorted(used):
            sc = scales[i]
            if len(sc) < 6 or sc[1] > e or sc[1] + sc[0] < w or sc[3] > n or sc[3] + sc[2] < s:
                continue
            x, y, h = (self._plane(i, k) for k in range(3))
            hit = np.nonzero((x >= w) & (x <= e) & (y >= s) & (y <= n))[0]
            if len(hit):
                where += [(i, int(k)) for k in hit]
                lon.append(x[hit]), lat.append(y[hit]), high.append(h[hit])
        self.where = where
        self.lon, self.lat, self.stored = (np.concatenate(v) if v else np.zeros(0) for v in (lon, lat, high))
        self.height = self.stored.copy()
        auto = self.stored < RASTER + 1
        if auto.any():
            if self.raster is None:
                raise DsfError("Die Kachel nennt keine Geländehöhen.")
            self.height[auto] = self._from_raster(self.lon[auto], self.lat[auto])

    def _load(self, i: int) -> list[np.ndarray]:
        if i not in self.planes:
            _, planes = _pool(self.data[self.spans[i][0]:self.spans[i][1]])
            self.planes[i] = [np.array(x, np.uint16) for x in planes]
        return self.planes[i]

    def _plane(self, i: int, k: int) -> np.ndarray:
        raw, size, off = self._load(i)[k], float(self.scales[i][2 * k]), float(self.scales[i][2 * k + 1])
        return raw * (size / 65535.0) + off if size else raw.astype(float)

    def _from_raster(self, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        grid = self.raster
        rows, cols = grid.shape
        y, x = (lat - np.floor(lat)) * (rows - 1), (lon - np.floor(lon)) * (cols - 1)
        y0, x0 = np.clip(y.astype(int), 0, rows - 2), np.clip(x.astype(int), 0, cols - 2)
        fy, fx = y - y0, x - x0
        return ((grid[y0, x0] * (1 - fx) + grid[y0, x0 + 1] * fx) * (1 - fy) + (grid[y0 + 1, x0] * (1 - fx) + grid[y0 + 1, x0 + 1] * fx) * fy)

    def at(self, lon: float, lat: float) -> float | None:
        """Geländehöhe an einer Stelle: aus dem Raster oder gemittelt aus den vier nächsten Netzpunkten."""
        if not len(self.lon):
            return None
        kx = 111320 * np.cos(np.radians(lat))
        d = np.hypot((self.lon - lon) * kx, (self.lat - lat) * 111320)
        near = np.argsort(d)[:4]
        if d[near[0]] > 2000:
            return None
        weight = 1 / np.maximum(d[near], 1)
        return float((self.height[near] * weight).sum() / weight.sum())

    def refine(self, lines: list[tuple[tuple[float, float], tuple[float, float]]], side: float, size: float) -> None:
        """Teilt Dreiecke, bis neben jeder Strecke (bis `side` Meter) keine Kante länger als `size` Meter ist. Geteilt wird immer
        die längste Kante und beide Dreiecke daran, so bleibt das Netz geschlossen."""
        if not len(self.lon) or not lines:
            return
        lon0, lat0 = lines[0][0]
        kx, ky = 111320 * float(np.cos(np.radians(lat0))), 111320.0
        segs = [(((a[0] - lon0) * kx, (a[1] - lat0) * ky), ((b[0] - lon0) * kx, (b[1] - lat0) * ky)) for a, b in lines]
        pad = side + 1200
        xs, ys = [p[0] for g in segs for p in g], [p[1] for g in segs for p in g]
        west, east, south, north = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
        points: dict[tuple[int, int], tuple] = {}           # (Pool, Nummer) -> (x, y, Werte aller Ebenen)

        def point(key: tuple[int, int]) -> tuple:
            if key not in points:
                i, k = key
                sc = self.scales[i]
                v = np.array([p[k] * sc[2 * n] / 65535.0 + sc[2 * n + 1] if sc[2 * n] else float(p[k]) for n, p in enumerate(self._load(i))])
                if v[2] < RASTER + 1:
                    v[2] = self._from_raster(v[:1], v[1:2])[0]
                x, y = (v[0] - lon0) * kx, (v[1] - lat0) * ky
                points[key] = (x, y, v, (round(x * 10), round(y * 10)))
            return points[key]

        def far(i: int) -> bool:
            w, dw, s, ds = self.scales[i][1], self.scales[i][0], self.scales[i][3], self.scales[i][2]
            return (w - lon0) * kx > east or (w + dw - lon0) * kx < west or (s - lat0) * ky > north or (s + ds - lat0) * ky < south
        away = {i for i in range(len(self.scales)) if len(self.scales[i]) < 6 or far(i)}
        work: dict[int, list] = {}
        local: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        for a, _, kind, v in self.prims:
            mine = set(v[:, 0].tolist())
            if mine <= away:
                continue
            for i in mine - local.keys():
                local[i] = (self._plane(i, 0) - lon0) * kx, (self._plane(i, 1) - lat0) * ky
            x = np.array([local[i][0][k] for i, k in v.tolist()])
            y = np.array([local[i][1][k] for i, k in v.tolist()])
            if not len(x) or x.min() > east or x.max() < west or y.min() > north or y.max() < south:
                continue
            keys = [tuple(t) for t in v.tolist()]
            work[a] = [(keys[p], keys[q], keys[r]) for p, q, r in _triangles(kind, len(keys))]

        def edge(p, q) -> tuple:
            a, b = point(p)[3], point(q)[3]         # auf 10 cm, Nachbarpools runden verschieden
            return (a, b) if a <= b else (b, a)

        def length(p, q) -> float:
            a, b = point(p), point(q)
            return float(np.hypot(a[0] - b[0], a[1] - b[1]))

        def close(p, q) -> bool:
            a, b = point(p), point(q)
            f = np.linspace(0, 1, max(3, int(length(p, q) / 10) + 2))
            x, y = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
            for (sx, sy), (ex, ey) in segs:
                dx, dy = ex - sx, ey - sy
                t = np.clip(((x - sx) * dx + (y - sy) * dy) / max(dx * dx + dy * dy, .01), 0, 1)
                if np.hypot(x - sx - t * dx, y - sy - t * dy).min() <= side:
                    return True
            return False
        made: dict[tuple, tuple[int, int]] = {}
        changed: set[int] = set()

        def middle(p, q) -> tuple[int, int]:
            pair = (p, q) if p <= q else (q, p)
            if pair not in made:
                a, b = point(p), point(q)
                key = made[pair] = (-1, len(self.fresh))
                self.fresh.append((a[2] + b[2]) / 2 if len(a[2]) == len(b[2]) else a[2])
                x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                points[key] = (x, y, self.fresh[-1], (round(x * 10), round(y * 10)))
            return made[pair]

        def split(t: tuple, marks: set) -> list[tuple]:
            cut = [(length(t[i], t[(i + 1) % 3]), i) for i in range(3) if edge(t[i], t[(i + 1) % 3]) in marks]
            if not cut:
                return [t]
            i = max(cut)[1]
            a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
            m = middle(a, b)
            return split((a, m, c), marks) + split((m, b, c), marks)
        near: dict[tuple, bool] = {}
        for _ in range(16):
            step("Gelände")
            count: dict[tuple, int] = {}
            rows = []                                       # je Dreieck: Kanten, die längste zuerst
            for tris in work.values():
                for t in tris:
                    es = sorted(((length(t[i], t[(i + 1) % 3]), edge(t[i], t[(i + 1) % 3]), t[i], t[(i + 1) % 3]) for i in range(3)), key=lambda r: (-r[0], r[1]))
                    rows.append(es)
                    for e in es:
                        count[e[1]] = count.get(e[1], 0) + 1
            marks: set = set()
            for es in rows:
                for size_m, e, p, q in es:
                    if size_m > size and count[e] > 1 and e not in marks:
                        if e not in near:
                            near[e] = close(p, q)
                        if near[e]:
                            marks.add(e)
            grew = True
            while grew:                                     # Rand der Kachel (nur ein Dreieck) bleibt ungeteilt
                grew = False
                for es in rows:
                    if es[0][1] not in marks and count[es[0][1]] > 1 and any(e[1] in marks for e in es[1:]):
                        marks.add(es[0][1])
                        grew = True
            if not marks:
                break
            for a, tris in work.items():
                new = [n for t in tris for n in split(t, marks)]
                if len(new) != len(tris):
                    work[a] = new
                    changed.add(a)
            if len(self.fresh) > 60000:
                raise ValueError("Der Bereich ist zu groß. Bitte weniger Brücken auf einmal anpassen.")
        self._fresh_commands({a: work[a] for a in changed})
        if self.fresh:
            v = [f[:3] for f in self.fresh]
            self.where += [(-1, k) for k in range(len(v))]
            lon, lat, high = (np.array([p[n] for p in v]) for n in range(3))
            self.lon, self.lat = np.concatenate([self.lon, lon]), np.concatenate([self.lat, lat])
            self.stored, self.height = np.concatenate([self.stored, high]), np.concatenate([self.height, high])

    def _fresh_commands(self, work: dict[int, list]) -> None:
        """Neue Punkte bekommen je Zahl der Ebenen einen eigenen Pool hinter den vorhandenen."""
        sizes = sorted({len(v) for v in self.fresh})
        pool_of, place = {n: len(self.spans) + i for i, n in enumerate(sizes)}, {}
        seen: dict[int, int] = {}
        for k, v in enumerate(self.fresh):
            place[k] = (pool_of[len(v)], seen.get(len(v), 0))
            seen[len(v)] = seen.get(len(v), 0) + 1
        if any(n > 65535 for n in seen.values()):
            raise ValueError("Der Bereich ist zu groß. Bitte weniger Brücken auf einmal anpassen.")
        for a, tris in work.items():
            out = b""
            for i in range(0, len(tris), 85):
                flat = [n for t in tris[i:i + 85] for key in t for n in (place[key[1]] if key[0] < 0 else key)]
                out += struct.pack(f"<BB{len(flat)}H", 24, len(flat) // 2, *flat)
            self.commands[a] = out

    def _fresh_pools(self, heights: dict[int, float]) -> tuple[bytes, bytes]:
        pools = scales = b""
        rows = [v.copy() for v in self.fresh]
        for k, h in heights.items():
            rows[k][2] = h
        for n in sorted({len(v) for v in rows}):
            table = np.array([v for v in rows if len(v) == n])
            low = np.floor(table.min(0) * 8) / 8            # in float32 genau darstellbar
            size = np.maximum(np.ceil((table.max(0) - low) * 8) / 8, .125)
            raw = np.clip(np.rint((table - low) / size * 65535), 0, 65535).astype("<u2")
            body = struct.pack("<IB", len(table), n) + b"".join(b"\0" + raw[:, i].tobytes() for i in range(n))
            pools += b"LOOP" + struct.pack("<I", len(body) + 8) + body
            scales += b"LACS" + struct.pack(f"<I{2 * n}f", 8 + 8 * n, *(x for i in range(n) for x in (size[i], low[i])))
        return pools, scales

    def write(self, new: dict[int, float]) -> bytes:
        """Datei mit neuen Höhen {Nummer des Netzpunkts: Meter}. Alles andere bleibt Byte für Byte."""
        blocks: dict[int, bytes] = {}
        per_pool: dict[int, dict[int, float]] = {}
        for n, h in new.items():
            pool, k = self.where[n]
            per_pool.setdefault(pool, {})[k] = h
        extra = self._fresh_pools(per_pool.pop(-1, {})) if self.fresh else (b"", b"")
        for i, points in per_pool.items():
            scale, off = self.scales[i][4], self.scales[i][5]
            planes = [p.copy() for p in self._load(i)]
            for k, h in points.items():
                v = round((h - off) * 65535.0 / scale) if scale else round(h)
                if not 0 <= v <= 65535:
                    raise ValueError(f"Die Höhe {h:.0f} m liegt außerhalb dessen, was die Kachel an dieser Stelle speichern kann ({off:.0f} bis {off + scale:.0f} m).")
                planes[2][k] = v
            blocks[self.spans[i][0]] = struct.pack("<IB", len(planes[0]), len(planes)) + b"".join(b"\0" + p.astype("<u2").tobytes() for p in planes)
        out = bytearray(self.data[:12])
        for name, a, z in _atoms(self.data, 12, len(self.data) - 16):
            body = self.data[a:z]
            if name == "GEOD":
                parts = [(sub, sa, self.data[sa - 8:sa - 4], blocks.get(sa, self.data[sa:sz])) for sub, sa, sz in _atoms(self.data, a, z)]
                last = {sub: sa for sub, sa, *_ in parts}
                body = b"".join(tag + struct.pack("<I", len(raw) + 8) + raw + (extra[("POOL", "SCAL").index(sub)] if sub in ("POOL", "SCAL") and last[sub] == sa else b"")
                                for sub, sa, tag, raw in parts)
            elif name == "CMDS" and self.commands:
                body, at = b"", 0
                for start, end, *_ in self.prims:
                    if start in self.commands:
                        body += self.cmds[at:start] + self.commands[start]
                        at = end
                body += self.cmds[at:]
            out += self.data[a - 8:a - 4] + struct.pack("<I", len(body) + 8) + body
        return bytes(out) + hashlib.md5(bytes(out)).digest()

    def range_of(self, n: int) -> tuple[float, float]:
        """Höhen, die der Netzpunkt annehmen kann."""
        if self.where[n][0] < 0:
            return -500.0, 9000.0
        s = self.scales[self.where[n][0]]
        return (s[5], s[5] + s[4]) if s[4] else (0.0, 65535.0)


def _raster(info: tuple, raw: bytes) -> np.ndarray:
    _, size, flags, width, height, scale, off = info
    kind = {(0, 4): "<f4", (1, 1): "i1", (1, 2): "<i2", (1, 4): "<i4", (2, 1): "u1", (2, 2): "<u2", (2, 4): "<u4"}.get((flags & 3, size))
    if kind is None or len(raw) < width * height * size:
        raise DsfError("Das Höhenraster der Kachel ist nicht lesbar.")
    return np.frombuffer(raw, kind, width * height).reshape(height, width) * (scale or 1.0) + off
