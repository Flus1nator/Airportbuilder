"""Vorlagen für Landmarken aus der Karte: Schleusen, Stadien, Industrie und Häfen mit nachgerechneten Maßen."""

import math

import pytest
from PIL import Image

from airportbuilder import landmark_sites, landmarks, photomodel

LAT, LON = 51.66, 7.0
MX, MY = 111320 * math.cos(math.radians(LAT)), 111320
LOCK_ENTRY = {"name": "Schleuse Testdorf", "lat": LAT, "lon": LON, "cat": "lock", "id": "way/1"}


def ring_way(length, width, turn=0.0, step=None, ident=1, **tags):
    """Geschlossener Umriss um die Mitte, turn Grad gegen den Uhrzeigersinn aus der Ostrichtung gedreht.
    step unterteilt die Kanten wie bei fein gezeichneten Wänden."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    corners = [(-length / 2, -width / 2), (length / 2, -width / 2), (length / 2, width / 2), (-length / 2, width / 2)]
    pts = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        n = max(1, int(math.dist((ax, ay), (bx, by)) // step)) if step else 1
        pts += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    geo = [(LON + (x * c - y * s) / MX, LAT + (x * s + y * c) / MY) for x, y in [*pts, pts[0]]]
    return {"osm": f"way/{ident}", "tags": tags, "pts": geo, "closed": True, "inner": []}


def parts(recipe):
    bodies = recipe["bodies"]
    return ([b for b in bodies if "Kammerwand" in b["name"]], [b["x"] for b in bodies if "Tor" in b["name"]],
            [b for b in bodies if b["name"].startswith("Wasser")])


def test_lock_mapped_as_a_ring():
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [ring_way(length=220, width=12, waterway="lock", lock="yes")])
    walls, gates, water = parts(recipe)
    assert len(walls) == 2 and all(210 <= max(b["l"], b["w"]) <= 235 for b in walls)
    assert max(gates) - min(gates) > 200
    (w,) = water
    assert w["l"] == pytest.approx(220, abs=.5) and w["w"] == pytest.approx(12.4, abs=.2)
    photomodel.build(photomodel.check(recipe))


@pytest.mark.parametrize("turn,heading", [(30, 150), (90, 90), (-20, 20)])
def test_turned_ring_with_many_points(turn, heading):
    way = ring_way(length=190, width=25, turn=turn, step=10, waterway="canal", lock="yes")
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [way])
    walls, gates, water = parts(recipe)
    (w,) = water
    assert w["l"] == pytest.approx(190, abs=.5) and w["w"] == pytest.approx(25.4, abs=.2)
    assert recipe["site"]["heading"] % 180 == pytest.approx(heading % 180, abs=.5)
    assert abs(w["x"]) < .5 and abs(w["y"]) < .5 and abs(w["rot"]) < .5
    assert max(gates) - min(gates) == pytest.approx(190, abs=1)


def test_ring_and_centre_line_give_one_chamber():
    line = {"osm": "way/2", "tags": {"waterway": "canal", "lock": "yes"}, "closed": False, "inner": [],
            "pts": [(LON - 100 / MX, LAT), (LON + 100 / MX, LAT)]}
    area = ring_way(length=220, width=12, waterway="lock", lock="yes")
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [area, line])
    assert [b["l"] for b in parts(recipe)[2]] == [pytest.approx(200, abs=.5)]


# ------------------------------------------------------------------ Kartenausschnitt in Metern um die Mitte

def m(value):
    """Meter mit 0,3 % Spielraum: So weit liegen zwei übliche Umrechnungen von Grad in Meter auseinander."""
    return pytest.approx(value, rel=.003, abs=.02)


def spot(x, y):
    return LON + x / MX, LAT + y / MY


def node(x, y, ident=1, **tags):
    return {"osm": f"node/{ident}", "tags": tags, "pts": [spot(x, y)], "closed": False, "inner": []}


def line(a, b, ident=1, **tags):
    return {"osm": f"way/{ident}", "tags": tags, "pts": [spot(*a), spot(*b)], "closed": False, "inner": []}


def block(x, y, length, width, ident=1, **tags):
    """Rechteck, Seiten in Ost- und Nordrichtung."""
    a, b = length / 2, width / 2
    pts = [spot(x + u, y + v) for u, v in ((-a, -b), (a, -b), (a, b), (-a, b), (-a, -b))]
    return {"osm": f"way/{ident}", "tags": tags, "pts": pts, "closed": True, "inner": []}


def entry(**more):
    return {"name": "Anlage Testdorf", "lat": LAT, "lon": LON, "id": "way/1", **more}


def named(recipe, word):
    return [b for b in recipe["bodies"] if b["name"].startswith(word)]


def top(b):
    return b["z"] + b["h"]


# ------------------------------------------------------------------ Schleusen

LOCK = {"waterway": "canal", "lock": "yes"}


def test_lock_from_a_centre_line_and_its_gates():
    """Mittellinie 200 m, Tore 90 m links und 85 m rechts der Mitte, 12 m breit: Die Kammer reicht von Tor zu Tor."""
    near = [line((-100, 0), (100, 0), maxwidth="12", **LOCK), node(-90, 0, 2, waterway="lock_gate"), node(85, 0, 3, waterway="lock_gate"),
            block(85, 20, 10, 8, 4, building="yes"), node(300, 0, 5, waterway="lock_gate")]
    recipe, notes = landmark_sites.lock(LOCK_ENTRY, near)
    walls, gates, (water,) = parts(recipe)
    assert (water["l"], water["w"]) == (m(175), 12.4) and water["x"] == m(-2.5) and water["y"] == m(0)
    assert sorted(gates)[0] == m(-90) and sorted(gates)[-1] == m(85)
    # Wände: je 5 m länger als die Kammer, 3 m dick, 1,2 m über und 2,5 m unter dem Boden
    assert [(b["l"], b["w"], b["h"], b["z"]) for b in walls] == [(m(185), 3.0, 3.7, -2.5)] * 2
    assert sorted(b["y"] for b in walls) == [m(-7.7), m(7.7)]
    # Das Hubtor steht dort, wo ein Haus steht. Über 150 m Länge sind die Türme 15 m hoch, die Brücke liegt darauf
    towers, (bridge,) = named(recipe, "Torturm"), named(recipe, "Torbrücke")
    assert [(b["h"], b["x"]) for b in towers] == [(15.0, m(85))] * 2 and (bridge["z"], bridge["h"]) == (15.0, 3.0)
    assert notes == ["1 Kammer und 1 Betriebsgebäude nach OpenStreetMap", "Die Höhe der Tortürme ist geschätzt"]


def test_small_lock_without_any_measures():
    """Ohne Breite gelten 10 m, eine kurze Kammer bekommt weder Türme noch dicke Wände."""
    recipe, notes = landmark_sites.lock(LOCK_ENTRY, [line((-20, 0), (20, 0), **LOCK)])
    walls, _, (water,) = parts(recipe)
    assert (water["l"], water["w"]) == (m(40), 10.4) and [b["w"] for b in walls] == [1.2, 1.2] and not named(recipe, "Torturm")
    assert notes == ["1 Kammer und 0 Betriebsgebäude nach OpenStreetMap"]


def test_lock_drawn_as_a_short_mark_uses_its_stated_length():
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [line((-3, 0), (3, 0), maxlength="80", maxwidth="9,5", **LOCK)])
    (water,) = parts(recipe)[2]
    assert water["l"] == m(80) and water["w"] == m(9.9)


@pytest.mark.parametrize("a,b", [((0, -100), (0, 100)), ((0, 100), (0, -100)), ((-100, 0), (100, 0)), ((100, 0), (-100, 0))])
def test_direction_of_drawing_does_not_turn_the_lock_round(a, b):
    """Gegen die Fließrichtung gezeichnet steht die Vorlage trotzdem richtig herum: Kurs zwischen -90 und 90 Grad."""
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [line(a, b, **LOCK)])
    heading = recipe["site"]["heading"]
    assert min(heading, 360 - heading) <= 90.1 and heading % 180 == pytest.approx(90 if a[0] == 0 else 0, abs=.1)


def test_two_chambers_are_told_apart():
    near = [line((-100, 0), (100, 0), 1, maxwidth="12", **LOCK), line((-40, 40), (40, 40), 2, maxwidth="7", **LOCK)]
    recipe, notes = landmark_sites.lock(LOCK_ENTRY, near)
    assert {b["name"]: b["l"] for b in named(recipe, "Wasser")} == {"Wasser große Kammer": m(200), "Wasser kleine Kammer": m(80)}
    assert notes[0].startswith("2 Kammern")


def test_lock_known_only_as_a_basin():
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [block(0, 0, 120, 14, natural="water", water="lock")])
    (water,) = parts(recipe)[2]
    assert water["l"] == m(120) and water["w"] == m(14)


@pytest.mark.parametrize("make,why", [("lock", "keine Schleusenkammer"), ("stadium", "keine Tribünen"), ("industry", "keine auffälligen Bauten"),
                                      ("harbour", "keine auffälligen Bauten"), ("power", "keine auffälligen Bauten")])
def test_empty_map_is_explained(make, why):
    with pytest.raises(ValueError, match=f"„Anlage Testdorf“: OpenStreetMap kennt hier {why}"):
        landmark_sites.MAKERS[make](entry(), [])


# ------------------------------------------------------------------ Stadien

def reach(bodies, axis):
    """Von wo bis wo die Ränge auf der Achse nach Osten reichen (nächster und fernster Schnitt mit y = 0)."""
    hits = []
    for b in bodies:
        turn = math.radians(b["rot"])
        pts = [(b["x"] + u * math.cos(turn) + v * math.sin(turn), b["y"] - u * math.sin(turn) + v * math.cos(turn)) for u, v in photomodel.footprint(b)]
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            if ay * by <= 0 and ay != by:
                hits.append(ax + (bx - ax) * ay / (ay - by))
    hits = [h for h in hits if h > 0]
    return min(hits), max(hits)


def test_stadium_around_its_pitch():
    """Bau 200 x 150 m, Spielfeld 105 x 68 m: 20 Abschnitte mit zwei Rängen, innen 9 m neben dem Feld."""
    near = [block(0, 0, 200, 150, 1, building="stadium", height="30"), block(0, 0, 105, 68, 2, leisure="pitch"),
            node(110, 80, 3, man_made="mast", **{"tower:type": "lighting", "height": "42"})]
    recipe, notes = landmark_sites.stadium(entry(), near)
    low, high, (field,), (mast,) = named(recipe, "Unterrang"), named(recipe, "Oberrang"), named(recipe, "Spielfeld"), named(recipe, "Flutlichtmast")
    assert len(low) == len(high) == 20 and {b["h"] for b in high} == {30.0} and {b["h"] for b in low} == {10.5}
    assert (field["l"], field["w"], field["h"]) == (m(105), m(68), .1)
    assert (mast["x"], mast["h"]) == (m(110), 42.0) and abs(mast["y"]) == m(80)
    assert notes == ["1 Bauteil nach OpenStreetMap"]
    # Der Bau reicht 100 m nach Osten, die Ränge beginnen 9 m neben dem Feld: 52,5 + 9 = 61,5 m und in der Mitte geteilt bei 80,75 m
    assert reach(low, "x") == (m(61.5), m(80.75)) and reach(high, "x") == (m(80.75), m(100))


def test_stadium_without_pitch_or_height_is_a_guess():
    recipe, notes = landmark_sites.stadium(entry(), [block(0, 0, 200, 150, building="stadium")])
    assert {b["h"] for b in named(recipe, "Oberrang")} == {28.0} and notes[-1] == "Höhen teils geschätzt"
    (field,) = named(recipe, "Spielfeld")                                               # übliches Innenfeld 122 x 84 m, ringsum 8 m Rand
    assert (field["l"], field["w"]) == (m(106), m(68))
    recipe, notes = landmark_sites.stadium(entry(), [block(0, 0, 60, 15, building="grandstand", name="Haupttribüne")])
    (stand,) = recipe["bodies"]
    assert (stand["name"], stand["h"]) == ("Haupttribüne", 12.0) and (stand["l"], stand["w"]) == (m(60), m(15))


# ------------------------------------------------------------------ Industrie und Häfen

def test_industry_keeps_what_stands_out():
    near = [block(0, 0, 900, 900, 1, landuse="industrial"),
            node(100, 50, 2, man_made="storage_tank", diameter="30", height="15"),
            block(-100, 0, 20, 20, 3, man_made="silo"),                                         # Fläche 400 m² wie ein Kreis mit 22,6 m
            node(0, 200, 4, man_made="chimney", height="120"),
            node(0, -200, 5, man_made="cooling_tower", height="100", diameter="80"),
            block(200, 0, 100, 50, 6, building="industrial"),                                   # groß, Höhe unbekannt: 14 m
            block(200, 200, 20, 20, 7, building="yes", height="40", name="Kesselhaus"),
            block(300, 0, 20, 20, 8, building="yes"),                                           # klein und unbekannt: bleibt weg
            node(600, 0, 9, man_made="silo"),                                                   # außerhalb der Anlage
            node(50, 0, 10, man_made="storage_tank", location="underground"), node(60, 0, 11, man_made="chimney", disused="yes")]
    recipe, notes = landmark_sites.works(entry(osm="way/1"), near)
    (tank,), (silo,), (chimney,), cooling = (named(recipe, n) for n in ("Tank", "Silo", "Schornstein", "Kühlturm"))
    assert (tank["d"], tank["h"], tank["x"]) == (30.0, 15.0, m(100)) and abs(tank["y"]) == m(50)
    assert (silo["d"], silo["h"], silo["x"]) == (pytest.approx(22.6, abs=.15), 18.0, m(-100))
    assert (chimney["d"], chimney["h"], chimney["top"]) == (5.0, 120.0, .7)
    # Kühlturm aus drei Stücken: unten 80 m, eingeschnürt auf 57,6 und 49,6 m, lückenlos bis 100 m
    assert [(b["d"], b["z"], top(b)) for b in cooling] == [(80.0, 0, 45.0), (57.6, 45.0, 78.0), (49.6, 78.0, pytest.approx(100))]
    (hall,), (boiler,) = named(recipe, "Gebäude"), named(recipe, "Kesselhaus")
    assert (hall["l"], hall["w"], hall["h"]) == (m(100.5), m(50.5), 14.2)      # ringsum 25 cm größer
    assert boiler["h"] == 40.2 and len(recipe["bodies"]) == 8
    # bei gleicher Zahl zuerst, was am meisten auffällt (3 × Höhe + Durchmesser): 380, 365, 76,6 und 75
    assert notes == ["Nur auffällige Bauten: 2 Gebäude, 1 Kühltürme, 1 Schornsteine, 1 Silos, 1 Tanks", "2 Höhen geschätzt"]
    photomodel.build(photomodel.check(recipe))


def test_harbour_crane_points_along_its_outline():
    """Kran 40 m hoch: Portal bis 12 m, Turm bis 33,2 m, Ausleger 44 m lang ab 33,2 m."""
    near = [block(0, 0, 100, 100, 1, landuse="port"), line((150, -20), (150, 20), 2, man_made="crane", height="40"),
            block(20, 0, 50, 20, 3, building="warehouse"), block(-20, 0, 40, 20, 4, building="warehouse")]
    recipe, notes = landmark_sites.MAKERS["harbour"](entry(osm="way/1"), near)
    portal, (tower,), (boom,) = named(recipe, "Kranportal"), named(recipe, "Kranturm"), named(recipe, "Kranausleger")
    assert [b["h"] for b in portal] == [12.0, 12.0] and (tower["z"], top(tower)) == (13.2, pytest.approx(33.2))
    assert (boom["l"], boom["z"]) == (44.0, 33.2) and abs(boom["rot"]) == 90.0          # der Kran steht nordsüd, auch außerhalb der Hafenfläche
    assert boom["x"] == m(150) and abs(boom["y"]) == m(12)
    (shed,) = named(recipe, "Gebäude")                                                  # 1000 m² zählen, 800 m² nicht
    assert shed["l"] == m(50.5) and shed["h"] == 9.2
    assert notes == ["Nur auffällige Bauten: 1 Krane, 1 Gebäude", "1 Höhen geschätzt"]


# ------------------------------------------------------------------ Karte lesen

def test_map_elements_become_shapes():
    nodes = [{"type": "node", "id": i, "lat": LAT + y / MY, "lon": LON + x / MX} for i, (x, y) in enumerate(
        [(0, 0), (100, 0), (100, 100), (0, 100), (40, 40), (60, 40), (60, 60), (40, 60)])]
    way = lambda ident, refs, **t: {"type": "way", "id": ident, "nodes": refs, "tags": t}  # noqa: E731
    data = {"elements": [*nodes, {"type": "node", "id": 9, "lat": LAT, "lon": LON, "tags": {"man_made": "crane"}},
                         way(1, [0, 1, 2]), way(2, [2, 3, 0]), way(3, [4, 5, 6, 7, 4]), way(4, [0, 1], waterway="canal"), way(5, [0, 99], building="yes"),
                         {"type": "relation", "id": 6, "tags": {"type": "multipolygon", "building": "stadium"}, "members": [
                             {"type": "way", "ref": 1, "role": "outer"}, {"type": "way", "ref": 2, "role": "outer"}, {"type": "way", "ref": 3, "role": "inner"},
                             {"type": "way", "ref": 77, "role": "outer"}]}]}
    found = {s["osm"]: s for s in landmark_sites.shapes(data)}
    assert set(found) == {"node/9", "way/4", "relation/6"}                              # Weg 5 hat nur einen bekannten Punkt
    ring = found["relation/6"]
    assert ring["closed"] and landmark_sites._area(ring["pts"]) == pytest.approx(10000, rel=.005)
    assert [round(landmark_sites._area(r)) for r in ring["inner"]] == [m(400)]


def test_unknown_kinds_are_converted_and_known_ones_ask_the_map(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(landmarks, "fetch_osm", lambda lat, lon, radius, cache: asked.append(radius) or {"elements": []})
    with pytest.raises(ValueError, match="keine Schleusenkammer"):
        landmark_sites.design(entry(kind="lock", reach=100), tmp_path)
    with pytest.raises(ValueError, match="keine Schleusenkammer"):
        landmark_sites.design(entry(kind="lock", reach=5000), tmp_path)
    assert asked == [200.0, 300.0]


def test_pointed_roof_stands_on_its_walls(tmp_path):
    """Turm 10 x 10 m, 50 m hoch, davon 20 m Spitze: Mauerwerk bis 30 m, darauf die Dachspitze. Ein Satteldach bleibt ein Bauteil."""
    square = [[-5, -5], [5, -5], [5, 5], [-5, 5]]
    part = lambda **more: {"ring": square, "h": 50, "min": 0, "kind": "brick", "color": "#aa5544", "roof_color": "#334455", "roof_h": 20, **more}  # noqa: E731
    recipe, _ = landmark_sites.design(entry(kind="tower", model="osm_parts", params={"parts": [part(roof="pyramidal")]}), tmp_path)
    (body,), (tip,) = named(recipe, "Bauteil"), named(recipe, "Dachspitze")
    assert (body["l"], body["w"], body["z"], body["h"]) == (10, 10, 0, 30) and (tip["z"], tip["h"], tip["top"]) == (30, 20, .03)
    recipe, _ = landmark_sites.design(entry(kind="tower", model="osm_parts", params={"parts": [part(roof="gabled")]}), tmp_path)
    (body,) = recipe["bodies"]
    assert (body["h"], body["roof"]["type"], body["roof"]["h"]) == (30, "gable", 20)


def catalog(model):
    return next(e for e in landmarks.catalog() if e["model"] == model)


@pytest.mark.parametrize("model", ["osm_parts", "tower", "lighthouse"])
def test_finished_landmark_keeps_its_height(model, tmp_path):
    e = catalog(model)
    recipe, notes = landmark_sites.design(e, tmp_path)
    assert max(top(b) for b in recipe["bodies"]) == pytest.approx(e["height"], rel=.02) and recipe["landmark"] == e["id"] and notes
    photomodel.build(recipe)


# ------------------------------------------------------------------ Farben aus Fotos

def test_colours_of_a_photo_go_to_walls_but_not_to_water(tmp_path):
    im = Image.new("RGB", (600, 400), (200, 180, 150))
    im.paste((110, 60, 50), (300, 0, 600, 400))
    im.save(tmp_path / "a.png")
    tones = landmark_sites.palette([tmp_path / "a.png", tmp_path / "fehlt.jpg"])
    assert tones == {"wall": "#ccb49c", "accent": "#6c3c3c"}        # je Farbe die Mitte ihrer Stufe von 24
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [line((-20, 0), (20, 0), **LOCK)])
    water, wall = named(recipe, "Wasser")[0], named(recipe, "Kammerwand")[0]
    gate = named(recipe, "Tor ")[0]
    before = [{k: v["color"] for k, v in b["faces"].items()} for b in (water, gate)]
    assert landmark_sites.recolor(recipe, tones) > 0
    assert [{k: v["color"] for k, v in b["faces"].items()} for b in (water, gate)] == before
    assert {v["color"] for k, v in wall["faces"].items() if k.startswith("w")} == {"#ccb49c"}


def test_photo_without_a_building_gives_no_colours(tmp_path):
    Image.new("RGB", (600, 400), (120, 160, 230)).save(tmp_path / "himmel.png")
    im = Image.new("RGB", (600, 400), (120, 160, 230))
    im.paste((200, 180, 150), (280, 180, 320, 220))                     # ein kleiner Fleck ist noch kein Bauwerk
    im.save(tmp_path / "fleck.png")
    assert landmark_sites.palette([tmp_path / "fleck.png"]) is None
    assert landmark_sites.palette([tmp_path / "himmel.png"]) is None and landmark_sites.palette([]) is None


# ------------------------------------------------------------------ Kirchen, Heliports, Sehenswürdigkeiten

def test_church_has_a_nave_with_gable_roof_and_a_tower_at_the_west_end():
    """Umriss 40 × 16 m in Ostrichtung, Höhe 48 m aus der Karte: Sie meint die Turmspitze."""
    near = [block(0, 0, 40, 16, 1, building="church", height="48")]
    recipe, notes = landmark_sites.church(entry(osm="way/1"), near)
    (nave,), (tower,), (spire,) = named(recipe, "Kirchenschiff"), [b for b in recipe["bodies"] if b["name"] == "Turm"], named(recipe, "Turmspitze")
    assert (nave["l"], nave["w"], nave["rot"], nave["roof"]["type"]) == (m(40), m(16), 0, "gable")
    assert tower["x"] == m(-15.6) and top(spire) == pytest.approx(48, abs=.05)
    assert notes[-1] == "Turmhöhe 48 m aus der Karte"
    photomodel.build(photomodel.check(recipe))


def test_church_without_height_says_that_the_tower_is_a_guess():
    recipe, notes = landmark_sites.church(entry(osm="way/1"), [block(0, 0, 16, 40, 1, building="chapel")])
    (nave,), (tower,) = named(recipe, "Kirchenschiff"), [b for b in recipe["bodies"] if b["name"] == "Turm"]
    assert (nave["l"], nave["rot"]) == (m(40), -90.0) and tower["y"] == m(-15.6)            # Nord-Süd: Turm am Südende
    assert notes[-1] == "Turmhöhe 26 m geschätzt"


def test_church_takes_the_height_of_the_mapped_tower():
    near = [block(0, 0, 40, 16, 1, building="church", height="20"),
            block(-18, 0, 6, 6, 2, **{"building:part": "tower", "height": "60"})]
    recipe, notes = landmark_sites.church(entry(osm="way/1"), near)
    (tower,), (spire,) = [b for b in recipe["bodies"] if b["name"] == "Turm"], named(recipe, "Turmspitze")
    assert (tower["x"], tower["l"]) == (m(-18), m(6)) and top(spire) == pytest.approx(60, abs=.05)
    assert notes[-1] == "Turmhöhe 60 m aus der Karte"


def test_heliport_is_a_pad_with_an_h_and_a_windsock():
    recipe, notes = landmark_sites.heliport(entry(osm="node/1"), [node(0, 0, 1, aeroway="helipad")])
    (pad,), bars, (sock,) = named(recipe, "Heliportplatte"), named(recipe, "H-Balken"), [b for b in recipe["bodies"] if b["name"] == "Windsack"]
    assert (pad["l"], pad["w"]) == (22.0, 22.0) and len(bars) == 3 and sock["z"] == 5.2
    assert "Größe geschätzt" in notes[0] and "kein Startplatz" in notes[1]
    photomodel.build(photomodel.check(recipe))


def test_castle_grounds_give_the_buildings_inside():
    near = [block(0, 0, 200, 100, 1, historic="castle"), block(-50, 0, 40, 20, 2, building="yes", height="15"),
            block(50, 0, 10, 10, 3, building="yes"), block(300, 0, 20, 20, 4, building="yes")]
    recipe, notes = landmark_sites.attraction(entry(osm="way/1"), near)
    assert len(recipe["bodies"]) == 2 and notes[:2] == ["2 Bauteile nach OpenStreetMap", "1 Höhen geschätzt"]
    photomodel.build(photomodel.check(recipe))


@pytest.mark.parametrize("make,why", [(landmark_sites.church, "keinen Umriss der Kirche"), (landmark_sites.heliport, "keinen Landeplatz"),
                                      (landmark_sites.attraction, "keinen Gebäudeumriss")])
def test_new_kinds_explain_an_empty_map(make, why):
    with pytest.raises(ValueError, match=why):
        make(entry(), [])


def test_what_does_not_fit_is_counted():
    """50 Tanks: höchstens 44 Bauten, der Rest steht mit seiner Zahl in den Hinweisen."""
    near = [node(i * 5 - 125, 0, i + 2, man_made="storage_tank", height=str(10 + i)) for i in range(50)]
    recipe, notes = landmark_sites.works(entry(), near)
    assert landmark_sites.MAX_PARTS == 44 and photomodel.MAX_BODIES == 60
    assert len(recipe["bodies"]) == 44 and notes[-1] == "6 weitere Bauten fehlen, die auffälligsten haben Vorrang"
    assert min(b["h"] for b in recipe["bodies"]) == 16.0                                  # die niedrigsten fehlen
