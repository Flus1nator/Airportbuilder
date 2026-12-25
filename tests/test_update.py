"""Programm-Update: herunterladen, entpacken, einspielen. Was auch schiefgeht: Das alte Programm bleibt startfähig."""
import builtins
import errno
import hashlib
import io
import json
import ssl
import sys
import tarfile
import urllib.error
import zipfile

import pytest

from airportbuilder import server, update

from .test_v06 import _program

URL = f"https://github.com/{update.REPO}/releases/download/v99.0.0/"
WIN = sys.platform == "win32"
NAME = "Airportbuilder-windows.zip" if WIN else "Airportbuilder-linux-x86_64.tar.gz"
pytestmark = pytest.mark.skipif(sys.platform not in ("win32", "linux"), reason="nur Windows/Linux")


def archive(exe: bool = True) -> bytes:
    """Release-Archiv wie vom Release-Workflow: ein Ordner „Airportbuilder“."""
    out = io.BytesIO()
    files = {f"Airportbuilder/{update.exe_name() if exe else 'liesmich'}": b"neu", "Airportbuilder/_internal/lib.txt": b"neu"}
    if WIN:
        with zipfile.ZipFile(out, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
    else:
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
    return out.getvalue()


class GitHub:
    """Antworten von GitHub. data: Inhalt des Downloads, fail: dieser Fehler statt einer Antwort."""

    def __init__(self) -> None:
        self.data, self.digest, self.fail, self.tag, self.body = archive(), "", {}, "v99.0.0", None

    def open(self, url: str, timeout: float = 20):
        what = "check" if url == update.API else "download"
        if isinstance(ex := self.fail.get(what), BaseException):
            raise ex
        if ex:
            return ex
        if what == "download":
            return io.BytesIO(self.data)
        digest = self.digest or "sha256:" + hashlib.sha256(self.data).hexdigest()
        asset = {"name": NAME, "size": len(self.data), "digest": digest, "browser_download_url": URL + NAME}
        return io.BytesIO(self.body or json.dumps({"tag_name": self.tag, "assets": [asset], "body": "Neu"}).encode())


@pytest.fixture
def github(tmp_path, monkeypatch):
    for name in ("LOCALAPPDATA", "APPDATA", "HOME"):
        monkeypatch.setenv(name, str(tmp_path / "heim"))
    gh = GitHub()
    monkeypatch.setattr(update, "_open", gh.open)
    return gh


@pytest.fixture
def app(tmp_path, monkeypatch, github):
    """Fertiges Programm in eigenem Ordner; started sammelt, was gestartet worden wäre."""
    folder = _program(tmp_path / "programm", "alt")
    monkeypatch.setattr(update, "app_dir", lambda: folder)
    github.started = []
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: github.started.append(cmd))
    return folder


def old_program_is_whole(app) -> None:
    for f in (update.exe_name(), "_internal/lib.txt"):
        assert (app / f).read_bytes() == b"alt"


def told(ex: BaseException) -> str:
    """Was in der Oberfläche steht."""
    return server.error_text(ex)


def failed_install(github, app) -> str:
    with pytest.raises(Exception) as ex:
        update.install(log=lambda m: None)
    old_program_is_whole(app)
    assert not github.started
    left = [p for p in update.work_dir().rglob("*") if p.is_file()] if update.work_dir().is_dir() else []
    assert not left, "Reste des abgebrochenen Downloads"
    return told(ex.value)


def test_install_downloads_unpacks_and_starts_the_new_program(github, app):
    seen, said = [], []
    assert update.install(lambda done, size: seen.append((done, size)), said.append) == {"version": "99.0.0"}
    new = update.work_dir() / "neu" / "Airportbuilder" / update.exe_name()
    assert new.read_bytes() == b"neu" and seen[-1] == (len(github.data), len(github.data))
    assert github.started == [[str(new), "--finish-update", str(app), str(update.os.getpid())]]
    assert not (update.work_dir() / NAME).exists() and said[-1] == "Airportbuilder startet gleich neu."
    old_program_is_whole(app)                               # ausgetauscht wird erst vom neuen Programm


def test_nothing_to_install(github, app, monkeypatch):
    github.tag = "v0.1.0"
    with pytest.raises(ValueError, match="neueste Version"):
        update.install()
    github.tag = "v99.0.0"
    monkeypatch.setattr(update, "app_dir", lambda: None)
    with pytest.raises(ValueError, match="nur im fertigen Programm"):
        update.install()
    monkeypatch.setattr(update, "app_dir", lambda: app)
    monkeypatch.setattr(update, "writable", lambda d: False)
    with pytest.raises(ValueError, match="Keine Schreibrechte"):
        update.install()
    assert not github.started


def test_wrong_checksum(github, app):
    github.digest = "sha256:" + "0" * 64
    assert "Prüfsumme" in failed_install(github, app)


def test_no_checksum(github, app):
    github.digest = "md5:x"
    assert "keine Prüfsumme" in failed_install(github, app)


def test_download_far_too_large(github, app, monkeypatch):
    monkeypatch.setattr(update, "MAX_BYTES", 10)
    assert "unerwartet groß" in failed_install(github, app)


