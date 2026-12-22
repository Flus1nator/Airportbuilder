"""0.6.1: robuste 3D-Vorschau, DSFTool/DDSTool aus X-Plane übernehmen."""
import hashlib
import io
import json
import zipfile

import pytest

from airportbuilder import server, tools
from airportbuilder.geo import oriented_box, oriented_dims
from airportbuilder.project import Project

from .test_v06 import _state, xp  # noqa: F401

P = (7.14, 50.866)


def test_box_of_identical_points():
    assert oriented_dims([P] * 4) == (0.0, 0.0, 0.0)
    assert oriented_box([P] * 4) == (P, 0.0, 0.0, 0.0)


# Leeres Modell, nur ein Punkt (Lampe), senkrechte Linie, kaputte Zahlen, NaN
@pytest.mark.parametrize("obj", [
    "A\n800\nOBJ\n",
    "A\n800\nOBJ\nPOINT_COUNTS 1 0 0 0\nVT 0 5 0 0 1 0 0 0\n",
    "A\n800\nOBJ\nVT 0 0 0 0 1 0 0 0\nVT 0 9 0 0 1 0 0 0\nVT 0 5 0 0 1 0 0 0\nIDX 0\nIDX 1\nIDX 2\nTRIS 0 3\n",
    "A\n800\nOBJ\nVT 0 x 0 0 1 0 0 0\nIDX 0\nTRIS 0 1\n",
    "A\n800\nOBJ\nVT nan 9 0 0 1 0 0 0\nVT 9 9 inf 0 1 0 0 0\nVT 0 0 0 0 1 0 0 0\nIDX 0\nIDX 1\nIDX 2\nTRIS 0 3\n",
])
def test_scene_survives_odd_models(xp, obj):  # noqa: F811
    """Fehler aus 0.6.0: ein Modell ohne Ausdehnung brach die ganze Vorschau mit „HTTP 400“ ab."""
    lib = xp / "Resources" / "default scenery" / "airport" / "objects"
    for f in ("truck.obj", "office.obj"):
        (lib / f).write_text(obj)
    st, project = _state(xp), Project("EDXX", [], base={"kind": "default", "choices": {}})
    sc = server.api_scene(st, {"project": project.to_json()})
    json.loads(server.to_json(sc), parse_constant=lambda c: pytest.fail(c))
    assert any(b["path"].endswith("Gray.agp") and b["building"] for b in sc["base"])


def test_broken_facade_becomes_box(xp, monkeypatch):  # noqa: F811
    from airportbuilder import scene

    def fail(*a, **k):
        raise ZeroDivisionError
    monkeypatch.setattr(scene, "facade_meshes", fail)
    st, project = _state(xp), Project("EDXX", [], base={"kind": "default", "choices": {}})
    sc = server.api_scene(st, {"project": project.to_json()})
    flat = [b for b in sc["base"] if b["path"].endswith("flat_building_01.fac")]
    assert flat and all(b["fallback"] for b in flat)
    assert any("nicht darstellbar (ZeroDivisionError" in line for line in st.log_lines)


def test_error_text_is_never_empty():
    for ex in (AssertionError(), MemoryError(), StopIteration(), ValueError()):
        try:
            raise ex
        except Exception as e:  # noqa: BLE001
            assert type(ex).__name__ in server.error_text(e)
    assert server.error_text(ValueError("Import nicht gefunden.")) == "Import nicht gefunden."


def test_json_without_nan():
    assert json.loads(server.to_json({"a": [1.5, float("nan")], "b": (float("inf"),)})) == {"a": [1.5, 0.0], "b": [0.0]}


# ------------------------------------------------------------------ DSFTool / DDSTool

@pytest.fixture
def box(tmp_path, monkeypatch):
    """Programmordner und X-Plane-Ordner; "Programme" haben nur den richtigen Dateikopf."""
    monkeypatch.setattr(tools, "MAGIC", {tools.sys.platform: b"EXE!"})
    monkeypatch.setattr(tools, "_program_tools", lambda: tmp_path / "app" / "tools")
    monkeypatch.setattr(tools, "_user_tools", lambda: tmp_path / "user" / "tools")
    monkeypatch.setattr(tools, "starts", lambda p: b"kaputt" not in p.read_bytes())
    root = tmp_path / "X-Plane 12"
    (root / "Custom Scenery" / "Werkzeuge" / "tools").mkdir(parents=True)
    return root


