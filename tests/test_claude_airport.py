"""Auftragsart „Flughafen“: Angaben an Claude, Prüfung der Gebäude, Übernehmen und Zurücknehmen."""

import base64
import io
import json
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from airportbuilder import claude_airport, claude_context, claude_tasks, photo_api, userlib
from airportbuilder.aptdat import Airport
from airportbuilder.models import place_ring
from airportbuilder.phototex import PhotoStore
from airportbuilder.project import Project, ProjectBuilding

AT = (7.0, 51.0)


def at(east, north):
    return place_ring([(east, north)], AT, 0)[0]


def ring(east, north, ln=30, wd=20):
    return [list(at(east + x, north + y)) for x, y in ((-ln / 2, -wd / 2), (ln / 2, -wd / 2), (ln / 2, wd / 2), (-ln / 2, wd / 2))]


def apt_lines():
    """Piste 300 m südlich, Rollweg „A“ 100 m südlich, Vorfeld um den Nullpunkt."""
    (w, s), (e, _) = at(-500, -300), at(500, -300)
    (tw, ts), (te, _) = at(-400, -100), at(400, -100)
    pave = [at(x, y) for x, y in ((-150, -80), (150, -80), (150, 80), (-150, 80))]
    return ["1 100 0 0 EDXX Testplatz",
            f"100 45.00 1 0 0.25 0 2 1 09 {s:.8f} {w:.8f} 0 0 2 0 0 1 27 {s:.8f} {e:.8f} 0 0 2 0 0 1",
            "110 1 0.25 0.00 Vorfeld", *[f"111 {lat:.8f} {lon:.8f}" for lon, lat in pave[:-1]], f"113 {pave[-1][1]:.8f} {pave[-1][0]:.8f}",
            "1200 Netz", f"1201 {ts:.8f} {tw:.8f} both 1 a", f"1201 {ts:.8f} {te:.8f} both 2 b", "1202 1 2 twoway taxiway A"]


def body(ln=30, wd=20, **kw):
    return {"id": "k1", "name": "Halle", "shape": "box", "l": ln, "w": wd, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0, "z": 0, "h": 8,
            "top": 1, "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "walls": None, "roof_paint": None, **kw}


def thing(name="Halle 1", east=0, north=0, replaces=("osm:1",), **kw):
    lon, lat = at(east, north)
    return {"name": name, "category": "hangar", "lon": lon, "lat": lat, "heading": 0, "bodies": [body()], "replaces": list(replaces), **kw}


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(userlib, "register", lambda lib: None)
    monkeypatch.setattr(claude_context, "_aerial",
                        lambda st, on, lat, lon, side: {"im": Image.new("RGB", (700, 700), (60, 140, 60)), "credit": "Testdienst",
                                                        "side": side, "lat": lat, "lon": lon})
    monkeypatch.setattr(claude_airport, "_has_aerial", lambda *a: True)
    claude_context._jobs.clear()
    ap = Airport(icao="EDXX", name="Testplatz", elevation_ft=100, lines=apt_lines())
    st = NS(settings={}, cache_dir=tmp_path, photos=PhotoStore(tmp_path / "fotos"), airport=lambda icao: ap, library=lambda: None,
            orthos=NS(store=None), log=lambda m: None, claude_tasks={})
    project = Project(icao="EDXX", buildings=[
        ProjectBuilding(id="osm:1", ring=ring(0, 0), category="hangar", height_m=9.4, height_source="nrw-gemessen", name="Halle Nord"),
        ProjectBuilding(id="osm:2", ring=ring(80, 0), category="tower", height_m=25, height_source="osm-height", name="Tower")])
    claude_airport.api_state(st, {"project": project.to_json()})
    st.project = project
    yield st
    claude_context._jobs.clear()


def _raise(*a, **kw):
    raise ValueError("kaputt")


def check(st, data):
    return claude_tasks.KINDS["airport"].check(st, {"icao": "EDXX"}, data)


# ------------------------------------------------------------------ Angaben an Claude

def test_context_names_airport_surfaces_and_every_building(st):
    about = claude_tasks.KINDS["airport"].context(st, {"icao": "EDXX"})
    text = "\n".join(p["text"] for p in about["parts"])
    assert about["title"] == "Flughafen EDXX bauen" and about["total"] == 2
    assert "EDXX Testplatz" in text and "Piste 09/27: 45 m breit" in text and "Rollweg A:" in text and "Befestigte Fläche Vorfeld" in text
    assert "id osm:1, „Halle Nord“" in text and "30.0 × 20.0 m, Höhe 9.4 m (gemessen" in text
    assert "id osm:2, „Tower“" in text and "Angabe in OpenStreetMap" in text
    assert [p["label"] for p in about["parts"]][1:] == ["2 Gebäude mit Umriss und Höhe", "Luftbild"]


def test_outline_and_position_fit_together(st):
    """Der genannte Umriss liegt mit lon, lat und heading wieder auf dem Gebäude der Karte."""
    f = claude_airport._frame(st.project.buildings[0])
    back = place_ring(f["pts"], (f["lon"], f["lat"]), f["heading"])
    for p in back:
        assert min(abs(p[0] - q[0]) + abs(p[1] - q[1]) for q in f["ring"]) < 1e-6


def test_images_show_overview_and_buildings_within_the_budget(st):
    pics = claude_tasks.KINDS["airport"].images(st, {"icao": "EDXX"}, 600_000)
    assert pics[0]["caption"].startswith("Luftbild: Übersicht EDXX") and len(pics) == 3
    raw = [base64.b64decode(p["data"]) for p in pics]
    assert sum(map(len, raw)) <= 600_000 and Image.open(io.BytesIO(raw[0])).format == "JPEG"


# ------------------------------------------------------------------ Prüfung

def test_a_building_of_the_map_is_accepted(st):
    clean, notes = check(st, thing())
    assert clean["replaces"] == ["osm:1"] and "_flag" not in clean and notes == []
    assert clean["recipe"]["site"]["icao"] == "EDXX" and clean["recipe"]["replaces"] == ["osm:1"]


@pytest.mark.parametrize("north, area", [(-300, "Piste 09/27"), (-100, "Rollweg A")])
def test_buildings_on_runway_or_taxiway_are_rejected(st, north, area):
    with pytest.raises(ValueError, match=area):
        check(st, thing(north=north, replaces=()))


def test_more_than_three_kilometres_away_is_rejected(st):
    with pytest.raises(ValueError, match="entfernt"):
        check(st, thing(north=4000, replaces=()))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, "7.0", None])
