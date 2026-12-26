"""Programm-Update: neue Version auf GitHub erkennen, herunterladen und einspielen.

Ablauf beim Einspielen (nur im fertigen Programm für Windows/Linux):
1. ZIP bzw. tar.gz des Releases laden, Prüfsumme vergleichen, neben den Projekten entpacken.
2. Das *neue* Programm mit --finish-update starten und das laufende beenden.
3. Das neue Programm wartet auf das Ende des alten, tauscht dessen Dateien aus und startet es neu.
Der Ordner "tools" (DSFTool) und fremde Dateien im Programmordner bleiben erhalten."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import Callable

from . import __version__
from .net import reason, urlopen

REPO = "Flus1nator/Airportbuilder"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
UA = f"Airportbuilder/{__version__}"
MAX_BYTES = 500_000_000


def version_tuple(v: str) -> tuple[int, ...]:
    m = re.match(r"v?(\d+(?:\.\d+)*)", v.strip())
    parts = [int(x) for x in m.group(1).split(".")] if m else [0]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def app_dir() -> Path | None:
    """Programmordner der fertigen Ausgabe, None beim Start aus dem Quellcode."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def exe_name() -> str:
    return "Airportbuilder.exe" if sys.platform == "win32" else "Airportbuilder"


def work_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    return Path(base) / "Airportbuilder" / "update"


def _open(url: str, timeout: float = 20):
    return urlopen(urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json, application/octet-stream"}),
        timeout=timeout)


def _asset(release: dict) -> dict | None:
    want = "-windows.zip" if sys.platform == "win32" else "-linux-x86_64.tar.gz" if sys.platform == "linux" else None
    return next((a for a in release.get("assets") or [] if want and a.get("name", "").endswith(want)), None)


class HttpStatusError(urllib.error.HTTPError, ValueError):
    """HTTP-Fehler mit deutschem Text. Bleibt ein HTTPError (selfcheck wertet den Status aus)."""

    def __str__(self) -> str:
        return f"GitHub hat mit dem HTTP-Status {self.code} geantwortet. Bitte später noch einmal versuchen."


def check(url: str = API) -> dict:
    """Neueste veröffentlichte Version abfragen und mit der eigenen vergleichen."""
    try:
        with _open(url) as r:
            data = r.read()
    except urllib.error.HTTPError as ex:
        raise HttpStatusError(ex.url, ex.code, ex.msg, ex.hdrs, ex.fp) from ex
    except (OSError, http.client.HTTPException) as ex:      # URLError und Zeitüberschreitung sind OSError
        if isinstance(getattr(ex, "reason", ex), ssl.SSLCertVerificationError):
            raise ValueError("Sichere Verbindung zu GitHub nicht möglich: Das Zertifikat wurde abgelehnt. "
                             "Bitte Datum, Uhrzeit und Virenscanner prüfen.") from ex
        raise ValueError("Keine Internetverbindung. GitHub ist nicht erreichbar.") from ex
    try:
        rel = json.loads(data.decode("utf-8"))
    except ValueError as ex:
        raise ValueError("GitHub hat eine unverständliche Antwort geschickt. Bitte später noch einmal versuchen.") from ex
    latest = str(rel.get("tag_name") or "").lstrip("v")
    asset = _asset(rel)
    newer = version_tuple(latest) > version_tuple(__version__)
    return {"current": __version__, "latest": latest, "newer": newer, "notes": rel.get("body") or "",
            "page": rel.get("html_url") or f"https://github.com/{REPO}/releases",
            "date": (rel.get("published_at") or "")[:10],
            # Aus dem Quellcode oder ohne passenden Download nur auf die Seite verweisen
            "can_install": bool(newer and asset and app_dir()),
            "asset": {k: asset.get(k) for k in ("name", "size", "digest", "browser_download_url")} if asset else None}


