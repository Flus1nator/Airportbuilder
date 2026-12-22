"""Startet die Oberfläche: eigenes Fenster (pywebview), sonst im Standardbrowser."""

from __future__ import annotations

import threading
import webbrowser

from . import __version__
from .server import start_server


def _window(url: str, quit_event: threading.Event) -> bool:
    """Eigenes Fenster öffnen. False, wenn pywebview oder ein Browser-Backend fehlt
    (z. B. Linux ohne GTK-WebKit/Qt): dann läuft die Oberfläche im Standardbrowser."""
    try:
        import webview  # pywebview: Windows = Edge WebView2, Linux = GTK-WebKit oder Qt
    except ImportError:
        return False
    try:
        webview.create_window(f"Airportbuilder {__version__}", url, width=1500, height=950,
                              background_color="#0f1115", min_size=(1000, 650))

        def close_on_quit() -> None:            # z. B. nach dem Laden eines Updates
            quit_event.wait()
            for w in list(webview.windows):
                w.destroy()

        threading.Thread(target=close_on_quit, daemon=True).start()
        webview.start()
        return True
    except Exception as e:  # noqa: BLE001 – kein Backend verfügbar
        print(f"Eigenes Fenster nicht möglich ({e}).")
        return False


def run_app() -> None:
    srv, st, url = start_server()
    try:
        if not _window(url, st.quit_event):
            st.browser_mode = True
            print(f"Airportbuilder läuft im Browser: {url}", flush=True)
            print("Beenden: Knopf „Beenden“ oben rechts oder Strg+C.", flush=True)
            webbrowser.open(url)
            try:
                st.quit_event.wait()
            except KeyboardInterrupt:
                pass
    finally:
        srv.shutdown()
