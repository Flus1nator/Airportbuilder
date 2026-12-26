"""Claude Desktop: die Erweiterung (Airportbuilder.mcpb) packen und die Brücke zwischen ihr und dem Baukasten.

Die Oberfläche meldet das offene Gebäude (open), die Erweiterung liest es (model) und schlägt eine Änderung vor
(propose), sieht sich das Ergebnis an (view), und die Oberfläche holt den Vorschlag ab (poll). Alle Wege verlangen den
Schlüssel aus session.json."""

from __future__ import annotations

import io
import json
import secrets
import threading
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__, claude_api, claude_context, claude_prompt, claude_views, instance, safefile
from .settings import settings_path

if TYPE_CHECKING:
    from .server import AppState

DATA = Path(__file__).resolve().parent / "data" / "claude_desktop"
NOTHING_OPEN = "Bitte den Airportbuilder starten und ein Gebäude im Baukasten öffnen."
CLOSED = "Dieses Gebäude ist nicht mehr geöffnet. Bitte gebaeude_lesen noch einmal aufrufen."
OLD_EXTENSION = ("Hinweis für den Nutzer: Die Erweiterung in Claude Desktop ist älter als der Airportbuilder, Fotos, Luftbild und Ansichten "
                 "fehlen deshalb. Bitte im Baukasten unter „Claude um Hilfe bitten“ die Erweiterung noch einmal speichern und in "
                 "Claude Desktop neu installieren.")
OLD_FOR_TASKS = ("Hinweis für den Nutzer: Die Erweiterung in Claude Desktop ist älter als der Airportbuilder und kennt Aufträge noch nicht. Bitte im "
                 "Airportbuilder im Fenster „Mit Claude“ die Erweiterung noch einmal speichern und in Claude Desktop neu installieren.")
READ_TASK = "Im Airportbuilder ist kein Gebäude, sondern ein Auftrag offen. Bitte auftrag_lesen aufrufen."
MAX_WAITING = 10
MAX_REPLY = 950_000         # Claude Desktop nimmt höchstens 1 MB je Antwort, Bilder zählen als Base64
_lock = threading.Lock()


def _schema() -> dict:
    """Wie beim Chat mit Schlüssel, dazu die Wahl, auf dem eigenen Vorschlag aufzubauen."""
    schema = claude_api.TOOL["input_schema"]
    more = {"type": "boolean", "description": "true: auf deinem letzten Vorschlag aufbauen, statt auf dem Stand im Baukasten."}
    return {**schema, "properties": {**schema["properties"], "auf_letztem_vorschlag": more}}


def bundle() -> bytes:
    """Die Erweiterung. Sie enthält weder Schlüssel noch Port: beides liest sie beim Aufruf vom Rechner."""
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = __version__
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("server/index.js", (DATA / "server" / "index.js").read_bytes())
        z.writestr("server/schema.json", json.dumps(_schema(), ensure_ascii=False))
    return out.getvalue()


def _current(st: "AppState") -> dict | None:
    return getattr(st, "bridge", None)


def announce(st: "AppState") -> None:
    """Daran findet die Erweiterung das Programm, wenn in settings.json kein Port steht."""
    safefile.write_json(settings_path().with_name("claude_desktop.json"), {"port": instance.ports(st.settings)[0]})


def _open_task(st: "AppState") -> dict | None:
    """Auftrag für Claude Desktop (claude_tasks), der gerade läuft."""
    return next((t for t in reversed(list((getattr(st, "claude_tasks", None) or {}).values()))
                 if t["way"] == "desktop" and t["state"] == "läuft"), None)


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
        place = body.get("place") if isinstance(body.get("place"), dict) else {}
        if same:
            last = now["last"]
            if last and recipe["bodies"] not in (now["recipe"]["bodies"], last["bodies"]):
                now["last"] = None                      # von Hand weitergebaut: der alte Vorschlag passt nicht mehr
            now.update(recipe=recipe, place=place)
            return {"id": ident}
        st.bridge = {"id": secrets.token_hex(6), "recipe": recipe, "place": place, "waiting": [], "last": None}
        announce(st)
        return {"id": st.bridge["id"]}


def api_bridge_model(st: "AppState", body: dict) -> dict:
    with _lock:
        now = _current(st)
        if now is None:
            if task := _open_task(st):
                task["old"] = not body.get("auftrag")   # ältere Erweiterungen kennen nur Gebäude
                raise ValueError(OLD_FOR_TASKS if task["old"] else READ_TASK)
            raise ValueError(NOTHING_OPEN)
        ident, recipe, place = now["id"], now["recipe"], now["place"]
    new = bool(body.get("images"))                      # ältere Erweiterungen können nur Text
    building = claude_prompt.building_json(recipe)
    room = (MAX_REPLY - 40_000 - len(json.dumps(building))) * 3 // 4
    # wartet auf Karte und Luftbild, deshalb ohne Sperre
    about = claude_context.gather(st, recipe, place, images=new, budget=max(60_000, min(claude_context.MAX_IMAGE_BYTES, room)))
    text = "\n\n".join([
        "Gebäude, das gerade im Baukasten von Airportbuilder offen ist. Änderungen schlägst du mit "
        "gebaeude_aendern vor; der Nutzer setzt sie dort ein oder verwirft sie."
        + (" Sieh dir jeden Vorschlag danach mit gebaeude_ansicht an, vergleiche ihn mit Fotos und Luftbild und bessere nach." if new else ""),
        *([] if new else [OLD_EXTENSION]),
        claude_prompt.AXES, claude_prompt.RULES, about["text"], "Aktuelles Gebäude:\n" + building])
    return {"id": ident, "text": text, "images": about["images"]}


def api_bridge_view(st: "AppState", body: dict) -> dict:
    """Bilder des letzten Vorschlags oder des Stands im Baukasten."""
    with _lock:
        now = _current(st)
        if now is None or now["id"] != body.get("id"):
            raise ValueError(CLOSED)
        last = now["last"] if body.get("which") != "baukasten" else None
        recipe = last or now["recipe"]
    what = "dein letzter Vorschlag" if last else "der Stand im Baukasten"
    return {"images": [claude_views.image(st, recipe, f"Sechs Ansichten, gezeigt ist {what}. Jede Ansicht hat ihren eigenen Maßstab.")]}


def api_bridge_propose(st: "AppState", body: dict) -> dict:
    with _lock:
        now = _current(st)
        if now is None or now["id"] != body.get("id"):
            raise ValueError(CLOSED)
        change = body.get("change")
        if not isinstance(change, dict):
            raise ValueError("Der Vorschlag ist leer.")
        base = now["recipe"]
        if change.get("auf_letztem_vorschlag"):
            if now["last"] is None:
                raise ValueError("Es gibt keinen Vorschlag, auf dem du aufbauen kannst. Bitte gebaeude_lesen noch einmal aufrufen und vom "
                                 "Stand im Baukasten ausgehen.")
            base = {**now["recipe"], "bodies": now["last"]["bodies"]}
        new, notes, summary = claude_prompt.apply(base, change)
        now["last"] = new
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
          "/api/bridge/view": api_bridge_view, "/api/bridge/propose": api_bridge_propose, "/api/bridge/poll": api_bridge_poll,
          "/api/claude_extension": api_claude_extension}
