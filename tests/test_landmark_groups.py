"""Landmarken-Gruppen: bilden, teilen, Länge, Baukasten-Grenze und was Import, Rücknahme und Überschreiben davon behalten."""
import json
from pathlib import Path

import pytest

from airportbuilder import changes, landmark_group_api, landmark_groups, landmark_import, landmark_pack, landmarks, landmarks_api, pack_items
from airportbuilder.dsfread import read_dsf
from airportbuilder.geo import distance_m, offset_point

from .disk_fixture import Faults, PowerCut, made, tree
from .pack_fixture import REL, overlay, state, tower

QUIET = lambda m: None  # noqa: E731


@pytest.fixture
def st(tmp_path, monkeypatch):
    return state(tmp_path, monkeypatch)


def group(*ids, name="Schleusen"):
    return {"id": "g1", "name": name, "members": list(ids)}


def taken(st, base: Path, count: int, name: str = "Reihe") -> list[dict]:
    """Übernommene Türme, je rund 700 m nebeneinander."""
    placed = "OBJECT_DEF objects/turm.obj\n" + "".join(f"OBJECT 0 {7.2 + n / 100:.6f} 50.2 0\n" for n in range(count))
    p = overlay(base, name, placed, {"objects/turm.obj": tower(), "objects/turm.png": "bild"})
    info = pack_items.read(p, st)
    return landmark_import.take(st, info, [i.key for i in info.items])


def commit(st, entries, name: str = "") -> str:
    body = {"ids": [e["id"] for e in entries], "lib": False, "xp": True}
    if name:
        body["group"] = name
    return landmarks_api.api_commit(st, body)["change"]


def bring(st, change: str) -> None:
    changes.import_groups(changes.load(change), ["landmarks"], st.settings, st.root, QUIET)


def marker(st) -> dict:
    return json.loads((landmark_pack.folder(st.root) / landmarks.MARKER).read_text(encoding="utf-8"))


def members(groups) -> list[list[str]]:
    return sorted(sorted(g["members"]) for g in groups)


# ------------------------------------------------------------------ Bilden und teilen

def test_split_one_out_of_four():
    rest, single = landmark_groups.split(group("a", "b", "c", "d"), ["b"])
    assert rest["members"] == ["a", "c", "d"] and single == ["b"]
    assert (rest["id"], rest["name"]) == ("g1", "Schleusen")


def test_split_two_out_of_four_keeps_the_rest_as_a_group():
    rest, single = landmark_groups.split(group("a", "b", "c", "d"), ["d", "a"])
    assert rest["members"] == ["b", "c"] and sorted(single) == ["a", "d"]


def test_split_leaves_no_group_of_one():
    rest, single = landmark_groups.split(group("a", "b", "c"), ["a", "b"])
    assert rest is None and sorted(single) == ["a", "b", "c"]


def test_split_all():
    assert landmark_groups.split(group("a", "b", "c"), None) == (None, ["a", "b", "c"])


def test_split_without_a_choice_is_refused():
    with pytest.raises(ValueError, match="mindestens eine"):
        landmark_groups.split(group("a", "b", "c"), [])


def test_a_group_needs_two_landmarks():
    with pytest.raises(ValueError, match="mindestens zwei"):
        landmark_groups.make("Eins", [{"id": "a"}, {"id": "a"}])


def test_a_landmark_is_only_in_one_group(st):
    s = landmarks.load_state()
    landmark_groups.store(s, group("a", "b", "c"))
    landmark_groups.store(s, {"id": "g2", "name": "Neu", "members": ["c", "d"]})
    assert members(s["groups"]) == [["a", "b"], ["c", "d"]]


def pair(metres: float) -> list[dict]:
    a = (7.2, 50.2)
    far = offset_point(a, metres, 0)
    k = metres / distance_m(a, far)                             # genau diese Entfernung nach dem Maß des Programms
    return [{"id": "a", "lon": a[0], "lat": a[1]}, {"id": "b", "lon": a[0] + (far[0] - a[0]) * k, "lat": a[1]}]


