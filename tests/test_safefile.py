"""Sicheres Schreiben und Lesen der JSON-Dateien: nichts Halbes, nichts Beschädigtes geht verloren."""

import json
import os
import threading
from pathlib import Path

import pytest

from airportbuilder import changes, project, safefile, settings


@pytest.fixture(autouse=True)
def fresh_hint(monkeypatch):
    monkeypatch.setattr(settings, "broken_file", None, raising=False)


def raise_oserror(*a, **k):
    raise OSError("Platte voll")


def test_half_written_file_is_set_aside(tmp_path):
    p = tmp_path / "EDXX.json"
    p.write_bytes(b'{"icao": "ED')
    data, broken = safefile.read_json(p)
    assert data is None and broken.name == "EDXX.json.defekt" and broken.read_bytes() == b'{"icao": "ED'
    assert not p.exists()


@pytest.mark.parametrize("content", [b"", b"[1, 2]", b"null", b'{"a": "\xff"}'])
def test_unusable_content_counts_as_broken(tmp_path, content):
    p = tmp_path / "a.json"
    p.write_bytes(content)
    data, broken = safefile.read_json(p)
    assert data is None and broken.read_bytes() == content


def test_missing_file_is_not_broken(tmp_path):
    assert safefile.read_json(tmp_path / "fehlt.json") == (None, None)
    assert list(tmp_path.iterdir()) == []


def test_earlier_broken_file_is_not_overwritten(tmp_path):
    p = tmp_path / "a.json"
    names = []
    for content in (b"{1", b"{2", b"{3"):
        p.write_bytes(content)
        names.append(safefile.read_json(p)[1].name)
    assert names == ["a.json.defekt", "a.json.defekt2", "a.json.defekt3"]
    assert [(tmp_path / n).read_bytes() for n in names] == [b"{1", b"{2", b"{3"]


def test_write_creates_folder_and_leaves_no_temp_file(tmp_path):
    p = tmp_path / "neu" / "a.json"
    safefile.write_json(p, {"ä": 1}, indent=1)
    assert p.read_bytes() == '{\n "ä": 1\n}'.encode("utf-8")
    assert [f.name for f in p.parent.iterdir()] == ["a.json"]


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    p = tmp_path / "a.json"
    safefile.write_json(p, {"a": 1})
    monkeypatch.setattr(os, "replace", raise_oserror)
    with pytest.raises(OSError):
        safefile.write_json(p, {"a": 2})
    assert json.loads(p.read_bytes()) == {"a": 1}
    assert [f.name for f in tmp_path.iterdir()] == ["a.json"]


def test_project_settings_and_changes_survive_a_failed_write(tmp_path, monkeypatch):
    saved = project.save_project(project.Project(icao="EDXX"), tmp_path)
    settings.save_settings({"last_icao": "EDXX"})
    change = changes.Change(id="c1", title="alt", groups={})
    change.save()
    before = [f.read_bytes() for f in (saved, settings.settings_path(), change.path)]
    monkeypatch.setattr(os, "replace", raise_oserror)
    change["title"] = "neu"
    for write in (lambda: project.save_project(project.Project(icao="EDXX", version=2), tmp_path),
                  lambda: settings.save_settings({"last_icao": "EDYY"}), change.save):
        with pytest.raises(OSError):
            write()
    assert [f.read_bytes() for f in (saved, settings.settings_path(), change.path)] == before


def test_broken_change_record_is_set_aside(tmp_path):
    change = changes.Change(id="c1", title="Airport EDXX", groups={})
    change.save()
    change.path.write_bytes(b'{"id": "c')
    with pytest.raises(ValueError, match="beschädigt"):
        changes.load("c1")
    assert change.path.with_name("c1.json.defekt").read_bytes() == b'{"id": "c'
    with pytest.raises(ValueError, match="nicht"):
        changes.load("c1")


def test_two_threads_store_the_same_file(tmp_path, monkeypatch):
    """Zwei Berechnungen im Baukasten legten dieselbe Textur zugleich ab, unter Windows scheiterte eine."""
    p, both, real, used = tmp_path / "neu" / "a.png", threading.Barrier(2, timeout=10), Path.write_bytes, []

    def write_together(self, data):
        used.append(self.name)
        both.wait()                                 # beide schreiben, bevor einer umbenennt
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", write_together)
    threads = [threading.Thread(target=safefile.keep, args=(p, b"bild")) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(used)) == 2 and p.read_bytes() == b"bild"
    assert [f.name for f in p.parent.iterdir()] == ["a.png"]


def test_file_that_is_being_read_counts_as_stored(tmp_path, monkeypatch):
    def refused(*a):
        raise PermissionError(13, "Zugriff verweigert")

    monkeypatch.setattr(os, "replace", refused)     # so antwortet Windows, wenn jemand die Datei gerade liest
    with pytest.raises(PermissionError):
        safefile.keep(tmp_path / "fehlt.png", b"bild")
    (tmp_path / "a.png").write_bytes(b"bild")
    safefile.keep(tmp_path / "a.png", b"bild")
    assert [f.name for f in tmp_path.iterdir()] == ["a.png"]
