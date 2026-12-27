"""„Speichern unter“: Text an einem selbst gewählten Ort ablegen. Im Browser lädt die Seite ihn herunter."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .settings import save_settings

if TYPE_CHECKING:
    from .server import AppState


def save_text(st: "AppState", name: str, text: str) -> dict:
    """{"saved": Pfad} nach dem Speichern, {"file": ""} nach dem Abbrechen, {"file", "text"} zum Herunterladen im Browser."""
    if st.pick_save is None:
        return {"file": name, "text": text}
    chosen = st.pick_save(str(st.settings.get("export_dir") or Path.home()), name)
    if not chosen:
        return {"file": "", "text": None}
    f = Path(chosen)
    if not f.name.lower().endswith(Path(name).suffix.lower()):
        f = f.with_name(f.name + Path(name).suffix)
        n, stem = 1, f.stem
        while f.exists():                       # nach diesem Namen hat das Fenster nicht gefragt: nichts überschreiben
            n += 1
            f = f.with_name(f"{stem}_{n}{Path(name).suffix}")
    f.write_text(text, encoding="utf-8", newline="\n")
    st.settings["export_dir"] = str(f.parent)
    save_settings(st.settings)
    return {"file": f.name, "saved": str(f)}


def api_save_log(st: "AppState", body: dict) -> dict:
    return save_text(st, "Airportbuilder-Protokoll.txt", str(body.get("text") or ""))
