"""Laminars Werkzeuge DSFTool und DDSTool im Ordner "tools" bereitstellen.

Beim Programmstart wird geprüft, ob beide da sind. Fehlende werden im X-Plane-12-Ordner gesucht und
kopiert. X-Plane selbst liefert sie nicht mit; wer sie dort nicht abgelegt hat, kann sie auf Knopfdruck
von Laminars Server laden (feste Version mit bekannter Prüfsumme)."""

from __future__ import annotations

import hashlib
import http.client
import io
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from collections import deque
from pathlib import Path
from typing import Callable

from . import __version__
from .net import reason, urlopen

Log = Callable[[str], None]

TOOLS = ("DSFTool", "DDSTool")
PAGE = "https://developer.x-plane.com/tools/xptools/"
# Laminars XPTools 24-5: Plattform -> (Adresse, SHA-256)
DOWNLOADS = {
    "win32": ("https://files.x-plane.com/public/xptools/xptools_win_24-5.zip",
              "8f472bd7ee3f7d419eae04a0af6d77edde38e63d6966ae2b5d0829c3f9645b41"),
    "linux": ("https://files.x-plane.com/public/xptools/xptools_lin_24-5.zip",
              "a2e9c1347f52e84aaca23709927ce36febc99fda60d143bdc884c65fae069924"),
}
MAGIC = {"win32": b"MZ", "linux": b"\x7fELF"}
# Große Datenordner, in denen keine Programme liegen
SKIP = {"earth nav data", "textures", "terrain", "objects", "orthophotos", "cifp", "maptiles", "global scenery",
        "gpucache", "dawncache", "sounds", "liveries", "node_modules", ".git"}
SEARCH_SECONDS = 60.0

_lock = threading.Lock()


def file_name(tool: str) -> str:
    return tool + (".exe" if sys.platform == "win32" else "")


def _program_tools() -> Path:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    return base / "tools"


def _user_tools() -> Path:
    from .settings import settings_path
    return settings_path().parent / "tools"


def folders() -> list[Path]:
    """Ordner, in denen die Werkzeuge liegen dürfen: neben dem Programm, sonst in den Benutzerdaten."""
    from .settings import load_settings
    out = [_program_tools(), _user_tools()]
    chosen = str(load_settings().get("dsftool") or "").strip()      # in den Einstellungen gewählter Ordner
    if chosen:
        p = Path(chosen)
        out.append(p if p.is_dir() else p.parent)
    return out


def target_folder() -> Path:
    from .update import writable
    p = _program_tools()
    try:
        p.mkdir(parents=True, exist_ok=True)
        if writable(p):
            return p
    except OSError:
        pass
    p = _user_tools()                       # z. B. Programm unter C:\\Programme
    p.mkdir(parents=True, exist_ok=True)
    return p


def installed(tool: str) -> Path | None:
    for d in folders():
        p = d / file_name(tool)
        if is_program(p):
            return p
    return None


def is_program(p: Path) -> bool:
    """Ausführbare Datei für dieses Betriebssystem (keine Mac-Version, keine leere Datei)?"""
    try:
        with open(p, "rb") as f:
            return f.read(4).startswith(MAGIC.get(sys.platform, b""))
    except OSError:
        return False


def starts(p: Path) -> bool:
    try:
        r = subprocess.run([str(p), "--version"], capture_output=True, timeout=30, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode in (0, 1)           # sonst z. B. fehlende DLL


def search(root: Path, names: set[str], seconds: float = SEARCH_SECONDS) -> tuple[dict[str, list[Path]], bool]:
    """Dateien mit diesen Namen (klein geschrieben) unter root, flache Ordner zuerst.

    Liefert auch, ob der ganze Ordner durchsucht wurde."""
    found: dict[str, list[Path]] = {n: [] for n in names}
    end = time.monotonic() + seconds
    todo = deque([Path(root)])
    while todo:
        if time.monotonic() > end:
            return found, False
        try:
            with os.scandir(todo.popleft()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if e.name.lower() not in SKIP:
                                todo.append(Path(e.path))
                        elif e.name.lower() in found and e.is_file():
                            found[e.name.lower()].append(Path(e.path))
                    except OSError:
                        continue
        except OSError:
            continue
        if all(found.values()):
            break
    return found, True


def _place(data: bytes, tool: str) -> Path:
    """Werkzeug in den Ordner "tools" schreiben; nur behalten, wenn es auch startet."""
    out = target_folder() / file_name(tool)
    tmp = out.with_name("neu_" + out.name)
    try:
        tmp.write_bytes(data)
        if sys.platform != "win32":
            tmp.chmod(0o755)
        if not starts(tmp):
            raise ValueError(f"{out.name} lässt sich auf diesem Rechner nicht starten.")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def status() -> dict:
    items = [{"name": t, "path": str(installed(t) or "")} for t in TOOLS]
    return {"items": items, "missing": [i["name"] for i in items if not i["path"]], "copied": [], "complete": True,
            "can_download": sys.platform in DOWNLOADS, "page": PAGE}


def ensure(root: Path | None, log: Log = print) -> dict:
    """Fehlende Werkzeuge aus dem X-Plane-Ordner nach "tools" kopieren."""
    with _lock:
        missing = [t for t in TOOLS if installed(t) is None]
        copied, complete = [], True
        if missing and root is not None:
            log(f"{' und '.join(missing)} im X-Plane-Ordner suchen …")
            found, complete = search(root, {file_name(t).lower() for t in missing})
            for t in missing:
                for p in found[file_name(t).lower()]:
                    if not is_program(p):
                        continue
                    try:
                        _place(p.read_bytes(), t)
                    except (OSError, ValueError) as ex:
                        log(f"{p} nicht übernommen: {ex}")
                        continue
                    copied.append({"name": t, "source": str(p)})
                    log(f"{file_name(t)} kopiert aus {p.parent}")
                    break
        return {**status(), "copied": copied, "complete": complete}


def download(log: Log = print) -> dict:
    """Fehlende Werkzeuge von Laminars Server laden."""
    if sys.platform not in DOWNLOADS:
        raise ValueError("Für dieses Betriebssystem gibt es keinen automatischen Download.")
    url, digest = DOWNLOADS[sys.platform]
    with _lock:
        missing = [t for t in TOOLS if installed(t) is None]
        if missing:
            log(f"Lade {url} …")
            req = urllib.request.Request(url, headers={"User-Agent": f"Airportbuilder/{__version__}"})
            try:
                with urlopen(req, timeout=60) as r:
                    data = r.read(50_000_000)
            except (OSError, http.client.HTTPException) as ex:
                raise ValueError(f"Die Werkzeuge ließen sich nicht laden: Der Server von X-Plane {reason(ex)}") from ex
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Der Download der Werkzeuge ist beschädigt oder wurde verändert (Prüfsumme stimmt nicht).")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for t in missing:
                    p = _place(z.read(f"tools/{file_name(t)}"), t)
                    log(f"{p.name} liegt jetzt in {p.parent}")
        return status()
