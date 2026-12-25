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


def remember(boot: str) -> None:
    """Kennung des laufenden Programms merken. Daran erkennt ein zweiter Start das eigene Programm."""
    _save({**_session(), "token": token(), "boot": boot})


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
    data = _session()
    for port in ports(settings):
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
