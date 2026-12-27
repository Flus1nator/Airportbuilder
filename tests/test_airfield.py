"""Rollfeld: Linien, Lichter und Schilder lesen, ändern, übernehmen und für die 3D-Vorschau aufbereiten."""
import math

import pytest

from airportbuilder import layout
from airportbuilder.airfield import field, sign_faces
from airportbuilder.aptdat import Airport

ROWS = """1 300 0 0 EDXX Testplatz
100 45.00 1 0 0.25 0 2 1 09 50.0 7.0 0.00 0.00 3 1 1 0 27 50.0 7.028 0.00 0.00 2 0 0 1
110 1 0.25 0.00 Rollfeld
111 50.001 7.001 3 102
111 50.001 7.002
113 50.002 7.002
120 Mittellinie A
112 50.0010 7.0010 50.0012 7.0012 1 101
111 50.0010 7.0030 4 104
115 50.0010 7.0040
20 50.0015 7.0015 270.00 0 2 {@L}A{@R}09-27{@@}{@Y,^l}B
21 50.0008 7.0030 2 90.0 3.0 09 PAPI
19 50.0020 7.0050 1 Windsack
1200
1201 50.0 7.0 both 0""".splitlines()

OTHER = """1 300 0 0 EDXX Fremd
100 45.00 1 0 0.25 1 3 1 09 50.0 7.0 0.00 0.00 3 4 1 0 27 50.0 7.028 0.00 0.00 2 0 0 1
120 Fremde Linie
111 50.0030 7.0010 1
115 50.0030 7.0020
120 Zweite
111 50.0040 7.0010 1
115 50.0040 7.0020
20 50.0035 7.0015 90.00 0 1 {@R}27""".splitlines()

LINE, SIGN, PAPI, SOCK, EDGE = 6, 10, 11, 12, 2
ORIGIN = (7.0, 50.0)


def airport(rows=ROWS) -> Airport:
    return Airport("EDXX", "Testplatz", 300, list(rows))


def text(edits) -> list[str]:
    return layout.apply_edits(airport(), edits).lines


def test_without_edits_every_row_stays():
    assert text({}) == ROWS and text({"runways": {}, "points": [], "added": [], "lines": {}}) == ROWS


def test_sign_can_be_changed_moved_and_removed():
    got = text({"points": [{"line": SIGN, "text": "{@L}B 1", "heading": 90, "size": 3, "lat": 50.5, "lon": 7.5}]})
    assert got[SIGN] == "20 50.50000000 7.50000000 90 0 3 {@L}B1", "ein Leerzeichen würde den Text abschneiden"
    assert not [x for x in text({"points": [{"line": SIGN, "deleted": True}]}) if x.startswith("20 ")]


def test_line_changes_its_type_and_lights():
    got = text({"lines": {str(LINE): {"type": 51, "light": 0}}})
    assert [x.split()[-1] for x in got[LINE + 1:LINE + 3]] == ["51", "51"]
    assert got[LINE + 1].split()[:5] == ROWS[LINE + 1].split()[:5], "die Kurve bleibt"
    assert got[LINE + 3] == "115 50.0010 7.0040", "der letzte Punkt trägt keine Linie"
    got = text({"lines": {str(LINE): {"light": 105}}})
    assert [x.split()[-2:] for x in got[LINE + 1:LINE + 3]] == [["1", "105"], ["4", "105"]], "die Markierung bleibt"


def test_line_can_be_removed_and_moved():
    got = text({"lines": {str(LINE): {"deleted": True}}})
    assert got == ROWS[:LINE] + ROWS[LINE + 4:]
    got = text({"lines": {str(LINE): {"move": [0.001, -0.002]}}})
    assert [float(v) for v in got[LINE + 1].split()[1:5]] == pytest.approx([50.002, 6.999, 50.0022, 6.9992])


def test_removing_a_pavement_edge_keeps_the_pavement():
    got = text({"lines": {str(EDGE): {"deleted": True}}})
    assert got[EDGE:EDGE + 4] == [ROWS[EDGE], "111 50.001 7.001", ROWS[EDGE + 2], ROWS[EDGE + 3]]


def test_new_sign_and_line_stand_before_the_taxi_network():
    got = text({"added": [{"code": 20, "lat": 50, "lon": 7, "text": "{@Y}C", "heading": 10, "size": 1},
                          {"code": 120, "nodes": [[50, 7], [50.1, 7], [50.1, 7.1]], "type": 1, "light": 101}]})
    at = got.index("1200")
    assert got[at - 5:at] == ["20 50.00000000 7.00000000 10.00 0 1 {@Y}C", "120 Linie", "111 50.00000000 7.00000000 1 101",
                              "111 50.10000000 7.00000000 1 101", "115 50.10000000 7.10000000"]


