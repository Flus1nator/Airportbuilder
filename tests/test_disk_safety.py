"""Der X-Plane-Ordner bleibt heil: Importieren und Rückgängig lassen jede fremde Datei Byte für Byte, wie sie war,
auch wenn mittendrin eine Dateioperation scheitert oder der Rechner ausgeht."""
import os
import shutil
import sys
from itertools import count
from pathlib import Path

import pytest

from airportbuilder import base as bs
from airportbuilder import builder, changes, changes_api, landmarks, links, scenery_ini
from airportbuilder.builder import build_project
from airportbuilder.dsfread import DsfItem
from airportbuilder.project import Project

from .disk_fixture import Faults, PowerCut, listed, made, tile_pack, tree
from .dsf_fixture import box_obj, fake_dsftool, make_pack, make_xplane
from .test_v06 import OFFICE, by_name, load, pb

QUIET = lambda m: None  # noqa: E731
KINDS = ["airport", "orthos", "overlays", "landmarks", "fremdes_paket", "standard_gebaeude", "verknuepfung", "flugplan"]
TILE = "zOrtho4XP_+39+002"
LINKED = "zOrtho4XP_+39+004"
OWN = "Airportbuilder_EDXX"
# Zeilenenden wie unter Windows, ein ausgeschaltetes Paket, ein Umlaut, keine Leerzeile am Ende
INI = ("I\r\n1000 Version\r\nSCENERY\r\n\r\nSCENERY_PACK Custom Scenery/Insel Übung/\r\nSCENERY_PACK Custom Scenery/Fremd_EDXX/\r\n"
       f"SCENERY_PACK_DISABLED Custom Scenery/{OWN}/\r\nSCENERY_PACK *GLOBAL_AIRPORTS*\r\nSCENERY_PACK_DISABLED Custom Scenery/{TILE}/\r\n"
       f"SCENERY_PACK Custom Scenery/zAlt_+39+003/\r\nSCENERY_PACK Custom Scenery/{LINKED}/\r\nSCENERY_PACK Custom Scenery/zOrtho4XP_+50+007/")


def _small_models(items, out, log=print):
    """Ein Würfel je Landmarke: Die echten Modelle zu rechnen dauert, und um sie geht es hier nicht."""
    (out / "objects").mkdir(parents=True)
    placed = []
    for e in items:
        (out / "objects" / f"{e['id']}.obj").write_text(box_obj(10, 10, e["height"]))
        placed.append(DsfItem("obj", f"objects/{e['id']}.obj", e["lon"], e["lat"]))
    return placed


