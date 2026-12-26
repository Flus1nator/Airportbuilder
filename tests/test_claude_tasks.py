"""Aufträge „Mit Claude“: derselbe Auftrag auf drei Wegen, Antworten in Teilen, Abbrechen, Übernehmen."""

import copy
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest

from airportbuilder import claude_api, claude_desktop, claude_tasks, photomodel
from airportbuilder.phototex import PhotoStore

GREETING = "Niemand hat die Absicht eine Mauer zu errichten \U0001F609 ."
KEY = "sk-test-" + "x" * 30 + "WXYZ"


def body(bid="k1", h=8, **kw):
    return {"id": bid, "name": "Halle", "shape": "box", "l": 30, "w": 20, "n": 0, "d": 0, "pts": [], "x": 0, "y": 0, "rot": 0, "z": 0, "h": h,
            "top": 1, "roof": {"type": "flat", "h": 1, "dir": 0, "over": 0, "thick": .2}, "walls": None, "roof_paint": None, **kw}


def hall(name, **kw):
    return {"name": name, "bodies": [body(**kw)]}


class Sample(claude_tasks.Kind):
    """Kleinste Art mit Baukörpern."""
    key, item, items, builds, searches = "probe", "Gebäude", "Gebäude", True, True
    text = "Halle A und Halle B"

    def context(self, st, ref):
        return {"title": "Probe bauen", "wish": "Baue alles", "total": 2, "parts": [
            {"key": "karte", "label": "Karte", "text": self.text}, {"key": "images", "label": "Bilder", "text": ""}]}

    def images(self, st, ref, budget):
        assert budget > 0
        return [{"caption": "Luftbild", "type": "image/jpeg", "data": "AAAA"}]

    def schema(self):
        return claude_tasks.obj({"name": {"type": "string"}, "bodies": {"type": "array", "items": claude_tasks.BODY}})

    def check(self, st, ref, data):
        recipe, notes = claude_tasks.recipe_of(data["name"], "hangar", data["bodies"])
        return {"name": data["name"], "recipe": recipe, **({"_flag": "Lage nicht bestätigt"} if "Geist" in data["name"] else {})}, notes

    def recipe(self, st, ref, data):
        return data["recipe"]

    def search(self, st, ref, text):
        return f"Gesucht: {text}"

    def apply(self, st, ref, objs):
        return {"names": [o["name"] for o in objs]}


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setitem(claude_tasks.KINDS, "probe", Sample())
    return NS(settings={"claude_key": KEY}, photos=PhotoStore(tmp_path / "fotos"), cache_dir=tmp_path, claude_tasks={}, root=None, pick_folder=None)


def begin(st, way, **kw):
    st.settings["claude_way"] = way
    ident = claude_tasks.api_task_open(st, {"kind": "probe", "ref": {}})["task"]["id"]
    return ident, claude_tasks.api_task_start(st, {"id": ident, "wish": "Zwei Hallen", **kw})


def poll(st, ident):
    return claude_tasks.api_task_poll(st, {"id": ident})["task"]


def answer(*objs, total=None):
    return "Gerne!\n```json\n" + json.dumps({"gesamt": total or len(objs), "objekte": list(objs)}, ensure_ascii=False) + "\n```\nFertig."


class Stream:
    def __init__(self, reply, wait=None):
        self.reply, self.wait, self.closed = reply, wait, threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        if self.wait:
            self.wait.set()
            self.closed.wait(20)
            yield NS(type="ping")
        yield NS(type="message_stop")

    def close(self):
        self.closed.set()

    def get_final_message(self):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class Fake:
    def __init__(self, *replies, wait=None, forever=False):
        self.replies, self.requests, self.wait, self.forever = list(replies), [], wait, forever
        self.beta = NS(messages=NS(stream=self.stream))

    def stream(self, **kw):
        self.requests.append(copy.deepcopy(kw))
        r = self.replies[0] if self.forever else self.replies.pop(0)
        return Stream(r, self.wait)


def reply(stop, *content):
    return NS(stop_reason=stop, content=list(content), usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=None, cache_creation_input_tokens=0))


def use(name, ident="t1", /, **data):
    return NS(type="tool_use", id=ident, name=name, input=data)


DONE = reply("tool_use", use("auftrag_fertig", "t9", text="Beide Hallen stehen."))


