"""Landmarken in einem Kartenausschnitt oder entlang einer Route finden.

Vorschläge kommen aus dem eigenen Katalog und aus OpenStreetMap (Overpass). Für häufige Bauformen gibt es Vorlagen
(Leuchtturm, Sendeturm, Schornstein, ...). Kirchen, Hochhäuser und andere Einzelbauten werden nur vorgeschlagen, wenn
OpenStreetMap ihre Form kennt. Schleusen, Stadien, Industrieanlagen, Kraftwerke und Häfen werden auf Wunsch gesucht
und von landmark_sites aus der Karte aufgebaut."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import landmark_sites, landmarks
from .geo import distance_m, point_in_ring
from .landmarks import Box, Entry
from .net import reason, urlopen
from .osm import USER_AGENT, join_rings

Log = Callable[[str], None]
MIRRORS = ("https://overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter", "https://overpass.private.coffee/api/interpreter")
STATES = ("importiert", "vorhanden", "einfach", "fehlt")   # jeder Status, den die Oberfläche beschriften muss
MAX_KM = 650.0
LIMIT = 60
SITE_LIMIT = 40
TALL_BUILDING = 80.0                            # ab hier genügt der Grundriss, darunter braucht es 3D-Teile
KINDS = {"lighthouse": "Leuchttürme", "windmill": "Windmühlen", "water_tower": "Wassertürme", "chimney": "Schornsteine",
         "cooling": "Kühltürme", "communication": "Sendetürme", "observation": "Aussichtstürme",
         "building": "Kirchen, Schlösser und Hochhäuser"}
# Wörter in Modellnamen anderer Pakete, die dieselbe Art von Bauwerk zeigen
CATS = {"lock": "Schleusen", "sights": "Wahrzeichen", "stadium": "Stadien", "industry": "Industrie und Kraftwerke", "harbour": "Häfen",
        "attraction": "Sehenswürdigkeiten", "church": "Kirchen", "heliport": "Heliports"}        # Reihenfolge wie in der Oberfläche
CAT_COLORS = {"lock": "#4fd0ff", "sights": "#ffd45e", "stadium": "#ff8fb0", "industry": "#ff9d5c", "harbour": "#9fe07a",
              "attraction": "#c79bff", "church": "#e3c3a0", "heliport": "#4fe0bd"}
SITE_CAT = {"lock": "lock", "stadium": "stadium", "industry": "industry", "power": "industry", "harbour": "harbour",
            "church": "church", "heliport": "heliport", "attraction": "attraction"}
GROUNDS = ("industry", "power", "harbour")      # Gelände: Was in ihrem Umriss liegt, geht in ihnen auf
TAKEN = ("chimney", "cooling", "water_tower", "communication", "building", *GROUNDS)     # nur was die Vorlage der Anlage auch baut
SAME = {"church": r"church|cathedral|chapel|kirche|kapelle|_dom_", "heliport": r"heli", "attraction": r"castle|schloss|(?<![a-z])burg|monument|denkmal",
        "lock": r"schleuse|sluice|ecluse|canal_?lock|ship_?lock", "stadium": r"stadi|arena|soccer", "industry": r"(?!)", "power": r"(?!)", "harbour": r"(?!)",
        "lighthouse": r"light_?house|leuchtturm|\bfar[oe]?_|phare", "windmill": r"wind_?mill|muehle|molino", "water_tower": r"water_?tower|wasserturm",
        "chimney": r"chimney|smoke_?stack|schornstein|kamin", "cooling": r"cooling", "communication": r"tv_?tower|radio_?tower|antenna|sendeturm|"
        r"fernsehturm|\bmast|telecom|comm_?tower", "observation": r"tower|turm|torre",
        "building": r"church|cathedral|kirche|dom_|castle|schloss|minster|abbey|palace|tower|skyscraper|temple"}


def span_km(box: Box) -> float:
    s, w, n, e = box
    lat = (s + n) / 2
    return max(distance_m((w, lat), (e, lat)), distance_m((w, s), (w, n))) / 1000


def _race(query: str, log: Log, timeout: float = 50) -> dict:
    """Mehrere Overpass-Server gestaffelt fragen, die erste brauchbare Antwort zählt. Nach timeout Sekunden ist Schluss."""
    end = time.monotonic() + timeout
    found: list[dict] = []
    problems: list[str] = []
    done = threading.Event()                    # eine Antwort ist da oder ein Server ist ausgefallen

    def ask(url: str) -> None:
        host = url.split("/")[2]
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode(), headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read())
            if "error" in str(d.get("remark", "")).lower():
                raise ValueError("Abfrage zu groß oder Server überlastet")
            found.append(d)
        except (OSError, ValueError) as ex:
            problems.append(f"{host} {reason(ex)}")
        done.set()

    asked = (*MIRRORS, MIRRORS[1])              # der zuverlässigste bekommt eine zweite Gelegenheit
    for i, url in enumerate(asked):
        threading.Thread(target=ask, args=(url,), daemon=True).start()
        if i < len(MIRRORS):                    # nach 4 Sekunden oder einem Ausfall gleich den nächsten fragen
            done.wait(4)
        else:
            end = max(end, time.monotonic() + 1)
            while not found and len(problems) <= i and (left := end - time.monotonic()) > 0:
                done.wait(left)
                done.clear()
        done.clear()
        if found:
            break
    if not found:
        for p in problems:
            log("  " + p)
        raise ValueError("OpenStreetMap antwortet gerade nicht. Bitte in ein paar Minuten noch einmal versuchen.")
    return found[0]


def _keep(cache: Path, query: str, ask: Callable[[], dict]) -> dict:
    """Antwort zwei Wochen lang wiederverwenden."""
    f = cache / "landmarken" / f"suche_{hashlib.sha1(query.encode()).hexdigest()[:20]}.json"
    if f.is_file() and time.time() - f.stat().st_mtime < 14 * 86400:
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            pass
    d = ask()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d), encoding="utf-8")
    return d


def _cached(cache: Path, query: str, log: Log, timeout: float = 50) -> dict:
    return _keep(cache, query, lambda: _race(query, log, timeout))


WIKIDATA = "https://query.wikidata.org/sparql"
_WD_KINDS = {"Q39715": {"man_made": "lighthouse"}, "Q1440300": {"man_made": "tower", "tower:type": "observation"},
             "Q11166728": {"man_made": "communications_tower"}, "Q1068623": {"man_made": "communications_tower"},
             "Q1798641": {"man_made": "communications_tower"}, "Q170477": {"man_made": "chimney"}, "Q193886": {"man_made": "cooling_tower"}}


def _wikidata(cache: Path, box: Box, log: Log) -> list[dict]:
    """Türme, Leuchttürme und Schornsteine mit bekannter Höhe aus Wikidata, in der Form der OpenStreetMap-Elemente."""
    s, w, n, e = box
    query = f"""PREFIX hint: <http://www.bigdata.com/queryHints#>
