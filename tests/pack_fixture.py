"""Kleine Overlay-Pakete mit eigenen Modellen und Texturen, dazu ein Programmzustand ohne Server."""
from pathlib import Path
from types import SimpleNamespace

from airportbuilder import builder, landmarks, pack_edit, userlib
from airportbuilder.library import load_library

from .dsf_fixture import FLAT_FAC, box_obj, fake_dsftool, make_xplane, text_to_dsf

HEAD = "PROPERTY sim/overlay 1\nPROPERTY sim/west 7\nPROPERTY sim/east 8\nPROPERTY sim/north 51\nPROPERTY sim/south 50\n"
REL = "Earth nav data/+50+000/+50+007.dsf"


def tower(size: float = 10, texture: str = "turm.png") -> str:
    """Quader mit TEXTURE-Zeile."""
    return box_obj(size, size, 30).replace("TEXTURE none.png", f"TEXTURE {texture}")


def overlay(base: Path, name: str, placed: str, files: dict[str, str | bytes], extra: str = "") -> Path:
    """Paket mit einer DSF. placed: DSFTool-Zeilen ab den Definitionen."""
    p = base / name
    for rel, data in {REL: text_to_dsf(HEAD + extra + placed), **files}.items():
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_bytes(data.encode() if isinstance(data, str) else data)
    return p


def one_tower(base: Path, name: str, lon: float = 7.2, lat: float = 50.2, size: float = 10) -> Path:
    return overlay(base, name, f"OBJECT_DEF objects/turm.obj\nOBJECT 0 {lon} {lat} 90\n",
                   {"objects/turm.obj": tower(size), "objects/turm.png": b"\x89PNG " + name.encode()})


def three(base: Path, name: str = "Region_West") -> Path:
    """Turm, Halle (Facade) und ein Verweis auf die Bibliothek von X-Plane."""
    return overlay(base, name, "OBJECT_DEF objects/turm.obj\nOBJECT_DEF lib/airport/buildings/office_1.obj\nPOLYGON_DEF objects/halle.fac\n"
                   "OBJECT 0 7.2 50.2 90\nOBJECT 1 7.3 50.3 0\n"
                   "BEGIN_POLYGON 0 9 2\nBEGIN_WINDING\nPOLYGON_POINT 7.4 50.4\nPOLYGON_POINT 7.401 50.4\nPOLYGON_POINT 7.401 50.401\n"
                   "POLYGON_POINT 7.4 50.401\nEND_WINDING\nEND_POLYGON\n",
                   {"objects/turm.obj": tower(), "objects/turm.png": b"\x89PNG", "objects/halle.fac": FLAT_FAC},
                   "PROPERTY sim/exclude_obj 7.19/50.19/7.21/50.21\n")


def tools(monkeypatch) -> Path:
    """DSFTool-Ersatz in allen Modulen, die schreiben."""
    fake_dsftool(monkeypatch)
    from airportbuilder import custompack, packtools_api
    for module in (landmarks, pack_edit):
        monkeypatch.setattr(module, "compile_dsf", builder.compile_dsf)
    for module in (landmarks, packtools_api):
        monkeypatch.setattr(module, "find_dsftool", builder.find_dsftool)
    monkeypatch.setattr(pack_edit, "decompile_dsf", custompack.decompile_dsf)
    return Path("DSFTool")


def state(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    """Was die Module vom Server brauchen: X-Plane-Ordner, Bibliothek, Zwischenspeicher, Einstellungen."""
    tool = tools(monkeypatch)
    root = make_xplane(tmp_path)
    lib = load_library(root)

    def library():
        userlib.register(lib)
        return lib

    return SimpleNamespace(root=root, cs=root / "Custom Scenery", library=library, cache_dir=tmp_path / "cache", tool=tool, scan={}, region_marks={},
                           settings={"backup_dir": str(tmp_path / "Backup"), "backup_on": True}, log=lambda m: None, log_lines=[])
