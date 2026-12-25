"""Update vom echten 0.13.0 auf das gerade gebaute Programm (läuft im Release-Workflow).

    python -m tests.check_update dist/Airportbuilder/Airportbuilder.exe [Paket von 0.13.0]

Der Quellcode von 0.13.0 legt einen Stand an: Projekt, Bibliothek, Backup-Ordner, eine importierte und eine nur erzeugte
Änderung. Danach ersetzt das neue Programm das veröffentlichte Paket wie im Betrieb und muss alles wiederfinden.
Eine Kopie des neuen Programms mit niedrigerer Versionsnummer reicht nicht: Sie kennt die neuen Datenformate schon."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from airportbuilder import __version__, instance, update

from . import check_dsftool
from .check_program import real_tools
from .dsf_fixture import make_xplane

OLD = "0.13.0"
SITE = "https://github.com/Flus1nator/Airportbuilder"
INI = "I\n1000 Version\nSCENERY\n\nSCENERY_PACK Custom Scenery/WED/\n"

# Läuft im Ordner des alten Quellcodes, benutzt also nur dessen Module
DRIVER = '''
import json, sys, time, urllib.request
from airportbuilder import __version__
from airportbuilder.server import start_server
assert __version__ == "0.13.0", __version__
srv, st, url = start_server()
def call(path, body):
    r = urllib.request.Request(url.split("/?")[0] + path, json.dumps(body).encode(), {"X-Token": st.token})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=300) as a:
        return json.loads(a.read())
project = json.loads(sys.argv[1])
call("/api/save", {"project": project})
item = call("/api/library_add", {"project": project, "target": {"building": project["buildings"][0]["id"]}, "name": "Halle aus 0.13.0"})["item"]
done = call("/api/build", {"project": project})["change"]
call("/api/changes/import", {"id": done["id"], "groups": ["airport"]})
while not (s := call("/api/changes/status", {}))["finished"]:
    time.sleep(.1)
assert not s["error"], s
ready = call("/api/landmarks_build", {"ids": ["gasometer_oberhausen"]})["change"]
srv.shutdown()
print("ERGEBNIS" + json.dumps({"active": done["id"], "ready": ready, "item": item["id"]}))
'''


def files(root: Path) -> dict[str, str]:
    """Alle Dateien mit Prüfsumme, ohne die Sicherungen der scenery_packs.ini, die das Programm absichtlich anlegt."""
    return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest() for f in root.rglob("*")
            if f.is_file() and not (f.name.startswith("scenery_packs.airportbuilder_") and f.suffix == ".bak")}


def main() -> None:
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        root, back = make_xplane(tmp), tmp / "Backup"
        real_tools(root)
        (root / "Custom Scenery" / "scenery_packs.ini").write_text(INI, encoding="utf-8", newline="\n")
        scratch = tmp / "dsf"
        scratch.mkdir()
        back.mkdir()
        env = {**os.environ, "HOME": str(tmp / "home"), "PYTHONUTF8": "1", "BROWSER": "/bin/true",
               "APPDATA": str(tmp / "roaming"), "LOCALAPPDATA": str(tmp / "local")}
        config = tmp / "roaming" / "Airportbuilder"
        config.mkdir(parents=True)
        (config / "settings.json").write_text(json.dumps({"xplane_root": str(root), "backup_dir": str(back), "margin_m": 555}), encoding="utf-8")
        before = files(root)

        # 1. Stand von 0.13.0 mit dessen eigenem Quellcode anlegen
        with zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f"{SITE}/archive/refs/tags/v{OLD}.zip", timeout=120).read())) as z:
            z.extractall(tmp / "quelle")
        source = next((tmp / "quelle").iterdir())
        rings = {n: check_dsftool._ring(at) for n, at in check_dsftool.NEW.items()}
        project = {"icao": "EDXX", "base": {"kind": "default", "choices": {}}, "buildings": [
            {"id": n, "name": n, "ring": r, "category": "commercial", "height_m": 6, "source": "manual"} for n, r in rings.items()]}
        r = subprocess.run([sys.executable, "-c", DRIVER, json.dumps(project)], cwd=source, env=env, capture_output=True, text=True,
                           encoding="utf-8", timeout=300)
        assert "ERGEBNIS" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]
        old = json.loads(r.stdout.rsplit("ERGEBNIS", 1)[1])
        assert files(root) != before, "0.13.0 hat nichts importiert"

        # 2. Veröffentlichtes Paket starten und wie im Betrieb durch das neue Programm ersetzen
        if len(sys.argv) > 2:
            package = Path(sys.argv[2]).resolve()
        else:
            name = f"Airportbuilder-{OLD}-" + ("windows.zip" if sys.platform == "win32" else "linux-x86_64.tar.gz")
            package = tmp / name
            with urllib.request.urlopen(f"{SITE}/releases/download/v{OLD}/{name}", timeout=600) as src, open(package, "wb") as f:
                shutil.copyfileobj(src, f)
        app = tmp / "Programme" / "Airportbuilder"
        app.parent.mkdir()
        shutil.move(update.unpack(package, tmp / "alt"), app)
        (app / "tools").mkdir(exist_ok=True)
        (app / "tools" / "eigene.txt").write_text("bleibt")
        assert not instance.running(instance.PORT), f"Port {instance.PORT} ist belegt"
        running = subprocess.Popen([str(app / exe.name)], env=env)
        try:
            time.sleep(8)
            assert running.poll() is None, "0.13.0 startet nicht"
            new = tmp / "neu" / "Airportbuilder"
            shutil.copytree(exe.parent, new, symlinks=True)
            swap = subprocess.Popen([str(new / exe.name), "--finish-update", str(app), str(running.pid)], env=env)
        finally:
            running.kill()
            running.wait()
        assert swap.wait(180) == 0, "Update fehlgeschlagen"

        # 3. Das neue Programm antwortet auf dem festen Port und kennt alles
        end = time.monotonic() + 120
        while instance.running(instance.PORT) is None:
            assert time.monotonic() < end, "Nach dem Update antwortet das Programm nicht auf dem festen Port"
            time.sleep(.2)
        token = json.loads((config / "session.json").read_text(encoding="utf-8"))["token"]

        def call(path: str, body: dict | None):
            req = urllib.request.Request(f"http://127.0.0.1:{instance.PORT}{path}", None if body is None else json.dumps(body).encode(),
                                         {"X-Token": token})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=300) as a:
                return json.loads(a.read())

        def finish() -> None:
            while not (s := call("/api/changes/status", {}))["finished"]:
                time.sleep(.1)
            assert not s["error"], s

        try:
            state = call("/api/state", None)
            assert not call("/api/tools_check", {})["missing"]              # wie die Oberfläche beim Öffnen
            assert state["version"] == __version__, state["version"]
            assert state["settings"]["margin_m"] == 555 and state["settings"]["backup_dir"] == str(back), "Einstellungen verloren"
            assert (app / "tools" / "eigene.txt").read_text() == "bleibt"
            opened = call("/api/open", {"icao": "EDXX"})["project"]
            assert {b["id"]: b["ring"] for b in opened["buildings"]} == rings, "Projekt verändert"
            assert old["item"] in json.dumps(call("/api/library", {})), "Bibliothek verloren"
            groups = {c["id"]: {g["key"]: g["state"] for g in c["groups"]} for c in call("/api/changes", {})["changes"]}
            assert groups.get(old["active"]) == {"airport": "importiert"} and list(groups.get(old["ready"], {})) == ["landmarks"], groups

            # Was unter 0.13.0 erzeugt wurde, lässt sich jetzt importieren, und beides restlos zurücknehmen
            call("/api/changes/import", {"id": old["ready"], "groups": ["landmarks"]})
            finish()
            for ident, group, mode in ((old["ready"], "landmarks", "delete"), (old["active"], "airport", "backup")):
                call("/api/changes/undo", {"id": ident, "groups": [group], "mode": mode})
                finish()
            after = files(root)
            assert after == before, sorted(k for k in {*after, *before} if after.get(k) != before.get(k))[:20]
        finally:
            call("/api/quit", {"force": True})
            end = time.monotonic() + 60
            while not instance.free(instance.PORT) and time.monotonic() < end:
                time.sleep(.2)
        print(f"Update von {OLD} auf {__version__}: Einstellungen, Projekt, Bibliothek und Änderungen da, alles zurückgenommen")


if __name__ == "__main__":
    main()