class World:
    """X-Plane-Ordner voller fremder Pakete und ein Backup auf einer anderen Platte."""

    def __init__(self, tmp: Path, monkeypatch) -> None:
        self.tmp, self.mp = tmp, monkeypatch
        fake_dsftool(monkeypatch)
        monkeypatch.setattr(landmarks, "find_dsftool", builder.find_dsftool)
        monkeypatch.setattr(landmarks, "compile_dsf", builder.compile_dsf)
        monkeypatch.setattr(landmarks, "build_landmarks", _small_models)
        bs._cache.clear()
        self.root = make_xplane(tmp)
        self.far = tmp / "Platte D"
        self.cs = self.root / "Custom Scenery"
        self.settings = {"backup_dir": str(self.far / "Backup"), "backup_on": True}
        (self.root / "Output" / "FMS plans").mkdir(parents=True)
        (self.root / "Output" / "FMS plans" / "EIGENER.fms").write_bytes(b"I\r\n1100 Version\r\n")
        (self.far / "Backup").mkdir(parents=True)
        make_pack(self.root)
        (self.cs / "Insel Übung").mkdir()
        (self.cs / "Insel Übung" / "library.txt").write_bytes(b"A\n800\nLIBRARY\n")
        (self.cs / OWN).mkdir()                                     # von Hand angelegt, ohne Kennzeichnung
        (self.cs / OWN / "Handarbeit.txt").write_bytes(b"lange gebaut")
        tile_pack(self.cs, TILE, (39, 2), [16])
        tile_pack(self.cs, "zAlt_+39+003", (39, 3), [16, 17])
        tile_pack(self.cs, "zOrtho4XP_+50+007", (50, 7), [16])
        links.make(tile_pack(self.far / "Sammlung", LINKED, (39, 4), [16]), self.cs / LINKED)
        scenery_ini.ini_path(self.root).write_bytes(INI.encode("utf-8"))

    def tree(self) -> dict[str, str]:
        return tree(self.root, self.far, without=self.root / "Output" / "Airportbuilder")

    def new(self, title: str) -> changes.Change:
        return changes.new(self.settings, self.root, title)

    # ---------------------------------------------------------- je Art eine erzeugte Änderung

    def make(self, kind: str) -> str:
        return getattr(self, f"_{kind}")()["id"]

    def _airport(self):
        c = self.new("Airport EDXX")
        p = c.folder / "pakete" / OWN
        (p / "Earth nav data").mkdir(parents=True)
        (p / "Earth nav data" / "apt.dat").write_bytes(b"neu")
        changes.set_group(c, "airport", [p], replace=True)
        return c

    def _orthos(self):
        c = self.new("Region")
        packs = [tile_pack(c.folder / "pakete", n, t, [18]) for n, t in ((TILE, (39, 2)), ("zOrtho4XP_+39+003", (39, 3)))]
        changes.set_group(c, "orthos", packs, replace=True)
        c["groups"]["orthos"]["items"][1]["replaces_ortho"] = [str(self.cs / "zAlt_+39+003")]
        c.save()
        return c

    def _overlays(self):
        c = made(self.settings, self.root, ["orthos", "overlays"])
        f = c.folder / "pakete" / "yAirportbuilder_Overlays" / "Earth nav data" / "+30+000" / "+39+002.dsf.inaktiv"
        f.parent.mkdir()
        f.write_bytes(b"overlay")
        return c

    def _landmarks(self, ident: str = "tetraeder_bottrop"):
        c = self.new("Landmarken")
        items = [e for e in landmarks.entries() if e["id"] == ident]
        out = c.folder / "pakete" / landmarks.PACK
        out.parent.mkdir(parents=True)
        landmarks.build_pack(self.root, items, out, None, QUIET)
        c["landmarks"] = items
        changes.set_group(c, "landmarks", [out], kind="shared", ids=[ident])
        return c

    def _landmarks_vorher(self):
        return self._landmarks("bramme_essen")

    def _build(self, cfg: dict):
        c = self.new("Airport EDXX")
        res = build_project(Project("EDXX", [pb("neu", OFFICE)], base=cfg), self.root, log=QUIET, stage=c.folder / "pakete")
        if res.edits:
            changes.set_merge(c, "airport", res.output_dir, res.edits, "1 Gebäude", res.own)
        else:
            changes.set_group(c, "airport", [res.output_dir], replace=True)
        return c

    def _fremdes_paket(self):
        own = self.cs / OWN / "Earth nav data"                      # das eigene Paket wird dabei abgeschaltet
        if not own.exists():
            own.mkdir()
            (own / "apt.dat").write_bytes(b"eigen")
        key = by_name(load(self.root, {"kind": "custom", "pack": "Fremd_EDXX"}))["Halle A.obj@7.140"].key
        c = self._build({"kind": "custom", "pack": "Fremd_EDXX", "fill_gaps": False, "choices": {key: "removed"}})
        assert c["groups"]["airport"]["items"][0]["switch_off"]
        return c

    def _standard_gebaeude(self):
        shutil.rmtree(self.cs / OWN, ignore_errors=True)            # hier gibt es noch kein eigenes Paket
        key = by_name(load(self.root, {"kind": "default"}))["Gray.agp@7.140"].key
        return self._build({"kind": "default", "choices": {key: "removed"}})

    def _verknuepfung(self):
        c = self.new("Route")
        changes.set_group(c, "orthos", [tile_pack(c.folder / "pakete", LINKED, (39, 4), [18])], replace=True)
        return c

    def _flugplan(self):
        c = self.new("Flugplan EDXXEDYY01")
        f = c.folder / "EDXXEDYY01.fms"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"I\n1100 Version\n")
        changes.set_file(c, "flightplan", f, self.root / "Output" / "FMS plans" / f.name)
        return c

    # ---------------------------------------------------------- jedes Mal frisch von der Platte, wie nach einem Neustart

    def run(self, ident: str) -> None:
        c = changes.load(ident)
        todo = [k for k, g in c["groups"].items() if g["state"] in (changes.READY, changes.SAVED)]
        changes.import_groups(c, todo, self.settings, self.root, QUIET)

    def undo(self, ident: str, mode: str = "delete") -> None:
        c = changes.load(ident)
        changes.undo_groups(c, list(c["groups"]), mode, self.settings, self.root, QUIET)