def download(asset: dict, target: Path, progress: Callable[[int, int], None] = lambda a, b: None) -> Path:
    url, size = asset["browser_download_url"], int(asset.get("size") or 0)
    if not url.startswith(f"https://github.com/{REPO}/releases/download/"):
        raise ValueError("Unerwartete Download-Adresse.")
    digest = str(asset.get("digest") or "")
    if not digest.startswith("sha256:"):
        raise ValueError("GitHub liefert keine Prüfsumme zu diesem Download.")
    target.mkdir(parents=True, exist_ok=True)
    out = target / Path(asset["name"]).name
    h, done = hashlib.sha256(), 0

    def fetch(step):
        """Fehler des Netzes auf Deutsch. Fehler der Festplatte gehen unverändert weiter."""
        try:
            return step()
        except (OSError, http.client.HTTPException) as ex:
            raise ValueError(f"Der Download ist abgebrochen: GitHub {reason(ex)}") from ex

    try:
        with fetch(lambda: _open(url, 60)) as r, open(out, "wb") as f:
            while chunk := fetch(lambda: r.read(1 << 18)):
                done += len(chunk)
                if done > MAX_BYTES:
                    raise ValueError("Der Download ist unerwartet groß.")
                h.update(chunk)
                f.write(chunk)
                progress(done, size)
        if h.hexdigest() != digest[len("sha256:"):].lower():
            raise ValueError("Der Download ist beschädigt (Prüfsumme stimmt nicht). Bitte noch einmal versuchen.")
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    return out


def unpack(archive: Path, target: Path) -> Path:
    """Entpacken und den Programmordner darin liefern."""
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z:
                z.extractall(target)
        else:
            with tarfile.open(archive) as t:
                t.extractall(target, filter="data")
    except (zipfile.BadZipFile, tarfile.TarError, gzip.BadGzipFile, zlib.error, EOFError) as ex:
        raise ValueError("Das heruntergeladene Archiv ist beschädigt. Bitte noch einmal versuchen.") from ex
    new = target / "Airportbuilder"
    if not (new / exe_name()).is_file():
        raise ValueError("Im Download fehlt das Programm.")
    return new


def writable(folder: Path) -> bool:
    probe = folder / ".airportbuilder_schreibtest"
    try:
        probe.write_text("x")
        probe.unlink()
        return True
    except OSError:
        return False


