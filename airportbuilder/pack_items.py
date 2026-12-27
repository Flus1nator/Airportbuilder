"""Was steht in einem Szeneriepaket? Listet jede Platzierung eines Ordners oder ZIP mit Lage, Kachel, Gruppe und Schalter.

Bei fremden Paketen zählt immer die ursprüngliche DSF: Hat der Reiter „Tools“ schon etwas abgeschaltet oder verschoben,
liegt das Original in <Paket>/airportbuilder_tools_backup. So behalten abgeschaltete Einträge ihre Kennung."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from . import custompack, landmarks, links, work
from .base import _find_file, _pretty
from .dsf import Tile, tile_folder, tile_name, tile_of
from .dsfread import Dsf, DsfError, DsfItem, parse_dsf
from .geo import distance_m
from .ortho_plan import dsf_properties
from .xpimport import NAV, find_packs, open_source

if TYPE_CHECKING:
    from .server import AppState

BACKUP = "airportbuilder_tools_backup"
_TILE = re.compile(r"([+-]\d\d)([+-]\d{3})\.dsf", re.IGNORECASE)
LOCKED = re.compile(r"^(?:zortho4xp|z_ortho|zortho|yortho|yautoortho|z_autoortho|zautoortho|global airports$|global scenery$)", re.IGNORECASE)
_LANDMARK = re.compile(r"(?:^|/)objects/landmarken/([^/]+?)(?:\.obj$|/)", re.IGNORECASE)


@dataclass
class PackItem:
    key: str                    # "<DSF>:<Nummer>" im Original, beim eigenen Set die Landmarken-Kennung
    name: str
    path: str
    lat: float
    lon: float
    heading: float
    tile: Tile
    landmark: str = ""          # Kennung, wenn das Paket von Airportbuilder stammt
    group: str = ""
    on: bool = True


@dataclass
class PackInfo:
    folder: Path
    title: str
    own: bool
    items: list[PackItem] = field(default_factory=list)
    groups: dict[str, str] = field(default_factory=dict)        # {Kennung: Name}
    notes: list[str] = field(default_factory=list)
    parsed: dict[str, list[DsfItem]] = field(default_factory=dict, repr=False)      # {DSF: Einträge des Originals}
    rest: int = 0               # Wälder, Linien, Bodenflächen und Kacheln mit Straßen, die sich nicht einzeln übernehmen lassen
    files: dict[str, str] = field(default_factory=dict, repr=False)                 # {Dateiname: DSF}
    partial: bool = False       # nur ein Ausschnitt oder einzelne Kacheln gelesen


class TooBig(ValueError):
    """Das Paket hat zu viele Objekte für eine Liste. Es lässt sich nur ausschnittsweise öffnen."""


Area = tuple[float, float, float, float]            # Süd, West, Nord, Ost
MAX_ITEMS, MAX_AREA_ITEMS, MAX_BYTES, MAX_TILES = 60_000, 20_000, 150_000_000, 4


# ------------------------------------------------------------------ Dateien des Pakets

def nav(pack: Path) -> Path | None:
    try:
        return next((d for d in Path(pack).iterdir() if d.name.lower() == NAV and d.is_dir()), None)
    except OSError:
        return None


def dsf_files(pack: Path) -> dict[str, Path]:
    """{„+51+007.dsf“ als Pfad im Paket: Datei}. Nur was X-Plane lädt: <10-Grad-Ordner>/<Kachel>.dsf."""
    d = nav(pack)
    out = {}
    for f in sorted(d.glob("*/*")) if d else ():
        m = _TILE.fullmatch(f.name)
        if m and f.parent.name == tile_folder((int(m[1]), int(m[2]))) and f.is_file():
            out[f.relative_to(pack).as_posix()] = f
    return out


def unused_dsf(pack: Path) -> int:
    """DSF an Stellen, an denen X-Plane sie nicht liest, etwa Winterfassungen in Unterordnern."""
    d = nav(pack)
    return sum(1 for f in d.rglob("*") if f.suffix.lower() == ".dsf" and f.is_file()) - len(dsf_files(pack)) if d else 0


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_state(pack: Path) -> dict[str, dict]:
    """{DSF: {"sha": unsere Fassung, "under": unsere Fassung unter einem Gebäudetausch,
    "off": {key: im Paket entfernt?}, "moved": {key: [Länge, Breite, Kurs]}}}"""
    try:
        d = json.loads((Path(pack) / BACKUP / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:         # nicht als „unverändert“ deuten, sonst gilt unsere Fassung als Original
        raise ValueError(f"Die Sicherungsdaten in „{Path(pack).name}/{BACKUP}“ sind gerade nicht lesbar. Bitte X-Plane beenden und noch einmal versuchen.") from ex
    return d if isinstance(d, dict) else {}


def swapped(pack: Path, rel: str, current: str) -> bool:
    """Hat der Reiter „Flughafen“ in dieser DSF Gebäude ausgetauscht (custompack), und ist das die aktuelle Fassung?"""
    return custompack._state(pack).get(rel) == current and (Path(pack) / custompack.BACKUP / rel).is_file()


def added_by_airport(pack: Path, rel: str, current: str) -> bool:
    """Kachel, die es im Paket nicht gab und die der Reiter „Flughafen“ angelegt hat: Es gibt kein Original dazu."""
    return custompack._state(pack).get(rel) == current and not (Path(pack) / custompack.BACKUP / rel).is_file()


def original(pack: Path, rel: str) -> tuple[bytes, dict]:
    """(ursprünglicher Inhalt, gültiger Stand). Hat der Hersteller die Datei erneuert, gilt die neue und der Stand ist leer."""
    pack = Path(pack)
    current = (pack / rel).read_bytes()
    state, saved, now = load_state(pack).get(rel) or {}, pack / BACKUP / rel, sha(current)
    layered = swapped(pack, rel, now)
    if state and saved.is_file():
        if now in (state.get("sha"), state.get("under")):
            return saved.read_bytes(), state
        if layered and sha((pack / custompack.BACKUP / rel).read_bytes()) in (state.get("sha"), state.get("under")):
            return saved.read_bytes(), state
    return ((pack / custompack.BACKUP / rel).read_bytes() if layered else current), {}


_large: "OrderedDict[str, Dsf]" = OrderedDict()      # zuletzt gelesene große Kacheln {Prüfsumme: Inhalt}


def parse(data: bytes, name: str) -> Dsf:
    """DSF lesen, auch 7z-gepackt."""
    work.step(name)
    if len(data) < 2_000_000:
        return parse_dsf(unpacked(data, name))
    key = sha(data)
    dsf = _large.get(key) or parse_dsf(unpacked(data, name))
    _large[key] = dsf
    while len(_large) > 4:
        _large.popitem(last=False)
    return dsf


def _tiles_in(a: Area) -> list[Tile]:
    s, w, n, e = map(math.floor, a)
    return [(la, lo) for la in range(s, n + 1) for lo in range(w, e + 1)]


def area_of(raw: object) -> Area | None:
    """Kartenausschnitt [Süd, West, Nord, Ost] aus einer Anfrage, höchstens MAX_TILES Kacheln groß."""
    if not raw:
        return None
    s, w, n, e = (float(v) for v in raw)            # type: ignore[union-attr]
    if not (-90 <= s < n <= 90 and -180 <= w < e <= 180):
        raise ValueError("Der Kartenausschnitt ist ungültig.")
    if (n - s) * (e - w) > MAX_TILES or len(_tiles_in((s, w, n, e))) > MAX_TILES:
        raise ValueError("Der Kartenausschnitt ist zu groß. Bitte näher heranzoomen, bis weniger als etwa 1 × 1 Grad zu sehen ist.")
    return s, w, n, e


def in_area(pack: Path, area: Area) -> dict[str, Path]:
    """DSF des Pakets, die den Ausschnitt berühren."""
    names = {tile_name(t) + ".dsf" for t in _tiles_in(area)}
    return {rel: f for rel, f in dsf_files(pack).items() if f.name.lower() in names}


def unpacked(data: bytes, name: str) -> bytes:
    from .dsfread import MAGIC, MAGIC_7Z, unpack_7z
    if data[:6] == MAGIC_7Z:
        import struct
        try:
            data = unpack_7z(data)
        except (IndexError, struct.error) as ex:
            raise DsfError(f"{name} ist beschädigt") from ex
    if data[:8] != MAGIC:
        raise DsfError(f"{name} ist keine DSF-Datei")
    return data


def local_file(pack: Path, path: str) -> Path | None:
    """Datei des Pakets zu einem Pfad aus der DSF. None: Verweis auf eine Bibliothek."""
    rel = path.replace("\\", "/").replace(":", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return None
    return _find_file(Path(pack), rel)


# ------------------------------------------------------------------ Was darf angefasst werden?

_kinds: dict[str, tuple] = {}       # {Paket: (Stand der DSF, Ergebnis)}: große Pakete zu lesen dauert


def _is_mesh(pack: Path, files: dict[str, Path]) -> bool:
    stand = tuple((rel, s.st_mtime_ns, s.st_size) for rel, f in files.items() for s in [f.stat()])
    known = _kinds.get(str(pack))
    if known and known[0] == stand:
        return known[1]
    mesh = False
    for f in files.values():
        try:
            props = dsf_properties(f)                       # leer: beschädigt, das meldet erst das Lesen
            if props and props.get("sim/overlay", "").strip() != "1":
                mesh = True
                break
        except (OSError, DsfError):
            continue
    _kinds[str(pack)] = (stand, mesh)
    return mesh


def kind(pack: Path) -> str:
    """"overlay", "airport", "library", "mesh" oder "leer"."""
    d = nav(pack)
    if (Path(pack) / "library.txt").is_file():
        return "library"
    if d and any(f.name.lower() == "apt.dat" for f in d.iterdir()):
        return "airport"
    files = dsf_files(pack)
    if not files:
        return "leer"
    return "mesh" if _is_mesh(Path(pack), files) else "overlay"


def has_roads(data: bytes) -> bool:
    """Bringt die (entpackte) DSF ein eigenes Straßennetz mit?"""
    from .dsfread import _atoms
    return any(sub == "NETW" and se > sa for name, a, e in _atoms(data, 12, len(data) - 16) if name == "DEFN" for sub, sa, se in _atoms(data, a, e))


def locked(pack: Path) -> str:
    """Grund, warum ein Paket nicht verändert oder zusammengeführt werden darf, sonst ""."""
    pack = Path(pack)
    if pack.name.lower() == landmarks.PACK.lower():
        return f"„{pack.name}“ ist dein eigenes Landmarken-Set und kann keine Quelle sein."
    if LOCKED.match(pack.name):
        return f"„{pack.name}“ enthält Luftbilder oder Gelände und bleibt unverändert."
    return {"library": f"„{pack.name}“ ist eine Bibliothek (library.txt) und bleibt ein eigenes Paket.",
            "airport": f"„{pack.name}“ enthält einen Flughafen (apt.dat) und bleibt ein eigenes Paket.",
            "mesh": f"„{pack.name}“ enthält Gelände und bleibt ein eigenes Paket.",
            "leer": f"In „{pack.name}“ stehen keine Objekte (keine DSF-Datei)."}.get(kind(pack), "")


def writable(pack: Path) -> None:
    """Verknüpfte Pakete liegen woanders und gehören vielleicht einem anderen Programm: nie hineinschreiben."""
    pack = Path(pack)
    if links.is_link(pack) or any(links.is_link(d) for d in (nav(pack), pack / BACKUP) if d and d.exists()):
        raise ValueError(f"„{pack.name}“ ist nur eine Verknüpfung und wird nicht verändert. Bitte den Ordner dahinter öffnen.")
    if pack.name.lower() == landmarks.PACK.lower() or LOCKED.match(pack.name):
        raise ValueError(locked(pack))
    if kind(pack) == "mesh":
        raise ValueError(locked(pack))


# ------------------------------------------------------------------ Lesen

def folders(source: str | Path, st: "AppState") -> list[Path]:
    """Alle Pakete in einem Ordner oder ZIP."""
    found = find_packs(open_source(str(source), st.cache_dir, everything=True))
    if not found:
        raise ValueError("Darin steckt kein X-Plane-Paket (kein Ordner „Earth nav data“).")
    return found


def _marker(pack: Path) -> dict:
    try:
        d = json.loads((pack / landmarks.MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def shown_name(it: DsfItem, known: dict[str, dict]) -> tuple[str, str]:
    """(Name, Landmarken-Kennung)"""
    m = _LANDMARK.search(it.path.replace("\\", "/"))
    ident = m.group(1) if m else ""
    return (known[ident]["name"] if ident in known else _pretty(it.path)), ident


def choices(source: str | Path, st: "AppState") -> list[dict]:
    """Pakete in einem Ordner oder ZIP mit mehreren, sonst leer."""
    found = folders(source, st)
    return [{"folder": str(p), "name": p.name} for p in found] if len(found) > 1 else []


def read(source: str | Path, st: "AppState", prefer: str = "", area: Area | None = None, only: set[str] | None = None,
         limit: bool = False) -> PackInfo:
    """prefer: Ordnername, der bei mehreren Paketen in der Quelle gewinnt. area: nur dieser Ausschnitt. only: nur diese DSF (Dateinamen).
    limit: zu große Pakete mit TooBig ablehnen."""
    from . import landmark_pack
    found = folders(source, st)
    pack = next((p for p in found if p.name.lower() == prefer.lower()), found[0])
    notes = [f"Darin stecken {len(found)} Pakete. Gezeigt wird „{pack.name}“."] if len(found) > 1 else []
    title = Path(str(source).strip().strip('"')).stem if pack.parent.name == "szenerie" else pack.name
    if links.same(pack, landmark_pack.folder(st.root)):
        info = _own(st, pack, notes)
        if area:
            info.items = [i for i in info.items if area[0] <= i.lat <= area[2] and area[1] <= i.lon <= area[3]]
        return info
    if why := locked(pack):
        if kind(pack) in ("mesh", "leer") or LOCKED.match(pack.name):
            raise ValueError(why)
        notes.append(why)
    info = PackInfo(pack, title, False, notes=notes)
    known = {e["id"]: e for e in landmarks.entries()}
    member: dict[str, str] = {}
    for g in _marker(pack).get("groups") or []:
        if isinstance(g, dict) and g.get("id"):
            info.groups[str(g["id"])] = str(g.get("name") or "Gruppe")
            member.update({str(i): str(g["id"]) for i in g.get("members") or []})
    other = 0
    files = in_area(pack, area) if area else {rel: f for rel, f in dsf_files(pack).items() if only is None or f.name in only}
    info.partial = area is not None or only is not None
    if limit and not area and sum(f.stat().st_size for f in files.values()) > MAX_BYTES:
        raise TooBig(f"„{title}“ ist sehr groß ({len(files)} Kacheln).")
    for rel, f in files.items():
        if limit and not area and len(info.items) > MAX_ITEMS:
            break
        try:
            data, state = original(pack, rel)
            dsf = parse(data, f.name)
        except (OSError, DsfError) as ex:
            info.notes.append(f"{f.name} ist nicht lesbar: {ex}")
            continue
        if not dsf.overlay:
            info.notes.append(f"{f.name} enthält Gelände und wird nicht gezeigt.")
            continue
        info.parsed[rel] = dsf.items
        if has_roads(unpacked(data, f.name)):
            info.rest += 1
            info.notes.append(f"{f.name} enthält Straßen. Sie werden nicht einzeln gezeigt.")
        gone, was_moved, was_off = set(state.get("deleted") or []), state.get("moved") or {}, state.get("off") or {}
        names: dict[str, tuple[str, str]] = {}
        for n, it in enumerate(dsf.items):
            if area and not (area[0] <= it.lat <= area[2] and area[1] <= it.lon <= area[3]):
                continue
            if not it.path.lower().endswith((".obj", ".agp", ".fac")):
                other += 1
                continue
            key = f"{f.name}:{n}"
            if key in gone:                         # gelöscht: nur noch unter „Änderungen“ zurückzuholen
                continue
            if it.path not in names:
                names[it.path] = shown_name(it, known)
            name, ident = names[it.path]
            lon, lat, heading = was_moved.get(key) or (it.lon, it.lat, it.heading)
            info.items.append(PackItem(key, name, it.path, lat, lon, heading, tile_of(it.lon, it.lat), ident,
                                       member.get(ident, ""), key not in was_off))
    if limit and not area and len(info.items) > MAX_ITEMS:
        raise TooBig(f"„{title}“ enthält mehr als {MAX_ITEMS // 1000}.000 Objekte.")
    if area and len(info.items) > MAX_AREA_ITEMS:
        mid, count = ((area[1] + area[3]) / 2, (area[0] + area[2]) / 2), len(info.items)
        info.items = sorted(info.items, key=lambda i: distance_m(mid, (i.lon, i.lat)))[:MAX_AREA_ITEMS]
        many, shown = (f"{n:,}".replace(",", ".") for n in (count, MAX_AREA_ITEMS))
        info.notes.append(f"Im Ausschnitt stehen {many} Objekte, gezeigt werden die {shown} nächsten zur Mitte. Näher heranzoomen und neu öffnen zeigt alle.")
    if not info.partial and (stray := unused_dsf(pack)):
        info.notes.append(f"{stray} DSF-Dateien liegen an Stellen, die X-Plane nicht lädt, und werden nicht gezeigt.")
    info.rest += other
    if other:
        info.notes.append(f"{other} Wälder, Linien und Bodenflächen werden nicht einzeln gezeigt. Sie bleiben im Paket.")
    return info


def _own(st: "AppState", pack: Path, notes: list[str]) -> PackInfo:
    """Das eigene Set: Es wird aus den Änderungen gebaut, deshalb zählen deren Einträge und nicht die DSF."""
    from . import landmark_pack
    state = landmarks.load_state()
    edits = state["edits"]
    info = PackInfo(pack, pack.name, True, notes=notes)
    member = {}
    for g in landmark_pack.groups(st.root):
        info.groups[g["id"]] = g["name"]
        member.update({i: g["id"] for i in g["members"]})
    for e in landmark_pack.current(st.root).values():
        if (edits.get(e["id"]) or {}).get("deleted"):
            continue
        x = landmarks.edited(e, edits)
        info.items.append(PackItem(e["id"], e["name"], e["id"], x["lat"], x["lon"], float(x.get("heading") or 0), tile_of(x["lon"], x["lat"]),
                                   e["id"], member.get(e["id"], ""), not (edits.get(e["id"]) or {}).get("off")))
    return info


def standing(pack: Path) -> tuple[set[str], dict[str, tuple[float, float, float]], set[str]]:
    """Was im ganzen Paket schon gilt: (ausgeschaltet, verschoben, davon gelöscht). Liest nur Kacheln mit Bearbeitung."""
    off, moved, deleted = set(), {}, set()
    for rel in load_state(pack):
        if (Path(pack) / rel).is_file():
            state = original(pack, rel)[1]
            off |= set(state.get("off") or {})
            deleted |= set(state.get("deleted") or [])
            moved.update({k: tuple(v) for k, v in (state.get("moved") or {}).items()})
    return off, moved, deleted


def placement(info: PackInfo, key: str) -> DsfItem:
    """Vollständige Platzierung zu einem Schlüssel eines fremden Pakets."""
    name, _, n = key.rpartition(":")
    if not info.files:
        info.files = {r.rsplit("/", 1)[-1]: r for r in dsf_files(info.folder)}
    rel = info.files.get(name)
    if rel is None or not n.isdigit():
        raise ValueError("Den Eintrag gibt es in diesem Paket nicht (mehr).")
    if rel not in info.parsed:
        info.parsed[rel] = parse(original(info.folder, rel)[0], name).items
    items = info.parsed[rel]
    if int(n) >= len(items):
        raise ValueError("Den Eintrag gibt es in diesem Paket nicht (mehr).")
    return items[int(n)]
