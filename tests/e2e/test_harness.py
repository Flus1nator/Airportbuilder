"""Die Prüfer der Testumgebung müssen selbst anschlagen."""
import contextlib
import json
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from . import gate
from .fakenet import FakeNet
from .ledger import Ledger, inventory

FULL = {"passed": ["test_a.py::test_x"], "failed": [], "skipped": []}


def sample_run(tmp_path, tests=1, failed=0, skipped=0, **ledger) -> gate.Run:
    """Vollständiger, grüner Lauf, in dem genau das Genannte nicht stimmt."""
    book = Ledger()
    book.used, book.routes, book.functions = set(book.known), gate.all_routes(), {"app.js:api": True}
    for k, v in ledger.items():
        setattr(book, k, v)
    names = lambda n, what: [f"test_{what}.py::test_{i}" for i in range(n)]                  # noqa: E731
    d = {"collected": max(1, tests), "passed": names(tests - failed - skipped, "gut"), "failed": names(failed, "rot"), "skipped": names(skipped, "aus"),
         "ledger": book.to_json()}
    (tmp_path / "lauf_1.json").write_text(json.dumps(d), encoding="utf-8")
    files = {f"airportbuilder/{m}.py": {"summary": {"percent_covered": 95.0}} for m in gate.TARGETS}
    (tmp_path / "coverage.json").write_text(json.dumps({"files": files, "totals": {"percent_covered": 90.0}}), encoding="utf-8")
    return gate.load(tmp_path)


# ------------------------------------------------------------------ Netz

def test_unknown_address_is_noticed_even_if_the_program_hides_it(app):
    with contextlib.suppress(Exception):
        urllib.request.urlopen("https://example.org/", timeout=2)
    assert app.net.leaks == ["example.org"]
    app.net.leaks.clear()


@pytest.mark.parametrize("address", ["example.org", "192.0.2.1"])
def test_nothing_gets_out_between_two_tests(address):
    with pytest.raises(OSError, match="gesperrt"):
        socket.create_connection((address, 443), timeout=2)


@pytest.mark.parametrize("way", ["name", "address"])
def test_socket_past_the_fake_net_is_stopped(net, way):
    with pytest.raises(OSError, match="nicht nachgebildet"):
        socket.create_connection(("example.org" if way == "name" else "192.0.2.1", 443), timeout=2)
    assert net.leaks == ["example.org" if way == "name" else "192.0.2.1"]
    net.leaks.clear()


def test_every_service_can_fail_and_come_back(net):
    urls = {"overpass": "https://overpass-api.de/api/interpreter", "wikidata": "https://query.wikidata.org/sparql", "simbrief": "https://www.simbrief.com/api/xml.fetcher.php"}
    for service, url in urls.items():
        for how, error in (("timeout", TimeoutError), ("429", urllib.error.HTTPError), ("500", urllib.error.HTTPError)):
            net.fail(service, how)
            with pytest.raises(error):
                urllib.request.urlopen(url)
        net.fail(service, "leer")
        assert urllib.request.urlopen(url).read() == b""
        net.fail(service, None)
    assert urllib.request.urlopen(urls["wikidata"]).read().startswith(b"{") and net.leaks == []


def test_no_service_is_forgotten():
    assert set(FakeNet()._hosts.values()) | {"update"} == set(FakeNet.SERVICES)


# ------------------------------------------------------------------ Testordner

def test_nothing_points_to_the_real_home(app, tmp_path):
    from airportbuilder import builder, settings, tools, userlib
    for p in (settings.settings_path(), builder.default_cache_dir(), userlib.default_dir(), Path.home(), tools.installed("DSFTool"), app.root):
        assert tmp_path in Path(p).parents


def test_restart_keeps_address_and_settings(app):
    url, app.state.settings["last_icao"] = app.url, "EDXX"
    from airportbuilder.settings import save_settings
    save_settings(app.state.settings)
    app.restart()
    assert app.url == url and app.state.settings["last_icao"] == "EDXX"
    with urllib.request.urlopen(url) as r:
        assert r.status == 200