def _clean_env() -> dict[str, str]:
    """Umgebung ohne die Pfade des laufenden PyInstaller-Programms (das neue bringt eigene mit)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if sys.platform == "linux":
        orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if orig:
            env["LD_LIBRARY_PATH"] = orig
    return env


def _spawn(cmd: list[str], cwd: Path) -> None:
    kw: dict = {"cwd": str(cwd), "env": _clean_env(), "close_fds": True, "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)


def install(progress: Callable[[int, int], None] = lambda a, b: None, log: Callable[[str], None] = print,
            info: dict | None = None) -> dict:
    """Update laden und das Einspielen anstoßen. Danach muss sich das laufende Programm beenden."""
    app = app_dir()
    info = info or check()
    if not info["newer"]:
        raise ValueError("Es ist bereits die neueste Version installiert.")
    if app is None or not info["asset"]:
        raise ValueError("Automatisch aktualisieren geht nur im fertigen Programm. Bitte über die Release-Seite laden.")
    if not writable(app):
        raise ValueError(f"Keine Schreibrechte im Programmordner {app}. Bitte die neue Version von der "
                         "Release-Seite laden und von Hand entpacken.")
    log(f"Lade Version {info['latest']} …")
    archive = download(info["asset"], work_dir(), progress)
    log("Entpacke …")
    try:
        new = unpack(archive, work_dir() / "neu")
    except BaseException:
        shutil.rmtree(work_dir() / "neu", ignore_errors=True)
        raise
    finally:
        archive.unlink(missing_ok=True)
    _spawn([str(new / exe_name()), "--finish-update", str(app), str(os.getpid())], work_dir())
    log("Airportbuilder startet gleich neu.")
    return {"version": info["latest"]}


# ------------------------------------------------------------------ zweiter Teil: läuft im neuen Programm

def wait_for_exit(pid: int, timeout: float = 60) -> bool:
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x00100000, False, pid)       # SYNCHRONIZE
        if not h:
            return True
        try:
            return k32.WaitForSingleObject(h, int(timeout * 1000)) == 0
        finally:
            k32.CloseHandle(h)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            # beendet, aber vom Elternprozess noch nicht abgeholt: für uns ist es weg
            if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
                return True
        except (OSError, IndexError):
            pass
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return True
        time.sleep(0.2)
    return False


def _retry(fn: Callable[[], None], timeout: float = 30) -> None:
    """Windows gibt Dateien eines beendeten Programms (und Virenscanner) manchmal verzögert frei."""
    end = time.monotonic() + timeout
    while True:
        try:
            return fn()
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.5)


def replace_program(new: Path, app: Path, timeout: float = 30) -> None:
    """Programmdateien in app durch die aus new ersetzen; bei einem Fehler bleibt das alte Programm."""
    swapped: list[tuple[Path, Path | None]] = []
    old_dir = app / "_alt"
    shutil.rmtree(old_dir, ignore_errors=True)
    old_dir.mkdir()
    try:
        for src in sorted(new.iterdir()):
            dst = app / src.name
            if src.name == "tools":                       # enthält das DSFTool des Nutzers
                dst.mkdir(exist_ok=True)
                for f in src.iterdir():
                    if f.is_file():
                        shutil.copy2(f, dst / f.name)
                continue
            bak: Path | None = None
            if dst.exists():
                bak = old_dir / src.name
                _retry(lambda d=dst, b=bak: os.replace(d, b), timeout)
            swapped.append((dst, bak))
            if src.is_dir():
                shutil.copytree(src, dst, symlinks=True)
            else:
                shutil.copy2(src, dst)
    except OSError:
        for dst, bak in reversed(swapped):
            if dst.is_dir():
                shutil.rmtree(dst, ignore_errors=True)
            else:
                dst.unlink(missing_ok=True)
            if bak is not None and bak.exists():
                os.replace(bak, dst)
        shutil.rmtree(old_dir, ignore_errors=True)
        raise
    shutil.rmtree(old_dir, ignore_errors=True)


def finish_update(app: str, pid: str) -> int:
    """Aufruf: Airportbuilder --finish-update <Programmordner> <PID des alten Programms>"""
    here, target = app_dir(), Path(app)
    log = work_dir() / "update.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if here is None or not (target / exe_name()).is_file() or here == target.resolve():
            raise ValueError(f"Kein Airportbuilder in {target}")
        if not wait_for_exit(int(pid)):
            raise TimeoutError("Das alte Programm läuft noch.")
        replace_program(here, target)
        log.write_text(f"Version {__version__} eingespielt.\n", encoding="utf-8")
        code = 0
    except Exception as ex:  # noqa: BLE001 – der Nutzer soll in jedem Fall wieder ein Programm haben
        log.write_text(f"FEHLER: {ex}\n", encoding="utf-8")
        code = 1
    if (target / exe_name()).is_file():
        _spawn([str(target / exe_name()), "--restarted"], target)
    return code


def leftovers() -> str | None:
    """Beim Start: Reste des letzten Updates löschen. Liefert dessen Ergebnis (einmalig)."""
    d = work_dir()
    if not d.is_dir():
        return None
    try:
        text = (d / "update.log").read_text(encoding="utf-8").strip()
    except OSError:
        return None                   # Update läuft evtl. noch
    end = time.monotonic() + 5
    while d.exists() and time.monotonic() < end:      # das neue Programm beendet sich gerade noch
        shutil.rmtree(d, ignore_errors=True)
        if d.exists():
            time.sleep(0.3)
    app = app_dir()
    if app is not None:
        shutil.rmtree(app / "_alt", ignore_errors=True)
    return text