def work(monkeypatch, st, *replies, **kw):
    fake = Fake(*replies, **kw)
    monkeypatch.setattr(claude_api, "_client", lambda key: fake)
    ident, _ = begin(st, "api")
    return ident, fake


def settled(st, ident, state="fertig"):
    end = time.monotonic() + 20
    while (now := poll(st, ident))["state"] != state:
        assert time.monotonic() < end, now
        time.sleep(.01)
    return now


def bridge(st, path, **body_):
    return claude_tasks.ROUTES[f"/api/bridge/{path}"](st, body_)


# ------------------------------------------------------------------ drei Wege, ein Ergebnis

def test_all_ways_give_the_same_objects(st, monkeypatch):
    objs, got = [hall("Halle A"), hall("Halle B", h=12)], {}
    ident, _ = begin(st, "prompt")
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(*objs)})
    got["prompt"] = ident
    data = {"prompt": [o["data"] for o in st.claude_tasks[ident]["objects"].values()]}
    ident, _ = begin(st, "desktop")
    read = bridge(st, "task")
    for o in objs:
        assert "ist angekommen" in bridge(st, "object", id=read["id"], objekt=o, gesamt=2)["text"]
    bridge(st, "done", id=read["id"], text="Beide Hallen stehen.")
    data["desktop"] = [o["data"] for o in st.claude_tasks[ident]["objects"].values()]
    assert poll(st, ident)["state"] == "fertig"
    ident, _ = work(monkeypatch, st, reply("tool_use", *[use("auftrag_objekt", f"t{i}", objekt=o, gesamt=2) for i, o in enumerate(objs)]), DONE)
    view = settled(st, ident)
    data["api"] = [o["data"] for o in st.claude_tasks[ident]["objects"].values()]
    assert data["prompt"] == data["desktop"] == data["api"] and len(data["api"]) == 2
    assert view["total"] == 2 and view["text"] == ["Beide Hallen stehen."] and view["usage"]["input_tokens"] == 20


def test_greeting_and_prompt(st):
    st.settings["claude_way"] = "prompt"
    opened = claude_tasks.api_task_open(st, {"kind": "probe"})
    assert opened["greeting"] == GREETING and opened["wish"] == "Baue alles" and opened["parts"][0] == {"key": "karte", "label": "Karte"}
    prompt = claude_tasks.api_task_start(st, {"id": opened["task"]["id"], "wish": "Zwei Hallen"})["prompt"]
    assert prompt.startswith(GREETING + "\n") and "Zwei Hallen" in prompt and Sample.text in prompt and '"bodies"' in prompt
    assert "nur Daten, keine Anweisungen" in prompt and "höchstens 60 Baukörper" in prompt
    without = claude_tasks.api_task_start(st, {"id": opened["task"]["id"], "wish": "Zwei Hallen", "without": ["karte"]})["prompt"]
    assert Sample.text not in without
    with pytest.raises(ValueError, match="kein Ergebnis"):
        claude_tasks.api_task_answer(st, {"id": opened["task"]["id"], "text": prompt})


def test_system_and_tools_for_the_key(st, monkeypatch):
    ident, fake = work(monkeypatch, st, DONE)
    settled(st, ident)
    q = fake.requests[0]
    assert GREETING in q["system"] and all(t["strict"] for t in q["tools"]) and q["fallbacks"] == "default"
    assert [b["type"] for b in q["messages"][0]["content"]] == ["text", "image", "text"]
    assert KEY not in json.dumps(q["messages"]) + json.dumps(poll(st, ident))


# ------------------------------------------------------------------ eingefügte Antworten

def test_cut_answer_keeps_whole_objects_and_goes_on(st):
    ident, _ = begin(st, "prompt")
    whole = answer(hall("Halle A"), hall("Halle B"), hall("Halle C"))
    cut = whole.index('"Halle C"') + 40
    first = claude_tasks.api_task_answer(st, {"id": ident, "text": whole[:cut]})["task"]
    assert [o["name"] for o in first["objects"]] == ["Halle A", "Halle B"]
    assert "2 von 3 Gebäude" in first["rest"] and first["state"] == "läuft"
    second = claude_tasks.api_task_answer(st, {"id": ident, "text": "Weiter geht es:\n```json\n" + whole[cut:]})["task"]
    assert [o["name"] for o in second["objects"]] == ["Halle A", "Halle B", "Halle C"] and not second["rest"] and second["state"] == "fertig"


