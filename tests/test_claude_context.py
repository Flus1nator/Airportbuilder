"""Was Claude über das echte Gebäude erfährt: Standort, Umriss, Höhe, Luftbild, Fotos und Ansichten des Modells."""

import base64
import copy
import io
import json
import threading

import numpy as np
import pytest
from PIL import Image

from airportbuilder import claude_context, claude_desktop, claude_views, instance, landmarks, photomodel
from airportbuilder.models import place_ring
from tests.test_claude_ways import ANSWER, HALL, bridge_open, bridge_propose, call, mcp, started  # noqa: F401

AT = (7.05, 51.6)
# Kurs 90: Die Rückseite des Modells zeigt nach Osten, vorne nach Westen
SITE = {"icao": "EDXX", "lon": AT[0], "lat": AT[1], "heading": 90}
OUTLINE = [(-15, -10), (15, -10), (15, 10), (5, 10), (5, 14), (-15, 14)]
PLACE = {"airport": "Testplatz", "building": {"name": "Halle 3", "height_m": 9.4, "height_source": "nrw-gemessen"}}


def osm(rings):
    """Antwort der Karte aus {Kennung: (Merkmale, Umriss in Metern des Modells)}."""
    elements, n = [], 0
    for way, (tags, ring) in rings.items():
        ids = []
        for lon, lat in place_ring(ring, AT, SITE["heading"]):
            n += 1
            ids.append(n)
            elements.append({"type": "node", "id": n, "lon": lon, "lat": lat})
        elements.append({"type": "way", "id": way, "nodes": [*ids, ids[0]], "tags": tags})
    return {"elements": elements}


@pytest.fixture
def world(started, monkeypatch):  # noqa: F811
    """Karte und Luftbild ohne Internet; das Luftbild ist einfarbig grün."""
    claude_context._jobs.clear()
    started.map = lambda: osm({7: ({"building": "hangar", "name": "Flugzeughalle Nord", "roof:shape": "gabled", "note": "egal"}, OUTLINE),
                               8: ({"building": "yes", "name": "Tower"}, [(x + 60, y) for x, y in ((0, 0), (5, 0), (5, 5), (0, 5))])})
    monkeypatch.setattr(landmarks, "fetch_osm", lambda *a, **k: started.map())
    started.air = lambda *a: {"im": Image.new("RGB", (700, 700), (60, 140, 60)), "credit": "Testdienst", "side": 80.0, "lat": AT[1], "lon": AT[0]}
    monkeypatch.setattr(claude_context, "_aerial", lambda *a: started.air(*a))
    yield started
    claude_context._jobs.clear()


def photo(st, colour=(200, 30, 30), size=(1600, 1200)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "JPEG")
    return st.photos.add(buf.getvalue())["id"]


def hall(**kw):
    return {**copy.deepcopy(HALL), "site": dict(SITE), **kw}


def picture(p):
    return Image.open(io.BytesIO(base64.b64decode(p["data"]))).convert("RGB")


def test_text_names_the_real_building(world):
    text = claude_context.gather(world.st, hall(), PLACE)["text"]
    assert "EDXX Testplatz" in text and "51.600000, 7.050000" in text
    assert "vorne (-y) nach 270° (Westen)" in text and "rechts (+x) nach 180° (Süden)" in text
    assert "Halle 3" in text and "9.4 m (gemessen" in text
    assert "way/7, 6 Ecken" in text and "-15.0, -10.0; 15.0, -10.0; 15.0, 10.0; 5.0, 10.0; 5.0, 14.0; -15.0, 14.0" in text
    assert "name = Flugzeughalle Nord" in text and "roof:shape = gabled" in text and "egal" not in text
    assert "Tower (6" in text and "im Süden" in text
    assert "Fotos" not in text                              # Bilder gibt es nur auf dem Weg über Claude Desktop


def test_directions_match_the_map():
    """Dieselbe Drehung wie beim Einsetzen am Flughafen: Punkt hinter dem Gebäude liegt in der genannten Richtung."""
    lon, lat = place_ring([(0, 100)], AT, 90)[0]
    assert lon > AT[0] + .001 and abs(lat - AT[1]) < 1e-6
    x, y = claude_context._local([(lon, lat)], SITE)[0]
    assert abs(x) < .01 and abs(y - 100) < .01


def test_missing_things_are_named(world):
    def down():
        raise ValueError("OpenStreetMap antwortet nicht.")
    world.map = down
    world.air = lambda *a: None
    text = claude_context.gather(world.st, hall(), {}, images=True)["text"]
    assert "OpenStreetMap antwortet nicht." in text and "keine offene Quelle" in text
    assert "Fotos: keine vorhanden" in text and "Höhe: nicht belegt" in text and "nicht unbedingt der echte Name" in text
    text = claude_context.gather(world.st, copy.deepcopy(HALL), {}, images=True)["text"]
    assert "Standort ist nicht bekannt" in text and "frag den Nutzer" in text


