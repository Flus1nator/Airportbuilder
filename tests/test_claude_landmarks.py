"""Landmarken mit Claude: Kartensuche, Prüfung der Lage, Erzeugen als Gruppe, Angaben je gewähltem Fund."""

import json
import math
import re
from types import SimpleNamespace as NS

import pytest

from airportbuilder import claude_landmarks, claude_tasks, landmark_scan, landmark_sites, landmarks, landmarks_api

LOCKS = [(51.66 + i * .001, 6.70 + i * .08) for i in range(6)]      # sechs Schleusen von West nach Ost
CANAL = "Wesel-Datteln-Kanal"


def near(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 111_000, (a[1] - b[1]) * 70_000)


def karte(query, log, timeout=50):
    """Nachgebildetes Overpass: der Kanal mit sechs Schleusen."""
    if "out ids 1" in query:
        lat, lon = map(float, re.search(r"around:150,([\d.]+),([\d.]+)", query).groups())
        return {"elements": [{"type": "way", "id": 1}] if any(near((lat, lon), p) <= 150 for p in LOCKS) else []}
    course = [{"type": "way", "id": 100 + i, "center": {"lat": a, "lon": o}, "tags": {"waterway": "canal", "name": CANAL}} for i, (a, o) in enumerate(LOCKS)]
    locks = [{"type": "way", "id": 200 + i, "bounds": {"minlat": a, "maxlat": a, "minlon": o - .001, "maxlon": o + .001},
              "tags": {"waterway": "canal", "lock": "yes", "lock_name": f"Schleuse {i + 1}", "name": CANAL}} for i, (a, o) in enumerate(LOCKS)]
    return {"elements": course + locks}


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(landmark_scan, "_race", karte)

    def built(st_, e, photo_ids):                   # der Bau selbst ist in test_landmark_sites geprüft
        return {**e, "model": "gebaut"}

    monkeypatch.setattr(landmarks_api, "_make", built)
    return NS(settings={}, cache_dir=tmp_path, scan={}, region_marks={}, root=tmp_path, claude_tasks={}, log=lambda _: None, pick_folder=None)


def lock(n, lat, lon, **kw):
    return {"name": f"Schleuse {n}", "cat": "lock", "lat": lat, "lon": lon, "osm": f"way/{200 + n}", "height": 0,
            "group": "Schleusen am Wesel-Datteln-Kanal", "bodies": None, **kw}


def deliver(st, *objs):
    ident = claude_tasks.api_task_open(st, {"kind": "landmarks", "ref": {}})["task"]["id"]
    claude_tasks.api_task_start(st, {"id": ident, "wish": f"Alle Schleusen entlang des {CANAL}s"})
    text = "```json\n" + json.dumps({"gesamt": len(objs), "objekte": list(objs)}, ensure_ascii=False) + "\n```"
    return ident, claude_tasks.api_task_answer(st, {"id": ident, "text": text})["task"]


def test_search_names_course_and_locks(st):
    out = claude_landmarks.search_map(st, {}, CANAL)
    assert "Schleusen am Gewässer (6)" in out and "Verlauf des Gewässers" in out
    assert all(f"Schleuse {i}" in out for i in range(1, 7)) and "way/200" in out


def test_search_input_cannot_leave_the_query():
    q = claude_landmarks._query('x"];node(1);out;\\ (.*)', (51.0, 6.0, 52.0, 7.0))
    assert 'x"]' not in q and "\\" not in q and '"name"~"x .' in q and "(.*)" not in q.split('"name"~')[1]


