"""Landmarken: Katalog, Modelle aus OpenStreetMap-3D-Teilen, Prüfung der installierten Szenerie, eigenes Paket.

Gebaut wird ein eigenes Overlay-Paket. Andere Pakete bleiben unverändert: Ersatzformen (etwa von simHeaven)
blendet X-Plane über kleine Ausschlussbereiche rund um jede Landmarke aus."""

from __future__ import annotations

import functools
import hashlib
import json
import math
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__, landmark_models, objscale, safefile, userlib
from .dsf import compile_dsf, dsf_text, find_dsftool, tile_name, tile_of, tile_folder, tile_relpath
from .dsfread import DsfError, DsfItem, read_dsf
from .geo import centroid, offset_point, point_in_ring, to_local
from .landmesh import Mesh, color, write
from .net import reason, urlopen
from .osm import USER_AGENT, join_rings
from .safefile import keep
from .settings import settings_path

Log = Callable[[str], None]
Entry = dict[str, Any]
Box = tuple[float, float, float, float]         # Süd, West, Nord, Ost

PACK = "b_Airportbuilder_Landmarken"
MARKER = "airportbuilder_landmarken.json"
DATA = Path(__file__).resolve().parent / "data" / "landmarks.json"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
NEAR_M = 90.0                                   # so weit um eine Landmarke wird die Szenerie geprüft
SKIP_PACKS = ("zortho", "yortho", "z_ortho", "y_ortho")
MAX_TRIANGLES = 500_000


# ------------------------------------------------------------------ Katalog und eigene Einträge

@functools.lru_cache(maxsize=1)
def catalog() -> tuple[Entry, ...]:
    return tuple(json.loads(DATA.read_text(encoding="utf-8"))["landmarks"])


def state_path() -> Path:
    return settings_path().parent / "landmarken.json"


def load_state() -> dict:
    """off: abgewählt, heights: geänderte Höhen, custom: selbst hinzugefügte Landmarken,
    models: eigenes Modell je Landmarke (Eintrag der Gebäudebibliothek), made: erzeugt, aber noch nicht importiert,
    edits: im Reiter „Tools“ abgeschaltet oder verschoben ({id: {off, lat, lon, heading, from}}), groups: Gruppen."""
    data = safefile.read_json(state_path())[0] or {}        # gesperrt heißt nicht leer: dann gibt es eine Meldung
    return {"off": list(data.get("off") or []), "heights": dict(data.get("heights") or {}),
            "custom": list(data.get("custom") or []), "models": dict(data.get("models") or {}), "made": dict(data.get("made") or {}),
            "edits": dict(data.get("edits") or {}), "groups": list(data.get("groups") or [])}


def save_state(state: dict) -> None:
    safefile.write_json(state_path(), state)


def entries(state: dict | None = None) -> list[Entry]:
    """Alle Landmarken mit den eigenen Höhen."""
    state = load_state() if state is None else state
    out = []
    for e in [*catalog(), *state["custom"]]:
        h = state["heights"].get(e["id"])
        out.append({**e, "height": float(h), "default_height": e["height"]} if h and e.get("estimated") else e)
    return out


def find_landmarks(bbox: Box) -> list[Entry]:
    """Landmarken in einem Ausschnitt (Süd, West, Nord, Ost)."""
    s, w, n, e = bbox
    return [x for x in entries() if s <= x["lat"] <= n and w <= x["lon"] <= e]


# ------------------------------------------------------------------ Modell

def build_mesh(entry: Entry) -> Mesh:
    fn = landmark_models.MODELS.get(entry.get("model"))
    if fn is None:
        raise ValueError(f"Unbekannte Vorlage: {entry.get('model')}")
    m = Mesh()
    params = dict(entry.get("params") or {})
    if entry["model"] not in ("osm_parts", "tetrahedron", "sky_arches"):
        params["h"] = float(entry["height"])
    fn(m, **params)
    if not m.parts:
        raise ValueError(f"„{entry['name']}“ hat keine sichtbaren Flächen.")
    if m.triangles > MAX_TRIANGLES:
        raise ValueError(f"„{entry['name']}“ ist zu aufwendig ({m.triangles} Dreiecke).")
    return m


