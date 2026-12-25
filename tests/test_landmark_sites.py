"""Vorlagen für Landmarken: Schleusen, die als geschlossener Ring kartiert sind."""

import math

import pytest

from airportbuilder import landmark_sites, photomodel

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