class Breaks(io.BytesIO):
    """Die Verbindung reißt nach dem ersten Stück ab."""

    def read(self, *a):
        if self.tell():
            raise ConnectionResetError(errno.ECONNRESET, "Connection reset by peer")
        return super().read(5)


@pytest.mark.parametrize("fail,said", [
    (urllib.error.URLError("x"), "Der Download ist abgebrochen: GitHub ist nicht erreichbar."),
    (urllib.error.HTTPError(URL, 500, "Internal Server Error", None, None), "Der Download ist abgebrochen: GitHub antwortet mit Fehler 500."),
    (Breaks(b"0123456789"), "Der Download ist abgebrochen: GitHub ist nicht erreichbar.")])
def test_download_breaks_off(github, app, fail, said):
    github.fail["download"] = fail
    assert failed_install(github, app) == said


def test_disk_full_while_downloading(github, app, monkeypatch):
    real = builtins.open

    class Full:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def write(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(update, "open", lambda p, mode="r", *a, **k: Full(real(p, mode, *a, **k)), raising=False)
    assert failed_install(github, app) == "Auf dem Laufwerk ist kein Platz mehr."


def test_disk_full_while_unpacking(github, app, monkeypatch):
    def full(self, target, *a, **k):
        (update.work_dir() / "neu" / "halb").write_bytes(b"x")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(zipfile.ZipFile if WIN else tarfile.TarFile, "extractall", full)
    assert failed_install(github, app) == "Auf dem Laufwerk ist kein Platz mehr."


@pytest.mark.parametrize("data", [b"<html>Wartung</html>", None], ids=["kein Archiv", "abgeschnitten"])
def test_broken_archive(github, app, data):
    github.data = data or github.data[:len(github.data) // 2]
    assert failed_install(github, app) == "Das heruntergeladene Archiv ist beschädigt. Bitte noch einmal versuchen."


def test_archive_without_program(github, app):
    github.data = archive(exe=False)
    assert failed_install(github, app) == "Im Download fehlt das Programm."


@pytest.mark.parametrize("fail,said", [
    (urllib.error.HTTPError(update.API, 403, "rate limit", None, None), "HTTP-Status 403"),
    (urllib.error.URLError("x"), "Keine Internetverbindung"),
    (urllib.error.URLError(ssl.SSLCertVerificationError("x")), "Zertifikat")])
def test_check_explains_failures(github, fail, said):
    github.fail["check"] = fail
    with pytest.raises(ValueError, match=said):
        update.check()


def test_check_with_unreadable_answer(github):
    github.body = b"<html>"
    with pytest.raises(ValueError, match="unverständliche Antwort"):
        update.check()


def test_finish_update_replaces_and_starts(tmp_path, monkeypatch, github):
    target, new = _program(tmp_path / "ziel", "alt"), _program(tmp_path / "neu", "neu")
    started = []
    monkeypatch.setattr(update, "app_dir", lambda: new)
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: started.append(cmd))
    monkeypatch.setattr(update, "wait_for_exit", lambda pid: True)
    assert update.finish_update(str(target), "1") == 0
    assert (target / update.exe_name()).read_bytes() == b"neu" and started == [[str(target / update.exe_name()), "--restarted"]]
    assert update.leftovers().startswith("Version ") and not update.work_dir().exists() and update.leftovers() is None


@pytest.mark.parametrize("why", ["läuft noch", "Platte voll", "falscher Ordner"])
def test_finish_update_that_fails_starts_the_old_program(tmp_path, monkeypatch, github, why):
    target, new = _program(tmp_path / "ziel", "alt"), _program(tmp_path / "neu", "neu")
    started = []
    monkeypatch.setattr(update, "app_dir", lambda: None if why == "falscher Ordner" else new)
    monkeypatch.setattr(update, "_spawn", lambda cmd, cwd: started.append(cmd))
    monkeypatch.setattr(update, "wait_for_exit", lambda pid: why != "läuft noch")

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    if why == "Platte voll":
        monkeypatch.setattr(update.shutil, "copy2", full)
    assert update.finish_update(str(target), "1") == 1
    old_program_is_whole(target)
    assert not (target / "_alt").exists() and started == [[str(target / update.exe_name()), "--restarted"]]
    assert update.leftovers().startswith("FEHLER: ")


def test_clean_env_drops_the_paths_of_the_running_program(monkeypatch):
    monkeypatch.setenv("_PYI_X", "1")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib/eigen")
    env = update._clean_env()
    assert "_PYI_X" not in env and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    if sys.platform == "linux":
        assert env["LD_LIBRARY_PATH"] == "/usr/lib/eigen"


def test_spawn_starts_a_detached_process(tmp_path):
    import time
    mark = tmp_path / "da"
    update._spawn([sys.executable, "-c", f"open({str(mark)!r}, 'w').close()"], tmp_path)
    end = time.monotonic() + 30
    while not mark.exists() and time.monotonic() < end:
        time.sleep(.05)
    assert mark.exists()