def test_span_limit_is_four_kilometres():
    assert landmark_groups.span_m(pair(4000)) == pytest.approx(4000, abs=.1)
    assert landmark_groups.fits_view(pair(4000))
    assert not landmark_groups.fits_view(pair(4001))


# ------------------------------------------------------------------ Als ein Modell im Baukasten

def recipe(name: str, bodies: int, lon: float) -> dict:
    return {"version": 1, "name": name, "category": "generic", "photos": [], "replaces": [],
            "site": {"icao": "", "lon": lon, "lat": 50.2, "heading": 0},
            "bodies": [{"id": f"k{n}", "name": "Bau", "shape": "box", "x": n * 3, "y": 0, "rot": 0, "z": 0, "l": 2, "w": 2, "h": 5,
                        "faces": {}} for n in range(bodies)]}


def test_sixty_bodies_open_as_one_model():
    assert len(landmark_groups.join("Werk", [recipe("A", 30, 7.2), recipe("B", 30, 7.21)])["bodies"]) == 60


def test_sixty_one_bodies_are_refused():
    with pytest.raises(ValueError, match="höchstens 60"):
        landmark_groups.join("Werk", [recipe("A", 30, 7.2), recipe("B", 31, 7.21)])


def test_bodies_go_back_to_their_landmark():
    two = [recipe("A", 2, 7.2), recipe("B", 2, 7.21)]
    whole = landmark_groups.join("Werk", two)
    assert landmark_groups.part("Werk", two, whole) == [None, None]
    whole["bodies"][-1]["h"] = 9
    first, second = landmark_groups.part("Werk", two, whole)
    assert first is None and [b["h"] for b in second["bodies"]] == [5, 9]
    assert [(b["x"], b["y"]) for b in second["bodies"]] == [pytest.approx((0, 0), abs=.02), pytest.approx((3, 0), abs=.02)]


def test_imported_models_are_edited_one_by_one(st, tmp_path):
    entries = taken(st, tmp_path, 2)
    g = landmark_group_api.api_group(st, {"name": "Paar", "ids": [e["id"] for e in entries]})["group"]
    with pytest.raises(ValueError, match="einzeln"):
        landmark_group_api.api_group_recipe(st, {"id": g["id"]})


def test_a_long_group_is_previewed_but_not_edited_as_one(st, tmp_path):
    p = overlay(tmp_path, "Weit", "OBJECT_DEF objects/turm.obj\nOBJECT 0 7.2 50.2 0\nOBJECT 0 7.3 50.2 0\n", {"objects/turm.obj": tower()})
    info = pack_items.read(p, st)
    ids = [e["id"] for e in landmark_import.take(st, info, [i.key for i in info.items])]
    r = landmark_group_api.api_group(st, {"name": "Weit", "ids": ids})
    assert not r["fits"] and r["span_m"] > 4000
    with pytest.raises(ValueError, match="4 km"):
        landmark_group_api.api_group_recipe(st, {"id": r["group"]["id"]})
    single = landmark_group_api.api_group_split(st, {"id": r["group"]["id"]})
    assert sorted(single["single"]) == sorted(ids) and single["groups"] == []


# ------------------------------------------------------------------ Speichern, Import, Rücknahme

def test_group_survives_import_undo_and_reimport(st, tmp_path):
    entries = taken(st, tmp_path, 3)
    ids = sorted(e["id"] for e in entries)
    change = commit(st, entries, "Schleusen")
    c = changes.load(change)
    assert members(c["landmark_groups"]) == [ids]
    landmarks.save_state({**landmarks.load_state(), "groups": []})      # ab hier zählt nur die Änderung
    for _ in range(2):
        bring(st, change)
        assert members(marker(st)["groups"]) == [ids] == members(landmark_groups.known(st.root))
        assert marker(st)["groups"][0]["name"] == "Schleusen"
        changes.undo_groups(changes.load(change), ["landmarks"], "backup", st.settings, st.root, QUIET)
        assert not landmark_pack.folder(st.root).exists()
        assert members(landmark_groups.known(st.root)) == [ids]              # im Backup, die Gruppe bleibt


