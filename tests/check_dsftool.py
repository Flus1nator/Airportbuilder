"""Echtes DSFTool im fertigen Programm: Flughafen, Overlay und Landmarke erzeugen und mit --dsf2text zurücklesen.

Alle übrigen Tests nutzen einen Nachbau des Werkzeugs. Aufruf mit dem laufenden Programm durch check_program.py."""
import subprocess
from pathlib import Path

from airportbuilder import landmarks
from airportbuilder.dsf import tile_relpath
from airportbuilder.geo import offset_point

from .dsf_fixture import DEFAULT_TEXT

TILE = (50, 7)
LANDMARK = "gasometer_oberhausen"
NEW = {"Neubau Ost": (7.1520, 50.8660), "Neubau West": (7.1480, 50.8680)}
_HEAD = "I\n800 Test\nDSF2TEXT\nPROPERTY sim/planet earth\nPROPERTY sim/west 7\nPROPERTY sim/east 8\nPROPERTY sim/south 50\nPROPERTY sim/north 51\n"
_LAND = "BEGIN_PATCH 0 0.0 -1.0 1 5\nBEGIN_PRIMITIVE 0\n" + "".join(
    f"PATCH_VERTEX {7 + x} {50 + y} 100 0 0\n" for x, y in ((0, 0), (0, 1), (1, 1), (0, 0), (1, 1), (1, 0))) + "END_PRIMITIVE\nEND_PATCH\n"
FOREST = [(7.30, 50.30), (7.31, 50.30), (7.31, 50.31)]
ROAD = [(7.40, 50.40), (7.41, 50.41), (7.42, 50.40)]
BEACH = [(7.60, 50.60), (7.61, 50.60)]


def _polygon(index: int, param: int, points) -> str:
    return (f"BEGIN_POLYGON {index} {param} 2\nBEGIN_WINDING\n" + "".join(f"POLYGON_POINT {x} {y}\n" for x, y in points)
            + "END_WINDING\nEND_POLYGON\n")


STANDARD = (_HEAD + "TERRAIN_DEF lib/g10/terrain10/gras.ter\nPOLYGON_DEF lib/g8/broad_tmp_wet.for\nPOLYGON_DEF lib/g10/beaches.bch\n"
            "NETWORK_DEF lib/g10/roads.net\n" + _LAND + _polygon(0, 255, FOREST) + _polygon(1, 0, BEACH)
            + f"BEGIN_SEGMENT 0 1 1 {ROAD[0][0]} {ROAD[0][1]} 0\nSHAPE_POINT {ROAD[1][0]} {ROAD[1][1]} 0\n"
              f"END_SEGMENT 2 {ROAD[2][0]} {ROAD[2][1]} 0\n")


def write(tool: Path, text: str, dsf: Path, tmp: Path) -> None:
    dsf.parent.mkdir(parents=True, exist_ok=True)
    src = tmp / "vorlage.txt"
    src.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run([str(tool), "--text2dsf", str(src), str(dsf)], check=True, capture_output=True, timeout=120)


def read(tool: Path, dsf: Path, tmp: Path) -> dict:
    """Inhalt einer DSF, vom echten Werkzeug gelesen: Objekte, Flächen und Straßen je mit Name und Punkten."""
    out = tmp / "gelesen.txt"
    out.unlink(missing_ok=True)
    subprocess.run([str(tool), "--dsf2text", str(dsf), str(out)], check=True, capture_output=True, timeout=120, cwd=tmp)
    names = {"OBJECT_DEF": [], "POLYGON_DEF": []}
    found = {"objects": [], "polygons": [], "roads": [], "patches": 0, "properties": []}
    for line in out.read_text("utf-8", "surrogateescape").splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] in names:
            names[t[0]].append(line.split(None, 1)[1].strip())
        elif t[0] == "PROPERTY":
            found["properties"].append((t[1], " ".join(t[2:])))
        elif t[0] in ("OBJECT", "OBJECT_AGL", "OBJECT_MSL"):
            found["objects"].append((names["OBJECT_DEF"][int(t[1])], (float(t[2]), float(t[3])), float(t[-1])))
        elif t[0] == "BEGIN_POLYGON":
            found["polygons"].append((names["POLYGON_DEF"][int(t[1])], []))
        elif t[0] == "POLYGON_POINT":
            found["polygons"][-1][1].append((float(t[1]), float(t[2])))
        elif t[0] == "BEGIN_SEGMENT":
            found["roads"].append([(float(t[4]), float(t[5]))])
        elif t[0] == "SHAPE_POINT":
            found["roads"][-1].append((float(t[1]), float(t[2])))
        elif t[0] == "END_SEGMENT":
            found["roads"][-1].append((float(t[2]), float(t[3])))
        elif t[0] == "BEGIN_PATCH":
            found["patches"] += 1
    return found


