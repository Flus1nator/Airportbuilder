"""Routenplaner: Start und Ziel, SimBrief, Optimieren, nächste Flugplätze, Export und Ablage für das FMS."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from . import changes, navdata, route_export
from .airports import load_index
from .geo import distance_m
from .net import reason, urlopen
from .osm import USER_AGENT
from .route import Route, Waypoint, _checked
from .settings import save_settings

if TYPE_CHECKING:
    from .server import AppState

SIMBRIEF = "https://www.simbrief.com/api/xml.fetcher.php"


def _airports(st: "AppState") -> list[dict]:
    return [a for a in load_index(st.root, st.cache_dir, st.log).values() if not a["closed"]]


def _airport(st: "AppState", code: str) -> Waypoint:
    code = code.strip().upper()
    if not code:
        raise ValueError("Bitte Start und Ziel als ICAO-Code eingeben, zum Beispiel LEPA.")
    idx = load_index(st.root, st.cache_dir, st.log)
    a = idx.get(code) or next((x for x in idx.values() if x["icao"] == code), None)
    if a is None:
        raise ValueError(f"Den Flugplatz {code} kennt deine X-Plane-Installation nicht.")
    return _point(a)


def _point(a: dict) -> Waypoint:
    return Waypoint(a["lat"], a["lon"], a["icao"] or a["id"], float(a["elev"]), True)


def _named(st: "AppState", r: Route) -> Route:
    if not r.points:
        raise ValueError("Die Route braucht mindestens zwei Punkte.")
    _checked(r.points)
    base = route_export.base_name(r, _airports(st))
    r.name = route_export.next_name(base, st.root / route_export.FMS_DIR, _planned(st))
    return r


def _planned(st: "AppState") -> list[str]:
    """Namen von Flugplänen, die erzeugt sind und beim Importieren ihren Platz brauchen."""
    return [Path(i["name"]).stem for c in changes.all_changes() if c.get("root") == str(st.root)
            for k, g in c["groups"].items() if k == "flightplan" and g["state"] == changes.READY for i in g["items"]]


def api_find(st: "AppState", body: dict) -> dict:
    a, b = _airport(st, str(body.get("from") or "")), _airport(st, str(body.get("to") or ""))
    vfr, cruise = bool(body.get("vfr")), min(60000.0, max(500.0, float(body.get("cruise_ft") or 5000)))
    if (a.lat, a.lon) == (b.lat, b.lon):
        raise ValueError("Start und Ziel sind derselbe Platz. Einen Rundflug zeichnest du am besten auf der Karte ein.")
    return _named(st, navdata.find(st.root, a, b, cruise, vfr)).to_json()


def api_optimize(st: "AppState", body: dict) -> dict:
    """VFR: Punkte in die kürzeste Reihenfolge bringen. IFR: zwischen Start und Ziel über Luftstraßen."""
    r = Route.from_json(body["route"])
    if len(r.points) < 2:
        raise ValueError("Die Route braucht mindestens zwei Punkte.")
    before = r.length_m()
    if body.get("vfr"):
        new = Route(navdata.shorten(r.points), r.name, r.cruise_ft, True)
        saved = (before - new.length_m()) / 1852
        note = f"Reihenfolge geändert, {saved:.1f} NM kürzer.".replace(".", ",", 1) if saved > 0.1 else "Die Reihenfolge ist schon die kürzeste."
    else:
        if distance_m((r.points[0].lon, r.points[0].lat), (r.points[-1].lon, r.points[-1].lat)) < 1000:
            raise ValueError("Ein Rundkurs lässt sich nicht über Luftstraßen legen. Bitte VFR wählen oder ein anderes Ziel setzen.")
        new = navdata.find(st.root, r.points[0], r.points[-1], float(body.get("cruise_ft") or 10000), False)
        note = new.notes[-1]
    return {"route": _named(st, new).to_json(), "before_nm": round(before / 1852, 1), "after_nm": round(new.length_m() / 1852, 1), "note": note}


def api_nearest(st: "AppState", body: dict) -> dict:
    """Die drei nächstgelegenen Flugplätze mit Landebahn."""
    lat, lon = float(body["lat"]), float(body["lon"])
    near = sorted((distance_m((a["lon"], a["lat"]), (lon, lat)), a["id"], a) for a in _airports(st)
                  if a["cls"] not in ("heli", "water") and abs(a["lat"] - lat) < 6)[:3]
    return {"airports": [{"icao": a["icao"] or a["id"], "name": a["name"], "nm": round(d / 1852, 1), "lat": a["lat"], "lon": a["lon"],
                          "elev": a["elev"], "runway_m": max((r["length"] for r in a["rwy"]), default=0)} for d, _, a in near]}


def api_name(st: "AppState", body: dict) -> dict:
    return {"name": _named(st, Route.from_json(body["route"])).name}


def _num(v: object) -> float | None:
    try:
        return float(str(v))
    except ValueError:
        return None


def parse_simbrief(d: dict) -> Route:
    """Letzten Flugplan eines SimBrief-Kontos (JSON) in eine Route wandeln."""
    def airport(x: dict) -> Waypoint:
        lat, lon = _num(x.get("pos_lat")), _num(x.get("pos_long"))
        if lat is None or lon is None:
            raise ValueError("Der SimBrief-Flugplan enthält keine Positionen.")
        return Waypoint(lat, lon, str(x.get("icao_code") or ""), _num(x.get("elevation")), True)

    a, b = airport(d.get("origin") or {}), airport(d.get("destination") or {})
    fixes = (d.get("navlog") or {}).get("fix") or []
    mid = []
    for f in [fixes] if isinstance(fixes, dict) else fixes:
        lat, lon, ident = _num(f.get("pos_lat")), _num(f.get("pos_long")), str(f.get("ident") or "")
        if lat is None or lon is None or ident in ("TOC", "TOD", a.name, b.name) or f.get("type") == "apt":
            continue
        kind = {"vor": "vor", "ndb": "ndb", "wpt": "fix"}.get(str(f.get("type")), "")
        via = str(f.get("via_airway") or "")
        mid.append(Waypoint(lat, lon, ident, _num(f.get("altitude_feet")), False, kind, via if re.fullmatch(r"[A-Z]{1,2}\d{1,4}[A-Z]?", via) else "DCT"))
    g = d.get("general") or {}
    return Route([a, *mid, b], cruise_ft=_num(g.get("initial_altitude")), vfr=False, notes=["Letzter Flugplan aus SimBrief."])


def api_simbrief(st: "AppState", body: dict) -> dict:
    user = str(body.get("user") or "").strip()
    if not re.fullmatch(r"[\w.@ -]{2,60}", user):
        raise ValueError("Bitte den SimBrief-Benutzernamen oder die Pilot-ID eingeben.")
    q = {"userid" if user.isdigit() else "username": user, "json": "1"}
    req = urllib.request.Request(f"{SIMBRIEF}?{urllib.parse.urlencode(q)}", headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
        if not isinstance(d, dict):
            raise ValueError("kein Flugplan")
    except urllib.error.HTTPError as ex:
        if ex.code == 400:
            raise ValueError("SimBrief kennt diesen Benutzer nicht oder er hat noch keinen Flugplan erstellt.") from ex
        raise ValueError(f"SimBrief {reason(ex)}") from ex
    except (OSError, ValueError) as ex:
        raise ValueError(f"SimBrief {reason(ex)}") from ex
    st.settings["simbrief_user"] = user
    save_settings(st.settings)
    return _named(st, parse_simbrief(d)).to_json()


def _cycle(st: "AppState") -> str:
    try:
        return navdata.load(st.root).cycle
    except (OSError, ValueError):
        return ""


def api_export(st: "AppState", body: dict) -> dict:
    r, fmt = _named(st, Route.from_json(body["route"])), str(body["format"])
    text = route_export.write(r, fmt, r.name, _cycle(st) if fmt == "fms" else "")
    if st.pick_folder is None:                  # im Browser lädt die Seite die Datei herunter
        return {"file": f"{r.name}.{fmt}", "text": text}
    folder = st.pick_folder(str(st.settings.get("export_dir") or Path.home()))
    if not folder:
        return {"file": "", "text": None}
    f = Path(folder) / f"{r.name}.{fmt}"
    n = 1
    while f.exists():                           # nie eine vorhandene Datei überschreiben
        n += 1
        f = Path(folder) / f"{r.name}_{n}.{fmt}"
    f.write_text(text, encoding="utf-8", newline="\n")
    st.settings["export_dir"] = str(folder)
    save_settings(st.settings)
    return {"file": f.name, "saved": str(f)}


def _put_plan(st: "AppState", c: changes.Change, r: Route, text: str) -> None:
    f = c.folder / f"{r.name}.fms"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8", newline="\n")
    changes.set_file(c, "flightplan", f, st.root / route_export.FMS_DIR / f.name)


def add_flightplan(st: "AppState", c: changes.Change, r: Route) -> None:
    """Die Route zu den Orthos derselben Änderung legen. Beim Import landet sie damit im FMS."""
    if len(r.points) < 2 or "flightplan" in c["groups"]:    # Umgebung eines Flughafens, oder schon vor einem Abbruch geschrieben
        return
    r = _named(st, r)
    text = route_export.write(r, "fms", r.name, _cycle(st))
    folder = st.root / route_export.FMS_DIR
    same = next((f for f in sorted(folder.glob(f"{route_export.PREFIX}*.fms")) if f.read_bytes() == text.encode()), None)
    if same:
        st.log(f"Der Flugplan liegt schon als „{same.stem}“ im FMS.")
        return
    _put_plan(st, c, r, text)
    st.log(f"Flugplan {r.name} geschrieben")


def api_save_fms(st: "AppState", body: dict) -> dict:
    """Flugplan dort ablegen, wo ihn das FMS im Simulator findet. Steht wie alles andere im Änderungsprotokoll."""
    r = _named(st, Route.from_json(body["route"]))
    text = route_export.write(r, "fms", r.name, _cycle(st))
    c = changes.new(st.settings, st.root, f"Flugplan {r.name}")
    try:
        _put_plan(st, c, r, text)
        changes.import_groups(c, ["flightplan"], st.settings, st.root, st.log)
    except BaseException:
        if c["groups"].get("flightplan", {}).get("state") != changes.ACTIVE:
            changes.discard(c)
        raise
    return {"name": r.name, "file": str(st.root / route_export.FMS_DIR / f"{r.name}.fms")}


ROUTES = {"/api/route/find": api_find, "/api/route/optimize": api_optimize, "/api/route/nearest": api_nearest, "/api/route/name": api_name,
          "/api/route/simbrief": api_simbrief, "/api/route/export": api_export, "/api/route/save_fms": api_save_fms}
