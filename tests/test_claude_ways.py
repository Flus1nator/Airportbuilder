"""Claude ohne API-Schlüssel und über Claude Desktop: Prompt, eingefügte Antwort, Brücke und Erweiterung."""

import copy
import http.client
import io
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from airportbuilder import claude_desktop, claude_prompt, instance, settings
from airportbuilder.phototex import PhotoStore
from airportbuilder.server import POST_ROUTES, start_server

KEYWORDS = ('"bodies"', '"remove"')


def make_body(bid, h=8, **kw):
    return {"id": bid, "name": "Halle", "shape": "box", "l": 30, "w": 20, "x": 0, "y": 0, "rot": 0, "z": 0, "h": h,
            "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "faces": {}, **kw}


HALL = {"version": 1, "name": "Halle", "category": "hangar", "photos": [], "site": None, "replaces": [], "bodies": [make_body("k1")]}
TOWER = {**HALL, "name": "Turm", "bodies": [make_body("k1", h=20, l=6, w=6)]}


def answer(**kw):
    body = {"id": "k1", "name": "Halle", "shape": "box", "l": 30, "w": 20, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0,
            "z": 0, "h": 12, "top": 1, "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2},
            "walls": None, "roof_paint": None, **kw}
    return json.dumps({"summary": "Halle höher", "set": [body], "remove": []})


ANSWER = answer()


@pytest.fixture
def hall():
    return copy.deepcopy(HALL)


# ------------------------------------------------------------------ Prompt und Antwort

def test_prompt_is_complete(hall):
    p = claude_prompt.make(hall, "Tor nach links")
    assert "Tor nach links" in p and all(k in p for k in KEYWORDS)
    assert "x nach rechts" in p and "walls = null" in p and '"id": "k1"' in p and "genau einem JSON-Block" in p
    assert "(noch kein Wunsch eingetragen)" in claude_prompt.make(hall, "  ")


def test_prompt_given_back_is_no_answer(hall):
    with pytest.raises(ValueError, match="kein Gebäudevorschlag"):
        claude_prompt.read(hall, claude_prompt.make(hall, "höher"))


@pytest.mark.parametrize("wrap", ["{}", "Gerne!\n```json\n{}\n```\nViel Spaß", "```\n{}\n```", "\ufeff{}\r\n", "Beispiel: {{x}}\n```json\n{}\n```",
                                  '{{"antwort": {}}}', 'So etwa: {{"set": [], "remove": ["zz"]}}\nBesser: {}'])
def test_answer_is_read_from_a_pasted_text(hall, wrap):
    new, _, summary = claude_prompt.read(hall, wrap.format(ANSWER))
    assert new["bodies"][0]["h"] == 12 and summary == "Halle höher"


@pytest.mark.parametrize("text", ["", "Das geht leider nicht.", '{"set": [', "[1, 2]"])
def test_unusable_answer_changes_nothing(hall, text):
    with pytest.raises(ValueError, match="kein Gebäudevorschlag"):
        claude_prompt.read(hall, text)


@pytest.mark.parametrize("h", [-5, 0, 1e9, "12", None, float("nan")])
def test_impossible_sizes_are_refused_or_limited(hall, h):
    try:
        new, notes, _ = claude_prompt.read(hall, answer(h=h))
    except ValueError:
        return
    assert notes and 0 < new["bodies"][0]["h"] <= 300       # nie still übernommen


def test_limited_sizes_are_named(hall):
    new, notes, _ = claude_prompt.read(hall, answer(h=1e9, x=5000, l=-3))
    b = new["bodies"][0]
    assert (b["h"], b["x"], b["l"]) == (300, 1000, 30)
    said = " ".join(notes)
    assert "Höhe auf 300 m begrenzt" in said and "x = 5000 auf 1000" in said and "l = -3 auf 30" in said


def test_left_out_values_stay(hall):
    new, notes, summary = claude_prompt.read(hall, '{"set": [{"id": "k1", "h": 12}]}')
    b = new["bodies"][0]
    assert (b["h"], b["l"], b["w"], b["name"]) == (12, 30, 20, "Halle") and not notes and summary == "Änderung am Modell"


@pytest.mark.parametrize("text", ['{"set": [1]}', '{"set": [{"id": "neu"}]}', '{"remove": ["gibtsnicht"]}', '{"set": [], "remove": []}',
                                  '{"set": [{"id": "k1", "roof": 3}]}'])
def test_wrong_proposals_are_refused(hall, text):
    with pytest.raises(ValueError):
        claude_prompt.read(hall, text)


def test_original_is_never_changed(hall):
    before = json.dumps(hall)
    claude_prompt.read(hall, ANSWER)
    assert json.dumps(hall) == before


def test_too_much_text_and_missing_building(hall):
    with pytest.raises(ValueError, match="zu lang"):
        claude_prompt.read(hall, "x" * 400_001)
    with pytest.raises(ValueError, match="zu lang"):
        claude_prompt.make(hall, "x" * 8001)
    with pytest.raises(ValueError, match="fehlt"):
        claude_prompt.make(None, "höher")
    with pytest.raises(ValueError, match="zu umfangreich"):
        claude_prompt.make({"name": "x" * 300_001, "bodies": []}, "höher")


# ------------------------------------------------------------------ Fotos und Erweiterung speichern

@pytest.fixture
def plain(tmp_path):
    xp = tmp_path / "xp"
    (xp / "Resources" / "default scenery").mkdir(parents=True)
    st = NS(pick_folder=None, settings={"xplane_root": str(xp)}, root=xp, photos=PhotoStore(tmp_path / "fotos"))
    st.photos.folder.mkdir()
    (st.photos.folder / "0123456789abcdef.jpg").write_bytes(b"bild")
    return st


def test_photos_go_to_the_work_folder_in_browser_mode(plain):
    body = {"photos": ["0123456789abcdef", "ffffffffffffffff"], "name": "Alte Halle / 2"}
    for name in ("Alte-Halle-2-Foto-1.jpg", "Alte-Halle-2-Foto-1 (2).jpg"):
        d = claude_prompt.api_claude_photos(plain, body)
        assert d["count"] == 1 and not d["chosen"]
        assert (plain.root / "Output" / "Airportbuilder" / "Claude-Fotos" / name).read_bytes() == b"bild"


def test_window_asks_for_the_folder(plain, tmp_path):
    plain.pick_folder = lambda start: ""                    # abgebrochen
    assert claude_prompt.api_claude_photos(plain, {"photos": ["0123456789abcdef"]})["count"] == 0
    assert claude_desktop.api_claude_extension(plain, {})["file"] == ""
    plain.pick_folder = lambda start: str(tmp_path / "ziel")
    d = claude_desktop.api_claude_extension(plain, {})
    assert d == {"file": str(tmp_path / "ziel" / "Airportbuilder.mcpb"), "chosen": True}
    assert (tmp_path / "ziel" / "Airportbuilder.mcpb").read_bytes()[:2] == b"PK"


def test_without_xplane_the_settings_folder_is_used(plain):
    class NoRoot:
        pick_folder, settings = None, {}

        @property
        def root(self):
            raise ValueError("kein X-Plane")

    assert claude_prompt.target_folder(NoRoot(), "Claude-Desktop") == (settings.settings_path().parent / "Claude-Desktop", False)
    with pytest.raises(ValueError, match="keine Fotos"):
        claude_prompt.api_claude_photos(plain, {"photos": []})


def unzip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.namelist(), "\n".join(z.read(n).decode("utf-8") for n in z.namelist())


def test_bundle_has_no_key_and_no_port():
    names, body = unzip(claude_desktop.bundle())
    assert sorted(names) == ["manifest.json", "server/index.js", "server/schema.json"]
    assert instance.token() not in body and "28407" not in body


def test_manifest_names_the_server():
    with zipfile.ZipFile(io.BytesIO(claude_desktop.bundle())) as z:
        m = json.loads(z.read("manifest.json"))
    from airportbuilder import __version__
    assert m["manifest_version"] == "0.3" and m["version"] == __version__ and m["server"]["type"] == "node"
    assert m["server"]["mcp_config"]["args"] == ["${__dirname}/server/index.js"]
    assert m["compatibility"]["platforms"] == ["win32", "darwin"]


# ------------------------------------------------------------------ Brücke und Erweiterung am laufenden Programm

@pytest.fixture
def started(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    srv, st, _ = start_server(0)
    instance.remember(st.boot, srv.server_address[1])
    s = NS(srv=srv, st=st, port=srv.server_address[1])
    yield s
    srv.shutdown()
    srv.server_close()


def call(s, path, body=None, token=None):
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=20)
    c.request("POST", path, json.dumps(body or {}), {"X-Token": s.st.token if token is None else token, "Content-Type": "application/json"})
    r = c.getresponse()
    raw = r.read()
    c.close()
    return NS(status=r.status, data=json.loads(raw) if r.status in (200, 400) else {})


def bridge_open(s, recipe, **kw):
    return call(s, "/api/bridge/open", {"recipe": recipe, **kw}).data["id"]


def bridge_propose(s, ident, text=ANSWER):
    return call(s, "/api/bridge/propose", {"id": ident, "change": json.loads(text)}).data


def test_routes_are_registered():
    assert {"/api/claude_prompt", "/api/claude_answer", "/api/claude_photos", "/api/claude_extension",
            "/api/bridge/open", "/api/bridge/model", "/api/bridge/propose", "/api/bridge/poll"} <= set(POST_ROUTES)


@pytest.mark.parametrize("path", ["open", "model", "propose", "poll"])
def test_bridge_needs_the_key(started, path):
    assert call(started, f"/api/bridge/{path}", token="falsch").status == 403


def test_prompt_and_answer_over_http(started):
    p = call(started, "/api/claude_prompt", {"recipe": HALL, "wish": "höher"}).data["prompt"]
    assert "höher" in p
    d = call(started, "/api/claude_answer", {"recipe": HALL, "text": ANSWER}).data
    assert d["recipe"]["bodies"][0]["h"] == 12 and d["summary"] == "Halle höher"


def test_proposal_reaches_the_builder_once(started):
    assert call(started, "/api/bridge/model").data["error"] == claude_desktop.NOTHING_OPEN
    ident = bridge_open(started, HALL)
    model = call(started, "/api/bridge/model").data
    assert model["id"] == ident and '"h": 8' in model["text"] and "x nach rechts" in model["text"]
    assert bridge_propose(started, ident)["ok"]
    assert bridge_open(started, TOWER, id=ident) == ident               # dasselbe Gebäude, neuer Stand
    d = call(started, "/api/bridge/poll", {"id": ident}).data
    assert d["open"] and [p["recipe"]["bodies"][0]["h"] for p in d["proposals"]] == [12]
    assert call(started, "/api/bridge/poll", {"id": ident}).data["proposals"] == []
    assert "leer" in call(started, "/api/bridge/propose", {"id": ident, "change": 3}).data["error"]


def test_proposal_for_a_closed_building_is_refused(started):
    old = bridge_open(started, HALL)
    bridge_open(started, TOWER)
    assert "nicht mehr geöffnet" in bridge_propose(started, old)["error"]
    assert call(started, "/api/bridge/poll", {"id": old}).data == {"open": False, "proposals": []}


def test_closing_the_builder_closes_the_bridge(started):
    ident = bridge_open(started, HALL)
    assert bridge_open(started, None, id="fremd") == ""                  # ein altes Fenster schließt nichts Neues
    assert call(started, "/api/bridge/model").status == 200
    bridge_open(started, None, id=ident)
    assert call(started, "/api/bridge/model").status == 400


class Mcp:
    """Spricht wie Claude Desktop mit der gepackten Erweiterung."""

    def __init__(self, folder):
        node = shutil.which("node")
        assert node, "node wird für diesen Test gebraucht"
        with zipfile.ZipFile(io.BytesIO(claude_desktop.bundle())) as z:
            z.extractall(folder)
        self.p = subprocess.Popen([node, str(folder / "server" / "index.js")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  env={**os.environ, "NO_PROXY": "*"})
        self.n = 0

    def __call__(self, method, params=None):
        self.n += 1
        self.p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n").encode())
        self.p.stdin.flush()
        reply = json.loads(self.p.stdout.readline())
        assert reply["id"] == self.n
        return reply

    def tool(self, name, **args):
        r = self("tools/call", {"name": name, "arguments": args})["result"]
        return r["content"][0]["text"], r.get("isError", False)

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=20)
        self.p.stdout.close()


@pytest.fixture
def mcp(tmp_path):
    m = Mcp(tmp_path / "erweiterung")
    yield m
    m.close()


def test_extension_speaks_mcp(mcp):
    r = mcp("initialize", {"protocolVersion": "2025-06-18"})["result"]
    assert r["protocolVersion"] == "2025-06-18" and "tools" in r["capabilities"]
    mcp.p.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\nkein json\n')
    tools = {t["name"]: t for t in mcp("tools/list")["result"]["tools"]}
    assert sorted(tools) == ["auftrag_ansicht", "auftrag_fertig", "auftrag_lesen", "auftrag_objekt", "gebaeude_aendern", "gebaeude_ansicht", "gebaeude_lesen", "karte_suchen"]
    assert tools["gebaeude_aendern"]["inputSchema"]["required"] == ["summary", "set", "remove"]
    assert mcp("ping")["result"] == {} and mcp("resources/list")["error"]["code"] == -32601


def test_extension_says_what_to_do_without_the_program(mcp):
    assert mcp.tool("gebaeude_lesen") == ("Bitte den Airportbuilder starten und dort ein Gebäude im Baukasten oder „Mit Claude“ öffnen.", True)


@pytest.mark.parametrize("port_in_settings", [True, False])
def test_extension_reads_and_proposes(started, mcp, monkeypatch, port_in_settings):
    if port_in_settings:
        settings.save_settings({"port": started.port})
    else:
        monkeypatch.setattr(instance, "PORT", started.port)             # der Standard-Port
    assert mcp.tool("gebaeude_aendern")[0] == "Bitte zuerst gebaeude_lesen aufrufen."
    ident = bridge_open(started, HALL)
    text, failed = mcp.tool("gebaeude_lesen")
    assert not failed and '"h": 8' in text
    text, failed = mcp.tool("gebaeude_aendern", **json.loads(ANSWER))
    assert not failed and "liegt im Baukasten" in text
    assert call(started, "/api/bridge/poll", {"id": ident}).data["proposals"][0]["summary"] == "Halle höher"
    bridge_open(started, TOWER)
    text, failed = mcp.tool("gebaeude_aendern", **json.loads(ANSWER))
    assert failed and "nicht mehr geöffnet" in text
    assert mcp.tool("unbekannt")[1]


# ------------------------------------------------------------------ Antworten, die ein echtes Claude nur aus dem Prompt geschrieben hat

@pytest.fixture
def real():
    folder = Path(__file__).parent / "data" / "claude_antworten"
    recipe = json.loads((folder / "gebaeude.json").read_text(encoding="utf-8"))

    def answered(name):
        new, _, summary = claude_prompt.read(recipe, (folder / f"{name}.txt").read_text(encoding="utf-8"))
        assert summary
        return recipe["bodies"], new["bodies"]
    return answered


def test_real_answer_raises_the_hall(real):
    (hall, annex), (new, other) = real("hoeher")
    assert new["h"] == hall["h"] + 4 and new["faces"] == hall["faces"] and other == annex


def test_real_answer_moves_the_gate(real):
    (hall, annex), (new, other) = real("tor")
    gate = next(i for i in new["faces"]["w0"]["items"] if i["type"] == "gate")
    assert gate["rect"] == [1, 0, 8, 6] and new["h"] == hall["h"] and other == annex


def test_real_answer_adds_three_windows(real):
    (hall, _), (same, annex) = real("fenster")
    row, = annex["faces"]["w0"]["items"]
    assert row["type"] == "window" and row["n"] == 3 and row["rect"][2] == 1.5 and same == hall
    assert not any(annex["faces"].get(w, {}).get("items") for w in ("w1", "w2", "w3"))