def own_model(ident: str, state: dict | None = None) -> dict | None:
    """Eigenes Modell einer Landmarke: Eintrag der Bibliothek, sonst None (dann gilt die Vorlage)."""
    iid = (state or load_state())["models"].get(ident)
    try:
        it = userlib.load_item(iid) if iid else None
    except ValueError:                          # aus der Bibliothek gelöscht
        return None
    return it if it and it.get("site") and userlib.ref_id(it.get("obj")) else None


def with_model(e: Entry, state: dict | None = None) -> Entry:
    """Lage und Höhe vom eigenen Modell übernehmen, falls es eines gibt."""
    it = own_model(e["id"], state)
    if it is None:
        if e.get("raw") or (e.get("model") == "own" and e.get("item")):     # aus einem fremden Paket, wie es dort stand
            return e
        return {k: v for k, v in e.items() if k not in ("item", "zones")}
    s = it["site"]
    e = {k: v for k, v in e.items() if k not in ("raw", "scale") and (k, v) != ("model", "own")}     # durch ein eigenes Modell ersetzt
    return {**e, "item": it["id"], "lat": s["lat"], "lon": s["lon"], "heading": s["heading"], "height": it["height_m"],
            "estimated": False, "zones": it.get("zones") or []}


def zones(entry: Entry) -> list[Box]:
    """Bereiche, in denen vorhandene Objekte ausgeblendet werden."""
    if entry.get("item") or entry.get("raw"):
        return [tuple(z) for z in entry.get("zones") or []]
    z = clear_box(entry)
    return [z] if z else []


def clear_box(entry: Entry) -> Box | None:
    """Bereich, in dem vorhandene Objekte und Gebäude ausgeblendet werden: clear = [West, Süd, Ost, Nord] in m."""
    c = entry.get("clear")
    if not c:
        return None
    w, s = offset_point((entry["lon"], entry["lat"]), c[0], c[1])
    e, n = offset_point((entry["lon"], entry["lat"]), c[2], c[3])
    return s, w, n, e


def edited(e: Entry, edits: dict[str, dict]) -> Entry:
    """Eintrag mit den Verschiebungen aus dem Reiter „Tools“."""
    x = edits.get(e["id"]) or {}
    if "lat" not in x or "lon" not in x:
        return e
    here = (e["lat"], e["lon"], float(e.get("heading") or 0))
    if x.get("from") and any(abs(a - b) > 1e-6 for a, b in zip(x["from"], here)):
        return e                                            # steht seither woanders (Reiter „Landmarken“): das Neuere gilt
    lat, lon = float(x["lat"]), float(x["lon"])
    heading = float(x.get("heading", e.get("heading") or 0))
    out = {**e, "lat": lat, "lon": lon, "heading": heading}
    dy, dx = lat - e["lat"], lon - e["lon"]
    if e.get("zones"):
        out["zones"] = [[z[0] + dy, z[1] + dx, z[2] + dy, z[3] + dx] for z in e["zones"]]
    if e.get("raw"):
        from .pack_edit import shifted
        turn = heading - float(e.get("heading") or 0)
        moved = []
        for r in e["raw"]:
            it = raw_item(r)
            ea, no = to_local([(it.lon, it.lat)], (e["lon"], e["lat"]))[0]
            a = math.radians(turn)
            at = offset_point((lon, lat), ea * math.cos(a) + no * math.sin(a), no * math.cos(a) - ea * math.sin(a))
            it = shifted(it, (*at, it.heading + turn))
            moved.append({**r, "lon": it.lon, "lat": it.lat, "heading": it.heading, "windings": it.windings})
        out["raw"] = moved
    return out


def raw_item(r: dict) -> DsfItem:
    return DsfItem(r["kind"], r["path"], float(r["lon"]), float(r["lat"]), float(r.get("heading") or 0), r.get("elevation"),
                   bool(r.get("agl")), int(r.get("param") or 0), [[tuple(p) for p in w] for w in r.get("windings") or []])


def _raw(e: Entry, out_dir: Path) -> list[DsfItem]:
    """Übernommene Platzierungen: eigene Dateien des fremden Pakets liegen in der Bibliothek, der Rest sind Verweise."""
    out = []
    for r in e["raw"]:
        it = raw_item(r)
        if iid := userlib.ref_id(it.path):
            home = f"objects/landmarken/{e['id']}_{iid}"
            if not (out_dir / home).is_dir():
                userlib.load_item(iid)                      # verständliche Meldung, wenn der Eintrag gelöscht wurde
                shutil.copytree(userlib.item_dir(iid), out_dir / home, ignore=shutil.ignore_patterns("item.json", userlib.RECIPE, "foto_*"))
                objscale.folder(out_dir / home, e.get("scale"))
            it.path = f"{home}/{it.path.rsplit('/', 1)[1]}"
        out.append(it)
    return out


