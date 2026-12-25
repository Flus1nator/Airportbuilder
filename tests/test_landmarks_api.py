"""Schnittstelle der Landmarken ohne Browser."""
import types

import pytest

from airportbuilder import landmarks, landmarks_api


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
    st = types.SimpleNamespace(scan={})
    assert [x["id"] for x in landmarks_api.api_list(st, {})["made"]] == made
    d = landmarks_api.api_drop(st, {"ids": [made[0], made[0], "gibt-es-nicht"]})
    assert [x["id"] for x in d["made"]] == made[1:]
    assert [x["id"] for x in landmarks_api.api_drop(st, {"id": made[1]})["made"]] == made[2:]
