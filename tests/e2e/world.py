"""Übungsordner von X-Plane und Nachbau des DSFTool für die Oberflächentests."""
import hashlib
import json
import struct
import sys
import threading
from pathlib import Path

from airportbuilder import builder, dsf, landmarks, ortho_build, ortho_tex, tools
from airportbuilder.dsf import tile_relpath
from airportbuilder.landmarks import MARKER

from .. import dsf_fixture
from ..dsf_fixture import APT_DAT, box_obj, dsf_to_text, make_xplane, text_to_dsf

TERRAIN = ((39, 2), (39, 3), (30, 3))           # +30+003 liegt außerhalb aller Bildquellen
FOREIGN = "zOrtho4XP_+50+007"                   # Kachel, die nicht vom Airportbuilder stammt
ISLAND = .05                                    # halbe Breite der Insel in Grad: klein, damit wenige Texturen entstehen
_lock = threading.Lock()
_TEXT = b"ABTX"                                 # eigener Abschnitt: der vollständige DSF-Text


def _encode(text: str) -> bytes:
    """DSF mit lesbaren Objekten. Der Text liegt zusätzlich als eigener Abschnitt darin, weil der Nachbau kein Gelände schreibt."""
    prop = {t[1]: t[2] for t in (x.split() for x in text.splitlines()) if len(t) == 3 and t[0] == "PROPERTY"}
    with _lock:
        old = dsf_fixture.TILE
        dsf_fixture.TILE = int(prop.get("sim/south", old[0])), int(prop.get("sim/west", old[1]))
        try:
            data = text_to_dsf(text)[:-16]
        finally:
            dsf_fixture.TILE = old
    raw = text.encode("utf-8", "surrogateescape")
    data += _TEXT[::-1] + struct.pack("<I", len(raw) + 8) + raw
    return data + hashlib.md5(data).digest()


def _decode(data: bytes) -> str:
    p, end = 12, len(data) - 16
    while p < end:
        size = struct.unpack_from("<I", data, p + 4)[0]
        if data[p:p + 4] == _TEXT[::-1]:
            return data[p + 8:p + size].decode("utf-8", "surrogateescape")
        p += size
    return dsf_to_text(data)


def _dsftool(cmd, cwd=None) -> str:
    _, way, src, out = cmd
    if way == "--text2dsf":
        Path(out).write_bytes(_encode(Path(src).read_text("utf-8", "surrogateescape")))
    else:
        Path(out).write_text(_decode(Path(src).read_bytes()), "utf-8", "surrogateescape")
    return ""


def install_tools(monkeypatch, folder: Path) -> None:
    """DSFTool und DDSTool aus dem Testordner, nie aus tools/ des Projekts. Texturen nur 256 statt 4096 Punkte groß."""
    folder.mkdir(parents=True)
    for t in tools.TOOLS:
        (folder / tools.file_name(t)).write_bytes(tools.MAGIC.get(sys.platform, b"") + b" Nachbau")
    monkeypatch.setattr(tools, "_program_tools", lambda: folder)
    monkeypatch.setattr(tools, "starts", lambda p: True)
    monkeypatch.setattr(dsf, "_run", _dsftool)
    for m in (ortho_tex, ortho_build):
        monkeypatch.setattr(m, "SIZE", 256)
    image = ortho_tex.cell_image
    monkeypatch.setattr(ortho_build, "cell_image", lambda *a, **k: image(*a, **{**k, "size": 256}))
    assert builder.find_dsftool(None, None) is not None


def quiet_catalog(monkeypatch) -> None:
    """Der mitgelieferte Katalog enthält Bauwerke auf Mallorca. In den beiden Übungskacheln zählen nur die nachgebildeten."""
    rest = [e for e in landmarks.catalog() if not (39 <= e["lat"] < 40 and 2 <= e["lon"] < 4)]
    monkeypatch.setattr(landmarks, "catalog", lambda: rest)


