"""Wälder aus DSF-Dateien und Waldarten (.for) aus den Bibliotheken lesen, gekürzte Waldarten schreiben."""

from __future__ import annotations

import hashlib
import re
import shutil
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .base import _find_file
from .dsfread import DsfError, _atoms, _strings, dsf_bytes
from .library import FacadeLibrary

Box = tuple[float, float, float, float]              # Süd, West, Nord, Ost
FOLDER = "airportbuilder_trees"                      # Ordner der gekürzten Waldarten im eigenen Paket
LEAF, NEEDLE, BUSH = 0, 1, 2

# Der Name der Waldart verrät den Bewuchs (X-Plane: broad_tmp_sdry.for, coni_tmp_sdry.for, mixed_…, shrb_…)
_WORDS = {"mixed": r"mix", "bush": r"shru?b|bush|scrub|hedge|heath|wetl|gorse|hecke|busch|strauch",
          "needle": r"needle|coni|evergr|pine|spruce|fir(?![a-z])|nadel", "leaf": r"broad|decid|leaf|oak|birch|beech|maple|laub"}
KINDS = {"leaf": "Laubwald", "needle": "Nadelwald", "mixed": "Mischwald", "bush": "Büsche und Hecken"}


@dataclass
class Wood:
    """Ein Waldpolygon. windings: außen, dann Löcher, je [(lon, lat), …]."""
    path: str
    windings: list[list[tuple[float, float]]]
    param: int = 255                                 # 0 bis 255 Dichte, +256 Reihe, +512 einzelne Punkte
    folder: Path | None = None                       # Paket, aus dem es stammt
    gaps: list[list[tuple[float, float]]] = field(default_factory=list)      # Ausschlussbereiche darüberliegender Pakete
    max_h: float | None = None                       # eigene Höchsthöhe in Metern
    own: bool = False                                # schreibt der Airportbuilder
    key: str = ""                                    # Element der Ausgangsszenerie
    airport: str = ""                                # Global Airports: zu welchem Flughafen es gehört

    @property
    def box(self) -> Box:
        xs, ys = [p[0] for p in self.windings[0]], [p[1] for p in self.windings[0]]
        return min(ys), min(xs), max(ys), max(xs)


@dataclass
class Woods:
    overlay: bool = True
    items: list[Wood] = field(default_factory=list)
    excludes: list[list[tuple[float, float]]] = field(default_factory=list)


def box_ring(b: Box) -> list[tuple[float, float]]:
    s, w, n, e = b
    return [(w, s), (e, s), (e, n), (w, n)]


