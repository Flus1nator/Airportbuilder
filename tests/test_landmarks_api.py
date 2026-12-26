"""Schnittstelle der Landmarken ohne Browser."""
import math
import types

import pytest

from airportbuilder import landmark_scan, landmark_sites, landmarks, landmarks_api


@pytest.fixture
def made(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    state = landmarks.load_state()
    ids = [e["id"] for e in landmarks.catalog()[:3]]
    state["made"] = {e["id"]: e for e in landmarks.catalog()[:3]}
    landmarks.save_state(state)
    return ids


def test_drop_with_unknown_and_duplicate_ids(made):
    st = types.SimpleNamespace(scan={}, root=None)
    assert [x["id"] for x in landmarks_api.api_list(st, {})["made"]] == made
    d = landmarks_api.api_drop(st, {"ids": [made[0], made[0], "gibt-es-nicht"]})
    assert [x["id"] for x in d["made"]] == made[1:]
    assert [x["id"] for x in landmarks_api.api_drop(st, {"id": made[1]})["made"]] == made[2:]


# ------------------------------------------------------------------ Suche: Gelände als eine Landmarke

LAT, LON = 51.66, 7.0
MX, MY = 111320 * math.cos(math.radians(LAT)), 111320


def outline(x, y, length, width):
    """Rechteck um (x, y) Meter als (Länge, Breite), geschlossen."""
    a, b = length / 2, width / 2
    return [(LON + (x + u) / MX, LAT + (y + v) / MY) for u, v in ((-a, -b), (a, -b), (a, b), (-a, b), (-a, -b))]


def shape(ident, pts, **tags):
    return {"osm": f"way/{ident}", "tags": tags, "pts": pts, "closed": True, "inner": []}


FENCE = outline(0, 0, 400, 400)
PLANT = [shape(1, FENCE, power="plant", name="Kraftwerk Testdorf"),
         shape(2, outline(-100, 0, 60, 60), man_made="cooling_tower", height="100"),
         shape(3, outline(0, 0, 60, 60), man_made="cooling_tower", height="100"),
         shape(4, outline(100, 0, 8, 8), man_made="chimney", height="150"),
         shape(5, outline(0, 100, 80, 40), building="industrial", height="30", name="Maschinenhalle")]


def bounds(pts):
    return {"minlat": min(p[1] for p in pts), "maxlat": max(p[1] for p in pts), "minlon": min(p[0] for p in pts), "maxlon": max(p[0] for p in pts)}


def searched(monkeypatch, tmp_path, outlines=True):
    church = outline(230, 0, 30, 15)            # 30 m neben dem Zaun
    sites = [{"type": "way", "id": 1, "tags": PLANT[0]["tags"], "bounds": bounds(FENCE)},
             {"type": "way", "id": 6, "tags": {"building": "church", "name": "Dorfkirche"}, "bounds": bounds(church)}]
    sights = [{"type": "way", "id": s["osm"].split("/")[1], "tags": s["tags"],
               "center": {"lon": sum(p[0] for p in s["pts"][:-1]) / 4, "lat": sum(p[1] for p in s["pts"][:-1]) / 4}} for s in PLANT[1:4]]

    def cached(cache, query, log, timeout=50):
        if "out geom" in query:
            if not outlines:
                raise ValueError("OpenStreetMap antwortet gerade nicht.")
            return {"elements": [{"type": "way", "id": 1, "geometry": [{"lon": a, "lat": b} for a, b in FENCE]}]}
        return {"elements": sites if "out tags bb" in query else sights}

    monkeypatch.setattr(landmark_scan, "_cached", cached)
    monkeypatch.setattr(landmark_scan, "_wikidata", lambda *a: [])
    monkeypatch.setattr(landmarks, "find_landmarks", lambda box: [])
    monkeypatch.setattr(landmarks, "check", lambda root, items, cache, log: {e["id"]: {"replaced": [], "objects": []} for e in items})
    monkeypatch.setattr(landmarks, "installed", lambda root: {})
    return landmark_scan.scan(tmp_path, tmp_path, (51.63, 6.97, 51.69, 7.03), cats={"sights", "industry", "church"}, log=lambda t: None)


def test_industrial_site_is_one_landmark_with_everything_on_it(monkeypatch, tmp_path):
    d = searched(monkeypatch, tmp_path)
    assert sorted(e["name"] for e in d["items"]) == ["Dorfkirche", "Kraftwerk Testdorf"]
    plant = next(e for e in d["items"] if e["kind"] == "power")
    assert sorted(plant["contains"]) == ["Kühlturm", "Kühlturm", "Schornstein"] and "outline" not in plant and "box" not in plant
    monkeypatch.setattr(landmark_sites, "_near", lambda e, cache, radius: PLANT)
    recipe, _ = landmark_sites.design(plant, tmp_path)
    names = [b["name"] for b in recipe["bodies"]]
    assert names.count("Kühlturm") == 6 and names.count("Schornstein") == 1 and names.count("Maschinenhalle") == 1


def test_without_outlines_nothing_is_lost(monkeypatch, tmp_path):
    d = searched(monkeypatch, tmp_path, outlines=False)
    assert len(d["items"]) == 5 and "Umrisse der Gelände fehlen" in d["note"]


def test_list_delivers_the_categories(made):
    cats = landmarks_api.api_list(types.SimpleNamespace(scan={}, root=None), {})["cats"]
    assert [c["id"] for c in cats] == ["lock", "sights", "stadium", "industry", "harbour", "attraction", "church", "heliport"]
    assert {c["title"] for c in cats} >= {"Sehenswürdigkeiten", "Kirchen", "Heliports"} and all(c["color"].startswith("#") for c in cats)


def test_new_kinds_are_recognised():
    found = [{"type": "way", "id": 1, "tags": {"building": "church", "name": "Kirche am Hafen"}, "bounds": bounds(outline(0, 0, 40, 16))},
             {"type": "node", "id": 2, "tags": {"aeroway": "helipad"}, "lat": LAT + .01, "lon": LON},
             {"type": "way", "id": 3, "tags": {"historic": "castle", "name": "Burg"}, "bounds": bounds(outline(1000, 0, 60, 40))},
             {"type": "way", "id": 4, "tags": {"tourism": "attraction", "building": "yes", "name": "Rathaus"}, "bounds": bounds(outline(2000, 0, 30, 20))}]
    got = landmark_scan._sites(found, {"church", "heliport", "attraction", "harbour"})
    assert sorted((e["name"], e["cat"]) for e in got) == [("Burg", "attraction"), ("Heliport", "heliport"), ("Kirche am Hafen", "church"),
                                                          ("Rathaus", "attraction")]
    query = landmark_scan._site_query(["(1,2,3,4)"], {"heliport"}, 10)
    assert query.endswith('(node[aeroway~"^(helipad|heliport)$"](1,2,3,4););out body 500;')


def test_ready_made_scenery_needs_a_name_of_its_own_and_every_word(monkeypatch, tmp_path):
    from airportbuilder import scenery_search
    item = ('data-product-grid-item="{n}" data-product-card-name><a href="https://secure.simmarket.com/{n}.phtml">{t}</a>'
            '<span data-product-simulator-chip>X-Plane 12</span>')
    asked = []
    monkeypatch.setattr(scenery_search, "_get", lambda url: asked.append(url) or item.format(n=1, t="Schleuse Dorsten XP12")
                        + item.format(n=2, t="Flugplatz Marl XP12"))
    got = scenery_search.search_landmark("Schleuse Dorsten", "", tmp_path, print)
    assert [r["title"] for r in got["results"]] == ["Schleuse Dorsten XP12"] and asked[0].endswith("keywords=Dorsten")
    assert [x["title"] for x in got["links"]] == ["X-Plane.to", "flightsim.to", "X-Plane.org"]
    assert scenery_search.search_landmark("Schleuse Dorsten", "", tmp_path, print)["results"] and len(asked) == 1
    assert scenery_search.search_landmark("Wasserturm", "", tmp_path, print)["skipped"] and len(asked) == 1