def test_an_imported_group_is_split_in_the_tools_tab(st, tmp_path):
    change = commit(st, taken(st, tmp_path, 2), "Paar")
    bring(st, change)
    ident = landmark_groups.known(st.root)[0]["id"]
    landmarks.save_state({**landmarks.load_state(), "groups": []})
    with pytest.raises(ValueError, match="Tools"):
        landmark_group_api.api_group_split(st, {"id": ident})


def test_old_pack_without_groups_is_read(st, tmp_path):
    change = commit(st, taken(st, tmp_path, 2))
    c = changes.load(change)
    c.pop("landmark_groups", None)                              # Protokoll und Kennzeichnung wie vor den Gruppen
    c.save()
    bring(st, change)
    f = landmark_pack.folder(st.root) / landmarks.MARKER
    d = marker(st)
    d.pop("groups", None)
    f.write_text(json.dumps(d), encoding="utf-8")
    info = pack_items.read(landmark_pack.folder(st.root), st)
    assert info.own and info.groups == {} and len(info.items) == 2 and {i.group for i in info.items} == {""}
    assert landmark_groups.known(st.root) == [] == landmark_pack.groups(st.root)


def test_group_survives_overwriting_an_archived_change(st, tmp_path):
    entries = taken(st, tmp_path, 2)
    change = commit(st, entries, "Paar")
    bring(st, change)
    old = changes.load(change)
    new = made(st.settings, st.root, ["orthos"])
    res = changes.merge(new, old, [])
    assert res["landmark_groups"] == old["landmark_groups"] and members(res["landmark_groups"]) == [sorted(e["id"] for e in entries)]
    assert [e["id"] for e in res["landmarks"]] == [e["id"] for e in old["landmarks"]]


def view(st):
    """Was das Paket enthält: (Landmarken, Gruppen), None ohne Paket. Jedes platzierte Modell muss vorhanden sein."""
    pack = landmark_pack.folder(st.root)
    if not pack.is_dir():
        return None
    d = marker(st)
    for dsf in pack.glob("Earth nav data/*/*.dsf"):
        assert all((pack / it.path).is_file() for it in read_dsf(dsf).items)
    return len(d["landmarks"]), [len(g["members"]) for g in d["groups"]], len(read_dsf(pack / REL).items)


def test_crash_while_importing_a_group(tmp_path, monkeypatch):
    def setup(base: Path):
        base.mkdir()
        monkeypatch.setenv("APPDATA", str(base / "appdata"))
        st = state(base, monkeypatch)
        bring(st, commit(st, taken(st, base, 1, "Alt")))
        return st, commit(st, taken(st, base, 3, "Neu")[1:], "Paar")

    st, change = setup(tmp_path / "zaehlen")
    old = view(st)
    with Faults(monkeypatch) as f:
        bring(st, change)
    total, new = f.count, view(st)
    assert old != new and new[1] == [2] and total

    for n in range(total):
        st, change = setup(tmp_path / f"n{n}")
        with pytest.raises(PowerCut):
            with Faults(monkeypatch, n, crash=True):
                bring(st, change)
        landmark_pack._recover(landmark_pack.folder(st.root))          # so beginnt jedes neue Schreiben des Pakets
        assert view(st) in (old, new), f"Abbruch bei Schritt {n}"
        if changes.load(change)["groups"]["landmarks"]["state"] != changes.ACTIVE:
            bring(st, change)
        assert view(st) == new, f"Wiederholung nach Schritt {n}"