def test_six_locks_become_one_group_and_the_invented_seventh_is_flagged(st):
    ident, task = deliver(st, *[lock(i + 1, *p) for i, p in enumerate(LOCKS)], lock(7, 51.9, 7.9))
    flags = {o["name"]: o["flag"] for o in task["objects"]}
    assert flags["Schleuse 7"] == "Lage nicht bestätigt" and [flags[f"Schleuse {i}"] for i in range(1, 7)] == [""] * 6
    ids = [o["id"] for o in task["objects"] if not o["flag"]]
    result = claude_tasks.api_task_apply(st, {"id": ident, "ids": ids})["result"]
    assert len(result["made"]) == 6
    assert [(g["name"], len(g["members"])) for g in result["groups"]] == [("Schleusen am Wesel-Datteln-Kanal", 6)]
    assert landmarks_api.api_drop(st, {"ids": result["ids"]})["made"] == [] and landmarks.load_state()["groups"] == []


def test_group_grows_when_taken_one_by_one(st):
    ident, task = deliver(st, *[lock(i + 1, *p) for i, p in enumerate(LOCKS[:3])])
    for o in task["objects"]:
        claude_tasks.api_task_apply(st, {"id": ident, "ids": [o["id"]]})
    assert [len(g["members"]) for g in landmarks.load_state()["groups"]] == [3]


def test_map_service_down_flags_instead_of_failing(st, monkeypatch):
    def down(query, log, timeout=50):
        raise ValueError("weg")

    monkeypatch.setattr(landmark_scan, "_race", down)
    _, task = deliver(st, lock(1, *LOCKS[0]))
    assert task["objects"][0]["flag"] == "Lage nicht bestätigt" and "Kartendienst" in " ".join(task["objects"][0]["notes"])


def test_one_that_cannot_be_built_takes_nothing(st, monkeypatch):
    def build(st_, e, photo_ids):
        if e["name"] == "Schleuse 2":
            raise ValueError("keine Kammer")
        return {**e, "model": "gebaut"}

    monkeypatch.setattr(landmarks_api, "_make", build)
    ident, task = deliver(st, lock(1, *LOCKS[0]), lock(2, *LOCKS[1]))
    with pytest.raises(ValueError, match="Schleuse 2"):
        claude_tasks.api_task_apply(st, {"id": ident, "ids": [o["id"] for o in task["objects"]]})
    assert landmarks.load_state()["made"] == {}


def test_chosen_finds_bring_outline_height_photos_and_template(st, monkeypatch):
    e = {"id": "osm_way_200", "name": "Schleuse Datteln", "cat": "lock", "kind": "lock", "model": "site", "lat": LOCKS[0][0],
         "lon": LOCKS[0][1], "osm": "way/200", "height": 12, "reach": 100}
    st.scan = {e["id"]: e}
    ring = [(e["lon"], e["lat"]), (e["lon"] + .001, e["lat"]), (e["lon"] + .001, e["lat"] + .001), (e["lon"], e["lat"])]
    monkeypatch.setattr(landmark_sites, "_near", lambda *a: [{"tags": {"lock": "yes"}, "pts": ring, "closed": True}])
    monkeypatch.setattr(landmark_sites, "design", lambda e_, cache: ({"name": "Vorlage Datteln", "category": "generic", "bodies": []}, []))
    ref = {"ids": [e["id"]], "photos": {e["id"]: ["0123456789abcdef"]}}
    d = claude_tasks.api_task_open(st, {"kind": "landmarks", "ref": ref})
    assert d["task"]["total"] == 1 and "1 Foto" in [p["label"] for p in d["parts"]]
    st.settings["claude_way"] = "prompt"
    prompt = claude_tasks.api_task_start(st, {"id": d["task"]["id"], "wish": d["wish"]})["prompt"]
    assert "Höhe 12 m" in prompt and "lock=yes: 0,0" in prompt and "Vorlage Datteln" in prompt


@pytest.mark.parametrize("bad", [{"cat": "burg"}, {"lat": 120}, {"lon": "7"}, {"height": -1}, {"bodies": []}])
def test_impossible_values_are_rejected(st, bad):
    _, task = deliver(st, lock(1, *LOCKS[0], **bad))
    assert task["objects"] == [] and task["rejected"]
