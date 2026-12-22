"""Startet die Oberfläche: eigenes Fenster (pywebview), sonst im Standardbrowser."""

from __future__ import annotations

import os
import threading
import webbrowser

from . import __version__
from .server import AppState, start_server


def _window(url: str, st: AppState) -> bool:
    """Eigenes Fenster öffnen. False, wenn pywebview oder ein Browser-Backend fehlt
    (z. B. Linux ohne GTK-WebKit/Qt): dann läuft die Oberfläche im Standardbrowser."""
    try:
        import webview  # pywebview: Windows = Edge WebView2, Linux = GTK-WebKit oder Qt
    except ImportError:
        return False
    try:
        win = webview.create_window(f"Airportbuilder {__version__}", url, width=1500, height=950,
                                    background_color="#0f1115", min_size=(1000, 650))

        def pick_folder(start: str) -> str:
            kind = getattr(webview, "FileDialog", None)          # ab pywebview 6, davor eine Konstante
            res = win.create_file_dialog(kind.FOLDER if kind else webview.FOLDER_DIALOG,
                                         directory=start if os.path.isdir(start) else "")
            return (res if isinstance(res, str) else res[0]) if res else ""

        st.pick_folder = pick_folder

        def close_on_quit() -> None:            # z. B. nach dem Laden eines Updates
            st.quit_event.wait()
            for w in list(webview.windows):
                w.destroy()

        threading.Thread(target=close_on_quit, daemon=True).start()
        webview.start()
        return True
    except Exception as e:  # noqa: BLE001 – kein Backend verfügbar
        st.pick_folder = None
        print(f"Eigenes Fenster nicht möglich ({e}).")
        return False


def run_app() -> None:
    srv, st, url = start_server()
    try:
        if not _window(url, st):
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