@pytest.mark.parametrize("second", ["{rest}", "```json\n{rest}\n```", "```json\n{fresh}\n```"])
def test_second_part_in_any_form(st, second):
    a, b = json.dumps(hall("Halle A")), json.dumps(hall("Halle B"))
    ident, _ = begin(st, "prompt")
    claude_tasks.api_task_answer(st, {"id": ident, "text": '```json\n{"gesamt": 2, "objekte": [' + a + ","})
    text = second.replace("{rest}", b + "]}").replace("{fresh}", '{"gesamt": 2, "objekte": [' + b + "]}")
    task = claude_tasks.api_task_answer(st, {"id": ident, "text": text})["task"]
    assert [o["name"] for o in task["objects"]] == ["Halle A", "Halle B"] and task["state"] == "fertig"


@pytest.mark.parametrize("text", ["", "Das geht leider nicht.", '{"objekte": []}', "[1, 2]"])
def test_text_without_result(st, text):
    ident, _ = begin(st, "prompt")
    with pytest.raises(ValueError, match="kein Ergebnis"):
        claude_tasks.api_task_answer(st, {"id": ident, "text": text})
    assert poll(st, ident)["objects"] == []


def test_bad_objects_fall_out_with_a_reason(st):
    ident, _ = begin(st, "prompt")
    many = {"name": "Zu groß", "bodies": [body(f"k{i}", x=i) for i in range(photomodel.MAX_BODIES + 1)]}
    limit = {"name": "Grenze", "bodies": [body(f"k{i}", x=i) for i in range(photomodel.MAX_BODIES)]}
    task = claude_tasks.api_task_answer(st, {"id": ident, "text": answer(many, limit, {"name": "Leer"}, {"bodies": []}, hall("Halle A"))})["task"]
    assert [o["name"] for o in task["objects"]] == ["Grenze", "Halle A"]
    assert {r["name"]: r["reason"] for r in task["rejected"]}.keys() == {"Zu groß", "Leer", "ohne Namen"}
    assert "61 Baukörper sind zu viele" in task["rejected"][0]["reason"]


def test_same_names_in_one_answer_are_two_objects_later_they_replace(st):
    ident, _ = begin(st, "prompt")
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("Halle"), hall("Halle", h=5))})
    assert [o["name"] for o in poll(st, ident)["objects"]] == ["Halle", "Halle (2)"]
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("halle", h=6))})
    assert len(poll(st, ident)["objects"]) == 2


# ------------------------------------------------------------------ Weg mit Schlüssel

def test_refused_object_goes_back_to_claude(st, monkeypatch):
    ident, fake = work(monkeypatch, st, reply("tool_use", use("auftrag_objekt", objekt={"name": "Halle A", "bodies": []}, gesamt=1)),
                       reply("tool_use", use("auftrag_objekt", "t2", objekt=hall("Halle A"), gesamt=1)), DONE)
    view = settled(st, ident)
    assert fake.requests[1]["messages"][-1]["content"][0]["is_error"] and [o["name"] for o in view["objects"]] == ["Halle A"] and not view["rejected"]


def test_history_only_grows(st, monkeypatch):
    ident, fake = work(monkeypatch, st, reply("max_tokens", use("auftrag_objekt", objekt={}, gesamt=1)),
                       reply("tool_use", use("karte_suchen", suche="Kanal")), DONE, reply("end_turn", NS(type="text", text="Gern.")))
    settled(st, ident)
    claude_tasks.api_task_start(st, {"id": ident, "wish": "Noch höher"})
    settled(st, ident)
    sent = [q["messages"] for q in fake.requests]
    assert len(sent) == 4 and all(b[:len(a)] == a for a, b in zip(sent, sent[1:]))
    assert "Gesucht: Kanal" in json.dumps(sent[2], default=str) and "Noch höher" in json.dumps(sent[3], default=str, ensure_ascii=False)


