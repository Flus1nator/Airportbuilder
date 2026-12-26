"""0.11.2: zusammengesetzte Bildquellen, Verknüpfungen aus dem Backup, Kachelordner wie bei Ortho4XP."""

import io
import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from airportbuilder import changes, links, ortho_build, ortho_sources, ortho_tiles, scenery_ini
from airportbuilder.ortho_grid import tile_xy
from airportbuilder.ortho_sources import GERMANY, SOURCES, Source, TileStore, allowed, choose
from tests.test_v11 import root, settings, tile_pack  # noqa: F401

QUIET = lambda m: None  # noqa: E731


def jpg(im):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=92)
    return b.getvalue()


# ------------------------------------------------------------------ Bildquellen

def test_wms_block_is_fetched_once_and_split(tmp_path, monkeypatch):
    store, calls = TileStore(tmp_path), []
    a = np.zeros((2048, 2048, 3), np.uint8)
    a[..., 0] = np.repeat(np.arange(8) * 30, 256)[None, :]
    a[..., 1] = 90

    def fetch(url, *_):
        calls.append(url)
        return jpg(Image.fromarray(a))
    monkeypatch.setattr(store, "_fetch", fetch)
    src = GERMANY[0]
    x, y = (int(v) // 8 * 8 for v in tile_xy(53.4, 7.6, 17))
    for i in range(8):
        im = np.asarray(Image.open(io.BytesIO(store.get(src, 17, x + i, y + 3))))
        assert abs(int(im[128, 128, 0]) - i * 30) < 6
    assert len(calls) == 1 and "LAYERS=ni_dop20" in calls[0] and "EPSG%3A3857" in calls[0]


def test_gaps_are_filled_from_the_neighbouring_source(tmp_path, monkeypatch):
    a = Source("AAA", "West", "a", ((50, 5, 54, 9),), "")
    b = Source("BBB", "Ost", "b", ((50, 5, 54, 9),), "")
    west = np.full((256, 256, 3), 255, np.uint8)
    west[:, :128] = (200, 30, 30)
    ost = np.full((256, 256, 3), 255, np.uint8)
    ost[:, 100:] = (30, 30, 200)
    store = TileStore(tmp_path)
    monkeypatch.setattr(store, "_fetch", lambda url, *a: jpg(Image.fromarray(west if url == "a" else ost)))
    x, y = (int(v) for v in tile_xy(52.5, 7.5, 15))
    im = np.asarray(Image.open(io.BytesIO(store.get(Source("EUR", "beide", "", a.areas, "", parts=(a, b)), 15, x, y)))).astype(int)
    assert im[128, 60, 0] > 150 > im[128, 60, 2] and im[128, 200, 2] > 150 > im[128, 200, 0]
    assert not (im.min(2) > 240).any()                          # kein weißer Saum an der Grenze


def test_failed_service_is_not_taken_for_missing_images(tmp_path, monkeypatch):
    store = TileStore(tmp_path)
    monkeypatch.setattr(store, "_fetch", lambda url, *a: (_ for _ in ()).throw(RuntimeError("Netz weg")))
    de = next(s for s in SOURCES if s.key == "DEU")
    x, y = (int(v) for v in tile_xy(53.4, 7.6, 15))
    with pytest.raises(RuntimeError, match="Niedersachsen"):
        store.get(de, 15, x, y)
    assert store.failures([(53.4, 7.6)], de) == ["Niedersachsen"] and not list(tmp_path.rglob("*.jpg"))


def test_failed_neighbour_does_not_stop_the_tile(tmp_path, monkeypatch):
    """Fällt Schleswig-Holstein aus, geht es auf der niedersächsischen Seite der Elbe weiter."""
    store = TileStore(tmp_path)
    half = np.full((2048, 2048, 3), 255, np.uint8)
    half[:, :1100] = (60, 120, 60)

    def fetch(url, *_):
        if "gdi-sh" in url:
            raise RuntimeError("Netz weg")
        return jpg(Image.fromarray(half))
    monkeypatch.setattr(store, "_fetch", fetch)
    de = next(s for s in SOURCES if s.key == "DEU")
    x, y = (int(v) // 8 * 8 for v in tile_xy(53.5, 9.2, 15))
    im = np.asarray(Image.open(io.BytesIO(store.get(de, 15, x + 4, y))))
    assert im[128, 20, 1] > 100 and im[128, 200].max() < 20


def test_settings_choose_the_source(tmp_path, monkeypatch):
    store = TileStore(tmp_path)
    have = {"DEU": 3, "PDOK": 9}
    grid = [(53.1 + i / 20, 7.1 + i / 50) for i in range(9)]
    xs = {tuple(int(v) for v in tile_xy(*p, 14)): i for i, p in enumerate(grid)}
    good = jpg(Image.fromarray(np.random.default_rng(1).integers(0, 255, (256, 256, 3), np.uint8)))
    monkeypatch.setattr(store, "get", lambda src, z, x, y: good if xs[x, y] < have.get(src.key, 0) else None)
    assert choose(store, (53, 7), grid).key == "PDOK"
    mixed = choose(store, (53, 7), grid, {"ortho_source": "DEU"})
    assert mixed.key == "EUR" and mixed.parts[0] is GERMANY[0] and mixed.parts[-1].key == "PDOK"
    assert choose(store, (53, 7), grid, {"ortho_sources": {"PDOK": False}}).key == "DEU"
    assert "PDOK" not in {s.key for s in allowed({"ortho_sources": {"PDOK": False}})}
    assert ortho_sources.available({}, (53, 7)) and not ortho_sources.available({}, (0, 0))


# ------------------------------------------------------------------ Verknüpfen und Verschieben

def ini(root):
    return (root / "Custom Scenery" / "scenery_packs.ini").read_text()


def test_link_from_backup_and_back(root, settings):  # noqa: F811
    far = tile_pack(Path(settings["backup_dir"]) / "Alt", "zOrtho4XP_+39+002", (39, 2), [17])
    link = root / "Custom Scenery" / far.name
    ortho_tiles.link(settings, root, str(far))
    assert links.is_link(link) and links.same(link, far) and f"SCENERY_PACK Custom Scenery/{far.name}/" in ini(root)
    rows = [t for t in ortho_tiles.inventory(settings, root) if t["tile"] == "+39+002"]
    assert len(rows) == 1 and rows[0]["state"] == "aktiv" and Path(rows[0]["linked"]) == far
    ortho_tiles.switch(settings, root, str(link), False)
    assert not link.exists() and far.name not in ini(root) and len(list((far / "textures").iterdir())) == 1
    assert [t["state"] for t in ortho_tiles.inventory(settings, root) if t["tile"] == "+39+002"] == ["backup"]


def test_move_loose_tile_in_and_out(root, settings):  # noqa: F811
    far = tile_pack(Path(settings["backup_dir"]), "zOrtho4XP_+39+002", (39, 2), [17])
    here = root / "Custom Scenery" / far.name
    ortho_tiles.move_in(settings, root, str(far), changes.Mover())
    assert here.is_dir() and not links.is_link(here) and not far.exists() and far.name in ini(root)
    ortho_tiles.move_out(settings, root, str(here), changes.Mover())
    assert far.is_dir() and not here.exists() and far.name not in ini(root)


def saved(root, settings, zl=18):
    c = changes.new(settings, root, "Route")
    p = tile_pack(c.folder / "pakete", "zOrtho4XP_+39+002", (39, 2), [zl])
    changes.set_group(c, "orthos", [p], replace=True)
    return c


def test_link_of_a_change_goes_when_the_backup_goes(root, settings):  # noqa: F811
    c = saved(root, settings)
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    changes.undo_groups(c, ["orthos"], "backup", settings, root, QUIET)
    where = c["groups"]["orthos"]["items"][0]["where"]
    link = root / "Custom Scenery" / "zOrtho4XP_+39+002"
    ortho_tiles.link(settings, root, where)
    changes.adopt_old(settings, root)
    assert [x["id"] for x in changes.all_changes()] == [c["id"]] and links.is_link(link)
    # importieren verschiebt den echten Ordner an die Stelle der Verknüpfung
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    assert link.is_dir() and not links.is_link(link) and ini(root).count("zOrtho4XP_+39+002") == 1
    changes.undo_groups(c, ["orthos"], "backup", settings, root, QUIET)
    ortho_tiles.link(settings, root, c["groups"]["orthos"]["items"][0]["where"])
    changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    assert not links.is_link(link) and "zOrtho4XP_+39+002" not in ini(root)


def test_same_folder_name_replaces_and_undo_restores(root, settings):  # noqa: F811
    cs = root / "Custom Scenery"
    old = tile_pack(cs, "zOrtho4XP_+39+002", (39, 2), [16])
    scenery_ini.register(root, [old], "ortho")
    c = saved(root, settings)
    c["groups"]["orthos"]["items"][0]["replaces_ortho"] = [str(old)]
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    row = [t for t in ortho_tiles.inventory(settings, root) if t["tile"] == "+39+002"]
    assert [(t["state"], t["zl"], t["change"]) for t in row] == [("aktiv", {"18": 1}, c["id"])]
    later = saved(root, settings, 19)
    changes.import_groups(later, ["orthos"], settings, root, QUIET)
    with pytest.raises(ValueError, match="baut darauf auf"):
        changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    changes.undo_groups(later, ["orthos"], "delete", settings, root, QUIET)
    changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    assert [t["zl"] for t in ortho_tiles.inventory(settings, root) if t["tile"] == "+39+002"] == [{"16": 1}]
    assert ini(root).count("SCENERY_PACK Custom Scenery/zOrtho4XP_+39+002/") == 1


def test_replacing_a_linked_tile_keeps_the_backup(root, settings):  # noqa: F811
    far = tile_pack(Path(settings["backup_dir"]), "zOrtho4XP_+39+002", (39, 2), [16])
    ortho_tiles.link(settings, root, str(far))
    c = saved(root, settings)
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    here = root / "Custom Scenery" / far.name
    assert not links.is_link(here) and far.is_dir()
    changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    assert links.is_link(here) and links.same(here, far) and far.name in ini(root)


def test_only_links_are_dropped(tmp_path):
    (tmp_path / "echt").mkdir()
    with pytest.raises(ValueError, match="keine Verknüpfung"):
        links.drop(tmp_path / "echt")
    links.make(tmp_path / "echt", tmp_path / "link")
    (tmp_path / "echt" / "a.txt").write_text("x")
    changes.remove(tmp_path / "link")
    assert (tmp_path / "echt" / "a.txt").is_file() and not (tmp_path / "link").exists()


# ------------------------------------------------------------------ Abbrüche

def two_tiles(root, settings):
    """Änderung mit zwei Kacheln, die erste ersetzt ein Paket von Ortho4XP."""
    old = tile_pack(root / "Custom Scenery", "zOrtho4XP_+39+002", (39, 2), [16])
    scenery_ini.register(root, [old], "ortho")
    c = changes.new(settings, root, "Route")
    packs = [tile_pack(c.folder / "pakete", f"zOrtho4XP_+39+00{n}", (39, n), [18]) for n in (2, 3)]
    changes.set_group(c, "orthos", packs, replace=True)
    return c


class Stops(changes.Mover):
    """Verschieben, das bei einer Kachel scheitert, als hätte X-Plane sie offen."""

    def __init__(self, word):
        super().__init__()
        self.word = word

    def move(self, src, dst):
        if self.word in str(src):
            raise ValueError("in Benutzung")
        super().move(src, dst)


def zoom(root, settings):  # noqa: F811
    return {t["tile"]: t["zl"] for t in ortho_tiles.inventory(settings, root) if t["state"] == "aktiv"}


def test_half_import_then_delete_restores_the_old_pack(root, settings):  # noqa: F811
    c = two_tiles(root, settings)
    with pytest.raises(ValueError, match="in Benutzung"):
        changes.import_groups(c, ["orthos"], settings, root, QUIET, Stops("+39+003"))
    with pytest.raises(ValueError, match="teilweise importiert"):
        changes.discard(c)
    changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    assert zoom(root, settings)["+39+002"] == {"16": 1}


@pytest.mark.parametrize("mode", ["backup", "delete"])
def test_undo_can_be_retried(root, settings, monkeypatch, mode):  # noqa: F811
    c = two_tiles(root, settings)
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    real, fail = changes._take_out, [True]

    def take_out(change, it, *a):
        if it["name"].endswith("3") and fail.pop():
            raise ValueError("in Benutzung")
        real(change, it, *a)
    fail = [False, True]
    monkeypatch.setattr(changes, "_take_out", take_out)
    with pytest.raises(ValueError, match="in Benutzung"):
        changes.undo_groups(c, ["orthos"], mode, settings, root, QUIET)
    changes.undo_groups(changes.load(c["id"]), ["orthos"], mode, settings, root, QUIET)
    assert zoom(root, settings) == {**zoom(root, settings), "+39+002": {"16": 1}} and "+39+003" not in zoom(root, settings)


def test_failed_restore_is_repeated(root, settings):  # noqa: F811
    c = two_tiles(root, settings)
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    with pytest.raises(ValueError, match="in Benutzung"):
        changes.undo_groups(c, ["orthos"], "backup", settings, root, QUIET, Stops("ersetzt"))
    c = changes.load(c["id"])
    changes.undo_groups(c, ["orthos"], "backup", settings, root, QUIET)
    assert zoom(root, settings)["+39+002"] == {"16": 1}
    assert all(Path(settings["backup_dir"]) in Path(i["where"]).parents for i in c["groups"]["orthos"]["items"])


def test_disabled_pack_stays_disabled_after_undo(root, settings):  # noqa: F811
    c = two_tiles(root, settings)
    scenery_ini.switch(root, root / "Custom Scenery" / "zOrtho4XP_+39+002", False)
    changes.import_groups(c, ["orthos"], settings, root, QUIET)
    changes.undo_groups(c, ["orthos"], "delete", settings, root, QUIET)
    assert "SCENERY_PACK_DISABLED Custom Scenery/zOrtho4XP_+39+002/" in ini(root)


def test_foreign_overlay_links_stay(root, settings, tmp_path):  # noqa: F811
    (tmp_path / "weg").mkdir()
    mine = root / "Custom Scenery" / "yOrtho4XP_Overlays_Platte"
    links.make(tmp_path / "weg", mine)
    (tmp_path / "weg").rmdir()                                  # Laufwerk nicht angeschlossen
    far = tile_pack(Path(settings["backup_dir"]), "zOrtho4XP_+39+002", (39, 2), [17])
    ortho_tiles.link(settings, root, str(far))
    ortho_tiles.switch(settings, root, str(root / "Custom Scenery" / far.name), False)
    assert links.is_link(mine)


@pytest.mark.parametrize("on_land", [False, True])
def test_outage_only_matters_on_land(tmp_path, monkeypatch, on_land):
    """Fällt der Dienst nur über dem Meer aus, entsteht die Textur trotzdem."""
    cell = ortho_build.cell_at(53.5, 7.5, 14)
    s, w, n, e = cell.bounds
    mid = (s + n) / 2
    store = TileStore(tmp_path / "bilder")

    def get(src, z, x, y):
        if (y - cell.y) < 8 or on_land:                         # Nordhälfte: Meer
            raise RuntimeError("Dienst weg")
        return jpg(Image.new("RGB", (256, 256), (90, 120, 70)))
    monkeypatch.setattr(store, "get", get)
    monkeypatch.setattr(store, "_fetch", lambda *a: (_ for _ in ()).throw(RuntimeError("Dienst weg")))
    south = mid - (n - s) / 8
    p = [(w, s), (e, s), (e, south), (w, south)]
    land = np.array([[(*p[i], 0) for i in t] for t in ((0, 1, 2), (0, 2, 3))], float)

    def build():
        return ortho_build.build_textures(tmp_path / "paket", (53, 7), [cell], SOURCES[1], store, [land], [],
                                          threading.Event(), lambda *a: None)
    if on_land:
        with pytest.raises(RuntimeError, match="Dienst weg"):
            build()
    else:
        assert build()[1] == []
