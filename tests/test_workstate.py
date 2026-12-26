"""Zwischenstand je Reiter auf der Server-Seite (workstate.py)."""
import pytest

from airportbuilder import server, workstate


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(workstate, "settings_path", lambda: tmp_path / "cfg" / "settings.json")
    return server.AppState()


def test_saved_stand_comes_back(st, tmp_path):
    saved = workstate.api_save(st, {"area": "orthos", "data": {"tiles": ["+39+002"], "zl": "16"}})
    assert (tmp_path / "cfg" / "stand" / "orthos.json").is_file()
    got = workstate.api_load(st, {"area": "orthos"})
    assert got == {"data": {"tiles": ["+39+002"], "zl": "16"}, "saved_at": saved["saved_at"]}


def test_nothing_saved_yet(st):
    assert workstate.api_load(st, {"area": "route"}) == {"data": None, "saved_at": None}


@pytest.mark.parametrize("area", ["../settings", "changes", "", None, ["airport"]])
def test_only_known_areas_become_files(st, tmp_path, area):
    with pytest.raises(ValueError):
        workstate.api_save(st, {"area": area, "data": {}})
    with pytest.raises(ValueError):
        workstate.api_load(st, {"area": area})
    assert not (tmp_path / "cfg").exists()


def test_data_must_be_an_object(st):
    with pytest.raises(ValueError):
        workstate.api_save(st, {"area": "route", "data": None})


def test_broken_file_is_set_aside(st, tmp_path):
    path = tmp_path / "cfg" / "stand" / "airport.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"data": {"icao"')
    assert workstate.api_load(st, {"area": "airport"}) == {"data": None, "saved_at": None}
    assert (path.parent / "airport.json.defekt").read_bytes() == b'{"data": {"icao"'


def test_finds_are_restored_only_on_request(st):
    st.scan = {"a": {"id": "a", "name": "Turm", "height": 12}}
    workstate.api_save(st, {"area": "landmarks", "data": {"on": ["a"]}})
    st.scan = {}
    workstate.api_load(st, {"area": "landmarks"})
    assert st.scan == {}                                            # nachsehen ändert nichts
    workstate.api_load(st, {"area": "landmarks", "restore": True})
    assert st.scan == {"a": {"id": "a", "name": "Turm", "height": 12}}


def test_write_error_is_reported(st, monkeypatch):
    def full(*a, **k):
        raise OSError("Datenträger voll")

    monkeypatch.setattr(workstate.safefile, "write_json", full)
    with pytest.raises(ValueError, match="Speichern nicht möglich"):
        workstate.api_save(st, {"area": "route", "data": {}})


def test_routes_are_registered():
    assert server.POST_ROUTES["/api/stand_save"] is workstate.api_save
    assert server.POST_ROUTES["/api/stand_load"] is workstate.api_load
    assert "/api/restart" not in server.POST_ROUTES