def build_landmarks(items: Iterable[Entry], out_dir: Path, log: Log = print) -> list[DsfItem | list[DsfItem]]:
    """Modelle nach out_dir/objects/landmarken schreiben; liefert je Eintrag die Platzierung (oder mehrere) für die DSF."""
    placed = []
    for e in items:
        if e.get("raw"):
            placed.append(_raw(e, out_dir))
            log(f"  {e['name']}: aus einem vorhandenen Paket")
            continue
        if e.get("item"):
            path = f"objects/landmarken/{e['id']}/{userlib.load_item(e['item'])['obj'].rsplit('/', 1)[1]}"
            shutil.copytree(userlib.item_dir(e["item"]), out_dir / "objects" / "landmarken" / e["id"],
                            ignore=shutil.ignore_patterns("item.json", userlib.RECIPE, "foto_*"))
            objscale.folder(out_dir / "objects" / "landmarken" / e["id"], e.get("scale"))
            log(f"  {e['name']}: eigenes Modell")
        else:
            m, path = build_mesh(e), f"objects/landmarken/{e['id']}.obj"
            write(m, out_dir / "objects" / "landmarken", e["id"])
            log(f"  {e['name']}: {m.triangles} Dreiecke")
        placed.append(DsfItem("obj", path, lon=e["lon"], lat=e["lat"], heading=float(e.get("heading") or 0)))
    return placed


# ------------------------------------------------------------------ Paket

def installed(root: Path) -> dict[str, str]:
    """Landmarken, die schon in Custom Scenery liegen: {id: Paketordner}."""
    out: dict[str, str] = {}
    try:
        dirs = [d for d in (Path(root) / "Custom Scenery").iterdir() if (d / MARKER).is_file()]
    except OSError:
        return out
    for d in dirs:
        out.update({i: d.name for i in pack_ids(d)})
    return out