def _terrain(lat: int, lon: int) -> str:
    """Rechteckige Insel in der Mitte der Kachel, ringsum Meer."""
    a, b = .5 - ISLAND, .5 + ISLAND
    out = ["I", "800", "DSF2TEXT", "PROPERTY sim/planet earth", f"PROPERTY sim/west {lon}", f"PROPERTY sim/east {lon + 1}",
           f"PROPERTY sim/south {lat}", f"PROPERTY sim/north {lat + 1}", "TERRAIN_DEF terrain_Water", "TERRAIN_DEF lib/g10/terrain10/gras.ter"]

    def patch(kind: int, x0: float, y0: float, x1: float, y1: float) -> None:
        out.extend([f"BEGIN_PATCH {kind} 0.0 -1.0 1 5", "BEGIN_PRIMITIVE 0"])
        for x, y in ((x0, y0), (x0, y1), (x1, y1), (x0, y0), (x1, y1), (x1, y0)):
            out.append(f"PATCH_VERTEX {lon + x:.6f} {lat + y:.6f} {-32768.0 if kind else 0.0} 0 0")
        out.extend(["END_PRIMITIVE", "END_PATCH"])

    patch(1, a, a, b, b)
    for box in ((0, 0, a, 1), (b, 0, 1, 1), (a, 0, b, a), (a, b, b, 1)):
        patch(0, *box)
    return "\n".join(out) + "\n"


def _objects(tile, name: str, at: tuple[float, float]) -> str:
    lat, lon = tile
    return (f"PROPERTY sim/overlay 1\nPROPERTY sim/west {lon}\nPROPERTY sim/east {lon + 1}\nPROPERTY sim/south {lat}\nPROPERTY sim/north {lat + 1}\n"
            f"OBJECT_DEF objects/{name}\nOBJECT 0 {at[1]:.6f} {at[0]:.6f} 0\n")


def _pack(root: Path, name: str, tile, obj: str, at, height: float) -> None:
    d = root / "Custom Scenery" / name
    (d / "objects").mkdir(parents=True)
    (d / "objects" / obj).write_text(box_obj(4, 4, height))
    f = d / tile_relpath(tile)
    f.parent.mkdir(parents=True)
    f.write_bytes(_encode(_objects(tile, obj, at)))


AIRPORT = """1      15 0 0 LEXX Inselplatz
1302 city Inselstadt
1302 datum_lat 39.520000
1302 datum_lon 2.520000
1302 icao_code LEXX
100 30.00 1 0 0.25 1 2 1 09 39.520000 2.510000 0 0 2 0 0 0 27 39.520000 2.524000 0 0 2 0 0 0

99
"""


def make_root(tmp: Path, marks: dict[str, dict]) -> Path:
    """X-Plane-Ordner mit Leerzeichen und Umlaut im Namen. marks: Landmarken in +39+003 je Status."""
    root = tmp / "X-Plane 12 Übung"
    make_xplane(tmp).rename(root)
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data" / "apt.dat"
    head, _, _ = APT_DAT.rpartition("99\n")
    apt.write_text(head + AIRPORT, encoding="utf-8")
    for t in TERRAIN:
        f = root / "Global Scenery" / "X-Plane 12 Global Scenery" / tile_relpath(t)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(_encode(_terrain(*t)))
    here = lambda s: (marks[s]["lat"], marks[s]["lon"])                                      # noqa: E731
    _pack(root, "Insel Leuchtfeuer", (39, 3), "leuchtturm.obj", here("vorhanden"), 20)
    _pack(root, "Insel Kleinkram", (39, 3), "klotz.obj", here("einfach"), 9)
    old = root / "Custom Scenery" / "Insel Vorrat"
    old.mkdir()
    (old / MARKER).write_text(json.dumps({"landmarks": [marks["importiert"]["id"]]}), encoding="utf-8")
    foreign = root / "Custom Scenery" / FOREIGN
    f = foreign / tile_relpath((50, 7))
    f.parent.mkdir(parents=True)
    f.write_bytes(_encode("PROPERTY sim/planet earth\nPROPERTY sim/west 7\nPROPERTY sim/east 8\nPROPERTY sim/south 50\nPROPERTY sim/north 51\n"))
    (foreign / "textures").mkdir()
    (foreign / "textures" / "21936_34032_XX16.dds").write_bytes(b"DDS ")
    (root / "Custom Scenery" / "scenery_packs.ini").write_bytes(
        ("I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/Insel Leuchtfeuer/\nSCENERY_PACK Custom Scenery/Insel Kleinkram/\n"
         f"SCENERY_PACK Custom Scenery/Insel Vorrat/\nSCENERY_PACK *GLOBAL_AIRPORTS*\nSCENERY_PACK Custom Scenery/{FOREIGN}/\n").encode())
    return root
