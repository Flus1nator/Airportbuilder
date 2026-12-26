"""Zwischenstand je Reiter: „Speichern“ legt ihn neben den Einstellungen ab, „Letzten Stand öffnen“ liest ihn wieder."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import safefile
from .settings import settings_path

if TYPE_CHECKING:
    from .server import AppState

AREAS = ("airport", "orthos", "landmarks", "route", "tools")


def state_path(area: object) -> Path:
    if area not in AREAS:                   # nur bekannte Namen werden zu Dateinamen
        raise ValueError(f"Unbekannter Bereich: {area}")
    return settings_path().with_name("stand") / f"{area}.json"


def api_save(st: "AppState", body: dict) -> dict:
    area, data = body.get("area"), body.get("data")
    path = state_path(area)
    if not isinstance(data, dict):
        raise ValueError("Es gibt nichts zu speichern.")
    out = {"data": data, "saved_at": datetime.now().isoformat(timespec="seconds")}
    if area == "landmarks":
        # Die Funde kennt nur das laufende Programm. Ohne sie ließe sich die Auswahl später nicht mehr prüfen oder erzeugen.
        out["scan"] = json.loads(json.dumps(st.scan, default=str))
    try:
        safefile.write_json(path, out)
    except OSError as ex:
        raise ValueError(f"Speichern nicht möglich: {ex}") from ex
    return {"saved_at": out["saved_at"]}


def api_load(st: "AppState", body: dict) -> dict:
    """Gespeicherter Stand eines Reiters. Ohne restore wird nur nachgesehen und am Programm nichts geändert."""
    area = body.get("area")
    try:
        data, broken = safefile.read_json(state_path(area))
    except OSError as ex:
        st.log(f"Gespeicherter Stand nicht lesbar: {ex}")
        data, broken = None, None
    if broken:
        st.log(f"Der gespeicherte Stand war beschädigt und liegt jetzt als {broken.name} daneben.")
    if not data or not isinstance(data.get("data"), dict):
        return {"data": None, "saved_at": None}
    scan = data.get("scan")
    if body.get("restore") and area == "landmarks" and isinstance(scan, dict):
        st.scan = {k: v for k, v in scan.items() if isinstance(v, dict)}
    return {"data": data["data"], "saved_at": data.get("saved_at")}


ROUTES = {"/api/stand_save": api_save, "/api/stand_load": api_load}
