"""Fester Port, dauerhafter Schlüssel und die Frage, ob das Programm schon läuft."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from . import safefile
from .settings import settings_path

PORT = 28407            # unterhalb der Bereiche, aus denen Windows und Linux zufällige Ports vergeben
TRIES = 10              # so viele Ports werden der Reihe nach probiert
KEY = re.compile(r"[A-Za-z0-9_-]{32,}")


def session_path() -> Path:
    return settings_path().with_name("session.json")


def _session() -> dict:
    try:
        return safefile.read_json(session_path())[0] or {}
    except OSError:
        return {}


def _save(data: dict) -> None:
    try:
        safefile.write_json(session_path(), data, private=True)
    except OSError:
        pass                # ohne Schreibrecht gilt der Schlüssel nur für diesen Start


def token() -> str:
    """Schlüssel der Oberfläche. Bleibt über Neustarts gleich, damit eine offene Seite weiter gilt."""
    data = _session()
    key = data.get("token")
    if not (isinstance(key, str) and KEY.fullmatch(key)):
        key = secrets.token_urlsafe(32)
        _save({**data, "token": key})
    return key


def remember(boot: str, port: int) -> None:
    """Kennung und Port des laufenden Programms merken. Daran erkennt ein zweiter Start das eigene Programm."""
    _save({**_session(), "token": token(), "boot": boot, "port": port})


def last_port() -> int:
    """Port, auf dem das Programm zuletzt lief (0 = unbekannt). Dort wartet nach „Neu starten“ die offene Seite."""
    port = _session().get("port")
    return port if valid(port) else 0


@contextmanager
def starting(timeout: float = 15):
    """Startsperre über alle Prozesse: Beim Doppelklick wartet der zweite, bis der erste seinen Port gemeldet hat.
    Endet ein Programm mitten im Start, gibt das Betriebssystem die Sperre frei."""
    try:
        path = session_path().with_name("start.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "ab")
    except OSError:
        yield                   # ohne Schreibrecht startet das Programm wie bisher
        return
    with f:
        end = time.monotonic() + timeout
        while not (held := _lock(f)) and time.monotonic() < end:
            time.sleep(.05)
        try:
            yield
        finally:
            if held:
                _unlock(f)


def _lock(f) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(f) -> None:
    if sys.platform == "win32":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_UN)


def restart_command() -> list[str]:
    """Aufruf des Programms, das beim Neustart das laufende ablöst (es wartet, bis dieses beendet ist)."""
    own = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "airportbuilder"]
    return [*own, "--after", str(os.getpid())]


def restart_folder() -> Path:
    """Arbeitsordner dafür: beim Programm bzw. dort, wo „python -m airportbuilder“ das Paket findet."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def exclusive(sock: socket.socket) -> None:
    """Unter Windows dürften sonst zwei Programme denselben Port öffnen."""
    if sys.platform == "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # Reste beendeter Verbindungen stören nicht


def free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        exclusive(s)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def valid(port: object) -> bool:
    return isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535


def ports(settings: dict) -> range:
    first = settings.get("port")
    if not valid(first):
        first = PORT
    return range(first, min(first + TRIES, 65536))


def running(port: int) -> dict | None:
    """Antwort von /api/ping, wenn auf diesem Port ein Airportbuilder läuft."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            data = json.loads(r.read(1000))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("app") == "airportbuilder" else None


def mine(settings: dict) -> str | None:
    """Adresse des Programms, das derselbe Nutzer schon gestartet hat. Das eines anderen Nutzers zählt nicht."""
    data, last = _session(), last_port()            # der letzte Port zählt auch, wenn inzwischen ein anderer eingestellt ist
    for port in dict.fromkeys([*([last] if last else []), *ports(settings)]):
        if not free(port) and data.get("boot") and (running(port) or {}).get("boot") == data["boot"]:
            return f"http://127.0.0.1:{port}/?t={token()}"
    return None


def claim(settings: dict, wait: float = 0) -> tuple[int, bool]:
    """(Port, Ausweichport?). wait: so lange auf den eigenen Port warten, statt auszuweichen (Neustart, Update)."""
    wanted = ports(settings)
    end = time.monotonic() + wait
    while not free(wanted[0]):
        if time.monotonic() >= end:
            break
        time.sleep(.1)
    for port in wanted:
        if free(port):
            return port, port != wanted[0]
    raise OSError(f"Kein freier Port zwischen {wanted[0]} und {wanted[-1]}. In settings.json lässt sich mit „port“ ein anderer festlegen.")