SELECT ?i ?a ?o ?h ?c ?w ?de ?en WHERE {{ hint:Query hint:optimizer "None".
 VALUES ?c {{ {' '.join('wd:' + k for k in _WD_KINDS)} }} ?t wdt:P279* ?c. ?i wdt:P31 ?t.
 ?i p:P2048/psn:P2048/wikibase:quantityAmount ?h. FILTER(?h>=10) ?i p:P625/psv:P625 ?v.
 ?v wikibase:geoLatitude ?a. FILTER(?a>{s:.3f}&&?a<{n:.3f}) ?v wikibase:geoLongitude ?o. FILTER(?o>{w:.3f}&&?o<{e:.3f})
 OPTIONAL {{ ?i wdt:P10689 ?w }} OPTIONAL {{ ?i rdfs:label ?de. FILTER(LANG(?de)="de") }} OPTIONAL {{ ?i rdfs:label ?en. FILTER(LANG(?en)="en") }}
 FILTER NOT EXISTS {{ ?i wdt:P576 ?x }} }} LIMIT 3000"""

    def ask() -> dict:
        req = urllib.request.Request(f"{WIKIDATA}?{urllib.parse.urlencode({'query': query, 'format': 'json'})}", headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(req, timeout=40) as r:
                return json.loads(r.read())
        except (OSError, ValueError) as ex:
            log(f"  query.wikidata.org {reason(ex)}")
            raise ValueError("Wikidata antwortet gerade nicht.") from ex

    out: dict[str, dict] = {}
    for b in _keep(cache, query, ask)["results"]["bindings"]:
        v = {k: x["value"] for k, x in b.items()}
        q = v["i"].rsplit("/", 1)[1]
        tags = {**_WD_KINDS[v["c"].rsplit("/", 1)[1]], "height": v["h"], "name": v.get("de") or v.get("en") or "", "wikidata": q}
        x = {"type": "way", "id": v["w"]} if v.get("w") else {"type": "wikidata", "id": q}
        if q in out and tags["man_made"] == "tower":     # Fernsehtürme sind oft auch als Aussichtsturm eingetragen
            continue
        out[q] = {**x, "source": "Wikidata", "lat": float(v["a"]), "lon": float(v["o"]), "tags": tags}
    return list(out.values())


def _query(areas: list[str], km: float) -> str:
    """Je größer der Ausschnitt, desto auffälliger müssen die Bauwerke sein."""
    tall = '[height~"^([89][0-9]|[1-9][0-9][0-9])"]' if km > 150 else '[height~"^([4-9][0-9]|[1-9][0-9][0-9])"]' if km > 60 else "[height]"
    known = "[wikidata]" if km > 150 else ""
    parts = []
    for where in areas:
        parts += [f'nwr[man_made~"^(tower|communications_tower|chimney|cooling_tower)$"]{tall}{where};',
                  f"nwr[man_made=lighthouse]{known}{where};", f"nwr[building][wikidata]{tall}{where};"]
        if km <= 150:
            parts.append(f'nwr[man_made~"^(water_tower|windmill)$"]{"[wikidata]" if km > 60 else ""}{where};')
    return f"[out:json][timeout:60];({''.join(parts)});out center tags 1500;"


def _site_query(areas: list[str], cats: set[str], km: float) -> str:
    """Größere Anlagen. In großen Ausschnitten zählen nur bekannte (mit Wikidata-Eintrag)."""
    known = "[wikidata]" if km > 40 else ""
    parts, points = [], []
    for where in areas:
        if "lock" in cats:
            parts.append(f'way[lock=yes]{"[maxlength]" if km > 120 else ""}{where};')
        if "stadium" in cats:
            parts += [f"nwr[leisure=stadium]{known}{where};", f"nwr[building=stadium]{known}{where};"]
        if "industry" in cats:
            parts += [f"nwr[power=plant][name]{known}{where};", f"wr[landuse=industrial][name]{known}{where};", f"wr[man_made=works][name]{known}{where};"]
        if "harbour" in cats:
            few = "[wikidata]" if km > 120 else ""
            parts += [f"wr[landuse=harbour]{few}{where};", f"wr[industrial=port]{few}{where};", f'wr[landuse=industrial][name~"hafen|harbou?r|port",i]{few}{where};']
        if "church" in cats:
            parts += [f'wr[building~"^(church|cathedral|chapel)$"][name]{known}{where};', f"wr[amenity=place_of_worship][religion=christian][building][name]{known}{where};"]
        if "attraction" in cats:
            parts += [f'wr[historic~"^(castle|monument)$"][name]{known}{where};', f'wr[building~"^(castle|palace)$"][name]{known}{where};',
                      f"wr[tourism=attraction][building][name]{known}{where};"]
        if "heliport" in cats:
            parts.append(f'wr[aeroway~"^(helipad|heliport)$"]{where};')
            points.append(f'node[aeroway~"^(helipad|heliport)$"]{where};')
    nodes = f"({''.join(points)});out body 500;" if points else ""      # Punkte haben bei „out tags“ keine Lage
    return f"[out:json][timeout:60];({''.join(parts)});out tags bb 3000;{nodes}"


def _site_kind(t: dict) -> str | None:
    if t.get("lock") == "yes":
        return "lock"
    if t.get("aeroway") in ("helipad", "heliport"):
        return "heliport"
    if t.get("leisure") == "stadium" or t.get("building") == "stadium":
        return "stadium"
    if t.get("power") == "plant":
        return None if re.search("solar|wind", t.get("plant:source", "")) else "power"
    if t.get("building") in landmark_sites.NAVES or t.get("amenity") == "place_of_worship" and t.get("religion") == "christian" and "building" in t:
        return "church"
    if not t.get("landuse") and t.get("man_made") != "works" and (t.get("historic") in ("castle", "monument")
                                                                  or t.get("building") in ("castle", "palace")
                                                                  or t.get("tourism") == "attraction" and "building" in t):
        return "attraction"
    if t.get("landuse") == "harbour" or t.get("industrial") == "port" or re.search(r"hafen\b|harbou?r\b|\bport\b", t.get("name", ""), re.I):
        return "harbour"
    return "industry" if t.get("landuse") == "industrial" or t.get("man_made") == "works" else None


def _chamber_name(t: dict) -> str:
    """„Große Kammer Schleuse Datteln“ -> „Schleuse Datteln“"""
    name = t.get("lock_name") or t.get("lock:name") or ""
    m = re.search(r"\b\w*(?:schleuse|sluis|lock|écluse)\b.*", name, re.I)
    name = m.group(0) if m and re.search(r"kammer|^(große|kleine|nord|süd|ost|west|alte|neue)", name, re.I) else name
    return re.sub(r"[\s,(-]*(?:(?:große|kleine|nördliche|südliche|östliche|westliche|nord|süd|ost|west|neue|alte)[\s-]*)?kammer\)?$", "", name, flags=re.I).strip(" ,-(")


def _sites(data: list[dict], cats: set[str]) -> list[Entry]:
    """Schleusen (Kammern zusammengefasst), Stadien, Anlagen und Häfen aus der Antwort auf _site_query."""
    out: list[Entry] = []
    locks: list[dict] = []
    for x in data:
        t, b = x.get("tags") or {}, x.get("bounds")
        kind = _site_kind(t)
        if kind is None or SITE_CAT[kind] not in cats or not (b or "lat" in x):
            continue
        s, w, n, e = (b["minlat"], b["minlon"], b["maxlat"], b["maxlon"]) if b else (x["lat"], x["lon"]) * 2
        lat, lon = (s + n) / 2, (w + e) / 2
        reach = distance_m((w, s), (e, n)) / 2
        name = t.get("name:de") or t.get("name") or ""
        if kind == "lock":
            locks.append({"id": x["id"], "name": _chamber_name(t), "lat": lat, "lon": lon, "len": max(landmarks._metres(t.get("maxlength")) or 0, 2 * reach),
                          "canal": name, "wide": landmarks._metres(t.get("maxwidth")) or 0})
            continue
        if kind in GROUNDS and reach < 90 or kind == "stadium" and not (name and reach > 55) or kind in ("church", "attraction") and not name:
            continue
        area = {"power": 150, "harbour": 60}.get(kind, 0)
        out.append({"id": f"osm_{x['type']}_{x['id']}", "name": name or {"harbour": "Hafen", "power": "Kraftwerk", "heliport": "Heliport"}.get(kind, "Anlage"),
                    "kind": kind, "lat": round(lat, 7), "lon": round(lon, 7), "reach": round(reach), "osm": f"{x['type']}/{x['id']}", "box": (s, w, n, e),
                    "score": area + min(reach, 1500) / 5 + (200 if "wikidata" in t else 0) + (landmarks._metres(t.get("capacity")) or 0) / 200})
    while locks:
        near, group = [locks.pop(0)], []
        while near:                             # Kammern nebeneinander und Schleusentreppen gehören zusammen
            a = near.pop()
            group.append(a)
            more = [b for b in locks if distance_m((a["lon"], a["lat"]), (b["lon"], b["lat"])) < 160 + (a["len"] + b["len"]) / 4
                    and (not a["name"] or not b["name"] or a["name"] == b["name"])]
            near += more
            locks = [b for b in locks if b not in more]
        name = next((a["name"] for a in group if a["name"]), "")
        canal = next((a["canal"] for a in group if a["canal"]), "")
        lat, lon = sum(a["lat"] for a in group) / len(group), sum(a["lon"] for a in group) / len(group)
        first = min(a["id"] for a in group)
        size = max(a["len"] for a in group)
        out.append({"id": f"osm_way_{first}", "name": name or (canal if "schleuse" in canal.lower() else f"Schleuse {canal}".strip()), "kind": "lock",
                    "lat": round(lat, 7), "lon": round(lon, 7), "chambers": len(group), "osm": f"way/{first}", "size": round(size),
                    "reach": round(max(distance_m((a["lon"], a["lat"]), (lon, lat)) + a["len"] / 2 for a in group)), "score": size + (60 if name else 0)})
    best: dict[tuple, Entry] = {}
    for e in out:                               # Gelände und Tribüne desselben Stadions nur einmal
        k = next((k for k, o in best.items() if o["kind"] == e["kind"] and distance_m((o["lon"], o["lat"]), (e["lon"], e["lat"])) < (250 if e["kind"] == "stadium" else 60)), (e["id"],))
        if k not in best or e["score"] > best[k]["score"]:
            best[k] = e
    for e in best.values():
        e.update(group=CATS[SITE_CAT[e["kind"]]], cat=SITE_CAT[e["kind"]], model="site", source="OpenStreetMap", height=0, estimated=False)
    return sorted(best.values(), key=lambda e: -e["score"])


def fold(items: list[Entry]) -> list[Entry]:
    """Funde im Umriss einer Anlage gehen in ihr auf: Ein Industriegelände ist eine einzige Landmarke.

    outline: Ringe aus (Länge, Breite). Die Anlage nennt die Namen in contains und die OSM-Kennungen in holds. Aufgenommen wird
    nur, was auch ihre Vorlage erfasst (Art und Abstand), damit nichts verloren geht."""
    grounds = sorted((e for e in items if e.get("kind") in GROUNDS and e.get("outline")), key=lambda e: -(e.get("reach") or 0))
    gone: set[str] = set()
    inside: dict[str, list[Entry]] = {}
    for g in grounds:
        if g["id"] in gone:
            continue
        limit = min(landmark_sites.RADIUS[g["kind"]], max(200.0, float(g.get("reach") or 0) + 60))
        for e in items:
            if e is g or e["id"] in gone or e.get("kind") not in TAKEN:
                continue
            at = (e["lon"], e["lat"])
            if distance_m(at, (g["lon"], g["lat"])) <= limit and any(point_in_ring(at, r) for r in g["outline"]):
                gone.add(e["id"])
                inside.setdefault(g["id"], []).append(e)
    out = []
    for e in items:
        if e["id"] in gone:
            continue
        if e["id"] in inside:
            e = {**e, "contains": [x["name"] for x in inside[e["id"]]], "holds": [x["osm"] for x in inside[e["id"]] if x.get("osm")]}
        out.append(e)
    return out


def _outlines(items: list[Entry], cache: Path, log: Log) -> str:
    """Umrisse der Gelände nachladen, in deren Rechteck andere Funde liegen. Ergebnis: Hinweis, falls das nicht ging."""
    need = {e["osm"]: e for e in items if e.get("kind") in GROUNDS and e.get("box")
            and any(x is not e and x.get("kind") in TAKEN and e["box"][0] <= x["lat"] <= e["box"][2] and e["box"][1] <= x["lon"] <= e["box"][3] for x in items)}
    if not need:
        return ""
    ids = {t: ",".join(sorted(o.split("/")[1] for o in need if o.startswith(t + "/"))) for t in ("way", "relation")}
    query = f"[out:json][timeout:30];({''.join(f'{t}(id:{i});' for t, i in ids.items() if i)});out geom;"
    try:
        data = _cached(cache, query, log, 25).get("elements", [])
    except ValueError:
        return "Die Umrisse der Gelände fehlen gerade, einzelne Bauten darauf stehen deshalb getrennt in der Liste."
    line = lambda g: [(p["lon"], p["lat"]) for p in g or [] if p]
    for x in data:
        e = need.get(f"{x.get('type')}/{x.get('id')}")
        if e is None:
            continue
        if x["type"] == "way":
            rings = [line(x.get("geometry"))]
        else:
            rings = join_rings([line(m.get("geometry")) for m in x.get("members", []) if m.get("type") == "way" and (m.get("role") or "outer") == "outer"])
        e["outline"] = [r for r in rings if len(r) > 3 and r[0] == r[-1]]
    return ""


def _kind(t: dict) -> str | None:
    mm, tt = t.get("man_made", ""), t.get("tower:type", "")
    if t.get("building") in ("stadium", "grandstand") or t.get("leisure") == "stadium" or "disused:man_made" in t:
        return None
    if mm in ("lighthouse", "windmill", "water_tower", "chimney"):
        return mm
    if mm == "cooling_tower" or tt == "cooling":
        return "cooling"
    if tt == "bell_tower":
        return "building"
    if mm == "communications_tower" or "communication" in tt:
        return "communication"
    if "observation" in tt or (mm == "tower" and t.get("tourism") == "viewpoint"):
        return "observation"
    return "building" if "building" in t else None


def _profile(kind: str, h: float, t: dict) -> tuple[str, dict, float]:
    """(Vorlage, Parameter, Halbmesser am Boden)"""
    c, light = "concrete", "#cbc7bd"
    if kind == "lighthouse":
        tint = {"red": "#b8493a", "brown": "#a48a6b", "grey": "#b9b6ae", "gray": "#b9b6ae"}.get(t.get("building:colour") or t.get("colour") or "", "#efece4")
        return "lighthouse", {"tint": tint}, max(1.6, h * 0.105)
    if kind == "windmill":
        return "windmill", {}, max(2.6, h * 0.26)
    if kind == "water_tower":
        r = max(2.0, h * 0.09)
        pr = [[r * 1.15, 0, c, light], [r, h * .12, c, light], [r, h * .62, c, light], [r * 2.3, h * .74, c, light], [r * 2.4, h * .93, c, light],
              [r * 0.4, h, "metal", "#7e8587"]]
        return "tower", {"center": [0, 0], "profile": pr}, r * 1.2
    if kind == "chimney":
        r = max(1.5, h * 0.035)
        red, white = ["plain", "#b5422f"], ["plain", "#e9e6df"]
        pr = [[r, 0, c, light], [r * .75, h * .7, c, light]]
        steps = 5 if h >= 90 else 0             # hohe Schornsteine tragen die Tagesmarkierung
        pr += [[r * (.75 - .1 * (i + 1) / steps), h * (.7 + .3 * (i + 1) / steps), *(red if i % 2 == 0 else white)] for i in range(steps)]
        return "tower", {"center": [0, 0], "profile": pr if steps else pr + [[r * .65, h, c, light]]}, r * 1.1
    if kind == "cooling":
        r = h * 0.38
        pr = [[r * (0.62 + 0.38 * abs((y - .78) / .78) ** 1.7), h * y, c, light] for y in (0, .1, .2, .3, .4, .5, .6, .7, .78, .88, 1)]
        return "tower", {"center": [0, 0], "profile": pr, "sides": 48}, r
    steel = t.get("tower:construction") in ("lattice", "guyed_lattice", "guyed_tube") or t.get("material") in ("steel", "metal") \
        or t.get("building:material") == "steel" or t.get("man_made") == "mast"
    if kind == "observation":
        if steel or t.get("material") == "wood" or t.get("building:material") == "wood":
            return "lattice_mast", {"platform": 0.88, "base": max(3.5, h * .16),
                                    **({"tint": "#8d6f50"} if "wood" in (t.get("material"), t.get("building:material")) else {})}, max(2.5, h * .1)
        r = max(1.8, h * 0.085)
        stone = "brick"
        pr = [[r * 1.05, 0, stone, "#b1a58f"], [r, h * .84, stone, "#b1a58f"], [r * 1.25, h * .86, stone, "#a39882"], [r * 1.25, h * .93, stone, "#a39882"],
              [0.1, h, "metal", "#6e6a63"]]
        return "tower", {"center": [0, 0], "profile": pr}, r * 1.1
    if steel and h < 260:
        return "lattice_mast", {}, max(1.2, h * .06)
    r = max(2.0, h * 0.032)                     # Sendeturm aus Beton mit Kanzel und Antenne
    pr = [[r, 0, c, light], [r * .72, h * .55, c, light], [r * 2.2, h * .57, c, "#b7b3a9"], [r * 2.4, h * .6, "windows", "#8b979d"],
          [r * 2.3, h * .625, c, "#b7b3a9"], [r * .6, h * .635, c, light], [r * .5, h * .74, c, light]]
    return "tower", {"center": [0, 0], "profile": pr, "mast": [[h * .74, h * .88, max(.5, r * .3), "#c9482f"], [h * .88, h, max(.3, r * .16), "#e9e6df"]]}, r * 1.1


DEFAULT_H = {"lighthouse": 15.0, "windmill": 11.0, "water_tower": 35.0}
MIN_H = {"chimney": 40.0, "cooling": 40.0, "communication": 40.0, "observation": 15.0, "building": 25.0}


def _entry(x: dict) -> Entry | None:
    t = x.get("tags") or {}
    kind = _kind(t)
    pos = x.get("center") or x
    if kind is None or "lat" not in pos:
        return None
    h = landmarks._metres(t.get("height"))
    guess = h is None or h < 4
    if guess:
        h = DEFAULT_H.get(kind)
    if not h or h < MIN_H.get(kind, 4) or h > 650:
        return None
    name = t.get("name:de") or t.get("name") or ""
    osm = f"{x['type']}/{x['id']}"
    e: Entry = {"id": "osm_" + osm.replace("/", "_"), "name": name, "group": KINDS[kind],
                "kind": kind, "lat": round(pos["lat"], 7), "lon": round(pos["lon"], 7), "height": round(h, 1), "osm": osm,
                "source": x.get("source") or "OpenStreetMap", "estimated": guess, "score": _score(kind, h, t, bool(name))}
    if not name and kind == "building" and h < TALL_BUILDING:
        return None
    if not name:
        e["name"] = {"lighthouse": "Leuchtturm", "windmill": "Windmühle", "water_tower": "Wasserturm", "chimney": "Schornstein",
                     "cooling": "Kühlturm", "communication": "Sendeturm", "observation": "Aussichtsturm", "building": "Gebäude"}[kind]
    if kind == "building":
        e["model"] = "osm_parts"                # Teile werden erst beim Ansehen oder Erzeugen geladen
        return e
    e["model"], e["params"], r = _profile(kind, h, t)
    e["tags"] = {k: t[k] for k in ("tower:construction", "material", "building:material", "colour", "building:colour", "man_made") if k in t}
    c = round(r + 2, 1)
    e["clear"] = [-c, -c, c, c]
    e["note"] = "Vorlage nach Bauart und Höhe, nicht nach dem Original modelliert"
    if e["source"] == "Wikidata":
        e["note"] += ". Die Lage stammt aus Wikidata und kann einige Meter abweichen"
    return e


def _score(kind: str, h: float, t: dict, named: bool) -> float:
    return (h + (40 if "wikidata" in t or "wikipedia" in t else 0) + (45 if kind == "lighthouse" else 0) + (10 if named else 0)
            - (25 if kind == "windmill" else 0))


def with_height(e: Entry, h: float) -> Entry:
    """Geschätzte Höhe ändern: Die Vorlage wird neu berechnet."""
    if e.get("custom") or "kind" not in e or e["kind"] == "building":
        return e
    model, params, r = _profile(e["kind"], h, e.get("tags") or {})
    c = round(r + 2, 1)
    return {**e, "height": h, "model": model, "params": params, "clear": [-c, -c, c, c]}


def complete(e: Entry, cache: Path) -> Entry:
    """Einzelbau: Grundriss und 3D-Teile aus OpenStreetMap ergänzen."""
    if e.get("model") == "site":
        return e
    if e.get("model") != "osm_parts" or (e.get("params") or {}).get("parts"):
        return e
    found = landmarks.buildings_from_osm(landmarks.fetch_osm(e["lat"], e["lon"], cache=cache))
    b = next((x for x in found if x["osm"] == e["osm"]), None) or next(
        (x for x in found if x["detailed"] and distance_m((x["lon"], x["lat"]), (e["lon"], e["lat"])) < 45), None)
    if b is None or not (b["detailed"] or e["height"] >= TALL_BUILDING):
        raise ValueError(f"„{e['name']}“: OpenStreetMap kennt die Form nicht genau genug.")
    new = landmarks.custom_entry(b)
    return {**new, "id": e["id"], "name": e["name"], "group": e["group"], "kind": e["kind"], "custom": False}


def _keep_detailed(items: list[Entry], cache: Path, log: Log) -> list[Entry]:
    """Einzelbauten ohne 3D-Teile weglassen: Ein hochgezogener Grundriss sieht nicht nach dem Bauwerk aus."""
    ask = [e for e in items if e["kind"] == "building"]
    if not ask:
        return items
    around = "".join(f'way["building:part"](around:12,{e["lat"]:.5f},{e["lon"]:.5f});' for e in ask)
    d = _cached(cache, f"[out:json][timeout:50];({around});out center 3000;", log, 25)
    pts = [(p["lon"], p["lat"]) for x in d.get("elements", []) if (p := x.get("center"))]
    good = {e["id"] for e in ask if sum(distance_m(p, (e["lon"], e["lat"])) < 70 for p in pts) >= 2 or e["height"] >= TALL_BUILDING
            and "church" not in e["name"].lower() and "kirche" not in e["name"].lower()}
    return [e for e in items if e["kind"] != "building" or e["id"] in good]


def _near_route(e: Entry, route: list[tuple[float, float]], width: float) -> bool:
    from .geo import to_local
    pts = to_local([(lon, lat) for lat, lon in route], (e["lon"], e["lat"]))
    if len(pts) == 1:
        return math.hypot(*pts[0]) <= width
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        k = min(1, max(0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1)))
        if math.hypot(ax + k * dx, ay + k * dy) <= width:
            return True
    return False


def scan(root: Path, cache: Path, box: Box | None, route: list[tuple[float, float]] | None = None, width_m: float = 5000,
         log: Log = print, ends_only: bool = False, cats: set[str] | None = None) -> dict:
    """Vorschläge samt Prüfung der vorhandenen Szenerie: {items, more}. ends_only: nur im Umkreis von Start und Ziel.
    cats: gesuchte Kategorien (CATS), ohne Angabe nur Wahrzeichen."""
    cats = set(cats or ("sights",)) & set(CATS)
    if route and ends_only:
        ends = list(dict.fromkeys((route[0], route[-1])))
        boxes = [(la - width_m / 111_000, lo - width_m / 111_000 / k, la + width_m / 111_000, lo + width_m / 111_000 / k)
                 for la, lo in ends for k in [max(0.2, math.cos(math.radians(la)))]]
        areas = [f"(around:{width_m:.0f},{la:.4f},{lo:.4f})" for la, lo in ends]
        km = width_m * 2 / 1000
    elif route:
        la, lo = [p[0] for p in route], [p[1] for p in route]
        pad = width_m / 111_000
        k = max(0.2, math.cos(math.radians(sum(la) / len(la))))
        box = (min(la) - pad, min(lo) - pad / k, max(la) + pad, max(lo) + pad / k)
        length = sum(distance_m((a[1], a[0]), (b[1], b[0])) for a, b in zip(route, route[1:])) / 1000
        step = max(1, len(route) // 200)
        line = route[::step] + ([route[-1]] if (len(route) - 1) % step else [])
        areas, boxes = [f"(around:{width_m:.0f}," + ",".join(f"{a:.4f},{b:.4f}" for a, b in line) + ")"], [box]
        km = min(149.0, length * 0.2) if length < 1000 else 200.0
    else:
        s, w, n, e = box
        if not (-85 <= s < n <= 85 and -180 <= w < e <= 180):
            raise ValueError("Der Ausschnitt ist ungültig. Bitte die Karte verschieben oder näher heranzoomen.")
        km = span_km(box)
        if km > MAX_KM:
            raise ValueError(f"Der Ausschnitt ist mit rund {km:.0f} km zu groß. Bitte näher heranzoomen (höchstens {MAX_KM:.0f} km).")
        areas, boxes = [f"({s:.3f},{w:.3f},{n:.3f},{e:.3f})"], [box]

    def inside(x: Entry) -> bool:
        if ends_only and route:
            return any(distance_m((x["lon"], x["lat"]), (lo, la)) <= width_m for la, lo in ends)
        return not route or _near_route(x, route, width_m)

    own = [] if "sights" not in cats else [{**e, "kind": "katalog"} for e in {x["id"]: x for b in boxes for x in landmarks.find_landmarks(b)}.values() if inside(e)]
    log("Suche Landmarken in OpenStreetMap und Wikidata …")
    note = ""
    sites: list[Entry] = []
    extra_note = ""
    with ThreadPoolExecutor(2) as pool:         # Wikidata ist die zweite Quelle, falls die OpenStreetMap-Server überlastet sind
        second = pool.submit(lambda: [x for b in boxes for x in _wikidata(cache, b, log)] if "sights" in cats else [])
        third = pool.submit(lambda: _cached(cache, _site_query(areas, cats, km), log, 50).get("elements", []) if cats - {"sights"} else [])
        try:
            data = _cached(cache, _query(areas, km), log, 35 if km > 60 else 50).get("elements", []) if "sights" in cats else []
        except ValueError as ex:
            data, first = [], ex
        else:
            first = None
        try:
            extra = second.result()
        except ValueError:
            extra = []
            extra_note = "Wikidata antwortet gerade nicht, einige Türme und Schornsteine können fehlen."
        try:
            sites = [e for e in _sites(third.result(), cats) if inside(e)]
        except ValueError as ex:
            extra_note += (" " if extra_note else "") + "Schleusen, Stadien, Industrie und Häfen fehlen, weil OpenStreetMap gerade nicht antwortet. Bitte später noch einmal untersuchen."
            if "sights" not in cats:
                raise ex from None
        if first and not own and not extra and not sites:
            raise first from None
    if first:
        note = "Die Server von OpenStreetMap antworten gerade nicht. " + (
            "Die Vorschläge stammen aus Wikidata, Hochhäuser und Kirchen fehlen. Später noch einmal überprüfen bringt mehr."
            if extra else "Gezeigt werden nur Landmarken aus dem Katalog.")
    found = sorted((e for x in data if (e := _entry(x)) and inside(e)), key=lambda e: -e["score"])
    found += sorted((e for x in extra if (e := _entry(x)) and inside(e)), key=lambda e: -e["score"])
    picked: list[Entry] = []
    for e in found:
        near = 250 if e["source"] == "Wikidata" else 60 if e["kind"] == "building" else 25      # Wikidata ist in der Lage ungenauer
        if not any(abs(o["lat"] - e["lat"]) < .002 and distance_m((o["lon"], o["lat"]), (e["lon"], e["lat"])) < near for o in own + picked):
            picked.append(e)
    picked.sort(key=lambda e: -e["score"])
    more = max(0, len(picked) - LIMIT)
    try:
        picked = _keep_detailed(picked[:LIMIT], cache, log)
    except ValueError:
        picked = [e for e in picked[:LIMIT] if e["kind"] != "building"]
        note = note or "Kirchen und Hochhäuser fehlen, weil OpenStreetMap gerade nur einen Teil beantwortet hat."
    # Eine Kirche oder ein Schloss mit 3D-Teilen steht schon unter den Wahrzeichen: Die genauere Form gewinnt
    known = own + picked
    sites = [s for s in sites if s["cat"] not in ("church", "attraction")
             or not any(o.get("osm") == s["osm"] or distance_m((o["lon"], o["lat"]), (s["lon"], s["lat"])) < 40 for o in known)]
    many = 0
    for c in cats - {"sights"}:                 # jede Kategorie bekommt ihren Platz
        its = [e for e in sites if e["cat"] == c]
        picked += its[:SITE_LIMIT]
        many += max(0, len(its) - SITE_LIMIT)
    more += many
    all_found = own + picked
    outline_note = _outlines(all_found, cache, log)
    note = " ".join(x for x in (note, extra_note, outline_note) if x)
    items = [{**{k: v for k, v in e.items() if k not in ("box", "outline")}, "cat": e.get("cat") or "sights"} for e in fold(all_found)]
    log(f"{len(items)} Landmarken gefunden, vorhandene Szenerie wird geprüft …")
    status = landmarks.check(root, items, cache, log)
    have = landmarks.installed(root)
    for e in items:
        e.update(judge(e, status[e["id"]], have))
    return {"items": items, "more": more, "note": note, "km": round(km)}


def judge(e: Entry, s: dict, have: dict[str, str]) -> dict:
    """Was die Prüfung ergeben hat: importiert | vorhanden | einfach | fehlt, dazu ein Satz für die Liste."""
    if e["id"] in have:
        return {"status": "importiert", "info": f"Schon in X-Plane importiert (Paket „{have[e['id']]}“)."}
    words = SAME.get(e["kind"]) or "|".join(v for k, v in SAME.items() if k not in ("church", "heliport", "attraction"))     # Katalog
    for o in s["objects"]:
        if o["dist"] <= 45 and (re.search(words, o["path"], re.I) or "landmark" in (o["pack"] + o["path"]).lower()):
            return {"status": "vorhanden", "info": f"„{o['pack']}“ zeigt hier schon {Path(o['path']).stem}."}
    solid = [r for r in s["replaced"] if "/details/" not in r["path"]]
    if solid:
        top = max(solid, key=lambda r: r["height"])
        return {"status": "einfach", "info": f"Ersetzt eine einfache Form aus „{top['pack']}“" + (f", {top['height']:.0f} m hoch." if top["height"] > 1 else ".")}
    return {"status": "fehlt", "info": "Dort steht bisher kein Modell."}
