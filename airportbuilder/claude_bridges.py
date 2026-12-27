"""„Mit Claude“ im Reiter „Tools“: Brücken eines Kartenausschnitts und das Gelände darunter aufeinander abstimmen.

X-Plane zeichnet Brücken aus dem Straßennetz zwischen ihren Enden. Sie passen nicht, wenn das Gelände an den Auffahrten zu tief
oder unter der Brücke zu hoch liegt. Claude nennt je Brücke die passenden Geländehöhen, das Programm verfeinert dort
das Netz der Ortho-Kachel und hebt oder senkt die Punkte. Eingesetzt wird das als Änderung, die sich zurücknehmen lässt."""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, claude_tasks, links, pack_items, scenery_ini
from .claude_landmarks import _ask, bbox_of, clean, number
from .dsf import tile_name, tile_of, tile_relpath
from .dsf_heights import Terrain, primitives
from .dsfread import dsf_bytes
from .geo import distance_m, to_local

if TYPE_CHECKING:
    from .server import AppState

MAX_DEG = 0.15                  # Kantenlänge des Ausschnitts
MAX_BRIDGES = 40
MIN_LENGTH_M = 25.0
MAX_CHANGE_M = 25.0             # mehr ist ein Irrtum und kein Brückenproblem
RAMP_M = 120.0                  # so weit vor den Enden wird das Gelände angeglichen
SIDE_M = 25.0                   # so weit neben der Fahrbahn
FINE_M = 15.0                   # so dicht wird das Netz neben der Brücke
EDGE = 2e-5                     # Punkte am Rand der Kachel bleiben, sonst reißt das Gelände zur Nachbarkachel auf
_WIDTH = {"motorway": 26, "trunk": 20, "primary": 14, "secondary": 11, "tertiary": 9, "rail": 8}
_ROADS = "motorway|trunk|primary|secondary|tertiary|unclassified|residential|motorway_link|trunk_link|primary_link"

RULES = f"""So lieferst du Brücken:
- Liefere je Brücke aus den Angaben, deren Gelände nicht passt, genau ein Objekt mit ihrer Kennung (id). Brücken, die passen, lässt du weg.
- start_m und end_m sind die Geländehöhen über dem Meer direkt an den beiden Brückenenden. Dort muss das Gelände so hoch sein wie die
  Fahrbahn, sonst knickt die Straße ab. under_m ist die Geländehöhe unter der Brücke, zum Beispiel Fluss, Tal oder die Straße darunter.
- Die Angaben zeigen das jetzige Höhenprofil entlang der Brücke. Üblich sind 5 bis 7 m Abstand über Straßen und Bahnen und 6 bis 12 m über
  Flüssen und Kanälen. Eine Brücke steigt selten steiler als 6 %, eine Bahnbrücke selten steiler als 2,5 %.
- Ändere so wenig wie möglich, nie mehr als {MAX_CHANGE_M:.0f} m gegenüber dem jetzigen Gelände. Runde auf ganze Meter.
- reason ist ein kurzer deutscher Satz, was nicht passte."""


def _query(box: tuple[float, float, float, float]) -> str:
    b = ",".join(f"{v:.5f}" for v in box)
    return f'[out:json][timeout:60];(way["bridge"]["highway"~"^({_ROADS})$"]({b});way["bridge"]["railway"="rail"]({b}););out tags geom;'


def _length(line: list[tuple[float, float]]) -> float:
    return sum(distance_m(a, b) for a, b in zip(line, line[1:]))


def _along(line: list[tuple[float, float]], d: float) -> tuple[float, float]:
    """Punkt nach d Metern. Vor dem Anfang und hinter dem Ende geht es gerade weiter."""
    whole = _length(line)
    if d <= 0 or d >= whole:
        a, b = (line[1], line[0]) if d <= 0 else (line[-2], line[-1])
        f = 1 + (-d if d <= 0 else d - whole) / max(distance_m(a, b), .1)
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
    for a, b in zip(line, line[1:]):
        s = distance_m(a, b)
        if d <= s:
            return a[0] + (b[0] - a[0]) * d / max(s, .1), a[1] + (b[1] - a[1]) * d / max(s, .1)
        d -= s
    return line[-1]