def pack_ids(pack: Path) -> list[str]:
    try:
        return [str(i) for i in json.loads((pack / MARKER).read_text(encoding="utf-8"))["landmarks"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def build_pack(root: Path, items: list[Entry], out: Path, dsftool: Path | None = None, log: Log = print,
               edits: dict[str, dict] | None = None, groups: list[dict] | None = None) -> dict:
    """Paket vollständig neu schreiben (im Arbeitsordner). Bei Fehlern bleibt die vorige Fassung erhalten.

    edits: Bearbeitungen aus dem Reiter „Tools“, nur für das gemeinsame Paket in X-Plane. groups: Gruppen für die Kennzeichnung."""
    if not items:
        raise ValueError("Es ist keine Landmarke ausgewählt.")
    tool = find_dsftool(dsftool, root)
    if tool is None:
        raise ValueError("Zum Bauen wird DSFTool gebraucht (Einstellungen: Ordner mit DSFTool und DDSTool).")
    tmp = out.with_name(out.name + ".neu")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        log(f"{len(items)} Landmarken werden erzeugt …")
        shown = [edited(e, edits or {}) for e in items if not ((edits or {}).get(e["id"]) or {}).get("off")]
        tmp.mkdir(parents=True)
        placed = build_landmarks(shown, tmp, log) if shown else []
        tiles: dict[tuple[int, int], list[tuple[Entry, DsfItem]]] = {}
        for e, its in zip(shown, placed):
            for it in its if isinstance(its, list) else [its]:
                tiles.setdefault(tile_of(it.lon, it.lat), []).append((e, it))
        for tile, group in sorted(tiles.items()):
            free = list(dict.fromkeys(tuple(z) for e, _ in group for z in zones(e)))
            txt = tmp / f"{tile_name(tile)}.txt"
            txt.write_text(dsf_text(tile, [], free, ("obj", "fac"), [it for _, it in group]),
                           encoding="utf-8", newline="\n")
            compile_dsf(tool, txt, tmp / tile_relpath(tile))
            txt.unlink()
        (tmp / MARKER).write_text(json.dumps({"version": __version__, "landmarks": [e["id"] for e in items], "groups": groups or []}, ensure_ascii=False),
                                  encoding="utf-8")
        (tmp / "LIESMICH.txt").write_text(
            f"Landmarken, erzeugt mit Airportbuilder {__version__}.\n\n"
            "Grundrisse und Gebäudeteile: © OpenStreetMap-Mitwirkende, ODbL 1.0 (openstreetmap.org/copyright).\n"
            "Texturen: vom Programm erzeugt.\n" + _photo_credits(items) +
            "\nEnthalten:\n" + "".join(f"- {e['name']}\n" for e in items),
            encoding="utf-8")
        shutil.rmtree(out, ignore_errors=True)
        tmp.rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"Fertig: {len(items)} Landmarken")
    return {"count": len(items), "tiles": [tile_name(t) for t in sorted(tiles)]}


def _photo_credits(items: list[Entry]) -> str:
    lines = [c for e in items if e.get("item") for c in userlib.load_item(e["item"]).get("credits") or []]
    foreign = list(dict.fromkeys(e["from"] for e in items if e.get("from")))
    text = "Fotos als Vorlage für Farben und Flächen:\n" + "".join(f"- {c}\n" for c in dict.fromkeys(lines)) if lines else ""
    return text + ("Übernommen aus vorhandenen Szenerien, es gelten deren Lizenzen:\n" + "".join(f"- {c}\n" for c in foreign) if foreign else "")


# ------------------------------------------------------------------ Was steht schon in der Szenerie?

def active_packs(root: Path) -> list[Path]:
    """Eingeschaltete Pakete aus scenery_packs.ini, neue Ordner zusätzlich. Ohne Luftbilder und eigenes Paket."""
    cs = Path(root) / "Custom Scenery"
    listed: dict[str, bool] = {}
    out: list[Path] = []
    try:
        lines = (cs / "scenery_packs.ini").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        key, _, path = line.strip().partition(" ")
        if key in ("SCENERY_PACK", "SCENERY_PACK_DISABLED") and path and not path.startswith("*"):
            p = Path(path.replace("\\", "/").rstrip("/"))
            p = p if p.is_absolute() or ":" in path[:3] else Path(root) / p
            listed[p.name.lower()] = True
            if key == "SCENERY_PACK":
                out.append(p)
    if cs.is_dir():
        out = [d for d in sorted(cs.iterdir()) if d.is_dir() and d.name.lower() not in listed] + out
    return [p for p in out if not (p / MARKER).is_file() and not p.name.lower().startswith(SKIP_PACKS)
            and (p / "Earth nav data").is_dir()]


def _near(path: Path, points: list[tuple[str, float, float]], cache: Path) -> dict[str, list]:
    """Objekte und Gebäude einer DSF nahe den Landmarken: id -> [Pfad, Ost, Nord, Höhe]."""
    st = path.stat()
    key = hashlib.sha1(json.dumps([str(path), st.st_mtime_ns, st.st_size, points, 1]).encode()).hexdigest()[:20]
    f = cache / "landmarken" / f"{key}.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    found: dict[str, list] = {i: [] for i, _, _ in points}
    for it in read_dsf(path).items:
        if it.kind == "obj":
            lon, lat, h = it.lon, it.lat, 0
        elif it.path.lower().endswith(".fac") and it.windings and it.windings[0]:
            w = it.windings[0]
            lon, lat, h = sum(p[0] for p in w) / len(w), sum(p[1] for p in w) / len(w), it.param
        else:
            continue
        for i, x, y in points:
            if abs(lat - y) < 0.001 and abs(lon - x) < 0.0016:
                e, n = to_local([(lon, lat)], (x, y))[0]
                if math.hypot(e, n) <= NEAR_M:
                    found[i].append([it.path, round(e, 1), round(n, 1), h])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(found), encoding="utf-8")
    return found