@pytest.fixture
def xplane(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


@pytest.fixture(params=["eine Platte", "zwei Platten"])
def disks(request, monkeypatch):
    """Zwei Platten: Umbenennen genügt nicht, es wird kopiert."""
    if request.param == "zwei Platten":
        monkeypatch.setattr(changes, "same_disk", lambda a, b: False)


def ready(xplane, kind) -> tuple[str, dict]:
    """Änderung und Stand davor. Eigenes, das die Art voraussetzt, steht schon da."""
    if kind == "landmarks":
        xplane.run(xplane.make("landmarks_vorher"))
    changes.discard(changes.load(xplane.make(kind)))
    before = xplane.tree()
    c = xplane.make(kind)
    assert xplane.tree() == before                          # erzeugen allein ändert nichts
    return c, before


@pytest.mark.parametrize("kind", KINDS)
def test_undo_restores_every_byte(xplane, kind, disks):
    c, before = ready(xplane, kind)
    xplane.run(c)
    assert xplane.tree() != before
    xplane.undo(c)
    assert xplane.tree() == before


def interrupted(xplane, monkeypatch, what, ident, n, crash) -> str:
    """what(ident) mit einem Fehler bei Schritt n. Liefert, was scheiterte, oder "", wenn es so viele Schritte gar nicht gibt."""
    with Faults(monkeypatch, n, crash) as f:
        try:
            what(ident)
        except (OSError, ValueError, PowerCut):
            if not f.failed_at:
                raise
    assert f.failed_at or n > 3
    return f.failed_at and f"Schritt {n}: {f.failed_at}"


@pytest.mark.parametrize("crash", [False, True], ids=["Fehler", "Absturz"])
@pytest.mark.parametrize("kind", KINDS)
def test_import_that_breaks_off_can_be_taken_back(xplane, monkeypatch, kind, crash, disks):
    c, before = ready(xplane, kind)
    for n in count():                                       # jede Dateioperation einmal scheitern lassen
        at = interrupted(xplane, monkeypatch, xplane.run, c, n, crash)
        xplane.undo(c)
        assert xplane.tree() == before, at
        if not at:
            break
        c = xplane.make(kind)


@pytest.mark.parametrize("crash", [False, True], ids=["Fehler", "Absturz"])
@pytest.mark.parametrize("kind", KINDS)
def test_import_can_be_repeated_after_breaking_off(xplane, monkeypatch, kind, crash, disks):
    c, before = ready(xplane, kind)
    xplane.run(c)
    names = set(xplane.tree())
    xplane.undo(c)
    at = "noch keiner"
    for n in count():
        if not at:
            break
        c = xplane.make(kind)
        at = interrupted(xplane, monkeypatch, xplane.run, c, n, crash)
        if at:
            xplane.run(c)
        assert set(xplane.tree()) == names, at
        xplane.undo(c)
        assert xplane.tree() == before, at


@pytest.mark.parametrize("crash", [False, True], ids=["Fehler", "Absturz"])
@pytest.mark.parametrize("kind", KINDS)
def test_undo_that_breaks_off_can_be_repeated(xplane, monkeypatch, kind, crash, disks):
    c, before = ready(xplane, kind)
    for n in count():
        xplane.run(c)
        at = interrupted(xplane, monkeypatch, xplane.undo, c, n, crash)
        xplane.undo(c)
        assert xplane.tree() == before, at
        if not at:
            break
        c = xplane.make(kind)


@pytest.mark.parametrize("crash", [False, True], ids=["Fehler", "Absturz"])
@pytest.mark.parametrize("kind", KINDS)
def test_way_through_the_backup_can_break_off(xplane, monkeypatch, kind, crash, disks):
    """Ins Backup und wieder zurück, unterwegs scheitert etwas. Danach endgültig löschen: alles wie vorher."""
    c, before = ready(xplane, kind)
    store = lambda i: xplane.undo(i, "backup")  # noqa: E731
    for what in (store, xplane.run):
        at = "noch keiner"
        for n in count(0, 2):                               # jeder zweite Schritt: Die übrigen Tests prüfen schon jeden
            if not at:
                break
            xplane.run(c)
            if what == xplane.run:
                store(c)
            at = interrupted(xplane, monkeypatch, what, c, n, crash)
            xplane.undo(c)
            assert xplane.tree() == before, at
            c = xplane.make(kind)


# ------------------------------------------------------------------ Offene Dateien

def test_file_in_use_stops_the_undo_before_anything_happens(xplane, monkeypatch):
    """Die zweite von zwei Kacheln ist gesperrt. Die erste darf dann nicht schon weg sein."""
    c = xplane.make("orthos")
    xplane.run(c)
    before, real = xplane.tree(), os.rename

    def rename(a, b, **k):
        if Path(a).name == "zOrtho4XP_+39+003":
            raise PermissionError(13, "Zugriff verweigert")
        real(a, b, **k)
    monkeypatch.setattr(os, "rename", rename)
    for mode in ("delete", "backup"):
        with pytest.raises(ValueError, match="Bitte X-Plane beenden"):
            xplane.undo(c, mode)
        assert xplane.tree() == before


@pytest.mark.skipif(sys.platform != "win32", reason="nur Windows sperrt offene Dateien")
def test_file_open_in_xplane(xplane):
    c = xplane.make("orthos")
    xplane.run(c)
    before = xplane.tree()
    for tile in (TILE, "zOrtho4XP_+39+003"):
        with open(next((xplane.cs / tile / "textures").iterdir()), "rb"):
            with pytest.raises(ValueError, match="X-Plane"):
                xplane.undo(c)
        assert xplane.tree() == before                      # ganz oder gar nicht


def test_locked_file_in_a_foreign_pack_leaves_it_untouched(xplane, monkeypatch):
    c = xplane.make("fremdes_paket")
    before, real = xplane.tree(), os.replace

    def replace(a, b, **k):
        if Path(b).suffix == ".dsf":
            raise PermissionError(13, "Zugriff verweigert")
        real(a, b, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", replace)
        with pytest.raises(ValueError, match="Bitte X-Plane beenden"):
            xplane.run(c)
    assert xplane.tree() == before and not changes.partial(changes.load(c))


def test_failed_import_leaves_no_trace_at_once(xplane, monkeypatch):
    """Lässt sich das neue Paket nicht hinstellen, liegt das fremde sofort wieder an seinem Platz."""
    c = xplane.make("airport")
    before, real = xplane.tree(), os.rename

    def rename(a, b, **k):
        if Path(a).parent.name == "pakete":
            raise PermissionError(13, "Zugriff verweigert")
        real(a, b, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "rename", rename)
        with pytest.raises(ValueError, match="in Benutzung"):
            xplane.run(c)
    assert xplane.tree() == before and not changes.partial(changes.load(c))
    changes.discard(changes.load(c))


# ------------------------------------------------------------------ Was der Nutzer dazwischen tut

def test_file_changed_since_the_import_stays_and_the_original_is_kept(xplane):
    dsf = xplane.cs / "Fremd_EDXX" / "Earth nav data" / "+50+000" / "+50+007.dsf"
    original = dsf.read_bytes()
    c = xplane.make("fremdes_paket")
    xplane.run(c)
    dsf.write_bytes(b"in WED bearbeitet")
    xplane.undo(c)
    assert dsf.read_bytes() == b"in WED bearbeitet"
    assert original in [f.read_bytes() for f in changes.load(c).folder.rglob("*.dsf")]


def test_broken_off_import_must_go_back_first(xplane, monkeypatch):
    """Eine zweite Änderung brach ab, während sie das Paket der ersten ersetzte: Die erste darf nicht darunter weggezogen werden."""
    before = xplane.tree()
    first, second = xplane.make("airport"), xplane.make("airport")
    xplane.run(first)
    after_first = xplane.tree()
    seen, at = 0, "noch keiner"
    for n in count():
        if not at:
            break
        at = interrupted(xplane, monkeypatch, xplane.run, second, n, True)
        if changes.partial(changes.load(second)):
            seen += 1
            with pytest.raises(ValueError, match="zuerst diese spätere"):
                xplane.undo(first)
            g = changes_api.view(changes.load(second))["groups"][0]
            assert (g["note"] == "Der Import brach ab. Bitte noch einmal importieren oder rückgängig machen.") == (g["state"] == "erzeugt")
        xplane.undo(second)
        assert xplane.tree() == after_first
        second = xplane.make("airport")
    assert seen
    xplane.undo(first)
    assert xplane.tree() == before


def test_leftovers_of_a_crash_are_not_taken_for_old_packs(xplane):
    d = xplane.cs / "zOrtho4XP_+39+009.wird_geloescht"
    d.mkdir()
    (d / "airportbuilder_ortho.json").write_text("{}")
    changes.adopt_old(xplane.settings, xplane.root)
    assert changes.all_changes() == []


# ------------------------------------------------------------------ scenery_packs.ini

HEAD = b"I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/a/\nSCENERY_PACK *GLOBAL_AIRPORTS*\nSCENERY_PACK Custom Scenery/zOrtho4XP_+50+007/"


@pytest.mark.parametrize("raw", [
    HEAD, HEAD + b"\n", HEAD + b"\n\n\n", (HEAD + b"\n").replace(b"\n", b"\r\n"), HEAD.replace(b"\n", b"\r\n"),
    HEAD.replace(b"/a/", b"/Fl\xfcghafen/"), HEAD.replace(b"/a/", "/a\u2028b\x85c/".encode()), b"\xef\xbb\xbf" + HEAD],
    ids=["ohne_Ende", "mit_Ende", "Leerzeilen", "Windows", "Windows_ohne_Ende", "kein_UTF8", "seltene_Trenner", "BOM"])
@pytest.mark.parametrize("place", ["top", "overlay", "ortho"])
def test_list_keeps_every_foreign_byte(xplane, raw, place):
    ini, new = scenery_ini.ini_path(xplane.root), xplane.cs / "Neu"
    ini.write_bytes(raw)
    assert scenery_ini.register(xplane.root, [new], place)
    now = ini.read_bytes()
    end = b"\r\n" if b"\r\n" in raw else b"\n"
    line = b"SCENERY_PACK Custom Scenery/Neu/"
    assert now.count(line) == 1 and now.replace(line + end, b"", 1) == raw
    assert scenery_ini.unregister(xplane.root, [new]) and ini.read_bytes() == raw


def test_switching_off_and_on_keeps_the_place(xplane):
    ini, raw = scenery_ini.ini_path(xplane.root), INI.encode("utf-8")
    alt = xplane.cs / "zAlt_+39+003"
    assert scenery_ini.switch(xplane.root, alt, False)
    assert ini.read_bytes() == raw.replace(b"SCENERY_PACK Custom Scenery/zAlt", b"SCENERY_PACK_DISABLED Custom Scenery/zAlt")
    assert scenery_ini.switch(xplane.root, alt, True) and ini.read_bytes() == raw


def test_unreadable_list_is_not_overwritten(xplane, monkeypatch):
    """Ist die Liste gerade gesperrt, darf sie nicht durch eine fast leere ersetzt werden."""
    ini, real = scenery_ini.ini_path(xplane.root), Path.read_bytes

    def locked(self):
        if self == ini:
            raise PermissionError(13, "Zugriff verweigert")
        return real(self)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", locked)
        with pytest.raises(OSError):
            scenery_ini.register(xplane.root, [xplane.cs / "Neu"], "top")
    assert ini.read_bytes() == INI.encode("utf-8")


def test_pack_missing_in_the_list_is_missing_again_after_undo(xplane):
    ini = scenery_ini.ini_path(xplane.root)
    ini.write_bytes(INI.replace(f"SCENERY_PACK_DISABLED Custom Scenery/{TILE}/\r\n", "").encode("utf-8"))
    before = xplane.tree()
    c = xplane.make("orthos")
    xplane.run(c)
    assert any(TILE in x for x in listed(xplane.root))
    xplane.undo(c)
    assert xplane.tree() == before


def test_new_order_between_import_and_undo_stays(xplane):
    ini = scenery_ini.ini_path(xplane.root)
    c = xplane.make("orthos")
    xplane.run(c)
    lines = ini.read_bytes().split(b"\r\n")
    new = b"SCENERY_PACK Custom Scenery/Dazugekommen/"
    ini.write_bytes(b"\r\n".join([*lines[:4], new, *lines[4:]]))
    xplane.undo(c)
    assert ini.read_bytes() == INI.encode("utf-8").replace(b"SCENERY\r\n\r\n", b"SCENERY\r\n\r\n" + new + b"\r\n")
