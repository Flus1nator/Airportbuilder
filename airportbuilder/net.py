"""HTTPS-Zugriffe mit verlässlichen Stammzertifikaten.

Das im fertigen Programm mitgelieferte OpenSSL sucht die Zertifikate dort, wo sie auf dem Baurechner
lagen (Ubuntu: /usr/lib/ssl). Auf Fedora, Arch, openSUSE usw. gibt es diesen Ordner nicht, und jeder
Abruf endete mit CERTIFICATE_VERIFY_FAILED. Windows wiederum lädt fehlende Stammzertifikate erst nach,
wenn ein Windows-Programm sie braucht; Python sieht sie bis dahin nicht. Deshalb gelten zusätzlich zu den
Standardpfaden (auch SSL_CERT_FILE) die Zertifikate des Systems und die mitgelieferten von certifi."""

from __future__ import annotations

import base64
import functools
import http.client
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Mapping, NamedTuple

# Zertifikatssammlungen der verbreiteten Distributionen; enthalten auch selbst eingerichtete (Firmenproxy)
SYSTEM_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",                   # Debian, Ubuntu, Arch, Gentoo
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",    # Fedora, RHEL
    "/etc/pki/tls/certs/ca-bundle.crt",                     # ältere Fedora/RHEL
    "/var/lib/ca-certificates/ca-bundle.pem",               # openSUSE
    "/etc/ssl/ca-bundle.pem",                               # ältere openSUSE
    "/etc/ssl/cert.pem",                                    # Alpine, macOS
)


def _load(ctx: ssl.SSLContext, path: str) -> bool:
    try:
        ctx.load_verify_locations(cafile=path)
        return True
    except (OSError, ssl.SSLError):         # fehlt oder nicht lesbar
        return False


@functools.lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if sys.platform != "win32":
        any(_load(ctx, p) for p in SYSTEM_BUNDLES)          # die erste vorhandene genügt
    try:
        import certifi
        _load(ctx, certifi.where())
    except ImportError:                     # Start aus dem Quellcode ohne certifi
        pass
    return ctx


def urlopen(req: urllib.request.Request | str, timeout: float = 60):
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())


class Reply(NamedTuple):
    status: int
    headers: Mapping[str, str]
    data: bytes


MAX_BYTES = 30_000_000          # größer ist kein Luftbild
MAX_OPEN = 8                    # offene Verbindungen je Thread, die älteste geht zuerst
MAX_MOVES = 5                   # so vielen Weiterleitungen wird gefolgt


class Session:
    """Viele kleine Abrufe über offene Verbindungen: je Thread und Rechner eine, statt jedes Mal neu zu verschlüsseln.

    Anders als urlopen liefert get auch Fehlercodes als Antwort. Netzfehler sind immer OSError."""

    def __init__(self) -> None:
        self._local = threading.local()

    def get(self, url: str, headers: Mapping[str, str], timeout: float = 60) -> Reply:
        for _ in range(MAX_MOVES + 1):
            reply = self._once(url, headers, timeout)
            where = reply.headers.get("Location") if reply.status in (301, 302, 303, 307, 308) else None
            if not where:
                return reply
            url = urllib.parse.urljoin(url, where)
        raise OSError("Zu viele Weiterleitungen")

    def _once(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise OSError("Ungültige Adresse")
        ready: dict = self._local.__dict__.setdefault("ready", {})
        key = parts.scheme, parts.netloc
        line = ready.pop(key, None) or _Line(parts, timeout)
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        reply = line.ask(path, headers, timeout)            # nach einem Fehler ist die Verbindung geschlossen und vergessen
        if line.is_open:
            ready[key] = line
            if len(ready) > MAX_OPEN:
                ready.pop(next(iter(ready))).close()
        return reply


class _Line:
    """Verbindung zu einem Rechner, wenn nötig über den Proxy des Systems (dieselben Regeln wie bei urlopen)."""

    def __init__(self, parts: urllib.parse.SplitResult, timeout: float) -> None:
        secure = parts.scheme == "https"
        try:
            port = parts.port or (443 if secure else 80)
            proxy = None if urllib.request.proxy_bypass(parts.netloc) else urllib.request.getproxies().get(parts.scheme)
            via = urllib.parse.urlsplit(proxy if "://" in proxy else f"http://{proxy}") if proxy else None
            host, at = (via.hostname, via.port or 80) if via else (parts.hostname, port)
        except ValueError as ex:
            raise OSError("Ungültige Adresse") from ex
        if not host:
            raise OSError("Ungültiger Proxy")
        self._prefix, self._extra = "", {}
        login = {}
        if via and via.username:
            pair = f"{urllib.parse.unquote(via.username)}:{urllib.parse.unquote(via.password or '')}"
            login = {"Proxy-Authorization": "Basic " + base64.b64encode(pair.encode()).decode("ascii")}
        if secure:
            self._conn = http.client.HTTPSConnection(host, at, timeout=timeout, context=ssl_context())
            if via:
                self._conn.set_tunnel(parts.hostname, port, headers=login)
        else:
            self._conn = http.client.HTTPConnection(host, at, timeout=timeout)
            if via:                                         # unverschlüsselt fragt man den Proxy mit der ganzen Adresse
                self._prefix, self._extra = f"http://{parts.netloc}", login

    @property
    def is_open(self) -> bool:
        return self._conn.sock is not None

    def close(self) -> None:
        self._conn.close()

    def ask(self, path: str, headers: Mapping[str, str], timeout: float) -> Reply:
        while True:
            used = self.is_open
            self._conn.timeout = timeout
            try:
                if used:
                    self._conn.sock.settimeout(timeout)
                self._conn.request("GET", self._prefix + path, headers={**headers, **self._extra})
                r = self._conn.getresponse()
                data = r.read(MAX_BYTES)
                if r.length or len(data) >= MAX_BYTES:      # vorzeitig getrennt oder viel zu groß
                    raise OSError("Unvollständige Antwort")
                r.close()
                return Reply(r.status, r.headers, data)
            except (http.client.HTTPException, OSError, UnicodeError) as ex:
                self.close()
                if used and not isinstance(ex, TimeoutError):
                    continue                                # der Dienst hat die offene Verbindung beendet: einmal neu aufbauen
                if isinstance(ex, OSError):
                    raise
                raise OSError(f"Unverständliche Antwort ({type(ex).__name__})") from ex
            except BaseException:
                self.close()
                raise


def reason(ex: BaseException) -> str:
    """Warum ein Dienst nichts lieferte, als Satzende: „SimBrief ist nicht erreichbar.“ Nie der Text von Python."""
    if isinstance(ex, urllib.error.HTTPError):
        return "ist gerade überlastet. Bitte später noch einmal versuchen." if ex.code in (429, 503) else \
            "lehnt die Anfrage gerade ab (Fehler 403). Bitte später noch einmal versuchen." if ex.code == 403 else f"antwortet mit Fehler {ex.code}."
    if isinstance(ex, OSError):
        return "ist nicht erreichbar."
    return "hat eine unverständliche Antwort geschickt."