def check(root: Path, items: list[Entry], cache: Path, log: Log = print) -> dict[str, dict]:
    """Je Landmarke: was an der Stelle steht und was davon ausgeblendet wird."""
    tiles: dict[tuple[int, int], list[Entry]] = {}
    for e in items:
        tiles.setdefault(tile_of(e["lon"], e["lat"]), []).append(e)
    out: dict[str, dict] = {e["id"]: {"replaced": [], "around": 0, "packs": [], "objects": []} for e in items}
    for pack in active_packs(root):
        for tile, group in tiles.items():
            f = pack / "Earth nav data" / tile_folder(tile) / f"{tile_name(tile)}.dsf"
            if not f.is_file():
                continue
            log(f"Lese {pack.name}, {tile_name(tile)} …")
            try:
                near = _near(f, [(e["id"], e["lon"], e["lat"]) for e in group], cache)
            except (DsfError, OSError, MemoryError) as ex:
                log(f"  nicht lesbar: {ex}")
                continue
            for e in group:
                c, res = e.get("clear"), out[e["id"]]
                for path, x, y, h in near.get(e["id"], []):
                    if path.lower().endswith(".obj") and "/details/" not in path:
                        res["objects"].append({"path": path, "pack": pack.name, "dist": round(math.hypot(x, y))})
                    if c and c[0] <= x <= c[2] and c[1] <= y <= c[3]:
                        res["replaced"].append({"path": path, "pack": pack.name, "height": h})
                        if pack.name not in res["packs"]:
                            res["packs"].append(pack.name)
                    else:
                        res["around"] += 1
    return out


# ------------------------------------------------------------------ OpenStreetMap-3D-Teile

GLASSY = {"glass", "mirror"}
METAL = {"metal", "steel", "sheet_metal", "aluminium", "copper", "zinc"}
HOUSES = {"office", "commercial", "residential", "apartments", "hotel", "university", "school", "public", "civic",
          "government", "hospital"}


def _metres(value: str | None) -> float | None:
    """Höhenangabe aus OSM ("34", "34 m", "34,5")."""
    try:
        v = float((value or "").lower().replace("m", "").replace(",", ".").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) and 0 <= v <= 900 else None


def _part(tags: dict, ring: list, parent: dict, whole: bool) -> dict | None:
    levels = _metres(tags.get("building:levels"))
    h = _metres(tags.get("height"))
    roof_h = _metres(tags.get("roof:height"))
    if h is None and levels:
        h = levels * 3.3 + (roof_h or 0)
    if h is None and whole:
        h = 8.0
    lowest = _metres(tags.get("min_height"))
    if lowest is None and _metres(tags.get("building:min_level")):
        lowest = _metres(tags.get("building:min_level")) * 3.3
    lowest = lowest or 0.0
    if not h or tags.get("location") == "underground":
        return None
    if lowest >= h:                             # vertauschte oder gleiche Angaben: dünne Platte
        lowest = max(0.0, h - 0.5)
    material = tags.get("building:material") or tags.get("material") or ""
    use = {**parent, **tags}
    if material in GLASSY:
        kind = "glass"
    elif "gasometer" in (tags.get("man_made"), parent.get("man_made")) and len(ring) > 12 and h - lowest > 20:
        kind = "plates"
    elif material in METAL:
        kind = "metal"
    elif h - lowest < 3:
        kind = "plain"
    elif material == "brick":
        kind = "brickwindows"
    elif use.get("building") in HOUSES or use.get("building:part") in HOUSES:
        kind = "windows"
    else:
        kind = "concrete"
    shape = tags.get("roof:shape") or "flat"
    if roof_h is None:
        roof_h = 0.0 if shape == "flat" else min(4.0, (h - lowest) * 0.3)
    tint = color(tags.get("building:colour") or parent.get("building:colour"),
                 {"glass": "#6f8794", "brickwindows": "#8a5140", "metal": "#9aa0a3"}.get(kind, "#b3ada2"))
    roof_kind = "glass" if tags.get("roof:material") in GLASSY else "plain"
    out = {"ring": [[round(x, 2), round(z, 2)] for x, z in ring], "h": h, "min": lowest, "kind": kind, "color": tint,
           "roof": shape, "roof_h": roof_h, "roof_kind": roof_kind,
           "roof_color": color(tags.get("roof:colour"), "#6f8794" if roof_kind == "glass" else "#7e7f7d")}
    d = _metres(tags.get("roof:direction"))
    return {**out, "roof_dir": d} if d is not None else out


