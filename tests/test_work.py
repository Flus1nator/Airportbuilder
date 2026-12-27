"""Abbrechen und Laufzeitgrenze langer Anfragen, dazu die Umwandlung von numpy-Werten in Antworten."""
import json
import threading

import numpy as np
import pytest

from airportbuilder import work
from airportbuilder.server import to_json


def test_numpy_values_do_not_break_an_answer():
    """Fehler aus 0.15.1: „Object of type bool is not JSON serializable“, die Bäume fehlten in der 3D-Vorschau."""
    assert json.loads(to_json({"a": np.bool_(True), "b": np.float32(1.5), "c": np.int64(3), "d": np.arange(2)})) == {"a": True, "b": 1.5, "c": 3, "d": [0, 1]}


def test_a_running_request_can_be_stopped_from_outside():
    ready, out = threading.Event(), []

    def run():
        try:
            with work.running("a"):
                while True:
                    work.step("Kachel 1")
                    ready.set()
        except work.Cancelled as ex:
            out.append(str(ex))

    t = threading.Thread(target=run)
    t.start()
    assert ready.wait(5) and work.api_state(None, {"job": "a"})["step"] == "Kachel 1"
    work.api_stop(None, {"job": "a"})
    t.join(5)
    assert out == ["Abgebrochen. Es wurde nichts geändert."] and work.api_state(None, {"job": "a"})["step"] == ""


def test_idle_time_grows_only_without_progress(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(work.time, "monotonic", lambda: now[0])
    with work.running("b"):
        now[0] += work.LIMIT_S + 1
        s = work.api_state(None, {"job": "b"})
        assert s["idle"] > s["limit"]
        work.step()
        assert work.api_state(None, {"job": "b"})["idle"] == 0


def test_without_a_mark_nothing_can_be_stopped():
    with work.running(""):
        work.step("frei")
    with pytest.raises(work.Cancelled), work.running("c"):
        work.api_stop(None, {"job": "c"})
        work.step()
