"""Das echte Programm als eigener Prozess (python -m airportbuilder), ohne Fenster: mehrmals starten und beenden."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from airportbuilder import instance

ROOT = Path(__file__).resolve().parents[1]
# Läuft in jedem Python-Prozess mit diesem PYTHONPATH: merkt Prozessnummer und geöffnete Browser-Adressen
SITE = """import os, webbrowser
def note(name, text):
    with open(os.path.join(os.environ["AB_TEST_NOTES"], name), "a", encoding="utf-8") as f:
        f.write(f"{text}\\n")
def _open(url, *a, **k):
    note("browser", url)
    return True
webbrowser.open = _open
note("pids", os.getpid())
"""


def lines(path):
    return path.read_text(encoding="utf-8").split() if path.is_file() else []


def until(check, what, seconds=30):
    end = time.monotonic() + seconds
    while not (found := check()):
        assert time.monotonic() < end, what
        time.sleep(.1)
    return found


def free_port():
    for port in range(30000 + os.getpid() % 2000, 45000):
        if instance.free(port):
            return port
    raise AssertionError("kein freier Port")


def test_program_keeps_its_address_over_three_starts(tmp_path):
    notes, extra, port = tmp_path / "notizen", tmp_path / "zusatz", free_port()
    notes.mkdir()
    extra.mkdir()
    (extra / "sitecustomize.py").write_text(SITE, encoding="utf-8")
    (extra / "webview.py").write_text("raise ImportError('im Test ohne Fenster')\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(extra), str(ROOT)]), "AB_TEST_NOTES": str(notes)}
    for name, sub in (("HOME", "heim"), ("USERPROFILE", "heim"), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        env[name] = str(tmp_path / sub)
    cfgs = [tmp_path / "roaming" / "Airportbuilder", tmp_path / "heim" / ".config" / "Airportbuilder"]
    if sys.platform != "win32":
        del env["APPDATA"]
    for cfg in cfgs:
        cfg.mkdir(parents=True)
        (cfg / "settings.json").write_text(json.dumps({"port": port, "check_updates": False}), encoding="utf-8")

    def key():
        f = next((c / "session.json" for c in cfgs if (c / "session.json").is_file()), None)
        return json.loads(f.read_text(encoding="utf-8"))["token"] if f else None

    def post(path, token):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"{}", headers={"X-Token": token}, method="POST")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
            return json.loads(r.read())

    boots, keys, p = [], [], None
    try:
        for n in range(3):
            p = subprocess.Popen([sys.executable, "-m", "airportbuilder"], cwd=ROOT, env=env)
            boots.append(until(lambda: (a := instance.running(port)) and a["boot"] not in boots and a["boot"], f"Start {n + 1} antwortet nicht"))
            keys.append(until(key, "kein Schlüssel"))
            assert post("/api/quit", keys[-1]) == {"quit": True}
            assert p.wait(30) == 0, "Das Programm beendet sich nicht"
    finally:
        if p is not None and p.poll() is None:
            p.kill()
            p.wait()
    assert len(set(boots)) == 3 and len(set(keys)) == 1
    assert lines(notes / "browser") == [f"http://127.0.0.1:{port}/?t={keys[0]}"] * 3
    with socket.socket() as s:
        instance.exclusive(s)
        s.bind(("127.0.0.1", port))