def meet(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ------------------------------------------------------------------ DSF

def _plane(data: bytes, p: int, count: int) -> tuple[np.ndarray, int]:
    enc = data[p]
    p += 1
    if enc & 2:                                      # Lauflängen
        parts, n = [], 0
        while n < count:
            run = data[p]
            k = run & 0x7F
            if not k:
                raise DsfError("DSF-Punktepool ist beschädigt")
            if run & 0x80:
                parts.append(np.full(k, struct.unpack_from("<H", data, p + 1)[0], np.uint16))
                p += 3
            else:
                parts.append(np.frombuffer(data, "<u2", k, p + 1))
                p += 1 + 2 * k
            n += k
        vals = np.concatenate(parts) if parts else np.zeros(0, np.uint16)
    else:
        vals = np.frombuffer(data, "<u2", count, p)
        p += 2 * count
    return (np.cumsum(vals, dtype=np.uint16) if enc & 1 else vals), p


def _lonlat(data: bytes, start: int, scale: list[tuple[float, float]]) -> np.ndarray:
    """Länge und Breite aller Punkte eines Pools. Weitere Ebenen (Texturen, Höhen) werden nicht entpackt."""
    count, planes = struct.unpack_from("<IB", data, start)
    if planes < 2:
        return np.zeros((0, 2))
    p, out = start + 5, []
    for i in range(2):
        vals, p = _plane(data, p, count)
        s, off = scale[i]
        out.append(vals * (s / 65535.0) + off if s else vals.astype(float))
    return np.stack(out, axis=1)


# Länge der übrigen Befehle: fester Teil, oder (Bytes davor, Bytes je Eintrag) mit einer Anzahl dahinter
_FIXED = {1: 2, 2: 4, 3: 1, 4: 2, 5: 4, 6: 1, 7: 2, 8: 4, 10: 4, 13: 6, 16: 0, 17: 1, 18: 9, 25: 4, 28: 4, 31: 4}
_LISTS = {9: (0, 2), 11: (0, 4), 12: (2, 2), 23: (0, 2), 26: (0, 2), 29: (0, 2), 24: (0, 4), 27: (0, 4), 30: (0, 4)}


def parse_woods(data: bytes, area: Box) -> Woods:
    try:
        return _parse(data, area)
    except (struct.error, IndexError, ValueError) as ex:
        raise ex if isinstance(ex, DsfError) else DsfError("DSF-Datei ist beschädigt") from ex


def _parse(data: bytes, area: Box) -> Woods:
    props: list[tuple[str, str]] = []
    polys: list[str] = []
    pools: list[int] = []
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
                props = list(zip(s[::2], s[1::2]))
            elif sub == "POLY":
                polys = _strings(data[sa:se])
            elif sub == "POOL":
                pools.append(sa)
            elif sub == "SCAL":
                f = struct.unpack(f"<{(se - sa) // 4}f", data[sa:se])
                scales.append(list(zip(f[::2], f[1::2])))
    out = Woods(overlay=("sim/overlay", "1") in props)
    out.excludes = [r for k, v in props if k == "sim/exclude_for" and (r := _exclusion(v))]
    airports = [v.strip().upper() for k, v in props if k == "sim/filter/aptid"]
    woods = {i for i, p in enumerate(polys) if p.lower().endswith(".for")}
    if not woods:
        return out
    cache: dict[int, np.ndarray] = {}
    pool = definition = 0
    filt = -1

    def add(param: int, windings) -> None:
        if pool not in cache:
            cache[pool] = _lonlat(data, pools[pool], scales[pool])
        pts = [cache[pool][list(w) if isinstance(w, tuple) else w] for w in windings]
        if not pts or not len(pts[0]):
            return
        (w, s), (e, n) = pts[0].min(axis=0), pts[0].max(axis=0)
        if s <= area[2] and n >= area[0] and w <= area[3] and e >= area[1]:
            out.items.append(Wood(polys[definition], [[(float(x), float(y)) for x, y in r] for r in pts], param,
                                  airport=airports[filt] if 0 <= filt < len(airports) else ""))

    p, end = 0, len(cmds)
    while p < end:
        c = cmds[p]
        p += 1
        if c == 1:
            pool = cmds[p] | cmds[p + 1] << 8
        elif c == 3:
            definition = cmds[p]
        elif c == 4:
            definition = cmds[p] | cmds[p + 1] << 8
        elif c == 5:
            definition = struct.unpack_from("<I", cmds, p)[0]
        hit = definition in woods
        if c == 13 and hit:
            param, first, last = struct.unpack_from("<HHH", cmds, p)
            add(param, [slice(first, last)])
        elif c == 12 and hit:
            param, n = struct.unpack_from("<HB", cmds, p)
            add(param, [struct.unpack_from(f"<{n}H", cmds, p + 3)])
        if c in _FIXED:
            p += _FIXED[c]
        elif c in _LISTS:
            before, each = _LISTS[c]
            p += before + 1 + each * cmds[p + before]
        elif c == 14:
            param, n = struct.unpack_from("<HB", cmds, p)
            p += 3
            wind = []
            for _ in range(n):
                k = cmds[p]
                wind.append(struct.unpack_from(f"<{k}H", cmds, p + 1))
                p += 1 + 2 * k
            if hit:
                add(param, wind)
        elif c == 15:
            param, n = struct.unpack_from("<HB", cmds, p)
            b = struct.unpack_from(f"<{n + 1}H", cmds, p + 3)
            if hit:
                add(param, [slice(x, y) for x, y in zip(b, b[1:])])
            p += 5 + 2 * n
        elif c in (32, 33, 34):
            size = {32: 1, 33: 2, 34: 4}[c]
            n = int.from_bytes(cmds[p:p + size], "little")
            p += size
            if n == 6:
                kind, value = struct.unpack_from("<Hi", cmds, p)
                if kind == 1:
                    filt = value
            p += n
        elif c not in _FIXED:
            raise DsfError(f"Unbekannter DSF-Befehl {c}")
    return out


def _exclusion(value: str) -> list[tuple[float, float]] | None:
    """Ausschlussbereich „West/Süd/Ost/Nord“, seit X-Plane 12 auch mit Vieleck hinter einem Strichpunkt."""
    box, _, poly = value.partition(";")
    try:
        w, s, e, n = (float(v) for v in box.split("/"))
        nums = [float(v) for v in poly.split(",")] if poly.strip() else []
    except ValueError:
        return None
    return list(zip(nums[::2], nums[1::2])) if len(nums) >= 6 else box_ring((s, w, n, e))


_cache: dict[tuple, Woods] = {}


def read_woods(path: Path, area: Box) -> Woods:
    """Wälder einer DSF im Bereich area, im Speicher gehalten, bis sich die Datei ändert."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, tuple(round(v, 4) for v in area))
    if key not in _cache:
        if len(_cache) > 60:
            _cache.clear()
        _cache[key] = parse_woods(dsf_bytes(path), area)
    return _cache[key]


# ------------------------------------------------------------------ Waldarten

@dataclass
class ForestInfo:
    spacing: tuple[float, float] = (12.0, 12.0)
    trees: list[tuple[float, float, float]] = field(default_factory=lambda: [(100.0, 8.0, 18.0)])      # Anteil, kleinste, größte Höhe
    look: str = "leaf"

    @property
    def top(self) -> float:
        return max(t[2] for t in self.trees)


def _heights(tok: list[str]) -> tuple[float, float, float] | None:
    """(Anteil, kleinste, größte Höhe). TREE und TREE2 haben sie an derselben Stelle."""
    if tok[:1] not in (["TREE"], ["TREE2"]) or len(tok) < 9:
        return None
    try:
        share, low, high = (float(v) for v in tok[6:9])
    except ValueError:
        return None
    return (share, low, high) if 0 <= share <= 100 and 0 <= low <= high <= 120 and high > 0 else None


def _exports(path: Path) -> list[tuple[str, Path, int, bool]]:
    """(virtueller Pfad, Datei, Rang, öffentlich). Jahreszeiten stehen vor dem Pfad: EXPORT_SEASON sum lib/….for …
    Rang 0: ohne Jahreszeit oder Sommer, Rang 1: andere Jahreszeiten."""
    out, public = [], True
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        tok = line.split()
        if tok and tok[0] in ("PUBLIC", "PRIVATE", "DEPRECATED"):
            public = tok[0] == "PUBLIC"
        if not tok or not tok[0].startswith("EXPORT") or ".for" not in line.lower():
            continue
        i = next((i for i, t in enumerate(tok[1:], 1) if t.lower().endswith(".for")), 0)
        if i and i + 1 < len(tok):
            season = tok[1] if "SEASON" in tok[0] else ""
            out.append((tok[i], path.parent / " ".join(tok[i + 1:]).replace("\\", "/"), int(bool(season) and "sum" not in season), public))
    return out


def look_of(name: str) -> str | None:
    low = name.lower()
    return next((k for k, rx in _WORDS.items() if re.search(rx, low)), None)


def read_forest(path: Path, virt: str = "") -> ForestInfo:
    """Abstand, Höhen und Bewuchs einer Waldart."""
    info, trees, notes = ForestInfo(), [], []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        tok = line.split()
        try:
            if tok[:1] == ["SPACING"] and len(tok) >= 3:
                info.spacing = max(1.0, float(tok[1])), max(1.0, float(tok[2]))
        except ValueError:
            continue
        if h := _heights(tok):
            trees.append(h)
            notes += tok[10:]
    if trees:
        info.trees = trees
    info.look = look_of(virt or path.name) or look_of(" ".join(notes)) or ("bush" if trees and info.top <= 4 else "leaf")
    return info


class ForestLibrary:
    """Alle Waldarten, die X-Plane und die installierten Bibliotheken anbieten."""

    def __init__(self, root: Path) -> None:
        self.paths: dict[str, Path] = {}
        self.own: set[str] = set()                   # aus X-Plane selbst, öffentlich
        rank: dict[str, int] = {}
        for base in ("Resources/default scenery", "Custom Scenery"):
            for f in sorted((Path(root) / base).glob("*/library.txt")):
                try:
                    found = _exports(f)
                except OSError:
                    continue
                for virt, real, season, public in found:
                    if virt not in self.paths or season < rank[virt]:
                        self.paths[virt], rank[virt] = real, season
                    if base.startswith("Resources") and public:
                        self.own.add(virt)
        self._info: dict[Path, ForestInfo] = {}

    def resolve(self, virt: str, folder: Path | None = None) -> Path | None:
        rel = virt.replace("\\", "/").replace(":", "/").lstrip("/")
        if folder is not None and (p := _find_file(folder, rel)):
            return p
        p = self.paths.get(rel)
        return p if p is not None and p.is_file() else None

    def info(self, virt: str, folder: Path | None = None) -> ForestInfo:
        p = self.resolve(virt, folder)
        if p is None:
            return ForestInfo(look=look_of(virt) or "leaf")
        if p not in self._info:
            try:
                self._info[p] = read_forest(p, virt)
            except OSError:
                self._info[p] = ForestInfo(look=look_of(virt) or "leaf")
        return self._info[p]

    def names(self) -> list[str]:
        return sorted(v for v, p in self.paths.items() if p.is_file())

    def choose(self, kind: str, near: list[str] = ()) -> str | None:
        """Waldart für einen Bewuchs. Vorrang hat, was X-Plane in der Umgebung selbst verwendet."""
        def fits(pool) -> list[str]:
            return [v for v in pool if self.resolve(v) and self.info(v).look == kind]
        for pool in (near, sorted(self.own), sorted(self.paths)):
            if found := fits(pool):
                # gemäßigtes, feuchtes Klima passt in Mitteleuropa am ehesten
                return min(found, key=lambda v: (pool is not near) * (("tmp" not in v) + ("wet" not in v)))
        return self.choose("leaf", near) if kind == "mixed" else None


def library(lib: FacadeLibrary, root: Path) -> ForestLibrary:
    if "forests" not in lib.model_cache:
        lib.model_cache["forests"] = ForestLibrary(root)
    return lib.model_cache["forests"]


def write_shorter(src: Path, out: Path, max_h: float) -> str:
    """Waldart nach out/airportbuilder_trees kopieren, höchstens max_h hoch. Ergebnis: ihr Pfad im Paket."""
    tag = hashlib.sha1(str(src).encode()).hexdigest()[:8]
    folder = out / FOLDER
    name = f"{re.sub(r'[^A-Za-z0-9_-]', '_', src.stem)[:40]}_{tag}_{round(max_h * 10):04d}.for"
    if (folder / name).is_file():
        return f"{FOLDER}/{name}"
    folder.mkdir(parents=True, exist_ok=True)
    factor = min(1.0, max_h / read_forest(src).top)
    lines = []
    for line in src.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        tok = line.split()
        if h := _heights(tok):
            tok[7:9] = [f"{v * factor:.2f}" for v in h[1:]]
            line = " ".join(tok)
        elif len(tok) > 1 and not tok[0].startswith("#"):
            for t in tok[1:]:
                if re.search(r"\.(png|dds)$", t, re.I) and (real := _texture(src.parent, t)):
                    new = f"{tag}_{real.name}"
                    if not (folder / new).is_file():
                        shutil.copyfile(real, folder / new)
                    line = line.replace(t, new)
        lines.append(line)
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape", newline="\n")
    return f"{FOLDER}/{name}"


def _texture(base: Path, rel: str) -> Path | None:
    """X-Plane nimmt statt einer PNG auch die gleichnamige DDS und umgekehrt."""
    rel = rel.replace("\\", "/")
    for r in (rel, rel[:-3] + "dds", rel[:-3] + "png"):
        p = base / r
        if p.is_file():
            return p
    return None
