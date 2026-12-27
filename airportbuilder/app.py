"""Startet die Oberfläche: eigenes Fenster (pywebview), sonst im Standardbrowser."""

from __future__ import annotations

import os
import threading
import webbrowser

from . import __version__, instance, ortho_ahead, server
from .server import AppState, start_server
from .settings import load_settings, settings_path


def _window(url: str, st: AppState) -> bool:
    """Eigenes Fenster öffnen. False, wenn pywebview oder ein Browser-Backend fehlt
    (z. B. Linux ohne GTK-WebKit/Qt): dann läuft die Oberfläche im Standardbrowser."""
    try:
        import webview  # pywebview: Windows = Edge WebView2, Linux = GTK-WebKit oder Qt
    except ImportError:
        return False
    try:
        win = webview.create_window(f"Airportbuilder {__version__}", url, width=1500, height=950,
                                    background_color="#0f1115", min_size=(1000, 650), text_select=True)

        def pick_folder(start: str) -> str:
            kind = getattr(webview, "FileDialog", None)          # ab pywebview 6, davor eine Konstante
            res = win.create_file_dialog(kind.FOLDER if kind else webview.FOLDER_DIALOG,
                                         directory=start if os.path.isdir(start) else "")
            return (res if isinstance(res, str) else res[0]) if res else ""

        def pick_save(start: str, name: str) -> str:
            """„Speichern unter“. Vor dem Überschreiben fragt das Fenster selbst."""
            kind = getattr(webview, "FileDialog", None)
            res = win.create_file_dialog(kind.SAVE if kind else webview.SAVE_DIALOG,
                                         directory=start if os.path.isdir(start) else "", save_filename=name)
            return (res if isinstance(res, str) else res[0]) if res else ""

        st.pick_folder, st.pick_save = pick_folder, pick_save

        def closing():
            """Fenster schließen: Läuft ein Auftrag oder ist etwas ungespeichert, fragt erst die Seite (False = bleibt offen)."""
            if st.quit_event.is_set() or not (server.busy_reason(st) or st.unsaved):
                return None

            def ask_page() -> None:
                try:
                    win.evaluate_js("setTimeout(quitApp)")
                except Exception:  # noqa: BLE001 – ohne Seite bleibt sonst kein Weg hinaus
                    st.quit_event.set()

            threading.Thread(target=ask_page, daemon=True).start()     # nicht im Fenster-Thread, das hinge
            return False

        win.events.closing += closing

        def close_on_quit() -> None:            # z. B. nach dem Laden eines Updates
            st.quit_event.wait()
            for w in list(webview.windows):
                w.destroy()

        threading.Thread(target=close_on_quit, daemon=True).start()
        if (port := os.environ.get("AIRPORTBUILDER_FENSTERTEST", "")).isdigit():       # nur tests/check_window.py setzt das
            webview.settings["REMOTE_DEBUGGING_PORT"] = int(port)
        # Eigener Ordner statt „privat“: So merkt sich das Fenster Legende, Filter und Ansicht über den Neustart
        webview.start(private_mode=False, storage_path=str(settings_path().with_name("fenster")))
        return True
    except Exception as e:  # noqa: BLE001 – kein Backend verfügbar
        st.pick_folder = st.pick_save = None
        print(f"Eigenes Fenster nicht möglich ({e}).")
        return False


def _start(wait: float):
    """Server auf dem festen Port. None, wenn das Programm schon läuft: Dann öffnet sich dessen Oberfläche."""
    settings = load_settings()
    with instance.starting():
        url, port, moved = None if wait else instance.mine(settings), 0, False
        if not url:
            port, moved = instance.claim(settings, wait)
            url = instance.mine(settings) if moved else None
        if not url:
            srv, st, address = start_server(port)
            instance.remember(st.boot, port)
    if url:
        print(f"Airportbuilder läuft schon: {url}", flush=True)
        webbrowser.open(url)
        return None
    url = address
    if moved:
        st.log(f"Port {instance.ports(settings)[0]} ist von einem anderen Programm belegt. Für diesen Start gilt Port {port}.")
    return srv, st, url


def run_app(wait: float = 0) -> None:
    """wait: Sekunden, die nach einem Update auf den eigenen Port gewartet wird."""
    started = _start(wait)
    if started is None:
        return
    srv, st, url = started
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
        ortho_ahead.stop(st)
        srv.shutdown()
        srv.server_close()