def test_broken_place_is_no_error(world):
    for site in ({"lon": "x"}, {"lon": 1, "lat": 99, "heading": 0}, {"lon": float("nan"), "lat": 1, "heading": 0}, 3):
        assert "nicht bekannt" in claude_context.gather(world.st, hall(site=site), {"building": 5})["text"]


def test_a_slow_map_does_not_block(world, monkeypatch):
    monkeypatch.setattr(claude_context, "WAIT_S", .05)
    go = threading.Event()
    first = world.map
    world.map = lambda: go.wait(20) and first()
    assert "antwortet noch nicht" in claude_context.gather(world.st, hall(), {})["text"]
    go.set()
    monkeypatch.setattr(claude_context, "WAIT_S", 20)
    assert "way/7" in claude_context.gather(world.st, hall(), {})["text"]


def test_placed_library_model_gets_its_place(world):
    r = hall(site=None)
    r["bodies"][0].update(x=100, y=0)                       # Nullpunkt der Vorlage 100 m neben dem Gebäude
    s = claude_context.site_of(r, {"placed": {"icao": "EDXX", "lon": AT[0], "lat": AT[1], "heading": 90}})
    lon, lat = place_ring([(100, 0)], (s["lon"], s["lat"]), 90)[0]
    assert abs(lon - AT[0]) < 1e-6 and abs(lat - AT[1]) < 1e-6


def test_photos_come_as_pictures_with_their_wall(world):
    a, b = photo(world.st), photo(world.st, (20, 20, 200))
    r = hall(photos=[{"id": a, "name": "Vorfeld"}, {"id": b, "name": "Rückseite"}])
    r["bodies"][0]["faces"] = {"w0": {"items": [{"type": "photo", "photo": a, "quad": [[0, 9], [9, 9], [9, 0], [0, 0]]}]}}
    d = claude_context.gather(world.st, r, PLACE, images=True)
    air, one, two = d["images"]
    assert "Testdienst" in air["caption"] and "80 × 80 m" in air["caption"]
    assert "Vorfeld" in one["caption"] and "Vorne, zeigt nach Westen" in one["caption"]
    assert "nicht angegeben" in two["caption"]
    red = np.asarray(picture(one)).reshape(-1, 3).mean(0)
    assert red[0] > 150 and red[1] < 80


def test_aerial_shows_the_footprint_where_it_stands(world):
    im = np.asarray(picture(claude_context.gather(world.st, hall(), PLACE, images=True)["images"][0])).astype(int)
    ys, xs = np.nonzero((im[..., 0] > 180) & (im[..., 1] < 110))
    k = 700 / 80                                            # Kurs 90: Länge 30 liegt in Nord-Süd-Richtung
    assert abs((ys.max() - ys.min()) / k - 30) < 1 and abs((xs.max() - xs.min()) / k - 20) < 1


def test_reply_fits_into_claude_desktop(world):
    rng = np.random.default_rng(1)
    ids = []
    for _ in range(8):
        buf = io.BytesIO()
        Image.fromarray(rng.integers(0, 255, (1200, 1600, 3), np.uint8)).save(buf, "JPEG", quality=95)
        ids.append(world.st.photos.add(buf.getvalue())["id"])
    bodies = [{**copy.deepcopy(HALL["bodies"][0]), "id": f"k{i}", "name": "Körper " * 20} for i in range(1, 60)]
    bridge_open(world, hall(photos=[{"id": i, "name": "Rauschen"} for i in ids], bodies=bodies), place=PLACE)
    d = call(world, "/api/bridge/model", {"images": True}).data
    assert len(d["images"]) == 1 + claude_context.MAX_PHOTOS and "Von 8 Fotos" in d["text"]
    assert len(json.dumps(d)) < 1_000_000


# ------------------------------------------------------------------ Ansichten