def test_taking_lines_from_another_scenery_replaces_only_lines():
    taken = layout.take_rows(airport(OTHER), ["lines"])
    assert taken["counts"] == {"lines": 2}
    got = text({"taken": taken})
    assert "120 Mittellinie A" not in got and "120 Fremde Linie" in got and ROWS[SIGN] in got
    lay = layout.parse_layout(airport(), {"taken": taken})
    lines = [f["properties"] for f in lay["features"]["features"] if f["properties"]["kind"] == "line"]
    assert [p["line"] for p in lines] == [layout.TAKEN, layout.TAKEN + 3]
    got = text({"taken": taken, "lines": {str(layout.TAKEN): {"deleted": True}}})
    assert "120 Fremde Linie" not in got and "120 Zweite" in got, "Übernommenes lässt sich weiter ändern"


def test_a_group_missing_in_the_other_scenery_keeps_the_own_one():
    taken = layout.take_rows(airport(OTHER), ["lines", "signs", "lights"])
    assert taken["kinds"] == ["lines", "signs"]
    assert ROWS[PAPI] in text({"taken": taken})
    light = layout.runway_lighting(airport(), airport(OTHER))["0"]
    assert (light["edge_lights"], light["centre_lights"], light["end0_approach_lights"]) == (3, 1, 4)


def test_changed_knows_every_kind_of_edit():
    assert not layout.changed({"runways": {}, "points": [], "added": [], "lines": {}, "taken": {}}) and not layout.changed(None)
    assert layout.changed({"lines": {"3": {"type": 1}}}) and layout.changed({"taken": {"rows": ["20 1 2 3 0 2 A"]}})


def test_sign_faces():
    assert sign_faces("{@L}A{@R}09-27{@@}{@Y,^l}B") == {
        "front": [{"s": "L", "t": "A"}, {"s": "R", "t": "09-27"}], "back": [{"s": "Y", "t": "←B"}]}
    assert sign_faces("{@L,A1,@R,no-entry}")["front"] == [{"s": "L", "t": "A1"}, {"s": "R", "t": "⊖"}]


def test_field_shows_lines_lights_and_signs_in_metres():
    f = field(airport(), {}, ORIGIN)
    line = next(x for x in f["lines"] if x["id"] == LINE)
    assert (line["types"], line["lights"], line["edge"]) == ([1, 4], [101, 104], False)
    assert line["segs"][0]["p"][:2] == [pytest.approx(71.5, abs=.5), pytest.approx(-111.2, abs=.5)], "Osten ist x, Norden ist minus z"
    assert line["segs"][0]["p"][-2:] == line["segs"][1]["p"][:2], "die Stücke schließen aneinander an"
    lamps = {x["id"]: x for x in f["lights"]}
    assert set(lamps[EDGE]["c"]) == {"#4d7dff"} and "#ffb52e" in lamps[LINE]["c"]
    assert f["signs"][0]["front"][1] == {"s": "R", "t": "09-27"} and f["signs"][0]["heading"] == 270
    assert {p["id"]: p["kind"] for p in f["points"]} == {PAPI: "light", SOCK: "windsock"}


def test_field_runway_lights_follow_the_edits():
    ids = lambda e: {x["id"] for x in field(airport(), e, ORIGIN)["lights"]}                          # noqa: E731
    assert {"rwy:0:edge", "rwy:0:app0", "rwy:0:app1"} <= ids({})
    off = {"runways": {"0": {"edge_lights": 0, "end0_approach_lights": 0, "end0_tdz": 0}}}
    assert not {"rwy:0:edge", "rwy:0:app0"} & ids(off)
    app = next(x for x in field(airport(), {}, ORIGIN)["lights"] if x["id"] == "rwy:0:app0")
    assert min(app["p"][::3]) == pytest.approx(-900, abs=5), "die Lichter stehen vor der Schwelle von 09, also im Westen"


def test_field_numbers_own_elements_below_zero():
    f = field(airport(), {"added": [{"code": 19, "lat": 50, "lon": 7}, {"code": 20, "lat": 50, "lon": 7, "text": "{@L}C"}]}, ORIGIN)
    assert [s["id"] for s in f["signs"]] == [SIGN, -2] and -1 in [p["id"] for p in f["points"]]


def test_chain_lights_keep_their_distance():
    f = field(airport(), {"lines": {str(LINE): {"light": 102}}}, ORIGIN)
    p = next(x for x in f["lights"] if x["id"] == LINE)["p"]
    pts = list(zip(p[::3], p[1::3]))
    gaps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    assert max(gaps) < 20.1
