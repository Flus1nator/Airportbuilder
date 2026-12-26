"""Prüft das fertig gebaute Programm vor der Veröffentlichung (läuft im Release-Workflow).

    python -m tests.check_program dist/Airportbuilder/Airportbuilder.exe [--window]

Baut einen kleinen X-Plane-Ordner mit Laminars echten Werkzeugen und einem Modell ohne Ausdehnung
(Ursache des Fehlers „HTTP 400“ in 0.6.0) und arbeitet mit einer Kopie des Programms.
--window startet zusätzlich die normale Oberfläche: Sie muss die Werkzeuge beim Öffnen selbst kopieren."""
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from airportbuilder import instance, tools
from airportbuilder.dsf import tile_relpath
from airportbuilder.ortho_plan import DDS_ALPHA, DDS_OPAQUE
from airportbuilder.ortho_sources import SOURCES

from . import check_dsftool, check_window
from .dsf_fixture import make_xplane
from .e2e.world import _terrain
from .tile_server import TileServer


def real_tools(root: Path) -> Path:
    """Laminars echte Werkzeuge dorthin legen, wo WED sie mitbringt."""
    url, digest = tools.DOWNLOADS[sys.platform]
    data = urllib.request.urlopen(url, timeout=120).read()
    assert hashlib.sha256(data).hexdigest() == digest, "XPTools: Prüfsumme"
    source = root / "Custom Scenery" / "WED" / "tools"
    source.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for t in tools.TOOLS:
            (source / tools.file_name(t)).write_bytes(z.read(f"tools/{tools.file_name(t)}"))
            (source / tools.file_name(t)).chmod(0o755)
    return source


def check_orthos(call, log, root: Path, tool: Path, tmp: Path) -> None:
    """Eine Ortho-Kachel über die Rechenprozesse der fertigen exe, Bilder vom eigenen Rechner. call(Adresse, Daten), log() -> Zeilen."""
    tile = (50, 8)
    check_dsftool.write(tool, _terrain(*tile).replace("-32768.0", "100.0"), root / "Global Scenery/X-Plane 12 Global Scenery" / tile_relpath(tile), tmp)
    server = TileServer()
    try:
        entry = {"key": "UEBUNG", "title": "Übung", "url": f"{server.url}/UEBUNG/{{z}}/{{x}}/{{y}}.jpg"}
        call("/api/providers", {"file": json.dumps({"airportbuilder_anbieter": 1, "anbieter": [entry]})})
        call("/api/settings", {"ortho_sources": {**{s.key: False for s in SOURCES}, "UEBUNG": True}})
        call("/api/tiles/ahead", {"on": False})
        plan = call("/api/tiles/plan", {"tiles": [{"tile": "+50+008", "zl": 15, "all": True}]})
        assert plan["total"]["textures"] > 1, plan["tiles"]
        call("/api/route/build", {"version": plan["version"]})
        end = time.monotonic() + 300
        while not (job := call("/api/route/status", {}))["finished"]:
            assert time.monotonic() < end, job
            time.sleep(.5)
        assert not job["error"] and not job["result"]["warnings"], (job, log())
        assert not any("Rechenprozess" in line for line in log()), log()       # sonst rechnete das Programm selbst
        change = next(c for c in call("/api/changes", {})["changes"] if c["id"] == job["result"]["change"])
        made = [f.stat().st_size for f in Path(change["folder"]).rglob("*.dds")]
        assert len(made) == plan["total"]["textures"] and set(made) <= {DDS_OPAQUE, DDS_ALPHA}, made
        assert len(list(Path(change["folder"]).rglob("*.dsf"))) == 1
        print(f"Orthos: {len(made)} Texturen über eigene Rechenprozesse, {server.requests} Abrufe über {server.connections} Verbindungen")
    finally:
        server.close()