def call(app, path, body):
    from airportbuilder.server import POST_ROUTES
    return POST_ROUTES[path](app.state, body)


def finish(app):
    for _ in range(600):
        for j in (app.state.orthos.job, app.state.task):
            if j is not None and not j.finished:
                threading.Event().wait(.05)
                break
        else:
            return
    raise AssertionError("Der Auftrag wird nicht fertig.")


def test_practice_landmarks_have_every_state(app):
    d = call(app, "/api/landmarks_scan", {"bbox": [39.05, 3.05, 39.95, 3.95]})
    assert {x["id"]: x["status"] for x in d["items"]} == {v: k for k, v in app.net.landmark_by_state.items()}
    d = call(app, "/api/landmarks_scan", {"bbox": [39.05, 2.05, 39.95, 2.95]})
    assert {x["id"]: x["status"] for x in d["items"]} == dict.fromkeys(app.net.landmark_ids, "fehlt")


def test_a_tile_and_landmarks_can_be_built_imported_and_undone(app):
    before = app.xplane_tree()
    plan = call(app, "/api/tiles/plan", {"tiles": [{"tile": "+39+003", "zl": 14, "all": True}]})
    call(app, "/api/route/build", {"version": plan["version"]})
    finish(app)
    assert not app.state.orthos.job.error
    call(app, "/api/landmarks_scan", {"bbox": [39.05, 2.05, 39.95, 2.95]})
    call(app, "/api/landmarks_build", {"ids": app.net.landmark_ids[:2], "change": app.state.orthos.job.change})
    c, = app.changes()
    assert app.packs() == [] and app.xplane_tree() == before and sorted(c["landmarks"]) == app.net.landmark_ids[:2]
    call(app, "/api/changes/import", {"id": c["id"], "groups": list(c["groups"])})
    finish(app)
    assert not app.state.task.error and "zOrtho4XP_+39+003" in app.packs()
    assert any((app.root / "Custom Scenery" / "zOrtho4XP_+39+003" / "textures").glob("*.dds"))
    call(app, "/api/changes/undo", {"id": c["id"], "groups": list(c["groups"]), "mode": "delete"})
    finish(app)
    assert not app.state.task.error and app.xplane_tree() == before


# ------------------------------------------------------------------ Buch

def test_ledger_knows_controls_nobody_opened(ledger, counts):
    assert "#rg-scan" in ledger.missing({})                  # kein Bereich geöffnet, trotzdem gemeldet
    assert "#rg-scan" not in ledger.missing({"#rg-scan": "Begründung"})


def test_inventory_covers_page_and_script_templates():
    found = inventory()
    assert len(found) > 300
    assert {"#btn-quit", "#ot-zl", "#step-scope [data-go]", "* [data-tip]", "* [data-mark]"} <= found


def test_only_real_clicks_count(ui, ledger, counts):
    ui.area("orthos")
    ui.page.evaluate("document.querySelector('#ot-show').click()")
    ui.idle()
    assert "#ot-show" in ledger.missing({})
    ui.click("#ot-show")
    ui.idle()
    assert "#ot-show" not in ledger.missing({})


def test_choosing_in_a_list_is_a_real_input(ui, ledger, counts):
    ui.area("orthos")
    ui.step("scope")
    ui.pick("#ot-zl", "14")
    ui.idle()
    assert "#ot-zl" not in ledger.missing({}) and ui.page.locator("#ot-zl").input_value() == "14"


def test_a_failed_test_proves_nothing():
    run, one = Ledger([]), Ledger(["#a"])
    one.used, one.functions = {"#a"}, {"a.js:f": True}
    run.add(one, passed=False)
    assert run.missing({}) == {"#a"} and run.functions == {"a.js:f": False}
    run.add(one)
    assert run.missing({}) == set() and run.functions == {"a.js:f": True}


# ------------------------------------------------------------------ Fehlerwächter

