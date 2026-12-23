"""HTTPS-Zugriffe mit verlässlichen Stammzertifikaten.

Das im fertigen Programm mitgelieferte OpenSSL sucht die Zertifikate dort, wo sie auf dem Baurechner
lagen (Ubuntu: /usr/lib/ssl). Auf Fedora, Arch, openSUSE usw. gibt es diesen Ordner nicht, und jeder
Abruf endete mit CERTIFICATE_VERIFY_FAILED. Windows wiederum lädt fehlende Stammzertifikate erst nach,
wenn ein Windows-Programm sie braucht; Python sieht sie bis dahin nicht. Deshalb gelten zusätzlich zu den
Standardpfaden (auch SSL_CERT_FILE) die Zertifikate des Systems und die mitgelieferten von certifi."""

from __future__ import annotations

import functools
import ssl
import sys
import urllib.request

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