def near(a, b, tol: float = 2e-5) -> bool:
    """Gleiche Stelle auf rund 2 m (eine DSF speichert Punkte gerastert)."""
    return len(a) == len(b) and all(abs(x - y) < tol for x, y in zip(a, b))


def same_ring(a, b) -> bool:
    a, b = list(a), list(b)
    return len(a) == len(b) and all(any(near(p, q) for q in b) for p in a)


def prepare(root: Path, tool: Path, tmp: Path) -> None:
    """Gelände mit Wald, Straße und Strand, dazu eine fremde Ortho-Kachel: Nur dann entsteht ein Overlay."""
    write(tool, DEFAULT_TEXT, root / "Global Scenery/Global Airports" / tile_relpath(TILE), tmp)
    write(tool, STANDARD, root / "Global Scenery/X-Plane 12 Global Scenery" / tile_relpath(TILE), tmp)
    write(tool, _HEAD + "TERRAIN_DEF lib/g10/terrain10/gras.ter\n" + _LAND, root / "Custom Scenery/zOrtho4XP_+50+007" / tile_relpath(TILE), tmp)


def _ring(center, w: float = 30, d: float = 20) -> list:
    return [list(offset_point(center, x, y)) for x, y in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def check(call, root: Path, tool: Path, tmp: Path) -> None:
    """call(Adresse, Daten) fragt das laufende Programm."""
    before = read(tool, root / "Global Scenery/Global Airports" / tile_relpath(TILE), tmp)
    rings = {name: _ring(at) for name, at in NEW.items()}
    project = {"icao": "EDXX", "base": {"kind": "default", "choices": {}},
               "buildings": [{"id": n, "name": n, "ring": r, "category": "commercial", "height_m": 6, "source": "manual"} for n, r in rings.items()]}
    built = call("/api/build", {"project": project, "overlays": True})
    assert built["buildings"] == len(NEW), built
    pack = {g["key"]: g for g in built["change"]["groups"]}
    assert set(pack) == {"airport", "overlays"}, (list(pack), built["warnings"])
    work = Path(built["change"]["folder"])
    files = {("overlays" if "overlay" in str(f.relative_to(work)).lower() else "airport"): f for f in work.rglob("*.dsf")}
    assert set(files) == {"airport", "overlays"}, list(work.rglob("*.dsf"))

    got = read(tool, files["airport"], tmp)
    # Der Nachbarflughafen (Filter 0) gehört nicht dazu, alles am eigenen Platz bleibt an seiner Stelle
    own = [o for o in before["objects"] if near(o[1], (7.15, 50.87)) is False]
    assert len(got["objects"]) >= len(own), got["objects"]
    for name, at, heading in own:
        assert any(n == name and near(p, at) and abs(h - heading) < .1 for n, p, h in got["objects"]), f"fehlt: {name} {at}"
    for name, ring in rings.items():
        center = NEW[name]
        assert (any(same_ring(p, ring) for _, p in got["polygons"])
                or any(near(p, center) for _, p, _ in got["objects"])), f"{name} steht nicht an seiner Stelle: {got}"

    over = read(tool, files["overlays"], tmp)
    assert ("sim/overlay", "1") in over["properties"] and over["patches"] == 0, "Overlay enthält Gelände"
    assert len(over["polygons"]) == 1 and over["polygons"][0][0].endswith(".for"), over["polygons"]
    assert same_ring(over["polygons"][0][1], FOREST), over["polygons"]
    assert len(over["roads"]) == 1 and all(near(a, b) for a, b in zip(over["roads"][0], ROAD)), over["roads"]

    entry = next(e for e in landmarks.catalog() if e["id"] == LANDMARK)
    made = call("/api/landmarks_build", {"ids": [LANDMARK]})
    assert made["count"] == 1 and not made["skipped"], made["skipped"]
    change = next(c for c in call("/api/changes", {})["changes"] if c["id"] == made["change"])
    dsf = list(Path(change["folder"]).rglob("*.dsf"))
    assert len(dsf) == 1, dsf
    mark = read(tool, dsf[0], tmp)
    assert len(mark["objects"]) == 1 and near(mark["objects"][0][1], (entry["lon"], entry["lat"])), mark["objects"]
    print(f"DSFTool: {len(got['objects'])} Objekte und {len(got['polygons'])} Flächen am Flughafen, Overlay und Landmarke an ihrer Stelle")