def test_numbers_are_checked(st, value):
    with pytest.raises(ValueError, match="lon muss eine Zahl sein"):
        check(st, thing(lon=value))


def test_unknown_ids_are_dropped_with_a_note(st):
    clean, notes = check(st, thing(replaces=("osm:1", "osm:999", 5)))
    assert clean["replaces"] == ["osm:1"] and "osm:999" in notes[0]


def test_overlap_with_a_kept_building_is_a_note(st):
    _, notes = check(st, thing(east=60, replaces=("osm:1",)))
    assert any("„Tower“" in n for n in notes)


def test_a_building_unknown_to_the_map_is_not_ticked(st):
    clean, _ = check(st, thing("Neubau", north=50, replaces=()))
    assert clean["_flag"] == "Lage nicht bestätigt"


# ------------------------------------------------------------------ Übernehmen und Zurücknehmen

def objects(st):
    return [check(st, thing())[0], check(st, thing("Tower neu", east=80, replaces=("osm:2",)))[0]]


def test_apply_and_place_the_whole_set(st):
    result = claude_tasks.KINDS["airport"].apply(st, {"icao": "EDXX"}, objects(st))
    placed = claude_airport.api_place(st, {"project": st.project.to_json(), "items": result["items"]})
    assert [b["name"] for b in placed["add"]] == ["Halle 1", "Tower neu"] and placed["exclude"] == ["osm:1", "osm:2"]
    assert len({b["id"] for b in placed["add"]}) == 2
    assert placed["add"][0]["instead"] == ["building:osm:1"]
    assert all(userlib.ref_id(b["obj"]) for b in placed["add"])
    json.dumps(placed)


def test_a_failure_leaves_nothing_in_the_library(st, monkeypatch):
    real, calls = photo_api.api_photo_save, []

    def second_fails(st, data):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("Platte voll")
        return real(st, data)

    monkeypatch.setattr(photo_api, "api_photo_save", second_fails)
    with pytest.raises(ValueError, match="Tower neu"):
        claude_tasks.KINDS["airport"].apply(st, {"icao": "EDXX"}, objects(st))
    assert userlib.items() == []