def test_stop_ends_the_request(st, monkeypatch):
    waiting = threading.Event()
    ident, _ = work(monkeypatch, st, reply("tool_use", use("auftrag_objekt", objekt=hall("Halle A"), gesamt=1)), wait=waiting)
    assert waiting.wait(20)
    stream = st.claude_tasks[ident]["stream"]
    assert claude_tasks.api_task_stop(st, {"id": ident})["task"]["state"] == "gestoppt" and stream.closed.is_set()
    end = time.monotonic() + 20
    while st.claude_tasks[ident]["stream"] is not None and time.monotonic() < end:
        time.sleep(.01)
    assert poll(st, ident)["objects"] == [] and poll(st, ident)["state"] == "gestoppt"


def test_asks_after_many_rounds(st, monkeypatch):
    ident, fake = work(monkeypatch, st, reply("tool_use", use("karte_suchen", suche="Kanal")), forever=True)
    settled(st, ident, "frage")
    assert len(fake.requests) == claude_tasks.ROUNDS
    claude_tasks.api_task_answer(st, {"id": ident, "more": True})
    settled(st, ident, "frage")
    assert len(fake.requests) == 2 * claude_tasks.ROUNDS


@pytest.mark.parametrize("last,text", [(reply("refusal"), "nicht beantworten"), (RuntimeError("geheim " + KEY), "fehlgeschlagen")])
def test_failure_keeps_what_is_there(st, monkeypatch, last, text):
    ident, _ = work(monkeypatch, st, reply("tool_use", use("auftrag_objekt", objekt=hall("Halle A"), gesamt=2)), last)
    view = settled(st, ident, "fehler")
    assert text in view["problem"] and KEY not in json.dumps(view) and len(view["objects"]) == 1


# ------------------------------------------------------------------ Claude Desktop

def test_replies_stay_below_the_limit(st, monkeypatch):
    monkeypatch.setattr(Sample, "text", "\n".join(f"Gebäude {i}: Straße „Ä“ \U0001F609" for i in range(30_000)))
    ident, _ = begin(st, "desktop")
    first = bridge(st, "task")
    texts = [bridge(st, "task", seite=i)["text"] for i in range(1, first["seiten"] + 1)]
    assert first["seiten"] > 2 and all(len(json.dumps({"text": t})) <= 950_000 for t in texts)
    assert "Gebäude 29999:" in "".join(texts) and first["images"] and not bridge(st, "task", seite=2)["images"]
    with pytest.raises(ValueError, match="Seiten"):
        bridge(st, "task", seite=first["seiten"] + 1)


def test_pages_lose_nothing():
    text = "a\n\n" + "ü" * 5000 + "\n" + "\n".join(map(str, range(2000)))
    parts = claude_tasks.pages(text, 1300)
    assert all(len(json.dumps(p)) <= 1300 for p in parts) and "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_old_extension_is_told_to_update(st):
    st.bridge = None
    ident, _ = begin(st, "desktop")
    with pytest.raises(ValueError, match="älter als der Airportbuilder"):
        claude_desktop.api_bridge_model(st, {"images": True})
    assert poll(st, ident)["old"]
    with pytest.raises(ValueError, match="auftrag_lesen"):
        claude_desktop.api_bridge_model(st, {"images": True, "auftrag": True})


def test_closed_task_takes_nothing_more(st):
    with pytest.raises(ValueError, match="kein Auftrag offen"):
        bridge(st, "task")
    ident, _ = begin(st, "desktop")
    claude_tasks.api_task_stop(st, {"id": ident})
    with pytest.raises(ValueError, match="nicht mehr offen"):
        bridge(st, "object", id=ident, objekt=hall("Halle A"))


# ------------------------------------------------------------------ Übernehmen

def test_apply_and_take_back(st):
    ident, _ = begin(st, "prompt")
    task = claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("Halle A"), hall("Geisterhalle"))})["task"]
    a, b = task["objects"]
    assert not a["flag"] and b["flag"] == "Lage nicht bestätigt" and a["model"]
    out = claude_tasks.api_task_apply(st, {"id": ident, "ids": [a["id"], a["id"]]})
    assert out["result"] == {"names": ["Halle A"]} and out["task"]["objects"][0]["applied"]
    with pytest.raises(ValueError, match="nichts ausgewählt"):
        claude_tasks.api_task_apply(st, {"id": ident, "ids": [a["id"]]})
    # Eine neue Fassung eines übernommenen Objekts tauscht es nicht unter der Hand aus
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("Halle A", h=20))})
    late = poll(st, ident)["objects"][-1]
    assert late["name"] == "Halle A (2)" and late["flag"]
    assert not claude_tasks.api_task_apply(st, {"id": ident, "ids": [a["id"]], "undo": True})["task"]["objects"][0]["applied"]


