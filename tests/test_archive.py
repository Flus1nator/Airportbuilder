"""Archiv für Änderungen: archivieren, zurückholen, überschreiben ohne die Originale zu verlieren."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from airportbuilder import changes, changes_api
from tests.test_v11 import root, settings  # noqa: F401 (Fixtures)

QUIET = lambda m: None  # noqa: E731
NAME = "zOrtho4XP_+39+002"


def pack(place, name, content: bytes):
    p = Path(place) / name
    (p / "Earth nav data").mkdir(parents=True)
    (p / "inhalt.bin").write_bytes(content)
    return p


def snapshot(folder):
    """Alle Dateien eines Ordners als Bytes (ohne die Markierung)."""
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in sorted(Path(folder).rglob("*")) if f.is_file()}


def made(settings, root, content, names=(NAME,), load=True):  # noqa: F811
    c = changes.new(settings, root, "Mallorca")
    packs = [pack(c.folder / "pakete", n, content) for n in names]
    changes.set_group(c, "orthos", packs, replace=True)
    if load:
        changes.import_groups(c, ["orthos"], settings, root, QUIET)
    return c


def here(root, name=NAME):  # noqa: F811
    return root / "Custom Scenery" / name


def undo(c, settings, root, mode="delete"):  # noqa: F811
    changes.undo_groups(changes.load(c["id"]), ["orthos"], mode, settings, root, QUIET)


def test_archive_and_unarchive(root, settings):  # noqa: F811
    c = made(settings, root, b"a")
    assert changes.archive([c["id"]]) == {"archived": [c["id"]]}
    assert len(changes.load(c["id"])["archived"]) == 19
    v = changes_api.view(changes.load(c["id"]))
    assert v["archived"] and v["types"] == ["Orthos"] and v["region"] == "Mallorca" and v["icao"] == ""
    assert changes.load(c["id"])["region"] == "Mallorca"
    changes.unarchive([c["id"]])
    assert "archived" not in changes.load(c["id"])


def test_unfinished_is_refused(root, settings):  # noqa: F811
    done = made(settings, root, b"a")
    c = made(settings, root, b"b", names=("zOrtho4XP_+51+007",), load=False)
    with pytest.raises(ValueError, match="noch nicht fertig"):
        changes.archive([done["id"], c["id"]])
    assert "archived" not in changes.load(done["id"])


def test_api(root, settings):  # noqa: F811
    st = SimpleNamespace(settings=settings, root=root, task=None, orthos=SimpleNamespace(job=None))
    c = made(settings, root, b"a")
    changes_api.ROUTES["/api/changes/archive"](st, {"ids": [c["id"]]})
    assert changes_api.api_list(st, {})["changes"][0]["archived"]
    changes_api.ROUTES["/api/changes/unarchive"](st, {"ids": [c["id"]]})
    assert not changes_api.api_list(st, {})["changes"][0]["archived"]


def two(settings, root):  # noqa: F811
    """Original, alte Änderung darüber (archiviert), neue darüber."""
    pack(root / "Custom Scenery", NAME, b"original\x00\r\n")
    before = snapshot(here(root))
    a = made(settings, root, b"alt")
    changes.archive([a["id"]])
    b = made(settings, root, b"neu")
    return before, a, b


def test_conflict_changes_nothing(root, settings):  # noqa: F811
    _, a, b = two(settings, root)
    res = changes.archive([b["id"]])
    assert res["conflicts"] == [{"id": b["id"], "title": b["title"],
                                 "old": {"id": a["id"], "title": a["title"], "archived": changes.load(a["id"])["archived"]}}]
    assert "archived" not in changes.load(b["id"]) and len(changes.all_changes()) == 2


@pytest.mark.parametrize("mode", ["delete", "backup"])
def test_replace_then_undo_restores_the_original(root, settings, mode):  # noqa: F811
    before, a, b = two(settings, root)
    changes.archive([b["id"]], "replace")
    [m] = changes.all_changes()
    assert m["id"] == b["id"] and m["title"] == a["title"] and m["archived"]
    assert not (b.folder / "ersetzt" / NAME).exists() and not changes.load(m["id"]).get("drop")
    assert (here(root) / "inhalt.bin").read_bytes() == b"neu"
    undo(m, settings, root, mode)
    assert snapshot(here(root)) == before
    if mode == "backup":                        # noch einmal hin und zurück
        changes.import_groups(changes.load(m["id"]), ["orthos"], settings, root, QUIET)
        assert (here(root) / "inhalt.bin").read_bytes() == b"neu"
        undo(m, settings, root)
        assert snapshot(here(root)) == before


def test_replace_twice(root, settings):  # noqa: F811
    before, _, b = two(settings, root)
    changes.archive([b["id"]], "replace")
    c = made(settings, root, b"drei")
    changes.archive([c["id"]], "replace")
    assert [x["id"] for x in changes.all_changes()] == [c["id"]]
    undo(c, settings, root)
    assert snapshot(here(root)) == before


def test_replace_of_two_separate_entries(root, settings):  # noqa: F811
    before, _, b = two(settings, root)
    changes.archive([b["id"]], "new")
    c = made(settings, root, b"drei")
    changes.archive([c["id"]], "replace")
    assert [x["id"] for x in changes.all_changes()] == [c["id"]]
    undo(c, settings, root)
    assert snapshot(here(root)) == before


def test_replace_after_old_went_to_backup(root, settings):  # noqa: F811
    pack(root / "Custom Scenery", NAME, b"original")
    before = snapshot(here(root))
    a = made(settings, root, b"alt")
    changes.archive([a["id"]])
    undo(a, settings, root, "backup")
    stored = Path(changes.load(a["id"])["groups"]["orthos"]["items"][0]["where"])
    b = made(settings, root, b"neu")
    changes.archive([b["id"]], "replace")
    assert not stored.exists() and len(changes.all_changes()) == 1
    undo(b, settings, root)
    assert snapshot(here(root)) == before


def test_replace_carries_the_other_tiles(root, settings):  # noqa: F811
    far = "zOrtho4XP_+39+003"
    pack(root / "Custom Scenery", NAME, b"original")
    before = snapshot(here(root))
    a = made(settings, root, b"alt", names=(NAME, far))
    changes.archive([a["id"]])
    b = made(settings, root, b"neu")
    changes.archive([b["id"]], "replace")
    [m] = changes.all_changes()
    assert sorted(i["name"] for i in m["groups"]["orthos"]["items"]) == [NAME, far] and here(root, far).is_dir()
    undo(m, settings, root)
    assert snapshot(here(root)) == before and not here(root, far).exists()


def test_new_entry_keeps_both(root, settings):  # noqa: F811
    before, a, b = two(settings, root)
    changes.archive([b["id"]], "new")
    assert len([c for c in changes.all_changes() if c.get("archived")]) == 2
    undo(b, settings, root)
    undo(a, settings, root)
    assert snapshot(here(root)) == before


def test_unclean_merge_is_refused(root, settings):  # noqa: F811
    before, a, b = two(settings, root)
    undo(b, settings, root, "backup")          # alt liegt in X-Plane, neu nur im Backup
    with pytest.raises(ValueError, match="Neuen Eintrag anlegen"):
        changes.archive([b["id"]], "replace")
    assert "archived" not in changes.load(b["id"]) and len(changes.all_changes()) == 2
    undo(a, settings, root)
    assert snapshot(here(root)) == before


def test_interrupted_cleanup_is_finished_later(root, settings, monkeypatch):  # noqa: F811
    before, a, b = two(settings, root)
    with monkeypatch.context() as m:
        m.setattr(changes, "finish_merges", lambda: None)
        changes.archive([b["id"]], "replace")
        assert changes.load(a["id"]) and [c["id"] for c in changes.all_changes()] == [b["id"]]
    changes.finish_merges()
    with pytest.raises(ValueError):
        changes.load(a["id"])
    undo(b, settings, root)
    assert snapshot(here(root)) == before


def test_region(root, settings):  # noqa: F811
    assert changes.region_of("+51+007") == "Nordrhein-Westfalen" and changes.region_of("+38+001") == "Ibiza"
    assert changes.region_of("+48+011") == "Bayern" and changes.region_of("+10+010") == "+10+010"
    c = changes.new(settings, root, "Leer")
    assert changes.region(c) == changes.NO_REGION
    p = pack(c.folder / "pakete", "Airportbuilder_EDXX", b"x")
    (p / "Earth nav data" / "+50+000").mkdir()
    (p / "Earth nav data" / "+50+000" / "+51+007.dsf").write_bytes(b"x")
    changes.set_group(c, "airport", [p])
    assert changes.region(c) == "Nordrhein-Westfalen"