@pytest.mark.parametrize("js,why", [
    ("console.error('schlimm')", "schlimm"), ("Promise.reject(new Error('still'))", "still"), ("fetch('/api/gibt-es-nicht', { method: 'POST' })", "403"),
    ("setTimeout(() => confirm('Wirklich?'))", "Wirklich"), ("fetch('https://example.org/').catch(() => {})", "example.org")])
def test_page_guard_notices(ui, counts, js, why):
    ui.page.evaluate(f"() => {{ {js}; }}")
    ui.idle()
    found = ui.finish()
    assert any(why in p for p in found), found
    ui._native.clear()
    ui.foreign.clear()


def test_expected_error_must_happen(ui, counts):
    ui.expect_error("kommt nie")
    assert ui.finish() == ["Erwarteter Fehler blieb aus: kommt nie"]
    ui._expected.clear()


def test_error_in_a_side_thread_is_noticed(quiet_threads):
    t = threading.Thread(target=lambda: 1 / 0)
    t.start()
    t.join()
    assert "ZeroDivisionError" in quiet_threads[0]
    quiet_threads.clear()


def test_buttons_out_of_reach_are_named(ui, counts):
    ui.page.evaluate("""() => document.body.insertAdjacentHTML('beforeend', '<button id="weg" style="position:fixed;left:-200px;top:10px">Weg</button>')""")
    assert "#weg" in ui.buttons_outside_view()


# ------------------------------------------------------------------ Auswertung

def test_gate_is_green_when_everything_was_used(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "WISHES", [])
    monkeypatch.setattr(gate, "EXEMPT", {})
    assert gate.problems(sample_run(tmp_path)) == [] and gate.main(str(tmp_path)) == 0


@pytest.mark.parametrize("report,why", [
    ({"skipped": 1}, "übersprungen"), ({"tests": 0}, "keine Tests"), ({"failed": 1}, "fehlgeschlagen"), ({"used": set()}, "nie bedient: #btn-quit"),
    ({"routes": set()}, "nie aufgerufen: /api/quit"), ({"functions": {"app.js:api": False}}, "nie gelaufen: app.js:api"), ({"functions": {}}, "nie gelaufen")])
def test_gate_is_red(tmp_path, report, why):
    assert any(why in p for p in gate.problems(sample_run(tmp_path, **report)))
    assert gate.main(str(tmp_path)) == 1


def test_gate_is_red_without_files(tmp_path):
    assert gate.main(str(tmp_path)) == 1


def test_gate_wants_reasons_and_proofs(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "WISHES", [("W1", "test_a.py::test_x"), ("W2", "test_gut.py::test_0")])
    monkeypatch.setattr(gate, "EXEMPT", {"#btn-quit": "weil", "/api/quit": "eine lange, aber überflüssige Begründung"})
    found = gate.problems(sample_run(tmp_path))
    assert "Wunsch ohne bestandenen Test: W1 (test_a.py::test_x)" in found and not any("W2" in p for p in found)
    assert "Ausnahme ohne Begründung: #btn-quit" in found and "überflüssige Ausnahme: /api/quit" in found


def test_gate_wants_coverage(tmp_path):
    sample_run(tmp_path)
    (tmp_path / "coverage.json").unlink()
    assert "Abdeckung gesamt: 0.0 % statt 80.0 %" in gate.problems(gate.load(tmp_path))


def test_a_wish_needs_every_variant():
    run = gate.Run(passed={"t.py::test_a[1]"}, failed=["t.py::test_a[2]"])
    assert not run.proves("t.py::test_a") and gate.Run(passed={"t.py::test_a[1]"}).proves("t.py::test_a")
    assert not gate.Run(passed={"t.py::test_ab"}).proves("t.py::test_a")


def test_no_fixed_waits():
    text = "".join(f.read_text("utf-8") for f in Path(__file__).parent.glob("*.py") if f.name != "test_harness.py")
    assert "time.sleep" not in text and "wait_for_timeout" not in text
