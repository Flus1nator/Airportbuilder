"""Gemeinsames für Tests an Änderungen in X-Plane: kleine Pakete, Prüfsummen eines Ordners, scheiternde Dateioperationen."""
import builtins
import hashlib
import io
import os
import re
import shutil
from pathlib import Path

from airportbuilder import changes, links
from airportbuilder.custompack import tile_relpath
from airportbuilder.ortho_grid import cell_at


def made(settings, root, groups, title="Region Mallorca"):
    """Änderung mit je einem kleinen Paket pro Gruppe."""
    c = changes.new(settings, root, title)
    names = {"orthos": "zAirportbuilder_Ortho_+39+002", "overlays": "yAirportbuilder_Overlays", "landmarks": "b_Airportbuilder_Landmarken",
             "airport": "Airportbuilder_EDXX"}
    for g in groups:
        p = c.folder / "pakete" / changes.free_name(names[g], settings, root)
        (p / "Earth nav data").mkdir(parents=True)
        (p / "inhalt.txt").write_text(c["id"] + g)
        changes.set_group(c, g, [p], "1 Stück", **({"replace": True} if g == "airport" else {}))
    return c


def listed(root):
    return [x for x in (root / "Custom Scenery" / "scenery_packs.ini").read_text().splitlines() if x.startswith("SCENERY")][1:]


def packs(root):
    return sorted(d.name for d in (root / "Custom Scenery").iterdir() if d.is_dir())


def tile_pack(base, name, tile, zls):
    p = base / name
    f = p / tile_relpath(tile)
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    (p / "textures").mkdir()
    for i, zl in enumerate(zls):
        c = cell_at(tile[0] + .3 + i / 10, tile[1] + .5, zl)
        (p / "textures" / f"{c.y}_{c.x}_BI{zl}.dds").write_bytes(b"d")
    return p


def tree(*folders: Path, without: Path | None = None) -> dict[str, str]:
    """Jede Datei mit Prüfsumme, jeder Ordner, jede Verknüpfung mit ihrem Ziel.

    Es fehlen nur der Arbeitsordner (without) und die absichtlich liegenden Kopien der scenery_packs.ini."""
    out = {}

    def walk(d: Path, name: str) -> None:
        for p in sorted(d.iterdir()):
            rel = f"{name}/{p.name}"
            if p == without or re.fullmatch(r"scenery_packs\.airportbuilder_\d.*\.bak", p.name):
                continue
            if links.is_link(p):
                out[rel] = f"-> {os.path.normcase(os.path.realpath(links.target(p)))}"
            elif p.is_dir():
                out[rel] = "Ordner"
                walk(p, rel)
            else:
                out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    for f in folders:
        walk(f, f.name)
    return out


class PowerCut(BaseException):
    """Der Rechner geht aus: keine Fehlerbehandlung des Programms läuft mehr."""


class Faults:
    """Zählt jede Dateioperation, die etwas ändert, und lässt die mit der Nummer at scheitern (None: keine).

    crash=False: Nur diese eine scheitert, als wäre die Platte voll. crash=True: Ab da geht nichts mehr."""

    def __init__(self, monkeypatch, at: int | None = None, crash: bool = False) -> None:
        self.mp, self.at, self.crash = monkeypatch, at, crash
        self.count, self._deep, self.failed_at = 0, False, ""

    def _hit(self, name: str, a: tuple) -> None:
        n, self.count = self.count, self.count + 1
        if self.at is None or n < self.at or (n > self.at and not self.crash):
            return
        self.failed_at = self.failed_at or f"{name} {a}"
        raise PowerCut(name) if self.crash else OSError(28, "Kein Platz auf dem Datenträger")

    def _wrap(self, m, module, name: str, half: bool = False) -> None:
        real = getattr(module, name)

        def do(*a, **k):
            if self._deep:                          # copy2 besteht je nach System aus mehreren Schritten und zählt als einer
                return real(*a, **k)
            self._deep = True
            try:
                before = self.failed_at
                try:
                    self._hit(name, a)
                except BaseException:
                    if half and not before:         # abgebrochene Kopie: Die Zieldatei ist da, aber unvollständig
                        with real_open(a[1], "wb") as f:
                            f.write(b"halb")
                    raise
                return real(*a, **k)
            finally:
                self._deep = False
        m.setattr(module, name, do)

    def __enter__(self) -> "Faults":
        self._ctx = self.mp.context()
        m = self._ctx.__enter__()
        for name in ("rename", "replace", "unlink", "remove", "rmdir", "mkdir", "symlink"):
            self._wrap(m, os, name)
        if os.name == "nt":
            import _winapi
            self._wrap(m, _winapi, "CreateJunction")
        for name in ("copy2", "copyfile"):
            self._wrap(m, shutil, name, half=True)

        def opener(file, mode="r", *a, **k):
            if not self._deep and isinstance(file, (str, os.PathLike)) and any(c in mode for c in "wax+"):
                before = self.failed_at
                try:
                    self._hit("open", (str(file), mode))
                except BaseException:
                    if not before:                  # angefangen zu schreiben: Die Datei ist da, aber leer
                        real_open(file, mode).close()
                    raise
            return real_open(file, mode, *a, **k)
        m.setattr(builtins, "open", opener)
        m.setattr(io, "open", opener)
        return self

    def __exit__(self, *ex) -> None:
        self._ctx.__exit__(None, None, None)


real_open = open
