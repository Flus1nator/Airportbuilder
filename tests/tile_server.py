"""Kleiner Bilddienst auf dem eigenen Rechner: Bildkacheln und WMS, auf Wunsch verschlüsselt und mit Antwortzeit.

    /<Name>/<z>/<x>/<y>.jpg             eine Bildkachel
    /<Name>?…REQUEST=GetMap&BBOX=…      ein Bild wie von einem WMS-Dienst
    /weiter/<Rest>                      Weiterleitung auf /<Rest>

Das Bild ist ein sanfter Verlauf über die ganze Welt: Kachel und WMS-Ausschnitt zeigen an derselben Stelle dieselbe Farbe."""
import functools
import io
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

from airportbuilder.ortho_sources import MERCATOR, WORLD, Source

CERT = Path(__file__).parent / "data" / "tls_localhost.pem"


@functools.lru_cache(maxsize=4096)
def picture(left: int, top: int, size: int) -> bytes:
    """Ausschnitt des Verlaufs ab diesem Bildpunkt."""
    x, y = np.meshgrid(np.arange(left, left + size) % 65536, np.arange(top, top + size) % 65536)
    a = np.stack([120 + 40 * np.sin(x / 900), 130 + 40 * np.sin(y / 1100), 100 + 30 * np.sin((x + y) / 1300)], -1)
    out = io.BytesIO()
    Image.fromarray(a.astype(np.uint8)).save(out, "JPEG", quality=95)
    return out.getvalue()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"               # Verbindungen bleiben offen
    disable_nagle_algorithm = True
    wbufsize = -1

    def do_GET(self) -> None:
        s: TileServer = self.server
        path = urllib.parse.urlsplit(self.path)          # über einen Proxy kommt die ganze Adresse an
        with s.lock:
            s.requests += 1
            n = s.requests
            s.paths.append(self.path)
        time.sleep(s.delay)
        if path.path.startswith("/weiter/"):
            return self._send(302, b"", Location=path.path[len("/weiter"):])
        if (status := s.answer(path.path, n)) != 200:
            return self._send(status, b"")
        q = {k.upper(): v[0] for k, v in urllib.parse.parse_qs(path.query).items()}
        if s.fixed is not None:
            body = s.fixed
        elif "BBOX" in q:
            w, _, e, north = map(float, q["BBOX"].split(","))
            size = int(q["WIDTH"])
            scale = size / (e - w)
            body = picture(round((w + MERCATOR) * scale), round((MERCATOR - north) * scale), size)
        else:
            _, _, _, x, y = path.path.split("/")
            body = picture(int(x) * 256, int(y.partition(".")[0]) * 256, 256)
        self._send(200, body)

    def _send(self, status: int, body: bytes, **more: str) -> None:
        self.send_response(status)
        for k, v in {"Content-Length": str(len(body)), **more}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        # Ohne Ankündigung trennen, wie es Dienste nach einer Weile tun
        self.close_connection = self.server.drop

    def log_message(self, *_) -> None:
        pass


class TileServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, tls: bool = False, delay: float = 0.0, fixed: bytes | None = None) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.delay, self.fixed = delay, fixed
        self.drop = False                                # nach jeder Antwort die Verbindung beenden
        self.answer = lambda path, n: 200                # Statuscode je Pfad und laufender Nummer
        self.requests = self.connections = 0
        self.paths: list[str] = []
        self.lock = threading.Lock()
        self._tls = None
        if tls:
            self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._tls.load_cert_chain(CERT)
        threading.Thread(target=self.serve_forever, args=(.05,), daemon=True, name="bilddienst").start()

    @property
    def url(self) -> str:
        return f"http{'s' if self._tls else ''}://127.0.0.1:{self.server_address[1]}"

    def finish_request(self, request, client_address) -> None:
        with self.lock:
            self.connections += 1
        if self._tls is None:
            return super().finish_request(request, client_address)
        with self._tls.wrap_socket(request, server_side=True) as secure:        # im Thread der Verbindung, sonst stünden alle an
            super().finish_request(secure, client_address)

    def handle_error(self, request, client_address) -> None:
        """Abgebrochene Verbindungen gehören zu den Tests."""

    def source(self, key: str = "TEST", **more) -> Source:
        return Source(key, f"Bilddienst {key}", f"{self.url}/{key}/{{z}}/{{x}}/{{y}}.jpg", (WORLD,), "", **more)

    def wms(self, key: str = "TESTWMS", **more) -> Source:
        return Source(key, f"Bilddienst {key}", f"{self.url}/{key}", (WORLD,), "", layer="bild", **more)

    def close(self) -> None:
        self.shutdown()
        self.server_close()


def client_context() -> ssl.SSLContext:
    """Vertraut nur dem Zertifikat dieses Bilddienstes."""
    ctx = ssl.create_default_context(cafile=str(CERT))
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT         # ein selbst ausgestelltes Zertifikat erfüllt die strengen Regeln nicht
    return ctx