def test_undo_removes_only_entries_no_project_needs(st):
    result = claude_tasks.KINDS["airport"].apply(st, {"icao": "EDXX"}, objects(st))
    ids = [i["id"] for i in result["items"]]
    placed = claude_airport.api_place(st, {"project": st.project.to_json(), "items": result["items"]})
    kept = st.project.to_json()
    kept["buildings"].append(placed["add"][0])
    assert claude_airport.api_drop(st, {"project": kept, "ids": [*ids, "m0123456789"]}) == {"deleted": [ids[1]]}
    assert [i["id"] for i in userlib.items()] == [ids[0]]


# ------------------------------------------------------------------ Grenzen und eigene Vorlagen

def test_airport_must_be_open(st):
    kind = claude_tasks.KINDS["airport"]
    for ref in ({}, {"icao": "EDYY"}):
        with pytest.raises(ValueError, match="öffnen"):
            kind.context(st, ref)


def test_what_is_left_out_is_named(st, monkeypatch):
    for name, n in (("MAX_LISTED", 1), ("MAX_APRONS", 0), ("MAX_TAXI_POINTS", 0)):
        monkeypatch.setattr(claude_airport, name, n)
    st.project.buildings.append(ProjectBuilding(id="osm:3", ring=ring(0, 60)[:2], category="hangar", height_m=5, height_source="", name="Strich"))
    claude_airport.api_state(st, {"project": st.project.to_json()})
    text = "\n".join(p["text"] for p in claude_tasks.KINDS["airport"].context(st, {"icao": "EDXX"})["parts"])
    assert "1 kleinere Gebäude" in text and "weitere befestigte Flächen" in text and "weitere Rollwegstücke" in text and "Strich" not in text


def test_own_photos_of_this_airport_go_along(st, monkeypatch, tmp_path):
    folder = tmp_path / "vorlage"
    folder.mkdir()
    Image.new("RGB", (400, 300), (200, 30, 30)).save(folder / "foto_abcdef0123456789.jpg")
    recipe = {"photos": [{"id": "abcdef0123456789", "w": 400, "h": 300}, {"id": "fehlt"}], "bodies": [body()]}
    (folder / userlib.RECIPE).write_text(json.dumps(recipe), encoding="utf-8")
    entry = {"id": "eigen1", "name": "Alter Tower", "photo": True, "site": {"icao": "EDXX"}}
    monkeypatch.setattr(userlib, "items", lambda: [{"id": "x"}, {**entry, "id": "fremd", "site": {"icao": "EDYY"}}, entry, {**entry, "id": "kaputt"}])
    monkeypatch.setattr(userlib, "item_dir", lambda i: folder if i == "eigen1" else tmp_path / "weg")
    assert [(it["id"], len(p)) for it, _, p in claude_airport._own_photos("EDXX")] == [("eigen1", 1)]
    kind = claude_tasks.KINDS["airport"]
    assert "1 Foto" in next(p["label"] for p in kind.context(st, {"icao": "EDXX"})["parts"] if p["key"] == "images")
    assert any("Alter Tower" in i["caption"] for i in kind.images(st, {"icao": "EDXX"}, 3_000_000))
    assert kind.images(st, {"icao": "EDXX"}, 0) == []
    monkeypatch.setattr(claude_context, "_photos", _raise)
    assert not any("Alter Tower" in i["caption"] for i in kind.images(st, {"icao": "EDXX"}, 3_000_000))


def test_wrong_place_and_wrong_replaces_are_rejected(st):
    with pytest.raises(ValueError, match="außerhalb der Erde"):
        check(st, {**thing(), "lat": 89})
    with pytest.raises(ValueError, match="Liste von ids"):
        check(st, {**thing(), "replaces": "osm:1"})


def test_hidden_and_floating_parts_do_not_block_the_taxiway(st):
    high = body(ln=10, wd=10, id="k2", z=claude_airport.OVERHEAD_M, x=0, y=-100)
    check(st, thing(bodies=[body(), high]))
    with pytest.raises(ValueError, match="Rollweg"):
        check(st, thing(bodies=[body(), {**high, "z": 0}]))