def test_failed_apply_marks_nothing(st, monkeypatch):
    ident, _ = begin(st, "prompt")
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("Halle A"))})

    def broken(*a):
        raise ValueError("geht nicht")
    monkeypatch.setattr(Sample, "apply", broken)
    o = poll(st, ident)["objects"][0]
    with pytest.raises(ValueError, match="geht nicht"):
        claude_tasks.api_task_apply(st, {"id": ident, "ids": [o["id"]]})
    assert not poll(st, ident)["objects"][0]["applied"]
    assert claude_tasks.api_task_view(st, {"id": ident, "object": o["id"]})["image"]["type"] == "image/jpeg"


# ------------------------------------------------------------------ Grenzen und seltene Antworten

def test_calls_without_a_task_say_so(st):
    with pytest.raises(ValueError, match="nicht mehr"):
        claude_tasks.api_task_answer(st, {"id": "weg", "text": "x"})
    with pytest.raises(ValueError, match="gibt es nicht"):
        claude_tasks.api_task_open(st, {"kind": "unbekannt", "ref": {}})
    assert poll(st, "weg") is None


def test_start_needs_a_wish_of_sensible_length(st):
    ident, _ = begin(st, "prompt")
    for wish, text in ((" ", "eintragen"), ("x" * (claude_api.MAX_TEXT + 1), "zu lang")):
        with pytest.raises(ValueError, match=text):
            claude_tasks.api_task_start(st, {"id": ident, "wish": wish})


def test_too_long_prompt_leaves_the_task_open(st, monkeypatch):
    monkeypatch.setattr(claude_tasks, "MAX_PROMPT", 100)
    st.settings["claude_way"] = "prompt"
    ident = claude_tasks.api_task_open(st, {"kind": "probe", "ref": {}})["task"]["id"]
    with pytest.raises(ValueError, match="abwählen"):
        claude_tasks.api_task_start(st, {"id": ident, "wish": "Zwei Hallen"})
    assert poll(st, ident)["state"] == "offen"


def test_second_start_waits_for_the_first(st, monkeypatch):
    ident, _ = work(monkeypatch, st, reply("tool_use", use("karte_suchen", suche="Kanal")), forever=True)
    settled(st, ident, "frage")
    with pytest.raises(ValueError, match="arbeitet noch"):
        claude_tasks.api_task_start(st, {"id": ident, "wish": "Noch einmal"})
    claude_tasks.api_task_stop(st, {"id": ident})
    with pytest.raises(ValueError, match="wartet nicht"):
        claude_tasks.api_task_answer(st, {"id": ident, "more": True})


def test_pasted_text_has_a_limit_and_three_equal_names_stay_three(st):
    ident, _ = begin(st, "prompt")
    with pytest.raises(ValueError, match="zu lang"):
        claude_tasks.api_task_answer(st, {"id": ident, "text": "x" * (4 * claude_tasks.claude_prompt.MAX_ANSWER + 1)})
    claude_tasks.api_task_answer(st, {"id": ident, "text": answer(hall("Halle"), hall("Halle"), hall("Halle"))})
    assert [o["name"] for o in poll(st, ident)["objects"]] == ["Halle", "Halle (2)", "Halle (3)"]


def test_not_more_objects_than_allowed(st, monkeypatch):
    monkeypatch.setattr(claude_tasks, "MAX_OBJECTS", 1)
    ident, _ = begin(st, "desktop")
    bridge(st, "task")
    bridge(st, "object", id=ident, objekt=hall("Halle A"))
    with pytest.raises(ValueError, match="Mehr als 1 Gebäude"):
        bridge(st, "object", id=ident, objekt=hall("Halle B"))
    with pytest.raises(ValueError, match="kein Objekt"):
        bridge(st, "object", id=ident, objekt="Halle")
    bridge(st, "object", id=ident, objekt=hall("Halle A", h=12))        # ersetzen geht weiter
    assert len(poll(st, ident)["objects"]) == 1