def test_views_show_each_side(world):
    r = copy.deepcopy(HALL)
    r["bodies"][0].update(l=30, w=20, h=8, roof={"type": "none"}, faces={
        "w0": {"mat": "farbe", "color": "#ff0000"}, "w1": {"mat": "farbe", "color": "#00ff00"},
        "w2": {"mat": "farbe", "color": "#0000ff"}, "w3": {"mat": "farbe", "color": "#ffff00"}})
    im = np.asarray(Image.open(io.BytesIO(claude_views.sheet(world.st, r))).convert("RGB")).astype(int)
    w, h = claude_views.CELL
    mid = {name: im[(i // 3) * (h + 26) + 26 + h // 2, i % 3 * w + w // 2] for i, (name, *_) in enumerate(claude_views.VIEWS)}
    assert mid["Vorne"].argmax() == 0 and mid["Rechts"].argmax() == 1 and mid["Hinten"].argmax() == 2
    assert min(mid["Links"][:2]) > 100 > mid["Links"][2]


def test_nearer_walls_hide_farther_ones(world):
    r = copy.deepcopy(HALL)
    paint = {f"w{i}": {"mat": "farbe", "color": "#ff0000"} for i in range(4)}
    r["bodies"] = [{**r["bodies"][0], "id": "a", "y": 40, "l": 20, "w": 5, "h": 8, "faces": {k: {"mat": "farbe", "color": "#0000ff"} for k in paint}},
                   {**r["bodies"][0], "id": "b", "y": 0, "l": 20, "w": 5, "h": 8, "faces": paint}]
    im = np.asarray(Image.open(io.BytesIO(claude_views.sheet(world.st, r))).convert("RGB")).astype(int)
    w, h = claude_views.CELL
    assert im[26 + h // 2, w // 2].argmax() == 0 and im[h + 52 + h // 2, w // 2].argmax() == 2


# ------------------------------------------------------------------ Brücke

def height(world, ident):
    return call(world, "/api/bridge/poll", {"id": ident}).data["proposals"][-1]["recipe"]["bodies"][0]["h"]


def test_claude_can_build_on_its_own_proposal(world):
    ident = bridge_open(world, hall())
    call(world, "/api/bridge/model", {"images": True})
    tower = {**json.loads(ANSWER)["set"][0], "id": "t1", "h": 25}
    first = {"summary": "Turm", "set": [tower], "remove": []}
    assert "keinen Vorschlag" in call(world, "/api/bridge/propose", {"id": ident, "change": {**first, "auf_letztem_vorschlag": True}}).data["error"]
    call(world, "/api/bridge/propose", {"id": ident, "change": first})
    call(world, "/api/bridge/propose", {"id": ident, "change": {**json.loads(ANSWER), "auf_letztem_vorschlag": True}})
    bodies = call(world, "/api/bridge/poll", {"id": ident}).data["proposals"][-1]["recipe"]["bodies"]
    assert [(b["id"], b["h"]) for b in bodies] == [("k1", 12), ("t1", 25)]
    bridge_open(world, hall(bodies=bodies), id=ident)               # eingesetzt: weiter darauf aufbauen
    assert world.st.bridge["last"]
    bodies = copy.deepcopy(bodies)
    bodies[0]["h"] = 5
    bridge_open(world, hall(bodies=bodies), id=ident)               # von Hand geändert: der alte Vorschlag passt nicht mehr
    assert world.st.bridge["last"] is None


def test_view_shows_proposal_or_builder(world, monkeypatch):
    seen = []
    monkeypatch.setattr(claude_views, "sheet", lambda st, r: seen.append(r["bodies"][0]["h"]) or b"x")
    ident = bridge_open(world, hall())
    assert "Stand im Baukasten" in call(world, "/api/bridge/view", {"id": ident}).data["images"][0]["caption"]
    bridge_propose(world, ident)
    assert "letzter Vorschlag" in call(world, "/api/bridge/view", {"id": ident, "which": "vorschlag"}).data["images"][0]["caption"]
    call(world, "/api/bridge/view", {"id": ident, "which": "baukasten"})
    assert seen == [8, 12, 8]
    assert call(world, "/api/bridge/view", {"id": "alt"}).data["error"] == claude_desktop.CLOSED


def test_an_old_extension_is_told_to_update(world):
    bridge_open(world, hall(), place=PLACE)
    d = call(world, "/api/bridge/model").data
    assert "Erweiterung noch einmal speichern" in d["text"] and "Flugzeughalle Nord" in d["text"] and d["images"] == []
    assert "Erweiterung noch einmal speichern" not in call(world, "/api/bridge/model", {"images": True}).data["text"]


def test_whole_round_in_claude_desktop(world, mcp, monkeypatch):  # noqa: F811
    """Lesen mit Bildern, vorschlagen, ansehen, nachbessern: über die gepackte Erweiterung wie in Claude Desktop."""
    monkeypatch.setattr(instance, "PORT", world.port)
    a = photo(world.st)

    def tool(name, **args):
        r = mcp("tools/call", {"name": name, "arguments": args})["result"]
        assert not r.get("isError"), r
        return r["content"]

    ident = bridge_open(world, hall(photos=[{"id": a, "name": "Vorfeld"}]), place=PLACE)
    got = tool("gebaeude_lesen")
    assert [c["type"] for c in got] == ["text", "text", "image", "text", "image"] and got[2]["mimeType"] == "image/jpeg"
    assert "Flugzeughalle Nord" in got[0]["text"] and '"h": 8' in got[0]["text"]
    assert "gebaeude_ansicht" in tool("gebaeude_aendern", **json.loads(ANSWER))[0]["text"]
    caption, view = tool("gebaeude_ansicht")
    assert "letzter Vorschlag" in caption["text"] and picture(view).width == 3 * claude_views.CELL[0]
    better = json.loads(ANSWER)
    better["set"][0].update(h=14)
    tool("gebaeude_aendern", **better, auf_letztem_vorschlag=True)
    assert height(world, ident) == 14


def test_prompt_has_the_same_facts(world):
    text = call(world, "/api/claude_prompt", {"recipe": hall(), "place": PLACE, "wish": "Nachbauen"}).data["prompt"]
    assert "Flugzeughalle Nord" in text and "Halle 3" in text and "(Westen)" in text and "Osten)" not in text.split("Regeln:")[0]
    assert photomodel.check(hall())
