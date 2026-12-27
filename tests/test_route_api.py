"""Routenplaner über seine Server-Aufrufe: Flugplätze, Reihenfolge, Export, Ablage für das FMS, unvollständige Angaben."""
import json
import urllib.error
from datetime import date
from types import SimpleNamespace

import pytest

from airportbuilder import changes, route_api, route_export
from airportbuilder.route import Route, parse_route

from .dsf_fixture import make_xplane
from .e2e.fakenet import Answer, FakeNet


def airport(icao, lat, lon, elev=100, kind=1):
    """Flugplatz mit einer Piste nach Osten, 0,02 Grad lang."""
    return (f"{kind}      {elev} 0 0 {icao} Platz {icao}\n1302 icao_code {icao}\n1302 datum_lat {lat}\n1302 datum_lon {lon}\n"
            f"100 30.00 1 0 0.25 1 2 1 09 {lat:.6f} {lon - .01:.6f} 0 0 2 0 0 0 27 {lat:.6f} {lon + .01:.6f} 0 0 2 0 0 0\n\n")


APT = "I\n1200 Version\n\n" + "".join([
    airport("AAAA", 50, 7, 300), airport("BBBB", 50, 8), airport("CCCC", 50.5, 7.5), airport("DDDD", 51.5, 7.5),
    airport("OSTA", -17, 179.5), airport("WEST", -17, -179.5),
    airport("HELI", 50, 7.1, kind=17).split("100 30")[0] + "102 H1 50.0 7.1 0 15 15 1 0 0 0.25 0\n\n",
    airport("SEEN", 50, 7.11, kind=16).split("100 30")[0] + "101 50.00 0 09 50.0 7.10 27 50.0 7.12\n\n"]) + "99\n"


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(route_export, "_today", lambda: date(2026, 12, 26))
    root = make_xplane(tmp_path)
    (root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat").write_text(APT, encoding="utf-8")
    return SimpleNamespace(root=root, cache_dir=tmp_path / "cache", log=lambda m: None, settings={}, pick_folder=None, pick_save=None)


def point(lat, lon, name="", airport=False, **more):
    return {"lat": lat, "lon": lon, "name": name, "airport": airport, **more}


START, GOAL = point(50, 7, "AAAA", True), point(50, 8, "BBBB", True)
ROUTE = {"points": [START, point(50.1, 7.5, "Burg"), GOAL], "cruise_ft": 3000, "vfr": True}


# ------------------------------------------------------------------ Start und Ziel

def test_direct_route_between_two_airports(st):
    d = route_api.api_find(st, {"from": " aaaa ", "to": "BBBB", "vfr": True, "cruise_ft": 4500})
    assert [(p["name"], round(p["lat"], 3), round(p["lon"], 3), p["alt_ft"], p["airport"]) for p in d["points"]] == [
        ("AAAA", 50.0, 7.0, 300.0, True), ("BBBB", 50.0, 8.0, 100.0, True)]
    assert d["name"] == "APB_AAAABBBB20261226" and d["cruise_ft"] == 4500 and d["vfr"] is True


@pytest.mark.parametrize("asked,flown", [(100, 500), (90000, 60000), (None, 5000)])
def test_cruise_altitude_stays_flyable(st, asked, flown):
    assert route_api.api_find(st, {"from": "AAAA", "to": "BBBB", "vfr": True, "cruise_ft": asked})["cruise_ft"] == flown


@pytest.mark.parametrize("a,b,why", [
    ("", "BBBB", "Bitte Start und Ziel als ICAO-Code eingeben"), ("AAAA", None, "Bitte Start und Ziel als ICAO-Code eingeben"),
    ("AAAA", "XYZQ", "Den Flugplatz XYZQ kennt deine X-Plane-Installation nicht."), ("AAAA", "aaaa", "derselbe Platz"),
    ("OSTA", "WEST", "Routen über die Datumsgrenze werden nicht unterstützt.")])
def test_route_that_cannot_be_found_is_explained(st, a, b, why):
    with pytest.raises(ValueError, match=why):
        route_api.api_find(st, {"from": a, "to": b, "vfr": True})


def test_nearest_airports_are_sorted_by_distance(st):
    """Hubschrauberlandeplatz und Wasserflugplatz liegen näher, zählen aber nicht."""
    d = route_api.api_nearest(st, {"lat": 50, "lon": 7.1})["airports"]
    assert [a["icao"] for a in d] == ["AAAA", "CCCC", "BBBB"]
    # 0,1 Grad Länge auf 50 Grad Nord: 0,1 · 111,32 km · cos 50° = 7,16 km = 3,9 NM
    assert d[0]["nm"] == pytest.approx(3.9, abs=.1) and d[0]["elev"] == 300
    # Piste: 0,02 Grad · 111,32 km · cos 50° = 1431 m
    assert d[0]["runway_m"] == pytest.approx(1431, abs=6)


# ------------------------------------------------------------------ Reihenfolge

def test_shorter_order_is_reported_in_nautical_miles(st):
    pts = [START, point(50, 7.75, "3"), point(50, 7.25, "1"), point(50, 7.5, "2"), GOAL]
    d = route_api.api_optimize(st, {"route": {"points": pts, "vfr": True}, "vfr": True})
    assert [p["name"] for p in d["route"]["points"]] == ["AAAA", "1", "2", "3", "BBBB"]
    # Ein Grad Länge auf 50 Grad Nord sind 71,6 km oder 38,6 NM, vorher 0,75 + 0,5 + 0,25 + 0,5 = 2 Grad
    assert d["after_nm"] == pytest.approx(38.6, abs=.2) and d["before_nm"] == pytest.approx(77.3, abs=.4)
    assert d["note"].startswith("Reihenfolge geändert, 38,") and d["note"].endswith(" NM kürzer.")


def test_best_order_is_left_alone(st):
    d = route_api.api_optimize(st, {"route": ROUTE, "vfr": True})
    assert d["note"] == "Die Reihenfolge ist schon die kürzeste." and d["before_nm"] == d["after_nm"]


@pytest.mark.parametrize("points,vfr,why", [
    ([], True, "mindestens zwei Punkte"), ([START], True, "mindestens zwei Punkte"),
    ([START, GOAL, START], False, "Rundkurs"), ([point(0, 179), point(0, -179)], True, "Datumsgrenze"),
    ([point(91, 0), GOAL], True, "keine gültige Position"), ([point(float("nan"), 0), GOAL], True, "keine gültige Position")])
def test_routes_that_cannot_be_ordered(st, points, vfr, why):
    with pytest.raises(ValueError, match=why):
        route_api.api_optimize(st, {"route": {"points": points}, "vfr": vfr})


# ------------------------------------------------------------------ Export und FMS

def test_name_continues_after_existing_plans(st):
    folder = st.root / "Output" / "FMS plans"
    folder.mkdir(parents=True)
    (folder / "apb_aaaabbbb20261226.fms").write_bytes(b"")
    assert route_api.api_name(st, {"route": ROUTE}) == {"name": "APB_AAAABBBB20261226_2"}
    far = {"points": [point(20, 20, "Oase"), GOAL]}
    assert route_api.api_name(st, {"route": far}) == {"name": "APB_ZZZZBBBB20261226"}     # kein Platz in der Nähe


@pytest.mark.parametrize("points,why", [([], "mindestens zwei Punkte"), ([START], "mindestens zwei Punkte"), ([point(0, 179), point(0, -179)], "Datumsgrenze")])
@pytest.mark.parametrize("call", ["api_export", "api_save_fms"])
def test_unfinished_route_is_neither_exported_nor_saved(st, call, points, why):
    before = sorted(st.root.rglob("*"))
    with pytest.raises(ValueError, match=why):
        getattr(route_api, call)(st, {"route": {"points": points}, "format": "gpx"})
    assert sorted(st.root.rglob("*")) == before and changes.all_changes() == []


def test_name_without_points_is_an_error_people_understand(st):
    with pytest.raises(ValueError, match="mindestens zwei Punkte"):
        route_api.api_name(st, {"route": {"points": []}})


def test_export_without_a_window_returns_the_text(st):
    d = route_api.api_export(st, {"route": ROUTE, "format": "gpx"})
    assert d["file"] == "APB_AAAABBBB20261226.gpx"
    assert [(p.lat, p.lon) for p in parse_route("x.gpx", d["text"]).points] == [(50, 7), (50.1, 7.5), (50, 8)]


def test_export_goes_where_the_user_says(st, tmp_path):
    out = tmp_path / "Export"
    out.mkdir()
    (out / "ohne.kml").write_bytes(b"alt")
    asked, answers = [], [str(out / "Mein Flug.kml"), str(out / "ohne"), ""]
    st.pick_save = lambda start, name: asked.append((start, name)) or answers.pop(0)
    export = lambda: route_api.api_export(st, {"route": ROUTE, "format": "kml"})      # noqa: E731
    assert export() == {"file": "Mein Flug.kml", "saved": str(out / "Mein Flug.kml")}
    assert b"<kml" in (out / "Mein Flug.kml").read_bytes()
    # Fehlt die Endung, kommt sie dazu. Nach diesem Namen hat das Fenster nicht gefragt, also wird nichts überschrieben
    assert export()["file"] == "ohne_2.kml" and (out / "ohne.kml").read_bytes() == b"alt"
    assert asked[0][1] == "APB_AAAABBBB20261226.kml" and asked[1][0] == str(out)      # beim zweiten Mal steht der letzte Ordner schon da
    assert export() == {"file": "", "text": None} and len(list(out.iterdir())) == 3


def test_plan_lands_where_the_fms_finds_it(st):
    d = route_api.api_save_fms(st, {"route": ROUTE})
    f = st.root / "Output" / "FMS plans" / "APB_AAAABBBB20261226.fms"
    assert d == {"name": "APB_AAAABBBB20261226", "file": str(f)}
    lines = f.read_bytes().decode().splitlines()
    assert lines[3:6] == ["ADEP AAAA", "ADES BBBB", "NUMENR 3"]
    assert lines[7] == "28 +50.100_+007.500 DRCT 3000.000000 50.100000 7.500000"
    c, = changes.all_changes()
    assert c["groups"]["flightplan"]["state"] == "importiert"


def test_plan_that_cannot_be_written_leaves_nothing_behind(st, monkeypatch):
    def fail(*a, **k):
        raise OSError(28, "Platte voll")
    monkeypatch.setattr(changes, "import_groups", fail)
    with pytest.raises(OSError):
        route_api.api_save_fms(st, {"route": ROUTE})
    assert changes.all_changes() == [] and not list(st.root.rglob("*.fms"))


def test_plan_waiting_for_its_import_keeps_its_name(st):
    c = changes.new(st.settings, st.root, "Route")
    route_api.add_flightplan(st, c, Route.from_json(ROUTE))
    assert c["groups"]["flightplan"]["count"] == "APB_AAAABBBB20261226.fms" and not list((st.root / "Output" / "FMS plans").glob("*.fms"))
    assert route_api.api_save_fms(st, {"route": {**ROUTE, "cruise_ft": 5000}})["name"] == "APB_AAAABBBB20261226_2"
    changes.import_groups(c, ["flightplan"], st.settings, st.root, st.log)
    assert (st.root / "Output" / "FMS plans" / "APB_AAAABBBB20261226.fms").is_file()


def test_same_plan_is_not_written_twice(st):
    route_api.api_save_fms(st, {"route": ROUTE})
    c = changes.new(st.settings, st.root, "Route")
    route_api.add_flightplan(st, c, Route.from_json(ROUTE))
    assert "flightplan" not in c["groups"]


# ------------------------------------------------------------------ SimBrief

def test_simbrief_account_is_remembered_after_success(st, monkeypatch):
    net = FakeNet.install(monkeypatch)
    d = route_api.api_simbrief(st, {"user": " 123456 "})
    assert "userid=123456" in net.calls[-1] and st.settings["simbrief_user"] == "123456" and d["vfr"] is False
    route_api.api_simbrief(st, {"user": "Uebung"})
    assert "username=Uebung" in net.calls[-1]


@pytest.mark.parametrize("user", ["", "x", "a/b", "ä&b"])
def test_impossible_simbrief_account_is_not_asked_for(st, monkeypatch, user):
    net = FakeNet.install(monkeypatch)
    with pytest.raises(ValueError, match="SimBrief-Benutzernamen"):
        route_api.api_simbrief(st, {"user": user})
    assert net.calls == []


@pytest.mark.parametrize("answer,why", [
    ({}, "keine Positionen"), ([], "unverständliche Antwort"), ({"origin": {"pos_lat": "x", "pos_long": "7"}, "destination": {}}, "keine Positionen"),
    ({"origin": {"pos_lat": "0", "pos_long": "179"}, "destination": {"pos_lat": "0", "pos_long": "-179"}}, "Datumsgrenze")])
def test_incomplete_simbrief_plan(st, monkeypatch, answer, why):
    net = FakeNet.install(monkeypatch)
    monkeypatch.setattr(net, "_simbrief", lambda url, *a: Answer(url, json.dumps(answer).encode()))
    with pytest.raises(ValueError, match=why):
        route_api.api_simbrief(st, {"user": "Uebung"})


def test_unknown_simbrief_account_is_told_apart_from_an_outage(st, monkeypatch):
    net = FakeNet.install(monkeypatch)

    def refuse(url, *a):
        raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)
    monkeypatch.setattr(net, "_simbrief", refuse)
    with pytest.raises(ValueError, match="SimBrief kennt diesen Benutzer nicht"):
        route_api.api_simbrief(st, {"user": "Uebung"})
    assert "simbrief_user" not in st.settings


def test_simbrief_plan_with_a_single_fix():
    ap = lambda n, la: {"icao_code": n, "pos_lat": str(la), "pos_long": "7"}  # noqa: E731
    fix = {"ident": "MITTE", "type": "vor", "pos_lat": "50.5", "pos_long": "7.1", "via_airway": "DCT"}
    r = route_api.parse_simbrief({"origin": ap("AAAA", 50), "destination": ap("BBBB", 51), "navlog": {"fix": fix}})
    assert [(p.name, p.kind) for p in r.points] == [("AAAA", ""), ("MITTE", "vor"), ("BBBB", "")] and r.cruise_ft is None
