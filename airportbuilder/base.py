"""Ausgangsszenerie: was in X-Plane für den Airport schon steht.

Entweder der X-Plane-Standard (Global Airports) oder ein vorhandenes Paket in Custom Scenery.
Deren Gebäude werden gelesen, in der 3D-Vorschau gezeigt und mit den erzeugten Gebäuden
verglichen. Je Gebäude entscheidet der Nutzer (project.base["choices"]):
  kein Eintrag = Original behalten, "alt" = erzeugtes Gebäude stattdessen, "removed" = entfernen."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .aptdat import Airport, global_apt_dat
from .buildings import Building
from .dsf import tile_of, tile_relpath
from .dsfread import Dsf, DsfError, DsfItem, read_dsf
from .facades import FacadeInfo, parse_fac, shown_height
from .geo import LonLat, clean_ring, expand_bbox, offset_point, oriented_dims, point_in_ring, signed_area_m2, to_local
from .library import NON_BUILDING, FacadeLibrary, parse_library_exports
from .mesh3d import Agp, parse_agp

Log = Callable[[str], None]

# Objekte, die nie als Gebäude gelten (Fahrzeuge, Flugzeuge, Bäume, Schilder …)
PROP = re.compile(r"vehicle|aircraft|airplane|plane_|helicopter|truck|\bcars?\b|car_|_cars?|\bbus|tree|forest|shrub|bush|"
                  r"light|lamp|pole|mast|antenna|beacon|windsock|sign|fence|barrier|cone|cart|trailer|"
                  r"ramp_equipment|jetway|people|person|pilot|parking|plant|flag|marking|grass|"
                  r"baggage|dolly|dollies|container|marshall|generator|bench|hydrant|"
                  r"elevation|terrain|asphalt|snow", re.IGNORECASE)
# Teile, die zu einem Gebäude gehören und mit ihm verschwinden (Tore, Dachaufbauten …)
PART = re.compile(r"door|roof|parts|entrance|canopy|skylight|pipe|interior|awning|window|_vent|aircon", re.IGNORECASE)

MIN_AREA_M2 = 12.0
MIN_HEIGHT_M = 2.2
MAX_FLAT_M2, FLAT_HEIGHT_M = 30_000.0, 10.0     # größer und flacher: Geländemodell, kein Gebäude
OVERLAP = 0.1                       # ab diesem Anteil stehen zwei Gebäude "am selben Platz"
DISPLACE = 0.3                      # ab diesem Anteil verdrängt ein Neubau auch benachbarte Originale
FORCED = ("manual", "import")       # ausdrücklich vom Nutzer gesetzt: verdrängt das Original


@dataclass
class BaseItem:
    key: str
    item: DsfItem
    tile: tuple[int, int]
    ring: list[LonLat] = field(default_factory=list)       # Grundfläche (nur Objekte/Facades)
    height: float = 0.0
    building: bool = False
    name: str = ""

    @property
    def visible(self) -> bool:
        """Wird in der 3D-Vorschau gezeigt (Objekte, AGP, Facades)."""
        return self.item.path.lower().endswith((".obj", ".agp", ".fac"))


@dataclass
class BaseScenery:
    kind: str
    title: str
    folder: Path | None
    items: list[BaseItem] = field(default_factory=list)
    assets: "Assets | None" = None
    elevation_m: float = 0.0
    problems: list[str] = field(default_factory=list)


@dataclass
class Resolution:
    """Ergebnis des Abgleichs: was vom Original bleibt und welche erzeugten Gebäude gebaut werden."""
    kept: list[BaseItem] = field(default_factory=list)
    dropped: dict[str, str] = field(default_factory=dict)          # Schlüssel -> Grund
    generated: list[Building] = field(default_factory=list)
    hidden: set[str] = field(default_factory=set)                  # erzeugt, aber Original bleibt stehen
    links: dict[str, list[str]] = field(default_factory=dict)      # Schlüssel -> passende erzeugte Gebäude
    replaces: dict[str, list[str]] = field(default_factory=dict)   # erzeugtes Gebäude -> Schlüssel


# ------------------------------------------------------------------ Dateien finden

def _find_file(base: Path, rel: str) -> Path | None:
    """Datei relativ zu base, auch bei abweichender Groß-/Kleinschreibung (Linux)."""
    p = base / rel
    if p.is_file():
        return p
    cur = base
    for part in Path(rel).parts:
        nxt = cur / part
        if not nxt.exists():
            try:
                nxt = next(c for c in cur.iterdir() if c.name.lower() == part.lower())
            except (StopIteration, OSError):
                return None
        cur = nxt
    return cur if cur.is_file() else None


class Assets:
    """Löst Pfade aus der DSF in echte Dateien auf: Paket, X-Plane-Library, fremde Libraries."""

    def __init__(self, root: Path, lib: FacadeLibrary, folder: Path | None = None) -> None:
        self.root, self.lib, self.folder = Path(root), lib, folder
        self._custom: dict[str, Path] | None = None
        self._cache: dict[tuple[str, str], Path | None] = {}
        self._dims: dict[Path, tuple | None] = {}
        self._fac: dict[Path, FacadeInfo | None] = {}
        self._agp: dict[Path, Agp | None] = {}

    def _custom_libs(self) -> dict[str, Path]:
        if self._custom is None:
            self._custom = {}
            for f in sorted((self.root / "Custom Scenery").glob("*/library.txt")):
                for ext in (".obj", ".fac", ".agp"):
                    try:
                        for virt, real in parse_library_exports(f, ext):
                            self._custom.setdefault(virt, real)
                    except OSError:
                        break
        return self._custom

    def resolve(self, path: str, near: Path | None = None) -> Path | None:
        k = (path, str(near or ""))
        if k not in self._cache:
            self._cache[k] = self._resolve(path, near)
        return self._cache[k]

    def _resolve(self, path: str, near: Path | None) -> Path | None:
        rel = path.replace("\\", "/").replace(":", "/").lstrip("/")
        for base in (near, self.folder):
            if base is not None and (p := _find_file(base, rel)):
                return p
        for p in self.lib.real_paths.get(rel) or []:
            if Path(p).is_file():
                return Path(p)
        p = self._custom_libs().get(rel)
        return p if p is not None and p.is_file() else None

    def obj_dims(self, p: Path) -> tuple[float, float, float, float, float] | None:
        """(x min, x max, z min, z max, Höhe) eines OBJ; flache Teile am Boden zählen nicht."""
        if p not in self._dims:
            self._dims[p] = _obj_dims(p)
        return self._dims[p]

    def fac_info(self, p: Path) -> FacadeInfo | None:
        if p not in self._fac:
            try:
                self._fac[p] = parse_fac(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                self._fac[p] = None
        return self._fac[p]

    def agp(self, p: Path) -> Agp | None:
        if p not in self._agp:
            try:
                self._agp[p] = parse_agp(p)
            except OSError:
                self._agp[p] = None
        return self._agp[p]


def _obj_dims(p: Path) -> tuple | None:
    verts = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("VT"):
                    t = line.split(None, 4)
                    if len(t) >= 4 and t[0] == "VT":
                        try:
                            verts.append((float(t[1]), float(t[2]), float(t[3])))
                        except ValueError:
                            pass
    except OSError:
        return None
    if not verts:
        return None
    top = max(v[1] for v in verts)
    body = [v for v in verts if v[1] >= min(1.0, top)]
    xs, zs = [v[0] for v in body], [v[2] for v in body]
    return min(xs), max(xs), min(zs), max(zs), top


# ------------------------------------------------------------------ Quellen

def custom_packs(root: Path, icao: str) -> list[dict]:
    """Fremde Pakete mit einer apt.dat für diesen Airport, aktivierte zuerst:
    {"name", "folder", "enabled"}. Pakete des Airportbuilders zählen nicht."""
    from .scenery_search import _apt_has
    root = Path(root)
    cs = root / "Custom Scenery"
    order: dict[str, tuple[int, bool]] = {}
    folders: list[Path] = [d for d in sorted(cs.iterdir()) if d.is_dir()] if cs.is_dir() else []
    try:
        lines = (cs / "scenery_packs.ini").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for i, line in enumerate(lines):
        m = re.match(r"\s*SCENERY_PACK(_DISABLED)?\s+(.+?)[\\/]?\s*$", line)
        if not m or m.group(2).startswith("*"):
            continue
        p = Path(m.group(2))
        p = p if p.is_absolute() else root / m.group(2).replace("\\", "/")
        order.setdefault(str(p).lower(), (i, not m.group(1)))
        if p.parent != cs and p.is_dir():        # Paket liegt außerhalb von Custom Scenery
            folders.append(p)
    out = []
    for d in folders:
        if d.name.lower() == "global airports" or "airportbuilder" in d.name.lower():
            continue
        if _apt_has(d / "Earth nav data" / "apt.dat", icao.upper()) is None:
            continue
        pos, enabled = order.get(str(d).lower(), (-1, True))
        out.append((not enabled, pos, {"name": d.name, "folder": str(d), "enabled": enabled}))
    return [x[2] for x in sorted(out, key=lambda x: x[:2])]


def sources(root: Path, icao: str) -> list[dict]:
    """Auswählbare Ausgangsszenerien in der Reihenfolge, in der X-Plane sie bevorzugt."""
    out = [{"kind": "custom", "pack": p["name"], "enabled": p["enabled"],
            "title": f"Custom Scenery: {p['name']}" + ("" if p["enabled"] else " (deaktiviert)")}
           for p in custom_packs(root, icao)]
    out.append({"kind": "default", "pack": "", "enabled": True, "title": "X-Plane-Standard (Global Airports)"})
    out.append({"kind": "none", "pack": "", "enabled": True, "title": "Keine, nur erzeugte Gebäude"})
    return out


def auto_base(root: Path, icao: str) -> dict:
    """Vorauswahl: aktives Custom-Paket, sonst X-Plane-Standard."""
    s = next(x for x in sources(root, icao) if x["enabled"])
    return {"kind": s["kind"], "pack": s["pack"], "fill_gaps": s["kind"] != "custom", "choices": {}}


def pack_folder(root: Path, icao: str, name: str) -> Path:
    for p in custom_packs(root, icao):
        if p["name"] == name:
            return Path(p["folder"])
    raise ValueError(f"Das Paket „{name}“ enthält {icao} nicht oder liegt nicht mehr in Custom Scenery.")


# ------------------------------------------------------------------ Laden

_cache: dict[tuple, BaseScenery] = {}


def dsf_files(folder: Path, airport: Airport, margin_m: float) -> list[tuple[tuple[int, int], Path]]:
    """Vorhandene DSF-Kacheln eines Pakets, die den Airport berühren."""
    pts = airport.coordinates()
    s, w, n, e = expand_bbox([p[0] for p in pts], [p[1] for p in pts], margin_m)
    out = []
    for lat in range(math.floor(s), math.floor(n) + 1):
        for lon in range(math.floor(w), math.floor(e) + 1):
            p = folder / tile_relpath((lat, lon))
            if p.is_file():
                out.append(((lat, lon), p))
    return out


def load_base(root: Path, airport: Airport, cfg: dict, lib: FacadeLibrary, log: Log = lambda m: None) -> BaseScenery | None:
    """Ausgangsszenerie lesen (im Speicher gehalten, bis sich eine Datei ändert)."""
    kind = cfg.get("kind") or "none"
    if kind == "none":
        return None
    if kind == "custom":
        from .custompack import original_dsf
        folder: Path | None = pack_folder(root, airport.icao, cfg.get("pack") or "")
        margin, title = 1500.0, f"Custom Scenery: {folder.name}"
        files = [(t, original_dsf(folder, p)) for t, p in dsf_files(folder, airport, margin)]
    else:
        folder, margin, title = None, 300.0, "X-Plane-Standard (Global Airports)"
        files = dsf_files(global_apt_dat(root).parent.parent, airport, margin)
    stamp = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for _, p in files)
    ck = (kind, str(folder), airport.icao, id(lib), stamp)
    if ck in _cache:
        return _cache[ck]
    base = BaseScenery(kind, title, folder, assets=Assets(Path(root), lib, folder),
                       elevation_m=airport.elevation_ft * 0.3048)
    pts = airport.coordinates()
    bbox = expand_bbox([p[0] for p in pts], [p[1] for p in pts], margin)
    seen: dict[str, int] = {}
    for tile, path in files:
        try:
            dsf = read_dsf(path)
        except (OSError, DsfError) as ex:
            base.problems.append(f"{path.name}: {ex}")
            continue
        if kind == "custom" and not dsf.overlay:
            continue                                    # Geländenetz, keine Gebäude
        for it in _airport_items(dsf, airport.icao, bbox, kind == "default"):
            k = item_key(it)
            seen[k] = seen.get(k, 0) + 1
            if seen[k] > 1:
                k += f"~{seen[k]}"
            b = BaseItem(k, it, tile)
            try:
                _describe(b, base.assets)
            except Exception as ex:  # noqa: BLE001 – ein unlesbares Modell darf nicht alles aufhalten
                b.ring, b.building = [], False
                log(f"Modell nicht auswertbar: {it.path} ({type(ex).__name__}: {ex})")
            base.items.append(b)
    for p in base.problems:
        log("Szenerie nicht lesbar: " + p)
    n = sum(b.building for b in base.items)
    log(f"{title}: {n} Gebäude, {sum(b.visible for b in base.items) - n} weitere Objekte")
    if len(_cache) > 4:
        _cache.clear()
    _cache[ck] = base
    return base


def _airport_items(dsf: Dsf, icao: str, bbox: tuple[float, float, float, float], by_filter: bool) -> Iterable[DsfItem]:
    """Elemente des Airports. Global Airports kennzeichnet jedes Element mit seiner Airport-ID."""
    ids = [a.strip().upper() for a in dsf.airports]
    s, w, n, e = bbox
    for it in dsf.items:
        if by_filter and ids:
            if 0 <= it.filter < len(ids) and ids[it.filter] == icao.upper():
                yield it
        elif w <= it.lon <= e and s <= it.lat <= n:
            yield it


def item_key(it: DsfItem) -> str:
    """Stabiler Schlüssel aus Pfad und Position (bleibt nach einem X-Plane-Update gleich)."""
    raw = f"{it.path}|{it.lon:.6f}|{it.lat:.6f}|{it.heading:.0f}|{len(it.windings and it.windings[0])}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def flat_winding(w: list[tuple[float, ...]], closed: bool = True) -> tuple[list[LonLat], list[int] | None]:
    """(Punkte, Wandart je Punkt) einer Facade; Bézierkurven werden in kurze Strecken zerlegt.

    Punktaufbau in der DSF: lon, lat [, Wandart] [, Steuerpunkt lon, lat]."""
    depth = len(w[0]) if w else 0
    kinds = depth in (3, 5)
    ctl = {4: 2, 5: 3}.get(depth)
    pts: list[LonLat] = []
    ks: list[int] = []
    n = len(w)
    for i, p in enumerate(w):
        a = (p[0], p[1])
        k = int(p[2]) if kinds else 0
        pts.append(a)
        ks.append(k)
        if ctl is None or (i == n - 1 and not closed):
            continue
        q = w[(i + 1) % n]
        b = (q[0], q[1])
        c0 = (p[ctl], p[ctl + 1])
        c1 = (2 * q[0] - q[ctl], 2 * q[1] - q[ctl + 1])
        if a == b or (max(abs(c0[0] - a[0]), abs(c0[1] - a[1])) < 1e-7
                      and max(abs(c1[0] - b[0]), abs(c1[1] - b[1])) < 1e-7):
            continue
        for j in range(1, 6):
            t = j / 6
            f = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
            pts.append((sum(x * y for x, y in zip(f, (a[0], c0[0], c1[0], b[0]))),
                        sum(x * y for x, y in zip(f, (a[1], c0[1], c1[1], b[1])))))
            ks.append(k)
    keep = [i for i in range(len(pts)) if i == 0 or pts[i] != pts[i - 1]]
    if closed and len(keep) > 1 and pts[keep[-1]] == pts[0]:
        keep.pop()
    return [pts[i] for i in keep], ([ks[i] for i in keep] if kinds else None)


def _rect(origin: LonLat, heading: float, x0: float, x1: float, n0: float, n1: float) -> list[LonLat]:
    """Rechteck in Objektkoordinaten (Osten/Norden bei Kurs 0) gedreht auf die Karte."""
    h = math.radians(heading)
    c, s = math.cos(h), math.sin(h)
    return [offset_point(origin, x * c + y * s, -x * s + y * c) for x, y in ((x0, n0), (x1, n0), (x1, n1), (x0, n1))]


def _pretty(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    name = re.sub(r"\.\w+$", "", parts[-1]).replace("_", " ").strip()
    if len(name) < 5 or re.fullmatch(r"[\d x.]+|[a-z]+ ?\d*", name):
        name = (parts[-2].replace("_", " ") + " " if len(parts) > 1 else "") + name
    return name[:1].upper() + name[1:]


def _describe(b: BaseItem, assets: Assets) -> BaseItem:
    """Name, Grundfläche und Höhe bestimmen und entscheiden, ob es ein Gebäude ist."""
    it, path = b.item, b.item.path
    b.name = _pretty(path)
    low = path.lower()
    if not b.visible:
        return b
    label = low if low.startswith("lib/") else low.replace("\\", "/").rsplit("/", 1)[-1]
    real = assets.resolve(path)
    pos = (it.lon, it.lat)
    if low.endswith(".fac"):
        info = assets.fac_info(real) if real else None
        closed = info is None or info.ring
        pts, _ = flat_winding(it.windings[0], closed)
        b.height = shown_height(info, float(it.param)) or float(it.param)
        if closed:
            b.ring = clean_ring(pts) if len(pts) >= 3 else []
        elif len(pts) >= 2 and info is not None:
            b.ring = _line_ring(pts, info)
        prop = bool(NON_BUILDING.search(label))
    else:
        box = None
        if low.endswith(".agp"):
            box = _agp_box(real, assets, it.elevation if it.agl else None) if real else None
        elif real and (d := assets.obj_dims(real)):
            box = (d[0], d[1], -d[3], -d[2], d[4])
        if box:
            if box[1] - box[0] > 0.01 and box[3] - box[2] > 0.01:      # sonst nur Lichter oder leeres Modell
                b.ring = _rect(pos, it.heading, *box[:4])
            b.height = box[4]
        prop = bool(PROP.search(label))
    area = abs(signed_area_m2(b.ring)) if len(b.ring) >= 3 else 0.0
    ground = area > MAX_FLAT_M2 and b.height < FLAT_HEIGHT_M and low.endswith(".obj")
    b.building = not prop and not ground and area >= MIN_AREA_M2 and b.height >= MIN_HEIGHT_M
    return b


def _line_ring(pts: list[LonLat], info: FacadeInfo) -> list[LonLat]:
    """Umriss einer offenen Facade (Linie mit Modellbreite), z. B. einer Satteldach-Halle."""
    a, e = pts[0], pts[-1]
    (ex, ey), = to_local([e], a)
    ln = math.hypot(ex, ey)
    if ln < 0.5:
        return []
    ux, uy = ex / ln, ey / ln
    rx, ry = uy, -ux
    return clean_ring([offset_point(a, ux * d + rx * o, uy * d + ry * o)
                       for d, o in ((0, info.x_min), (ln, info.x_min), (ln, info.x_max), (0, info.x_max))])


def _agp_box(real: Path, assets: Assets, agl: float | None) -> tuple[float, float, float, float, float] | None:
    """Grundfläche und Höhe der Gebäude in einem AGP (ohne Autos, Bäume usw.)."""
    agp = assets.agp(real)
    if agp is None:
        return None
    big, every = [], []
    for o in agp.objects:
        p = assets.resolve(o.path, real.parent)
        d = assets.obj_dims(p) if p else None
        if not d:
            continue
        h = math.radians(o.heading)
        c, s = math.cos(h), math.sin(h)
        cs = [(o.x + x * c - z * s, o.y - x * s - z * c) for x in d[:2] for z in d[2:4]]
        box = (min(p[0] for p in cs), max(p[0] for p in cs), min(p[1] for p in cs), max(p[1] for p in cs),
               d[4] + o.lift(agl))
        every.append(box)
        if (not PROP.search(o.path.rsplit("/", 1)[-1]) and d[4] >= MIN_HEIGHT_M
                and (d[1] - d[0]) * (d[3] - d[2]) >= MIN_AREA_M2):
            big.append(box)
    for _, h, pts, _ in agp.facades:
        if pts:
            box = (min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts), h)
            every.append(box)
            big.append(box)
    boxes = big or every
    if not boxes:
        return None
    return (min(b[0] for b in boxes), max(b[1] for b in boxes), min(b[2] for b in boxes),
            max(b[3] for b in boxes), max(b[4] for b in boxes))


# ------------------------------------------------------------------ Abgleich

class _Shape:
    """Grundriss mit Stichprobenpunkten für schnelle Überdeckungstests."""

    def __init__(self, ring: list[LonLat]) -> None:
        self.ring = ring
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        self.w, self.e, self.s, self.n = min(xs), max(xs), min(ys), max(ys)
        self.points: list[LonLat] = []
        for grid in (9, 25):                             # sehr schmale Formen feiner abtasten
            self.points = [(self.w + (self.e - self.w) * (i + .5) / grid, self.s + (self.n - self.s) * (j + .5) / grid)
                           for i in range(grid) for j in range(grid)]
            self.points = [p for p in self.points if point_in_ring(p, ring)]
            if len(self.points) >= 12:
                break

    def near(self, o: "_Shape") -> bool:
        return self.w <= o.e and o.w <= self.e and self.s <= o.n and o.s <= self.n

    def share_in(self, o: "_Shape") -> float:
        if not self.points or not self.near(o):
            return 0.0
        return sum(point_in_ring(p, o.ring) for p in self.points) / len(self.points)


def _distance_to_ring(pt: LonLat, ring: list[LonLat]) -> float:
    pts = to_local(ring, pt)
    best = math.inf
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1.0)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def resolve(base: BaseScenery | None, cfg: dict, generated: list[Building], origins: dict[str, str] | None = None,
            import_rings: list[list] | None = None) -> Resolution:
    """Original und erzeugte Gebäude abgleichen. origins: Herkunft je erzeugtem Gebäude."""
    if base is None:
        return Resolution(generated=list(generated))
    r = Resolution()
    choices = cfg.get("choices") or {}
    origins = origins or {}
    fill = cfg.get("fill_gaps", base.kind != "custom")
    shapes = {b.key: _Shape(b.ring) for b in base.items if b.building}
    gen = {g.osm_id: _Shape(g.ring) for g in generated if len(g.ring) >= 3}
    displaces: set[tuple[str, str]] = set()              # (Original, erzeugt): passen nicht nebeneinander
    for key, a in shapes.items():
        r.links[key] = []
        for gid, g in gen.items():
            if not a.near(g):
                continue
            inside, around = a.share_in(g), g.share_in(a)
            if inside >= OVERLAP or around >= OVERLAP:
                r.links[key].append(gid)
                if inside >= DISPLACE or around >= 0.5 or origins.get(gid) in FORCED:
                    displaces.add((key, gid))

    removed = {k: "entfernt" for k in choices if choices[k] == "removed"}
    rings = [_Shape(x) for x in import_rings or [] if len(x) >= 3]
    for key, a in shapes.items():
        if any(a.share_in(i) >= DISPLACE or i.share_in(a) >= DISPLACE for i in rings):
            removed.setdefault(key, "import")

    shown = {g for g in gen if origins.get(g) in FORCED}
    for key, choice in choices.items():
        if choice == "alt" and key in shapes and key not in removed:
            removed[key] = "alternative"
            shown.update(r.links[key])
    # Was der Neubau verdrängt, darf nicht im selben Volumen stehen bleiben. Weitere Neubauten kommen
    # erst dazu, wenn an ihrem Platz kein Original mehr steht: so bleibt der Tausch auf das gewählte
    # Gebäude und seine direkten Nachbarn begrenzt.
    places: dict[str, list[str]] = {}
    for key, gids in r.links.items():
        for g in gids:
            places.setdefault(g, []).append(key)
    # Ein ausdrücklich gesetztes Gebäude (Kopie, eigenes Modell) nimmt auch dem erzeugten den Platz
    forced = [gen[g] for g in shown if origins.get(g) in FORCED]
    taken = {g for g, a in gen.items() if g not in shown and any(
        a.near(f) and (a.share_in(f) >= OVERLAP or f.share_in(a) >= OVERLAP) for f in forced)}
    changed = True
    while changed:
        changed = False
        for g, keys in places.items():
            if g not in shown and g not in taken and all(removed.get(k) == "alternative" for k in keys):
                shown.add(g)
                changed = True
        for key, gid in displaces:
            if gid in shown and key not in removed:
                removed[key] = "alternative"
                changed = True
    # Ohne Original an ihrem Platz füllen erzeugte Gebäude Lücken (wenn gewünscht)
    occupied = {g for key, gids in r.links.items() if removed.get(key) != "import" for g in gids}
    for g in generated:
        if g.osm_id in shown or (fill and g.osm_id not in occupied and g.osm_id not in taken):
            r.generated.append(g)
        else:
            r.hidden.add(g.osm_id)

    by_key = {b.key: b for b in base.items}
    for key, gids in r.links.items():
        if removed.get(key) == "alternative":
            for g in gids:
                if g in shown:
                    r.replaces.setdefault(g, []).append(key)
    # Tore, Dachaufbauten und Dinge im Gebäude verschwinden mit ihm
    gone_rings = [_Shape(by_key[k].ring) for k in removed if k in shapes]
    for b in base.items:
        if b.key in removed:
            r.dropped[b.key] = removed[b.key]
            continue
        if b.visible and not b.building and gone_rings and not _is_tree(b.item.path):
            c = _middle(b)
            part = bool(PART.search(b.item.path.rsplit("/", 1)[-1])) or b.item.elevation is not None
            if any(point_in_ring(c, s.ring) or (part and _distance_to_ring(c, s.ring) < 2.0) for s in gone_rings):
                r.dropped[b.key] = "teil"
                continue
        r.kept.append(b)
    return r


def connected(r: Resolution, keys: Iterable[str]) -> set[str]:
    """Alle Originale, die über gemeinsame erzeugte Gebäude mit keys zusammenhängen."""
    seen, todo = set(), list(keys)
    while todo:
        k = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        gids = set(r.links.get(k) or [])
        todo += [o for o, g in r.links.items() if o not in seen and gids.intersection(g)]
    return seen


def _is_tree(path: str) -> bool:
    return bool(re.search(r"tree|forest|shrub|bush", path, re.IGNORECASE))


def _middle(b: BaseItem) -> LonLat:
    w = b.item.windings[0] if b.item.windings else None
    if not w:
        return b.item.lon, b.item.lat
    return sum(p[0] for p in w) / len(w), sum(p[1] for p in w) / len(w)


def dims_text(ring: list[LonLat], height: float) -> str:
    length, width, _ = oriented_dims(ring) if len(ring) >= 3 else (0, 0, 0)
    return f"{length:.0f} × {width:.0f} m, {height:.1f} m hoch".replace(".", ",")