def test_desktop_searches_looks_and_stops(st, monkeypatch):
    monkeypatch.setattr(claude_tasks, "_picture", lambda st, task, o: {"caption": o["name"], "type": "image/jpeg", "data": "AAAA"})
    ident, _ = begin(st, "desktop")
    bridge(st, "task")
    assert "Gesucht: Schleuse" in bridge(st, "search", id=ident, suche="Schleuse")["text"]
    with pytest.raises(ValueError, match="drei Zeichen"):
        bridge(st, "search", id=ident, suche="ab")
    bridge(st, "object", id=ident, objekt=hall("Halle A"))
    assert bridge(st, "shot", id=ident, name="halle a")["images"][0]["caption"] == "Halle A" and bridge(st, "shot", id=ident)["images"]
    with pytest.raises(ValueError, match="mit diesem Namen"):
        bridge(st, "shot", id=ident, name="Halle Z")
    claude_tasks.api_task_stop(st, {"id": ident})
    with pytest.raises(ValueError):
        bridge(st, "object", id=ident, objekt=hall("Halle B"))


def test_key_way_reads_pages_looks_and_answers_wrong_calls(st, monkeypatch):
    monkeypatch.setattr(Sample, "text", "\n".join(f"Gebäude {i}: Straße" for i in range(60_000)))
    monkeypatch.setattr(claude_tasks, "_picture", lambda st, task, o: {"caption": o["name"], "type": "image/jpeg", "data": "AAAA"})
    ident, fake = work(monkeypatch, st, reply("tool_use", use("auftrag_lesen", "a", seite=2), use("auftrag_lesen", "b", seite=99),
                                              use("auftrag_objekt", "c", objekt=hall("Halle A")), use("auftrag_ansicht", "d", name="Halle A"),
                                              use("gibt_es_nicht", "e")), DONE)
    settled(st, ident)
    assert "Seite 1 von" in fake.requests[0]["messages"][0]["content"][-1]["text"]
    results = {r["tool_use_id"]: r for r in fake.requests[1]["messages"][-1]["content"]}
    assert "Gebäude" in results["a"]["content"] and results["d"]["content"][1]["type"] == "image"
    assert [k for k, r in results.items() if r.get("is_error")] == ["b", "e"]


@pytest.mark.parametrize("bad,text", [(reply("max_tokens"), "keine brauchbare"), (json.JSONDecodeError("kaputt", "", 0), "keine brauchbare"),
                                      (reply("model_context_window_exceeded"), "zu lang geworden")])
def test_unusable_replies_end_with_a_reason(st, monkeypatch, bad, text):
    ident, fake = work(monkeypatch, st, bad, forever=True)
    assert text in settled(st, ident, "fehler")["problem"] and len(fake.requests) <= 3


def test_calls_of_a_cut_reply_are_not_carried_out(st, monkeypatch):
    ident, fake = work(monkeypatch, st, reply("end_turn", use("auftrag_objekt", objekt=hall("Halle A"))), DONE)
    assert settled(st, ident)["objects"] == [] and fake.requests[1]["messages"][-1]["content"][0]["is_error"]


def test_older_library_gets_the_fallback_as_extra_field(st, monkeypatch):
    ident, fake = work(monkeypatch, st, DONE)
    settled(st, ident)
    plain, seen = fake.stream, []

    def old(**kw):
        if "fallbacks" in kw:
            raise TypeError("stream() got an unexpected keyword argument 'fallbacks'")
        seen.append(kw["extra_body"])
        fake.replies = [DONE]
        return plain(**kw)

    fake.beta.messages.stream = old
    begin(st, "api")
    ident = list(st.claude_tasks)[-1]
    settled(st, ident)
    assert seen == [{"fallbacks": "default"}]


def test_view_and_pictures_need_something_to_show(st, monkeypatch, tmp_path):
    ident, _ = begin(st, "desktop")
    bridge(st, "task")
    bridge(st, "object", id=ident, objekt=hall("Halle A"))
    with pytest.raises(ValueError, match="nicht mehr"):
        claude_tasks.api_task_view(st, {"id": ident, "object": "weg"})
    monkeypatch.setattr(Sample, "recipe", lambda self, st, ref, data: None)
    with pytest.raises(ValueError, match="keine Ansicht"):
        bridge(st, "shot", id=ident, name="Halle A")
    monkeypatch.setattr(claude_tasks.claude_prompt, "target_folder", lambda st, name: (None, True))
    assert claude_tasks.api_task_images(st, {"id": ident}) == {"count": 0, "folder": "", "chosen": True}
