"""„Claude um Hilfe bitten“ mit einem nachgebauten Anthropic-Client (kein Netz, kein echter Schlüssel)."""

import copy
import json
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from airportbuilder import claude_api, photomodel
from airportbuilder.phototex import PhotoStore
from airportbuilder.settings import load_settings

KEY = "sk-test-" + "x" * 30 + "WXYZ"


class AuthenticationError(Exception):
    status_code = 401


class BadRequestError(Exception):
    status_code = 400


class APIConnectionError(Exception):
    pass


class Fake:
    """Spielt vorbereitete Antworten ab und merkt sich jede Anfrage."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(create=self.create))
        self.messages = NS(create=self.create)

    def create(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def reply(stop="end_turn", *content):
    return NS(stop_reason=stop, content=list(content), model=claude_api.MODEL,
              usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=None, cache_creation_input_tokens=0))


def text(t):
    return NS(type="text", text=t)


def call(data, ident="t1"):
    return NS(type="tool_use", id=ident, name="modell_aendern", input=data)


def body(bid, **kw):
    return {"id": bid, "name": "Haus", "shape": "box", "l": 8, "w": 6, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0,
            "z": 0, "h": 5, "top": 1, "roof": {"type": "gable", "h": 2, "dir": 0, "over": .3, "thick": .2},
            "walls": None, "roof_paint": None, **kw}


def change(*bodies, remove=(), summary="Ich ändere etwas."):
    return {"summary": summary, "set": list(bodies), "remove": list(remove)}


PHOTO_ITEM = {"type": "photo", "photo": "0123456789abcdef", "quad": [[0, 0], [1, 0], [1, 1], [0, 1]], "rect": None}
RECIPE = {"name": "Stellwerk", "photos": [{"id": "0123456789abcdef", "name": "a.jpg"}], "bodies": [
    {"id": "k1", "name": "Turm", "shape": "box", "l": 6, "w": 5, "h": 9, "x": 0, "y": 0, "rail": {"h": 1},
     "faces": {"w0": {"mat": "ziegel", "items": [PHOTO_ITEM]}}},
    {"id": "k2", "name": "Schuppen", "shape": "box", "l": 4, "w": 4, "h": 3, "x": 10, "y": 0, "faces": {}}]}


@pytest.fixture
def st(tmp_path):
    return NS(settings={"claude_key": KEY}, photos=PhotoStore(tmp_path / "fotos"), log_lines=[])


def run(monkeypatch, st, *replies, chat=None, **extra):
    fake = Fake(*replies)
    monkeypatch.setattr(claude_api, "_client", lambda key: fake)
    chat = chat or claude_api.api_claude_open(st, {})["chat"]
    out = claude_api.api_claude_send(st, {"chat": chat, "text": "Bitte ändern", "recipe": copy.deepcopy(RECIPE), **extra})
    return out, fake, chat


def test_greeting_exact(st):
    out = claude_api.api_claude_open(st, {})
    assert out["greeting"] == "Niemand hat die Absicht eine Mauer zu errichten 😉 ."
    assert out["set"] is True
    assert out["greeting"] in claude_api.SYSTEM


def test_key_never_returned(st, monkeypatch):
    st.settings = {}
    assert claude_api.api_claude_key(st, {}) == {"set": False, "hint": ""}
    saved = claude_api.api_claude_key(st, {"key": f"  {KEY}\n"})
    assert saved == {"set": True, "hint": "…WXYZ"}
    assert load_settings()["claude_key"] == KEY
    assert "claude_key" not in claude_api.public_settings(st.settings)
    fake = Fake(reply("max_tokens"))
    monkeypatch.setattr(claude_api, "_client", lambda key: fake)
    tested = claude_api.api_claude_test(st, {})
    assert tested == {"ok": True, "model": "claude-opus-5-6"} and fake.requests[0]["max_tokens"] == 16
    out, _, _ = run(monkeypatch, st, reply("end_turn", text("Gern.")))
    assert KEY not in json.dumps([saved, tested, out, claude_api.api_claude_open(st, {})])
    with pytest.raises(ValueError) as ex:
        claude_api.api_claude_key(st, {"key": "kein schlüssel " + KEY})
    assert KEY not in str(ex.value)
    assert claude_api.api_claude_key(st, {"clear": True}) == {"set": False, "hint": ""}
    assert "claude_key" not in load_settings()


def test_request_shape_and_plain_answer(st, monkeypatch):
    out, fake, _ = run(monkeypatch, st, reply("end_turn", text("Er ist 9 m hoch.")))
    assert out["reply"] == "Er ist 9 m hoch." and out["proposals"] == []
    assert out["usage"]["input_tokens"] == 10
    q = fake.requests[0]
    assert q["model"] == "claude-opus-5-6" and q["max_tokens"] == 16000 and q["fallbacks"] == "default"
    assert q["betas"] == ["server-side-fallback-2026-07-01"] and q["tool_choice"] == {"type": "auto"}
    assert q["output_config"] == {"effort": "medium"} and q["cache_control"] == {"type": "ephemeral"}
    assert not {"thinking", "temperature"} & set(q)
    sent = json.dumps(q["messages"])
    assert "0123456789abcdef" not in sent and "k2" in sent


def test_strict_schema():
    unions = []

    def walk(s):
        if isinstance(s, dict):
            if s.get("type") == "object":
                assert s["additionalProperties"] is False and s["required"] == list(s["properties"])
            unions.extend([s] if "anyOf" in s else [])
            for v in s.values():
                walk(v)
        elif isinstance(s, list):
            for v in s:
                walk(v)

    walk(claude_api.TOOL["input_schema"])
    assert claude_api.TOOL["strict"] is True and len(unions) <= 16


def test_merge_add_replace_remove(st, monkeypatch):
    window = {"side": "all", "type": "window", "width": 1.2, "height": 1.4, "bottom": 1, "count": 0, "spacing": 0,
              "rows": 2, "row_step": 2.5, "color": "#334455"}
    data = change(body("k1", l=7, w=5, h=9),
                  body("k3", x=20, walls={"mat": "putz", "color": "#ffffff", "items": [window]},
                       roof_paint={"mat": "dachziegel", "color": "#884433"}), remove=["k2"])
    out, fake, _ = run(monkeypatch, st, reply("tool_use", text("Ich baue um."), call(data)), reply("end_turn", text("Fertig.")))
    recipe = out["proposals"][0]["recipe"]
    k1, k3 = recipe["bodies"]
    assert [k1["id"], k3["id"]] == ["k1", "k3"] and recipe["photos"] == RECIPE["photos"]
    assert k1["l"] == 7 and k1["faces"]["w0"]["items"] == [PHOTO_ITEM] and k1["rail"] == {"h": 1}
    assert k3["faces"]["roof"]["mat"] == "dachziegel"
    assert [it["type"] for it in k3["faces"]["w0"]["items"]] == ["window", "window"]
    photomodel.build(recipe)
    assert out["reply"] == "Ich baue um.\n\nFertig."


def test_new_walls_replace_photo_faces():
    walls = {"mat": "beton", "color": "#999999", "items": []}
    new, _ = claude_api.apply_change(RECIPE, change(body("k1", walls=walls)))
    assert new["bodies"][0]["faces"]["w0"] == {"mat": "beton", "color": "#999999"}
    assert RECIPE["bodies"][0]["faces"]["w0"]["items"] == [PHOTO_ITEM]


def test_invalid_input_is_retried_and_history_appends(st, monkeypatch):
    bad = call(change(body("k 9!")), "t1")
    good = call(change(body("k9")), "t2")
    out, fake, chat = run(monkeypatch, st, reply("tool_use", bad), reply("tool_use", good), reply("end_turn", text("Jetzt passt es.")))
    assert len(out["proposals"]) == 1
    second = fake.requests[1]["messages"]
    result = second[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t1" and result["is_error"]
    before = copy.deepcopy(claude_api._chats[chat]["messages"])
    ident = out["proposals"][0]["id"]
    _, fake2, _ = run(monkeypatch, st, reply("end_turn", text("Ok.")), chat=chat, outcome=[{"id": ident, "used": False}])
    sent = fake2.requests[0]["messages"]
    assert repr(sent[:len(before)]) == repr(before)                 # nur angehängt
    assert "verworfen" in json.dumps(sent[-1]["content"], ensure_ascii=False)


def test_gives_up_after_three_rounds(st, monkeypatch):
    bad = [reply("tool_use", call(change(remove=["gibtsnicht"]), f"t{i}")) for i in range(3)]
    out, fake, chat = run(monkeypatch, st, *bad)
    assert out["proposals"] == [] and "genauer" in out["reply"] and len(fake.requests) == 3
    _, fake2, _ = run(monkeypatch, st, reply("end_turn", text("Ok.")), chat=chat)
    first = fake2.requests[0]["messages"][-1]["content"][0]
    assert first["type"] == "tool_result" and first["tool_use_id"] == "t2"


def test_schema_failure_retries_once(st, monkeypatch):
    out, fake, _ = run(monkeypatch, st, reply("schema_enforcement_failed"), reply("end_turn", text("Da.")))
    assert out["reply"] == "Da." and len(fake.requests[1]["messages"]) == 1
    with pytest.raises(ValueError, match="keinen brauchbaren"):
        run(monkeypatch, st, reply("schema_enforcement_failed"), reply("schema_enforcement_failed"))


@pytest.mark.parametrize("answer, words", [
    (reply("refusal"), "nicht beantworten"),
    (reply("max_tokens", call(change(remove=["k2"]))), "zu lang"),
    (AuthenticationError("invalid x-api-key " + KEY), "lehnt den API-Schlüssel ab"),
    (BadRequestError("Your credit balance is too low"), "Guthaben"),
    (APIConnectionError(KEY), "Keine Verbindung"),
])
def test_errors_in_german_and_history_unchanged(st, monkeypatch, answer, words):
    chat = claude_api.api_claude_open(st, {})["chat"]
    with pytest.raises(ValueError, match=words) as ex:
        run(monkeypatch, st, answer, chat=chat)
    assert KEY not in str(ex.value)
    assert ex.value.__context__ is None or ex.value.__suppress_context__      # Ursache nicht ins Protokoll
    state = claude_api._chats[chat]
    assert state["messages"] == [] and not state["busy"]


def test_photos_only_when_asked_and_only_once(st, monkeypatch, tmp_path):
    import io
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1600), "red").save(buf, "JPEG")
    pid = st.photos.add(buf.getvalue())["id"]
    _, fake, chat = run(monkeypatch, st, reply("end_turn", text("Ja.")), photos=[pid])
    assert [b["type"] for b in fake.requests[0]["messages"][0]["content"]] == ["image", "text", "text"]
    _, fake2, _ = run(monkeypatch, st, reply("end_turn", text("Ja.")), chat=chat, photos=[pid])
    assert "image" not in [b["type"] for b in fake2.requests[0]["messages"][-1]["content"]]


def test_missing_key_and_unknown_chat(st):
    with pytest.raises(ValueError, match="nicht mehr da"):
        claude_api.api_claude_send(st, {"chat": "weg", "text": "a", "recipe": RECIPE})
    st.settings = {}
    with pytest.raises(ValueError, match="kein API-Schlüssel"):
        claude_api.api_claude_send(st, {"chat": "weg", "text": "a", "recipe": RECIPE})


@pytest.mark.parametrize("side", ["front", "right", "back", "left"])
def test_gate_can_stand_at_the_left_corner(side):
    """„Tor nach links“: left zählt von außen gesehen ab der linken Ecke, ohne Angabe steht es weiter mittig."""
    gate = {"side": side, "type": "gate", "width": 3, "height": 3, "bottom": 0, "count": 1, "spacing": 0, "rows": 1, "row_step": 0,
            "color": "#9aa3a8"}

    def rect(**kw):
        walls = {"mat": "trapez", "color": "#c8ccd0", "items": [{**gate, **kw}]}
        new, notes = claude_api.apply_change(RECIPE, change(body("k9", l=12, w=12, h=6, walls=walls)))
        faces = new["bodies"][-1]["faces"]
        return faces[{"front": "w0", "right": "w1", "back": "w2", "left": "w3"}[side]].get("items", [{}])[0].get("rect"), notes

    assert rect(left=1)[0] == [1, 0, 3, 3]
    assert rect(left=-1)[0] == rect()[0] == [4.5, 0, 3, 3]
    assert rect(left=10)[0] is None and rect(left=10)[1]
    assert rect(left=1, count=0)[0] == [1, 0, 3, 3]