def _mesh_of(st: "AppState", tile: tuple[int, int]) -> Path | None:
    """Ordner des Pakets, dessen Gelände X-Plane in dieser Kachel zeigt."""
    from .packtools_api import _rows
    for r in _rows(st.root):
        if r["fixed"] or r["missing"] or not r["on"]:
            continue
        folder = Path(r["folder"])
        if tile_name(tile) in scenery_ini.classify(folder)[1] and (folder / tile_relpath(tile)).is_file():
            return folder
    return None


def _terrain(st: "AppState", line: list[tuple[float, float]]) -> tuple[Path, Terrain]:
    tile = tile_of(*line[0])
    if any(tile_of(*p) != tile for p in line):
        raise ValueError("Die Brücke geht über die Grenze zweier Kacheln und wird ausgelassen.")
    pack = _mesh_of(st, tile)
    if pack is None:
        raise ValueError(f"Für {tile_name(tile)} gibt es kein eingeschaltetes Ortho-Paket. Das Gelände von X-Plane selbst bleibt unverändert, "
                         "bitte zuerst im Reiter „Orthos“ diese Kachel erzeugen.")
    f = pack / tile_relpath(tile)
    pad = .004
    box = (min(p[1] for p in line) - pad, min(p[0] for p in line) - pad, max(p[1] for p in line) + pad, max(p[0] for p in line) + pad)
    data, parsed = _data(st, f)
    return pack, Terrain(data, box, parsed)


def _data(st: "AppState", f: Path) -> tuple[bytes, list]:
    """Entpackte Kachel. Die letzte bleibt im Speicher, je Auftrag wird sie für jede Brücke gebraucht."""
    s = f.stat()
    key, have = (str(f), s.st_mtime_ns, s.st_size), getattr(st, "bridge_tile", None)
    if have is None or have[0] != key:
        data = dsf_bytes(f)
        have = st.bridge_tile = (key, (data, primitives(data)))
    return have[1]


def find(st: "AppState", box: tuple[float, float, float, float]) -> list[dict]:
    """Brücken im Ausschnitt, die längsten zuerst: [{id, name, kind, width, line, length}]"""
    if box[2] - box[0] > MAX_DEG or box[3] - box[1] > MAX_DEG:
        raise ValueError("Der Kartenausschnitt ist zu groß. Bitte näher heranzoomen, bis etwa 10 × 10 km zu sehen sind.")
    out = []
    for e in _ask(st, _query(box), 60).get("elements", []):
        line = [(float(p["lon"]), float(p["lat"])) for p in e.get("geometry") or [] if p]
        tags = e.get("tags") or {}
        if len(line) < 2 or (size := _length(line)) < MIN_LENGTH_M or tags.get("bridge") == "no":
            continue
        kind = "rail" if tags.get("railway") else str(tags.get("highway", "")).removesuffix("_link")
        name = clean(tags.get("bridge:name") or tags.get("name") or tags.get("ref") or ("Bahnbrücke" if kind == "rail" else "Brücke"), 60)
        out.append({"id": f"b{int(e['id'])}", "name": name, "kind": kind, "width": _WIDTH.get(kind, 7), "line": line, "length": round(size)})
    return sorted(out, key=lambda b: -b["length"])[:MAX_BRIDGES]


def _profile(t: Terrain, b: dict) -> list[tuple[str, float | None]]:
    n = b["length"]
    spots = [("150 m davor", -150), ("75 m davor", -75), ("Anfang", 0), ("ein Viertel", n / 4), ("Mitte", n / 2), ("drei Viertel", 3 * n / 4),
             ("Ende", n), ("75 m dahinter", n + 75), ("150 m dahinter", n + 150)]
    return [(name, t.at(*_along(b["line"], d))) for name, d in spots]


def refine(t: Terrain, bridges: list[dict]) -> None:
    """Dichteres Netz an Brücken und Auffahrten. Sonst liegen dort oft nur alle 100 m Punkte."""
    lines = []
    for b in bridges:
        a, z, n = b["line"][0], b["line"][-1], max(distance_m(b["line"][0], b["line"][-1]), 1)
        dx, dy = (z[0] - a[0]) / n * RAMP_M, (z[1] - a[1]) / n * RAMP_M
        lines.append(((a[0] - dx, a[1] - dy), (z[0] + dx, z[1] + dy)))
    t.refine(lines, max(b["width"] for b in bridges) / 2 + SIDE_M, FINE_M)


