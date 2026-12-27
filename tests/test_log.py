"""Protokoll: Jede Zeile erscheint genau einmal, auch wenn zwischendurch eine neue Aktion beginnt."""
from types import SimpleNamespace

from airportbuilder import savefile
from airportbuilder.server import Log


def test_old_lines_never_come_back():                       # 0.15.1 F10
    log = Log()
    log.append("Szenerie-Suche: Fehler 403")
    first = log.since(0)
    assert first == {"lines": ["Szenerie-Suche: Fehler 403"], "next": 1}
    log.clear()
    assert log.since(first["next"]) == {"lines": [], "next": 1}
    log.append("neu")
    assert log.since(first["next"]) == {"lines": ["neu"], "next": 2} and log == ["neu"]


def test_restarted_program_counts_from_zero():
    log = Log(["eins"])
    assert log.since(40) == {"lines": [], "next": 1}        # die Seite merkt an der kleineren Zahl, dass sie von vorn lesen muss


def test_log_is_saved_as_text(tmp_path):                    # 0.15.1 F11
    st = SimpleNamespace(settings={}, pick_save=lambda start, name: str(tmp_path / name))
    d = savefile.api_save_log(st, {"text": "Zeile eins\nGebäude\n"})
    assert d["saved"] == str(tmp_path / "Airportbuilder-Protokoll.txt")
    assert (tmp_path / "Airportbuilder-Protokoll.txt").read_bytes() == "Zeile eins\nGebäude\n".encode()
