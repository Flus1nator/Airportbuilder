"""Weitere Bildanbieter aus einer privaten Anbieterdatei.

Der Airportbuilder liefert nur frei nutzbare Luftbilddienste mit. Wer andere Anbieter nutzen möchte, erzeugt einmal
eine JSON-Datei aus seiner Ortho4XP-Installation (ortho4xp_import.py) oder lädt eine vorhandene. Der Inhalt bleibt in den Einstellungen auf diesem Rechner. Aufbau:

    {"airportbuilder_anbieter": 1, "anbieter": [
      {"key": "BEISPIEL", "title": "Beispiel", "credit": "© Beispiel", "url": "https://example.org/{z}/{x}/{y}.jpg",
       "max_zl": 19, "area": [süd, west, nord, ost]}]}

Platzhalter der Adresse: {z} {x} {y} {quadkey} und {switch:a,b,c} für mehrere Server. Mit "layer" ist sie ein WMS-Dienst
in Web Mercator. "max_zl", "credit", "layer" und "area" dürfen fehlen. Neue Anbieter sind aus, bis man sie einschaltet."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .ortho_sources import SOURCES, WORLD, Source

HOLDER = re.compile(r"\{(z|x|y|quadkey|switch:[^{}]+)\}")
TAKEN = {p.key for s in SOURCES for p in (s, *s.parts)}


def check(d: dict) -> Source:
    """Quelle zu einem Eintrag; ValueError sagt, was daran nicht stimmt."""
    if not isinstance(d, dict):
        raise ValueError("Eintrag ist kein Anbieter")
    key, title, url, layer = (str(d.get(k) or "").strip() for k in ("key", "title", "url", "layer"))
    name = title or key or "Eintrag ohne Namen"
    if not re.fullmatch(r"[A-Z]{2,12}", key) or key in TAKEN:      # steht im Dateinamen vor der Detailstufe
        raise ValueError(f"{name}: „key“ muss aus 2 bis 12 Großbuchstaben bestehen und darf nicht vergeben sein")
    if not re.match(r"https?://[^/\s]+", url) or re.search(r"[{}\s]", HOLDER.sub("", url)):
        raise ValueError(f"{name}: Adresse ist ungültig")
    found = {m.partition(":")[0] for m in HOLDER.findall(url)}
    if not layer and not ("quadkey" in found or {"x", "y", "z"} <= found):
        raise ValueError(f"{name}: In der Adresse fehlen Platzhalter")
    try:
        top = int(d.get("max_zl") or 19)
        area = tuple(float(v) for v in d.get("area") or WORLD)
        fits = 15 <= top <= 19 and len(area) == 4 and -90 < area[0] < area[2] < 90 and -180 <= area[1] < area[3] <= 180
    except (TypeError, ValueError):
        fits = False
    if not fits:
        raise ValueError(f"{name}: „max_zl“ (15 bis 19) oder „area“ (Süd, West, Nord, Ost) ist ungültig")
    return Source(key, title or key, url, (area,), str(d.get("credit") or title or key), max_zl=top, layer=layer, extern=True)


def read(text: str) -> list[dict]:
    """Inhalt der Datei prüfen und in der Form für die Einstellungen zurückgeben."""
    try:
        d = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        raise ValueError("Das ist keine Anbieterdatei.") from None
    if not isinstance(d, dict) or d.get("airportbuilder_anbieter") != 1 or not isinstance(d.get("anbieter"), list) or not d["anbieter"]:
        raise ValueError("Das ist keine Anbieterdatei.")
    keys = [check(p).key for p in d["anbieter"]]
    if len(set(keys)) < len(keys):
        raise ValueError("In der Anbieterdatei kommt ein „key“ doppelt vor.")
    return d["anbieter"]


def write(entries: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"airportbuilder_anbieter": 1, "anbieter": entries}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def external(settings: dict) -> tuple[Source, ...]:
    """Die gespeicherten Anbieter; von Hand verdorbene Einträge fallen weg."""
    out = {}
    for d in settings.get("ortho_providers") or ():
        try:
            s = check(d)
        except ValueError:
            continue
        out.setdefault(s.key, s)
    return tuple(out.values())