def put(folder, tool, data=b"EXE! gut"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / tools.file_name(tool)).write_bytes(data)


def test_tools_are_copied_from_xplane(box, tmp_path):
    src = box / "Custom Scenery" / "Werkzeuge" / "tools"
    put(src, "DSFTool"), put(src, "DDSTool")
    r = tools.ensure(box, lambda m: None)
    assert r["missing"] == [] and [c["name"] for c in r["copied"]] == ["DSFTool", "DDSTool"]
    for t in tools.TOOLS:
        assert (tmp_path / "app" / "tools" / tools.file_name(t)).read_bytes() == b"EXE! gut"
        assert (src / tools.file_name(t)).is_file()                  # kopiert, nicht verschoben
    assert tools.ensure(box, lambda m: pytest.fail(m))["copied"] == []   # zweiter Start: nichts zu tun


def test_only_missing_tool_is_copied_and_existing_kept(box, tmp_path):
    put(box, "DSFTool", b"EXE! anderes"), put(box, "DDSTool")
    put(tmp_path / "app" / "tools", "DSFTool", b"EXE! meins")
    assert [c["name"] for c in tools.ensure(box, lambda m: None)["copied"]] == ["DDSTool"]
    assert (tmp_path / "app" / "tools" / tools.file_name("DSFTool")).read_bytes() == b"EXE! meins"


def test_unusable_tools_are_skipped(box, tmp_path):
    put(box, "DSFTool", b"mac-version")
    put(box / "Resources", "DDSTool", b"EXE! kaputt")
    log = []
    r = tools.ensure(box, log.append)
    assert r["missing"] == ["DSFTool", "DDSTool"] and not r["copied"] and r["complete"]
    assert any("lässt sich auf diesem Rechner nicht starten" in x for x in log)
    assert list((tmp_path / "app" / "tools").iterdir()) == []


def test_missing_xplane_folder(box):
    assert tools.ensure(None, lambda m: None)["missing"] == ["DSFTool", "DDSTool"]


def test_readonly_program_folder_uses_user_folder(box, tmp_path, monkeypatch):
    from airportbuilder import update
    from airportbuilder.dsf import find_dsftool
    monkeypatch.setattr(update, "writable", lambda p: False)
    put(box, "DSFTool")
    tools.ensure(box, lambda m: None)
    want = tmp_path / "user" / "tools" / tools.file_name("DSFTool")
    assert want.is_file() and tools.installed("DSFTool") == want
    monkeypatch.setattr("airportbuilder.dsf.Path.cwd", lambda: tmp_path)
    assert find_dsftool(str(tmp_path / "weg" / "DSFTool.exe")) is not None      # veralteter Pfad in den Einstellungen


def test_download_checks_digest(box, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for t in tools.TOOLS:
            z.writestr(f"tools/{tools.file_name(t)}", b"EXE! neu")
    data = buf.getvalue()
    monkeypatch.setattr(tools.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(data))
    monkeypatch.setattr(tools, "DOWNLOADS", {tools.sys.platform: ("https://x", "00")})
    with pytest.raises(ValueError, match="Prüfsumme"):
        tools.download(lambda m: None)
    assert tools.status()["missing"] == ["DSFTool", "DDSTool"]
    monkeypatch.setattr(tools, "DOWNLOADS", {tools.sys.platform: ("https://x", hashlib.sha256(data).hexdigest())})
    assert tools.download(lambda m: None)["missing"] == []


def test_terrain_models_are_no_buildings():
    from airportbuilder.base import PROP
    assert PROP.search("objects/elevation_xp_09.obj") and not PROP.search("objects/tower.obj")


def test_self_check(xp, tmp_path, monkeypatch):  # noqa: F811
    """Dieselbe Prüfung läuft im Release-Workflow mit dem fertigen Programm."""
    from airportbuilder.cli import main
    from airportbuilder.settings import save_settings
    save_settings({"xplane_root": str(xp)})
    monkeypatch.setattr(tools, "ensure", lambda root, log: tools.status())
    out = tmp_path / "bericht.json"
    assert main(["--self-check", "EDXX", str(out)]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["page"] and r["buildings"] == 3 and not r["errors"]
    save_settings({"xplane_root": str(tmp_path / "fehlt")})
    assert main(["--self-check", "EDXX", str(out)]) == 1
