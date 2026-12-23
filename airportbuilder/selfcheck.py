"""Selbsttest des fertigen Programms:  Airportbuilder --self-check <ICAO> <Bericht.json>

Startet den Server wie im Normalbetrieb und ruft über HTTP dieselben Adressen auf wie die Oberfläche:
Seite, 3D-Bibliothek, Werkzeugprüfung und 3D-Szene samt aller Modelle. Ändert keine Szenerie."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def self_check(icao: str, report: str) -> int:
    from .server import start_server
    srv, st, url = start_server()
    base = url.split("/?")[0]
    out: dict = {"errors": []}

    def call(path: str, body: dict | None = None) -> bytes:
        req = urllib.request.Request(base + path, headers={"X-Token": st.token},
                                     data=None if body is None else json.dumps(body).encode("utf-8"))
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=300) as r:
                return r.read()
        except urllib.error.HTTPError as ex:
            text = ex.read().decode("utf-8", "replace")
            out["errors"].append(f"{path.split('?')[0]}: HTTP {ex.code} {text[:500]}")
            return b"{}"

    try:
        page = call("/").decode("utf-8")
        files = ["/static/" + p for p in ("app.js", "airports.js", "library.js", "texedit.js", "viewer.js", "replace.js", "fotobau.js", "autobau.js", "xpimport.js", "style.css")]
        out["page"] = "<html" in page and all(len(call(f)) > 1000 for f in files)
        out["tools"] = json.loads(call("/api/tools_check", {}))
        project = {"icao": icao, "buildings": [], "base": {"kind": "default", "choices": {}}}
        scene = json.loads(call("/api/scene", {"project": project}))
        items = scene.get("base") or []
        out["models"] = len(items)
        out["buildings"] = sum(1 for b in items if b["building"])
        refs = {p["ref"] for b in items for p in b["parts"]} | {o["ref"] for o in scene.get("objects") or []}
        out["meshes"] = sum(1 for r in sorted(refs) if call("/api/mesh?ref=" + urllib.parse.quote(r)) != b"{}")
        # Gebäude aus Fotos: Schrift, Fenster und alle Materialien brauchen mitgelieferte Dateien
        recipe = json.loads(call("/api/photo_start", {})).get("recipe") or {}
        if recipe:
            recipe["bodies"][0]["faces"] = {
                "w0": {"items": [{"type": "text", "text": "Ü", "rect": [1, 1, 3, 1]}, {"type": "window", "rect": [5, 1, 2, 1]}]},
                "w1": {"mat": "ziegel"}, "w2": {"mat": "trapez"}, "roof": {"mat": "dachziegel"}}
            out["photo_faces"] = len(json.loads(call("/api/photo_scene", {"recipe": recipe})).get("faces") or [])
            out["auto_share"] = _auto_check(call, recipe)
    except Exception as ex:  # noqa: BLE001
        out["errors"].append(f"{type(ex).__name__}: {ex}")
    finally:
        srv.shutdown()
    out["log"] = st.log_lines
    Path(report).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if out["errors"] or not out.get("page") else 0


def _auto_check(call, recipe: dict) -> float:
    """Erzeugung aus Fotos anlaufen lassen: Netz, OpenCV und Rechenprozesse müssen im fertigen Programm arbeiten."""
    import base64
    import io
    import time
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (480, 320), (110, 170, 230))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 200, 480, 320), fill=(95, 95, 95))
    d.rectangle((90, 120, 390, 215), fill=(225, 222, 215), outline=(60, 60, 60), width=3)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    p = json.loads(call("/api/photo_add", {"name": "test.png", "data": base64.b64encode(buf.getvalue()).decode()}))
    call("/api/auto_start", {"recipe": recipe, "photos": [p], "sure_roof": True})
    end, s = time.monotonic() + 200, {}
    while time.monotonic() < end:
        s = json.loads(call("/api/auto_status", {}))
        if s.get("done") or s.get("share", 0) > .3:
            break
        time.sleep(1)
    if s.get("error"):
        raise RuntimeError("Gebäude aus Fotos: " + s["error"])
    call("/api/auto_cancel", {})
    while time.monotonic() < end and not json.loads(call("/api/auto_status", {})).get("done"):
        time.sleep(.5)
    return s.get("share", 0)


def net_check(report: str) -> int:
    """Airportbuilder --net-check <Bericht.json>: Update-Suche und Werkzeug-Download über das Internet."""
    from . import tools, update
    out: dict = {"errors": [], "log": []}
    try:                                    # OpenCV braucht auf fremden Distributionen alle Bibliotheken im Programm
        import numpy as np
        from . import vision
        out["vision"] = list(vision.classes(np.zeros((240, 320, 3), np.uint8), 320).shape)
    except Exception as ex:  # noqa: BLE001
        out["errors"].append(f"Bilderkennung: {ex}")
    try:
        out["update"] = update.check()["latest"]
    except urllib.error.HTTPError as ex:
        # GitHub begrenzt Abfragen je Adresse; eine Antwort heißt trotzdem: Die Verbindung steht
        out["update"] = f"HTTP {ex.code}"
        if ex.code not in (403, 429):
            out["errors"].append(f"Update-Suche: HTTP {ex.code}")
    except Exception as ex:  # noqa: BLE001
        out["errors"].append(f"Update-Suche: {ex}")
    try:
        out["missing"] = tools.download(out["log"].append)["missing"]
        if out["missing"]:
            out["errors"].append("Werkzeuge fehlen nach dem Download")
    except Exception as ex:  # noqa: BLE001
        out["errors"].append(f"Werkzeug-Download: {ex}")
    Path(report).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if out["errors"] else 0