def main() -> None:
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        root = make_xplane(tmp)
        (root / "Resources/default scenery/airport/objects/truck.obj").write_text("A\n800\nOBJ\n")
        source = real_tools(root)

        env = {**os.environ, "APPDATA": str(tmp / "roaming"), "HOME": str(tmp / "home")}
        for cfg in (tmp / "roaming", tmp / "home" / ".config"):
            if sys.platform != "win32":
                env.pop("APPDATA", None)
            (cfg / "Airportbuilder").mkdir(parents=True)
            (cfg / "Airportbuilder" / "settings.json").write_text(json.dumps({"xplane_root": str(root)}), encoding="utf-8")

        quiet = {} if sys.platform == "win32" else {"BROWSER": "/bin/true"}

        def copied(app: Path) -> bool:
            return all((app / "tools" / tools.file_name(t)).is_file()
                       and (app / "tools" / tools.file_name(t)).read_bytes() == (source / tools.file_name(t)).read_bytes()
                       for t in tools.TOOLS)

        app = tmp / "programm 1"
        shutil.copytree(exe.parent, app, symlinks=True)
        report = tmp / "bericht.json"
        code = subprocess.run([str(app / exe.name), "--self-check", "EDXX", str(report)], env=env, timeout=300).returncode
        print(report.read_text(encoding="utf-8").encode("ascii", "backslashreplace").decode())
        r = json.loads(report.read_text(encoding="utf-8"))
        assert code == 0 and not r["errors"], "Selbsttest fehlgeschlagen"
        assert r["buildings"] == 3 and r["models"] >= 3 and r["meshes"] >= 2, "3D-Szene unvollständig"
        assert r["photo_faces"] >= 5, "Gebäude aus Fotos unvollständig"
        assert r["auto_share"] > .3, "Erzeugung aus Fotos läuft nicht"
        assert not r["tools"]["missing"] and copied(app), "Werkzeuge nicht kopiert"

        # Update-Suche und Werkzeug-Download über HTTPS (0.7.0 fand auf manchen Systemen keine Zertifikate)
        app = tmp / "programm 3"
        shutil.copytree(exe.parent, app, symlinks=True)
        report = tmp / "netz.json"
        code = subprocess.run([str(app / exe.name), "--net-check", str(report)], env=env, timeout=300).returncode
        print(report.read_text(encoding="utf-8").encode("ascii", "backslashreplace").decode())
        assert code == 0 and all((app / "tools" / tools.file_name(t)).is_file() for t in tools.TOOLS), "Netzwerktest"
        assert list(app.glob("_internal/certifi/cacert.pem")), "Zertifikate fehlen im Programm"

        if sys.platform.startswith("linux"):            # der Browser darf keine mitgelieferten Bibliotheken laden
            seen, browser = tmp / "browser.txt", tmp / "browser"
            browser.write_text(f'#!/bin/sh\necho "url=$1 lib=$LD_LIBRARY_PATH" > "{seen}.neu"\nmv "{seen}.neu" "{seen}"\n')
            browser.chmod(0o755)
            p = subprocess.Popen([str(app / exe.name)], env={**env, "BROWSER": str(browser), "LD_LIBRARY_PATH": "/eigene"})
            try:
                end = time.monotonic() + 60
                while not seen.is_file():
                    assert p.poll() is None and time.monotonic() < end, "Browser nicht geöffnet"
                    time.sleep(.2)
            finally:
                p.kill()
                p.wait()
            text = seen.read_text()
            assert "url=http://127.0.0.1:" in text and text.strip().endswith("lib=/eigene"), text
            print("Browser: startet mit den Bibliotheken des Systems")

        # Zweimal nacheinander gestartet: gleiche Adresse. Ein zweites Programm daneben endet sofort.
        app, keys = tmp / "programm 1", []
        for _ in range(2):
            p = subprocess.Popen([str(app / exe.name)], env={**env, **quiet})
            try:
                end = time.monotonic() + 90
                while instance.running(instance.PORT) is None:
                    assert p.poll() is None and time.monotonic() < end, "Programm antwortet nicht auf dem festen Port"
                    time.sleep(.2)
                assert subprocess.run([str(app / exe.name)], env={**env, **quiet}, timeout=90).returncode == 0, "Zweiter Start"
                assert instance.running(instance.PORT) and p.poll() is None, "Das erste Programm läuft nicht weiter"
            finally:
                p.kill()
                p.wait()
            keys += [json.loads(f.read_text(encoding="utf-8"))["token"] for f in tmp.glob("*/**/Airportbuilder/session.json")]
        assert len(keys) == 2 and keys[0] == keys[1], "Adresse hat sich geändert"
        print(f"Adresse: zweimal Port {instance.PORT} mit demselben Schlüssel")

        # „Neu starten“, dreimal mit offener Verbindung: gleiche Adresse, neues Programm, das alte ist beendet
        def ping() -> str | None:
            return (instance.running(instance.PORT) or {}).get("boot")

        def post(path: str, body: dict | None = None) -> dict:
            token = next(json.loads(f.read_text(encoding="utf-8"))["token"] for f in tmp.glob("*/**/Airportbuilder/session.json"))
            req = urllib.request.Request(f"http://127.0.0.1:{instance.PORT}{path}", data=json.dumps(body or {"force": True}).encode(), headers={"X-Token": token}, method="POST")
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10 if body is None else 300) as r:
                return json.loads(r.read())

        def log() -> list[str]:
            token = next(json.loads(f.read_text(encoding="utf-8"))["token"] for f in tmp.glob("*/**/Airportbuilder/session.json"))
            req = urllib.request.Request(f"http://127.0.0.1:{instance.PORT}/api/log", headers={"X-Token": token})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
                return json.loads(r.read())["lines"]

        def until(check, what: str):
            end = time.monotonic() + 90
            while not (found := check()):
                assert time.monotonic() < end, what
                time.sleep(.2)
            return found

        p = subprocess.Popen([str(app / exe.name)], env={**env, **quiet})
        try:
            boots = [until(ping, "Programm antwortet nicht")]
            for n in range(3):
                page = socket.create_connection(("127.0.0.1", instance.PORT))
                page.sendall(f"GET /api/ping HTTP/1.1\r\nHost: 127.0.0.1:{instance.PORT}\r\n\r\n".encode())
                assert post("/api/restart") == {"restart": True}
                boots.append(until(lambda: (b := ping()) not in (None, *boots) and b, f"Neustart {n + 1} kam nicht zurück"))
                page.close()
                if n == 0:                                  # weitere Prozesse kennen wir nicht: Sie haben den Port freigegeben
                    assert p.wait(60) == 0, "Das alte Programm läuft noch"
            xp_tool, scratch = source / tools.file_name("DSFTool"), tmp / "dsf"
            scratch.mkdir()
            check_dsftool.prepare(root, xp_tool, scratch)
            check_dsftool.check(post, root, xp_tool, scratch)
            check_orthos(post, log, root, xp_tool, scratch)
            post("/api/quit")
            until(lambda: instance.free(instance.PORT), "Programm beendet sich nicht")
        finally:
            if instance.running(instance.PORT):         # nach einem Fehler läuft sonst das neu gestartete weiter
                post("/api/quit")
            p.poll() is None and p.kill()
        print(f"Neustart: dreimal auf Port {instance.PORT}")

        if "--window" in sys.argv:
            app = tmp / "programm 2"
            shutil.copytree(exe.parent, app, symlinks=True)
            p = subprocess.Popen([str(app / exe.name)], env={**env, **check_window.ENV})
            try:
                end = time.monotonic() + 90
                while not copied(app):
                    assert p.poll() is None, "Programm hat sich beendet"
                    assert time.monotonic() < end, "Oberfläche hat die Werkzeuge nicht kopiert"
                    time.sleep(1)
                post("/api/save", {"project": check_window.project()})
                check_window.check()
            finally:
                p.kill()
                p.wait()
            print("Fenster: Werkzeuge beim Start kopiert")
    print("OK")


if __name__ == "__main__":
    main()
