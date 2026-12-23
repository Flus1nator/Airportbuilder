"""0.7.1: HTTPS-Zugriffe finden ihre Zertifikate auch ohne die Standardpfade von OpenSSL."""
import re
import ssl
from pathlib import Path

import pytest

from airportbuilder import net


@pytest.fixture
def no_defaults(monkeypatch):
    """Wie der Linux-Build auf Fedora oder Arch: OpenSSL findet an seinen Standardpfaden nichts."""
    monkeypatch.setattr(net.ssl, "create_default_context", lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    monkeypatch.setattr(net.sys, "platform", "linux")
    net.ssl_context.cache_clear()
    yield
    net.ssl_context.cache_clear()


def test_bundled_certificates_without_system(no_defaults, monkeypatch):
    pytest.importorskip("certifi")
    monkeypatch.setattr(net, "SYSTEM_BUNDLES", ("/gibt/es/nicht.pem",))
    ctx = net.ssl_context()
    assert ctx.cert_store_stats()["x509_ca"] > 50
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_system_certificates_without_certifi(no_defaults, monkeypatch, tmp_path):
    certifi = pytest.importorskip("certifi")
    bundle = tmp_path / "system.pem"
    bundle.write_bytes(Path(certifi.where()).read_bytes())
    broken = tmp_path / "kaputt.pem"
    broken.write_text("kein Zertifikat")
    monkeypatch.setitem(net.sys.modules, "certifi", None)
    monkeypatch.setattr(net, "SYSTEM_BUNDLES", ("/gibt/es/nicht.pem", str(broken), str(bundle)))
    assert net.ssl_context().cert_store_stats()["x509_ca"] > 50


def test_all_downloads_use_the_context():
    for p in Path(net.__file__).parent.glob("*.py"):
        if p.name != "net.py":
            assert not re.search(r"urllib\.request\.urlopen|create_default_context", p.read_text(encoding="utf-8")), p.name
