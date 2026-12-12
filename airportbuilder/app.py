"""Startet die Oberfläche: eigenes Fenster (pywebview), sonst im Standardbrowser."""

from __future__ import annotations

import time
import webbrowser

from . import __version__
from .server import start_server


def run_app() -> None:
    srv, _, url = start_server()
    try:
        import webview  # pywebview: nutzt unter Windows Edge WebView2

        webview.create_window(f"Airportbuilder {__version__}", url, width=1500, height=950,
                              background_color="#0f1115", min_size=(1000, 650))
        webview.start()
    except ImportError:
        print(f"pywebview nicht installiert – öffne im Browser: {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        srv.shutdown()