def buildings_from_osm(data: dict) -> list[dict]:
    """Gebäude eines OSM-Ausschnitts mit ihren 3D-Teilen, höchste zuerst.

    Ergebnis: {osm, name, lat, lon, height, parts, detailed, size}; Ringe in m (x Ost, z Süd) ab lat/lon."""
    nodes = {x["id"]: (x["lon"], x["lat"]) for x in data.get("elements", []) if x["type"] == "node"}
    ways = {x["id"]: [nodes[n] for n in x.get("nodes", []) if n in nodes]
            for x in data.get("elements", []) if x["type"] == "way"}
    shapes = []
    for x in data.get("elements", []):
        tags = x.get("tags") or {}
        if not ("building" in tags or "building:part" in tags or tags.get("man_made") in ("tower", "gasometer", "chimney", "storage_tank")):
            continue
        if x["type"] == "way":
            r = ways[x["id"]]
            if len(r) >= 4 and r[0] == r[-1]:
                shapes.append((f"way/{x['id']}", tags, r))
        elif x["type"] == "relation" and tags.get("type") == "multipolygon":
            segs = [ways[m["ref"]] for m in x.get("members", [])
                    if m["type"] == "way" and m.get("role") in ("outer", "") and m["ref"] in ways]
            for r in join_rings(segs)[:1]:
                shapes.append((f"relation/{x['id']}", tags, r))
    pieces = [s for s in shapes if s[1].get("building:part", "no") != "no"]
    out = []
    for osm, tags, ring in shapes:
        if tags.get("building:part", "no") != "no":
            continue
        lon, lat = centroid(ring)

        def local(r: list) -> list:
            return [(e, -n) for e, n in to_local(r, (lon, lat))]

        inside = [p for t, p in ((s[1], _part(s[1], local(s[2]), tags, False)) for s in pieces
                                 if point_in_ring(centroid(s[2]), ring)) if p]
        parts = inside or [p for p in [_part(tags, local(ring), {}, True)] if p]
        if not parts:
            continue
        xs, zs = [q[0] for q in local(ring)], [q[1] for q in local(ring)]
        out.append({"osm": osm, "name": tags.get("name") or "", "lat": round(lat, 7), "lon": round(lon, 7),
                    "height": max(p["h"] for p in parts), "parts": parts, "detailed": bool(inside),
                    "known": bool(inside) or "height" in tags or "building:levels" in tags,
                    "box": [round(v, 1) for v in (min(xs), -max(zs), max(xs), -min(zs))]})
    return sorted(out, key=lambda b: (-b["height"], -len(b["parts"])))


def fetch_osm(lat: float, lon: float, radius: float = 130.0, cache: Path | None = None) -> dict:
    """Kleiner OSM-Ausschnitt rund um einen Punkt (30 Tage im Zwischenspeicher)."""
    if not (-80 <= lat <= 80 and -180 <= lon <= 180):
        raise ValueError("Ungültige Position.")
    w, s = offset_point((lon, lat), -radius, -radius)
    e, n = offset_point((lon, lat), radius, radius)
    box = f"{w:.5f},{s:.5f},{e:.5f},{n:.5f}"
    f = cache / "landmarken" / f"osm_{hashlib.sha1(box.encode()).hexdigest()[:16]}.json" if cache else None
    if f and f.is_file() and time.time() - f.stat().st_mtime < 30 * 86400:
        return json.loads(f.read_text(encoding="utf-8"))
    req = urllib.request.Request(f"{OSM_API}?bbox={box}", headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=60) as r:
            raw = r.read()
    except OSError as ex:
        raise ValueError(f"OpenStreetMap {reason(ex)}") from ex
    try:
        data = json.loads(raw)
    except ValueError as ex:
        raise ValueError(f"OpenStreetMap {reason(ex)} Bitte später noch einmal versuchen.") from ex
    if f:
        keep(f, raw)
    return data


def custom_entry(b: dict) -> Entry:
    """Eigene Landmarke aus einem Gebäude von buildings_from_osm."""
    x0, y0, x1, y1 = b["box"]
    return {"id": "osm_" + b["osm"].replace("/", "_"), "name": b["name"] or f"Gebäude {b['osm']}", "group": "Eigene",
            "lat": b["lat"], "lon": b["lon"], "height": b["height"], "model": "osm_parts", "params": {"parts": b["parts"]},
            "source": "OpenStreetMap-3D-Teile" if b["detailed"] else "OpenStreetMap-Grundriss", "osm": b["osm"],
            "clear": [x0 - 3, y0 - 3, x1 + 3, y1 + 3], "custom": True}
