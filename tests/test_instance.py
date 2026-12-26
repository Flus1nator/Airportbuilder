"""Fester Port, dauerhafter Schlüssel, zweiter Start."""
import http.client
import http.server
import json
import os
import socket
import subprocess
import sys
import threading

import pytest

from airportbuilder import app, cli, instance, server, settings, update

ORIGINAL_PORT = instance.PORT


def consecutive(n):
    """Erster von n freien Ports hintereinander, nie im Bereich des echten Programms."""
    for first in range(20000 + os.getpid() % 5000, 28000, n):
        if all(instance.free(p) for p in range(first, first + n)):
            return first
    raise AssertionError("keine freien Ports")


@pytest.fixture(autouse=True)
def own_port(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(server, "detect_xplane_roots", lambda: [])
    monkeypatch.setattr(instance, "PORT", consecutive(instance.TRIES + 1))
    return instance.PORT


@pytest.fixture
def start():
    open_servers = []

    def go(port):
        srv, st, url = server.start_server(port)
        open_servers.append(srv)
        return srv, st, url

    yield go
    for srv in open_servers:
        srv.shutdown()
        srv.server_close()


def stop(srv):
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def busy():
    socks = []

    def take(*ports):
        for p in ports:
            s = socket.socket()
            instance.exclusive(s)
            s.bind(("127.0.0.1", p))
            s.listen(1)
            socks.append(s)

    yield take
    for s in socks:
        s.close()


@pytest.fixture
def web_server(own_port):
    """Fremder Webserver, der auf jede Anfrage mit self.answer antwortet."""
    class Handler(http.server.BaseHTTPRequestHandler):
        answer = b"{}"

        def log_message(self, *a):
            pass

        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.answer)

    srv = http.server.HTTPServer(("127.0.0.1", own_port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield Handler
    stop(srv)


def call(port, path, token="", host=None, method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        c.request(method, path, body=b"{}" if method == "POST" else None,
                  headers={"X-Token": token, **({"Host": host} if host else {})})
        r = c.getresponse()
        return r.status, r.headers, r.read()
    finally:
        c.close()


def test_standard_port():
    assert ORIGINAL_PORT == 28407


def test_same_address_on_every_start(own_port):
    urls = []
    for _ in range(3):
        srv, _, url = server.start_server(instance.claim({})[0])
        urls.append(url)
        stop(srv)
    assert len(set(urls)) == 1 and urls[0].startswith(f"http://127.0.0.1:{own_port}/?t=")


def test_port_is_free_again_after_use(own_port, start):
    srv, _, url = start(own_port)
    page = socket.create_connection(("127.0.0.1", own_port))       # eine Seite hält ihre Verbindung offen
    page.sendall(b"GET /api/ping HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    assert b"airportbuilder" in page.makefile("rb").read()
    stop(srv)
    assert instance.claim({}, wait=10) == (own_port, False)
    page.close()
    assert start(own_port)[2] == url


def test_restart_waits_for_the_old_program(own_port, monkeypatch):
    s = socket.socket()
    instance.exclusive(s)
    s.bind(("127.0.0.1", own_port))
    s.listen(1)
    waits = []
    monkeypatch.setattr(instance.time, "sleep", lambda t: (waits.append(t), len(waits) == 3 and s.close()))
    assert instance.claim({}, wait=10) == (own_port, False) and len(waits) == 3


def test_foreign_program_on_the_port(own_port, busy):
    busy(own_port)
    assert instance.claim({}) == (own_port + 1, True)


def test_all_ports_taken(own_port, busy):
    busy(*range(own_port, own_port + instance.TRIES))
    with pytest.raises(OSError, match="Kein freier Port"):
        instance.claim({})


def test_second_server_cannot_take_the_port(own_port, start):
    start(own_port)
    assert instance.running(own_port)["app"] == "airportbuilder"
    with pytest.raises(OSError):
        server.start_server(own_port)


@pytest.mark.parametrize("answer", [b"", b"[]", b"{}", b'{"app": "anderes"}', b"<html>\xff"])
def test_other_web_server_is_not_mistaken_for_us(own_port, web_server, answer):
    web_server.answer = answer
    assert instance.running(own_port) is None


def test_own_port_from_the_settings(own_port):
    assert instance.claim({"port": own_port + 5}) == (own_port + 5, False)


@pytest.mark.parametrize("port", [0, 80, 1023, 65536, -1, "abc", None, 30111.5, True])
def test_bad_port_falls_back_to_the_standard(own_port, port):
    assert instance.claim({"port": port}) == (own_port, False)


def test_last_port_has_no_followers():
    assert list(instance.ports({"port": 65535})) == [65535]


def test_ping_tells_nothing_private(own_port, start):
    _, st, _ = start(own_port)
    status, headers, body = call(own_port, "/api/ping")
    assert status == 200 and set(json.loads(body)) == {"app", "version", "boot"}
    assert "Access-Control-Allow-Origin" not in headers


@pytest.mark.parametrize("content", ["", "{", "[]", '{"token": ""}', '{"token": 5}', '{"token": "kurz"}',
                                     '{"token": "<script>xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"}'])
def test_broken_session_file_gets_a_new_key(content):
    p = instance.session_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    first = instance.token()
    assert instance.KEY.fullmatch(first) and instance.token() == first


@pytest.mark.skipif(sys.platform == "win32", reason="Dateirechte gibt es so nur unter Linux")
def test_only_the_user_can_read_the_key():
    instance.session_path().parent.mkdir(parents=True)
    leftover = instance.session_path().with_name("session.json.neu")
    leftover.write_text("")
    leftover.chmod(0o644)
    instance.token()
    assert instance.session_path().stat().st_mode & 0o777 == 0o600


def test_permanent_key_does_not_leak(own_port, start):
    _, st, _ = start(own_port)
    key = instance.token()
    assert st.token == key and key not in "\n".join(st.log_lines)
    assert call(own_port, "/api/state", key)[0] == 200
    assert call(own_port, "/api/state", "falsch")[0] == 403
    for host in ("fremde-seite.example", f"fremde-seite.example:{own_port}", "127.0.0.1.fremd.example", "localhost.fremd.example"):
        assert call(own_port, "/api/state", key, host)[0] == 403
        assert call(own_port, "/api/ping", host=host)[0] == 403
        assert call(own_port, "/api/settings", key, host, "POST")[0] == 403
    assert call(own_port, "/api/state", key, f"localhost:{own_port}")[0] == 200


# ------------------------------------------------------------------ Programmstart

@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(app.webbrowser, "open", urls.append)
    return urls


@pytest.fixture
def first(start, monkeypatch):
    """Erster Start wie run_app, nur ohne Fenster."""
    monkeypatch.setattr(app, "start_server", start)
    return app._start(0)


def test_second_start_opens_the_running_one(first, opened):
    assert app._start(0) is None and opened == [first[2]]


def test_second_start_ends_with_code_0(first, opened):
    assert cli.main([]) == 0 and opened == [first[2]]


def test_running_program_is_found_on_the_fallback_port(own_port, busy, start, opened, monkeypatch):
    monkeypatch.setattr(app, "start_server", start)
    busy(own_port)
    _, st, url = app._start(0)
    assert f":{own_port + 1}/" in url
    assert st.log_lines == [f"Port {own_port} ist von einem anderen Programm belegt. Für diesen Start gilt Port {own_port + 1}."]
    assert app._start(0) is None and opened == [url]


def test_program_of_another_user_is_left_alone(own_port, start, opened, monkeypatch):
    """Dessen Schlüssel kennen wir nicht, die Oberfläche käme mit 403."""
    start(own_port)
    monkeypatch.setattr(app, "start_server", start)
    assert f":{own_port + 1}/" in app._start(0)[2] and opened == []


def test_double_click_starts_only_one(own_port, start, opened, monkeypatch):
    """Zwei Starts im selben Augenblick: Der zweite wartet auf den ersten und öffnet dessen Oberfläche."""
    both, slow, results = threading.Barrier(2), threading.Event(), []

    def started(port):
        slow.wait(.5)                       # hier lag die Lücke zwischen „Port ist frei“ und „Port ist belegt“
        return start(port)

    def click():
        both.wait()
        results.append(app._start(0))

    monkeypatch.setattr(app, "start_server", started)
    clicks = [threading.Thread(target=click) for _ in range(2)]
    [c.start() for c in clicks]
    [c.join(30) for c in clicks]
    ran, = [r for r in results if r]
    assert len(results) == 2 and f":{own_port}/" in ran[2] and opened == [ran[2]]


def test_running_program_is_found_after_the_port_was_changed(own_port, first, opened):
    """Neuer Port gespeichert, aber noch nicht neu gestartet: Ein zweites Programm daneben gäbe zwei Schreiber."""
    settings.save_settings({**settings.load_settings(), "port": own_port + instance.TRIES})
    assert app._start(0) is None and opened == [first[2]]


def test_restart_does_not_end_at_the_old_program(own_port, first, opened, monkeypatch):
    old = first[0]
    monkeypatch.setattr(instance.time, "sleep", lambda t: stop(old))
    assert app._start(10)[2] == first[2] and opened == []


def test_update_starts_the_new_program_with_patience(tmp_path, monkeypatch):
    target, cmds = tmp_path / "app", []
    target.mkdir()
    (target / update.exe_name()).write_text("")
    monkeypatch.setattr(update, "app_dir", lambda: None)
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: cmds.append(cmd))
    update.finish_update(str(target), "0")
    assert cmds == [[str(target / update.exe_name()), "--restarted"]]
    waits = []
    monkeypatch.setattr(app, "run_app", lambda wait=0: waits.append(wait))
    assert cli.main(["--restarted"]) == 0 and cli.main([]) == 0 and waits == [10, 0]


# ------------------------------------------------------------------ Einstellung

def test_port_setting_is_checked():
    st = server.AppState()
    server.api_settings(st, {"port": 30111})
    assert settings.load_settings()["port"] == 30111
    for bad in (80, 65536, "30111", 1.5, True):
        with pytest.raises(ValueError, match="zwischen 1024 und 65535"):
            server.api_settings(st, {"port": bad})
    assert settings.load_settings()["port"] == 30111
    server.api_settings(st, {"port": None})
    assert instance.ports(settings.load_settings())[0] == instance.PORT


def test_page_may_open_many_connections_at_once(own_port):
    """Die Seite lädt rund 30 Dateien gleichzeitig. Bei kurzer Warteschlange wies Windows einige ab, dann fehlten Skripte."""
    srv = server.Server(("127.0.0.1", own_port), http.server.BaseHTTPRequestHandler)       # nimmt noch nichts an
    waiting = []
    try:
        for _ in range(60):
            waiting.append(socket.create_connection(("127.0.0.1", own_port), timeout=1))
    finally:
        for s in waiting:
            s.close()
        srv.server_close()
    assert len(waiting) == 60


# ------------------------------------------------------------------ Neustart

def test_restart_command_names_the_old_process(monkeypatch):
    assert instance.restart_command() == [sys.executable, "-m", "airportbuilder", "--after", str(os.getpid())]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert instance.restart_command() == [sys.executable, "--after", str(os.getpid())]


def test_after_waits_for_the_old_process_and_opens_no_tab(monkeypatch):
    steps = []
    monkeypatch.setattr(update, "wait_for_exit", lambda pid, timeout=60: steps.append(("wartet", pid)) or True)
    monkeypatch.setattr(app, "run_app", lambda wait=0, reopen=True: steps.append(("start", wait, reopen)))
    assert cli.main(["--after", "4711"]) == 0
    assert steps == [("wartet", 4711), ("start", 10, False)]


@pytest.mark.parametrize("reopen,moved,tabs", [(True, False, 1), (False, False, 0), (False, True, 1)])
def test_tab_is_opened_only_when_needed(own_port, busy, start, opened, monkeypatch, reopen, moved, tabs):
    """Nach einem Neustart lädt sich die offene Seite selbst neu, außer die Adresse hat sich geändert."""
    def started(port):
        srv, st, url = start(port)
        st.quit_event.set()
        return srv, st, url

    monkeypatch.setattr(app, "start_server", started)
    monkeypatch.setattr(app, "_window", lambda url, st: False)
    if moved:
        busy(own_port)
    app.run_app(wait=0.2, reopen=reopen)
    assert len(opened) == tabs


def test_restart_on_a_new_port_opens_the_new_address(own_port, start, opened, monkeypatch):
    """Port geändert und „Neu starten“: Die alte Seite wartet am alten Port, also muss eine neue aufgehen."""
    def started(port):
        srv, st, url = start(port)
        st.quit_event.set()
        return srv, st, url

    monkeypatch.setattr(app, "start_server", started)
    monkeypatch.setattr(app, "_window", lambda url, st: False)
    app.run_app(reopen=False)
    assert opened == []
    settings.save_settings({**settings.load_settings(), "port": own_port + 1})
    app.run_app(wait=.2, reopen=False)
    assert len(opened) == 1 and f":{own_port + 1}/" in opened[0]
    app.run_app(wait=.2, reopen=False)
    assert len(opened) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="Zombie-Prozesse gibt es nur unter Linux")
def test_ended_but_not_collected_process_counts_as_gone():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        assert update.wait_for_exit(p.pid, 10)
    finally:
        p.wait()


def test_refusal_arrives_even_with_a_body(own_port, start):
    """Bleibt der Inhalt der Anfrage ungelesen, bricht Windows die Verbindung ab, bevor die Seite die Antwort liest."""
    srv = start(0)[0]
    for path, code in (("/api/busy?t=falsch", b"403"), (f"/api/gibtesnicht?t={instance.token()}", b"404")):
        with socket.create_connection(srv.server_address, timeout=10) as s:
            s.sendall(f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n\r\n".encode())
            s.settimeout(.3)
            with pytest.raises(TimeoutError):
                s.recv(100)                         # erst den Inhalt lesen, dann ablehnen
            s.settimeout(10)
            s.sendall(b"{}")
            assert code in s.recv(100)


def test_starts_without_write_access_to_the_settings_folder(monkeypatch):
    """Dann gilt der Schlüssel nur für diesen Start, und der Doppelklick-Schutz entfällt."""
    file = instance.session_path().parent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"")                               # wo der Ordner hingehört, liegt eine Datei: Lesen und Schreiben scheitern
    assert instance.KEY.fullmatch(instance.token())
    instance.remember("start", 28407)
    assert instance.last_port() == 0
    with instance.starting():
        pass