def shape(t: Terrain, b: dict, start: float, end: float, under: float) -> dict[int, float]:
    """Neue Höhen der Netzpunkte rund um eine Brücke {Nummer: Meter}. An den Auffahrten steigt oder fällt das Gelände zu den
    Enden hin, unter der Brücke wird es nur gesenkt."""
    line, n = b["line"], max(b["length"], 1)
    at = line[0]
    a, z = to_local([line[0], line[-1]], at)
    ux, uy = (z[0] - a[0]) / n, (z[1] - a[1]) / n
    size = math.hypot(ux, uy) or 1.0
    ux, uy, reach = ux / size, uy / size, math.hypot(z[0] - a[0], z[1] - a[1])
    out: dict[int, float] = {}
    for k, (x, y) in enumerate(to_local(list(zip(t.lon.tolist(), t.lat.tolist())), at)):
        lon, lat = t.lon[k], t.lat[k]
        if min(lon - math.floor(lon), math.ceil(lon) - lon, lat - math.floor(lat), math.ceil(lat) - lat) < EDGE:
            continue
        along, side = x * ux + y * uy, abs(x * uy - y * ux)
        half, now = b["width"] / 2, float(t.height[k])
        if side > half + SIDE_M:
            continue
        soft = 1 - max(0.0, side - half) / SIDE_M             # seitlich auslaufend
        if along <= 0 or along >= reach:
            far = -along if along <= 0 else along - reach
            if far > RAMP_M:
                continue
            want = now + ((start if along <= 0 else end) - now) * (1 - far / RAMP_M) * soft
        else:
            clear = min(along, reach - along) / reach          # an den Widerlagern bleibt die Höhe der Enden
            deck = start + (end - start) * along / reach
            low = deck if clear < .08 else under
            want = now + (min(now, low) - now) * soft if clear >= .08 else now + (low - now) * soft
        lo, hi = t.range_of(k)
        want = min(max(want, lo), hi)
        if abs(want - now) >= .5:
            out[k] = float(want)
    return out


