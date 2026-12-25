"""Claude Desktop: die Erweiterung (Airportbuilder.mcpb) packen und die Brücke zwischen ihr und dem Baukasten.

Die Oberfläche meldet das offene Gebäude (open), die Erweiterung liest es (model) und schlägt eine Änderung vor
(propose), die Oberfläche holt den Vorschlag ab (poll). Alle vier Wege verlangen den Schlüssel aus session.json."""

from __future__ import annotations

import io
import json
import secrets
import threading
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__, claude_api, claude_prompt, instance, safefile
from .settings import settings_path

if TYPE_CHECKING:
    from .server import AppState

DATA = Path(__file__).resolve().parent / "data" / "claude_desktop"
NOTHING_OPEN = "Bitte den Airportbuilder starten und ein Gebäude im Baukasten öffnen."
CLOSED = "Dieses Gebäude ist nicht mehr geöffnet. Bitte gebaeude_lesen noch einmal aufrufen."
MAX_WAITING = 10
_lock = threading.Lock()


def bundle() -> bytes:
    """Die Erweiterung. Sie enthält weder Schlüssel noch Port: beides liest sie beim Aufruf vom Rechner."""
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = __version__
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("server/index.js", (DATA / "server" / "index.js").read_bytes())
        z.writestr("server/schema.json", json.dumps(claude_api.TOOL["input_schema"], ensure_ascii=False))
    return out.getvalue()


def _current(st: "AppState") -> dict | None:
    return getattr(st, "bridge", None)


def api_bridge_open(st: "AppState", body: dict) -> dict:
    recipe, ident = body.get("recipe"), str(body.get("id") or "")
    with _lock:
        now = _current(st)
        same = now is not None and now["id"] == ident
        if recipe is None:                              # Baukasten geschlossen
            if same:
                st.bridge = None
            return {"id": ""}
        claude_prompt.building_json(recipe)
        if same:
            now["recipe"] = recipe
            return {"id": ident}
        st.bridge = {"id": secrets.token_hex(6), "recipe": recipe, "waiting": []}
        # Daran findet die Erweiterung das Programm, wenn in settings.json kein Port steht
        safefile.write_json(settings_path().with_name("claude_desktop.json"), {"port": instance.ports(st.settings)[0]})
        return {"id": st.bridge["id"]}


def api_bridge_model(st: "AppState", body: dict) -> dict:
    with _lock:
        now = _current(st)
        if now is None:
            raise ValueError(NOTHING_OPEN)
        text = "\n\n".join([
            "Gebäude, das gerade im Baukasten von Airportbuilder offen ist. Änderungen schlägst du mit "
            "gebaeude_aendern vor; der Nutzer setzt sie dort ein oder verwirft sie.",
            claude_prompt.AXES, claude_prompt.RULES, "Aktuelles Gebäude:\n" + claude_prompt.building_json(now["recipe"])])
        return {"id": now["id"], "text": text}


def api_bridge_propose(st: "AppState", body: dict) -> dict:
    with _lock:
        now = _current(st)
        if now is None or now["id"] != body.get("id"):
            raise ValueError(CLOSED)
        change = body.get("change")
        if not isinstance(change, dict):
            raise ValueError("Der Vorschlag ist leer.")
        new, notes, summary = claude_prompt.apply(now["recipe"], change)
        now["waiting"] = [*now["waiting"], {"id": "d" + secrets.token_hex(4), "summary": summary, "recipe": new,
                                            "notes": notes}][-MAX_WAITING:]
        return {"ok": True, "notes": notes}


def api_bridge_poll(st: "AppState", body: dict) -> dict:
    with _lock:
        now = _current(st)
        if now is None or now["id"] != body.get("id"):
            return {"open": False, "proposals": []}
        waiting, now["waiting"] = now["waiting"], []
        return {"open": True, "proposals": waiting}


def api_claude_extension(st: "AppState", body: dict) -> dict:
    folder, chosen = claude_prompt.target_folder(st, "Claude-Desktop")
    if folder is None:
        return {"file": "", "chosen": True}
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "Airportbuilder.mcpb"
    path.write_bytes(bundle())                          # eine ältere Fassung wird ersetzt
    return {"file": str(path), "chosen": chosen}


ROUTES = {"/api/bridge/open": api_bridge_open, "/api/bridge/model": api_bridge_model,
          "/api/bridge/propose": api_bridge_propose, "/api/bridge/poll": api_bridge_poll,
          "/api/claude_extension": api_claude_extension}