class Bridges(claude_tasks.Kind):
    key, item, items, rules = "bridges", "Brücke", "Brücken", RULES

    def _known(self, st: "AppState", ref: dict) -> dict[str, dict]:
        box = bbox_of(ref)
        if box is None:
            raise ValueError("Der Kartenausschnitt fehlt.")
        return {b["id"]: b for b in find(st, box)}

    def context(self, st: "AppState", ref: dict) -> dict:
        found, lines, skipped = self._known(st, ref), [], defaultdict(int)
        for b in found.values():
            try:
                _, t = _terrain(st, b["line"])
                heights = [(n, h) for n, h in _profile(t, b) if h is not None]
            except (OSError, ValueError) as ex:
                skipped[str(ex)] += 1
                continue
            if heights:
                lines.append(f"{b['id']}: {b['name']}, {b['kind']}, {b['length']} m lang. Gelände: " + ", ".join(f"{n} {h:.0f} m" for n, h in heights))
        if not lines:
            raise ValueError(next(iter(skipped), "Im Kartenausschnitt stehen bei OpenStreetMap keine Brücken ab 25 m Länge."))
        parts = [{"key": "bridges", "label": f"{len(lines)} Brücke{'n' if len(lines) > 1 else ''} mit Höhenprofil", "text": "\n".join(lines)}]
        if skipped:
            parts.append({"key": "skipped", "label": f"Ausgelassene Brücken: {sum(skipped.values())}", "text": "\n".join(f"{n} ×: {t}" for t, n in skipped.items())})
        return {"title": "Brücken und Gelände anpassen", "wish": "Prüfe die Brücken in diesem Ausschnitt und passe das Gelände an, wo es nicht stimmt.",
                "total": None, "parts": parts}

    def schema(self) -> dict:
        text, num = {"type": "string"}, {"type": "number"}
        return claude_tasks.obj({"name": text, "id": text, "start_m": num, "end_m": num, "under_m": num, "reason": text})

    def check(self, st: "AppState", ref: dict, data: dict) -> tuple[dict, list[str]]:
        b = self._known(st, ref).get(str(data.get("id")))
        if b is None:
            raise ValueError(f"Die Brücke {clean(data.get('id'), 20)} steht nicht in den Angaben.")
        start, end, under = (number(data.get(k), -450, 6000, k) for k in ("start_m", "end_m", "under_m"))
        if under > min(start, end):
            raise ValueError("under_m muss unter den beiden Enden liegen.")
        _, t = _terrain(st, b["line"])
        spots = dict(_profile(t, b))
        for what, new, old in (("start_m", start, spots["Anfang"]), ("end_m", end, spots["Ende"]), ("under_m", under, spots["Mitte"])):
            if old is not None and abs(new - old) > MAX_CHANGE_M:
                raise ValueError(f"{what} weicht {abs(new - old):.0f} m vom jetzigen Gelände ab, erlaubt sind {MAX_CHANGE_M:.0f} m.")
        steep = abs(end - start) / b["length"]
        if steep > .1:
            raise ValueError(f"Zwischen den Enden stiege die Brücke um {steep * 100:.0f} %.")
        refine(t, [b])
        moved = shape(t, b, start, end, under)
        out = {"name": data["name"], "id": b["id"], "start_m": start, "end_m": end, "under_m": under, "reason": clean(data.get("reason"), 200),
               "line": [[lat, lon] for lon, lat in b["line"]], "points": len(moved)}
        if not moved:
            return {**out, "_flag": "ohne Wirkung"}, ["Das Gelände an dieser Brücke passt schon."]
        return out, []

    def brief(self, data: dict) -> dict:
        return {"line": data["line"], "text": f"Enden {data['start_m']:.0f} m und {data['end_m']:.0f} m, darunter {data['under_m']:.0f} m, "
                                              f"{data['points']} Netzpunkte. {data['reason']}"}

    def apply(self, st: "AppState", ref: dict, objs: list[dict]) -> dict:
        from .packtools_api import _busy, _prepared
        _busy(st)
        known = self._known(st, ref)
        packs: dict[tuple[Path, tuple[int, int]], list[dict]] = defaultdict(list)
        for o in objs:
            b = known.get(o["id"])
            if b is None:
                raise ValueError(f"Die Brücke „{o['name']}“ gibt es im Ausschnitt nicht mehr.")
            tile = tile_of(*b["line"][0])
            packs[_terrain(st, b["line"])[0], tile].append({**b, **{k: o[k] for k in ("start_m", "end_m", "under_m")}})

        def fill(c: changes.Change) -> list[str]:
            merges, points = {}, 0
            for (pack, tile), mine in packs.items():
                if links.is_link(pack):
                    raise ValueError(f"„{pack.name}“ ist nur eine Verknüpfung und wird nicht verändert.")
                f, pad = pack / tile_relpath(tile), .004
                pts = [p for b in mine for p in b["line"]]
                data, parsed = _data(st, f)
                t = Terrain(data, (min(p[1] for p in pts) - pad, min(p[0] for p in pts) - pad, max(p[1] for p in pts) + pad, max(p[0] for p in pts) + pad), parsed)
                refine(t, mine)
                new: dict[int, float] = {}
                for b in mine:
                    for k, h in shape(t, b, b["start_m"], b["end_m"], b["under_m"]).items():
                        if k not in new or abs(h - t.height[k]) > abs(new[k] - t.height[k]):      # nebeneinander liegende Fahrbahnen
                            new[k] = h
                if not new:
                    continue
                points += len(new)
                out = c.folder / "pakete" / pack.name
                (out / tile_relpath(tile)).parent.mkdir(parents=True, exist_ok=True)
                (out / tile_relpath(tile)).write_bytes(t.write(new))
                if (pack / pack_items.BACKUP).is_dir():
                    raise ValueError(f"„{pack.name}“ ist schon im Deepdive bearbeitet und bleibt unverändert.")
                merges[pack] = out
            if not merges:
                raise ValueError("Das Gelände an diesen Brücken passt schon.")
            changes.set_packs(c, [], [], [(new, pack) for pack, new in merges.items()], count=f"{len(objs)} Brücken, {points} Netzpunkte")
            return ["Das Gelände wird an diesen Brücken feiner und in der Höhe angepasst. In X-Plane bitte einmal darüberfliegen und prüfen."]
        title = objs[0]["name"] if len(objs) == 1 else f"{len(objs)} Brücken"
        return _prepared(st, f"Gelände: {title}", fill)


claude_tasks.register(Bridges())
