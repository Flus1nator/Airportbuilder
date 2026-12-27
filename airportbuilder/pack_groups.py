"""Deepdive: Ordnung der Objekte. Bereich eines Pakets, Art eines Objekts und selbst gebildete Gruppen über Pakete hinweg."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from . import safefile
from .settings import settings_path

if TYPE_CHECKING:
    from .pack_items import PackInfo

MARK = "airportbuilder_gruppen.json"        # liegt in Paketen, deren Objekte alle zu einer Gruppe gehören
OWN = "d:"                                  # Kennung selbst gebildeter Gruppen
# Art eines Objekts nach seinem Dateinamen, der erste Treffer gilt
_KINDS = [(name, re.compile(words, re.IGNORECASE)) for name, words in (
    ("Bäume und Pflanzen", r"tree|baum|forest|bush|hedge|veget|plant_|palm|grass"),
    ("Brücken", r"bridge|br(ue|ü)cke|viaduct|overpass"),
    ("Fahrzeuge und Schiffe", r"vehicle|\bcars?\b|_cars?[_./]|truck|\bbus|ship|boat|vessel|ferry|train|wagon|aircraft|plane_|tug|cart"),
    ("Lampen und Masten", r"light(?!house)|lamp|laterne|pole|mast|pylon|antenna|radio|flood"),
    ("Zäune und Mauern", r"fence|zaun|wall_|mauer|barrier|guardrail"),
    ("Industrie", r"industr|factory|fabrik|silo|tank|chimney|schornstein|refinery|power|cooling|crane|kran|gasometer|warehouse|chem|wind_?turb|windmill|turbine"),
    ("Türme", r"tower|turm|church|kirche|cathedral|lighthouse|minar"),
    ("Flughafengebäude", r"terminal|hangar|jetway|airport|control_|fire_station|gate"),
    ("Häuser", r"house|haus|residen|apart|villa|cottage|suburb|hotel|school|shop|office|urban|commercial|building|gebaeude|gebäude|halle|\.fac$"),
)]


def kind_of(path: str, name: str = "") -> str:
    path = path.replace("\\", "/")
    for source in (path.rsplit("/", 1)[-1] + " " + name, path):
        for label, words in _KINDS:
            if words.search(source):
                return label
    return "Sonstige Objekte"


def area_of(folder: Path, own: bool, kind: str) -> str:
    """Bereich eines Pakets, die Ebene über den Paketen."""
    name = folder.name.lower()
    if own or "landmark" in name:
        return "Landmarken"
    if kind == "airport" or name.startswith("airportbuilder_"):
        return "Flughäfen"
    if "simheaven" in name or "x-world" in name or "overlay" in name:
        return "Umgebung"
    return "Weitere Szenerien"


def _file() -> Path:
    return settings_path().with_name("deepdive_gruppen.json")


def load() -> dict[str, dict]:
    """{Kennung: {"name", "members": ["<Paketordner>|<Schlüssel>"]}}"""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save(groups: dict[str, dict]) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    safefile.write_json(f, {k: v for k, v in groups.items() if v["members"]})


def release(members: Iterable[str]) -> dict[str, dict]:
    """Objekte aus ihren selbst gebildeten Gruppen nehmen."""
    gone, groups = set(members), load()
    for g in groups.values():
        g["members"] = [m for m in g["members"] if m not in gone]
    _save(groups)
    return groups


def store(name: str, members: Iterable[str]) -> str:
    """Gruppe anlegen oder unter demselben Namen ergänzen. Ein Objekt steht nur in einer Gruppe."""
    members = list(dict.fromkeys(members))
    groups = release(members)
    ident = next((k for k, g in groups.items() if g["name"].lower() == name.lower()), OWN + uuid.uuid4().hex[:10])
    groups.setdefault(ident, {"name": name, "members": []})["members"] += members
    _save(groups)
    return ident


def pack_group(folder: Path) -> str:
    """Name der Gruppe, zu der alle Objekte dieses Pakets gehören, sonst ""."""
    try:
        d = json.loads((Path(folder) / MARK).read_text(encoding="utf-8"))
        return str(d.get("all") or "")[:80]
    except (OSError, ValueError, AttributeError):
        return ""


def assign(info: "PackInfo") -> dict[str, tuple[str, str]]:
    """{Schlüssel: (Kennung, Name)} der Gruppen, die im Deepdive gebildet wurden."""
    head, out = info.folder.name.lower() + "|", {}
    if name := pack_group(info.folder):
        out = {i.key: ("p:" + info.folder.name, name) for i in info.items}
    for ident, g in load().items():
        out.update({m[len(head):]: (ident, g["name"]) for m in g["members"] if m.lower().startswith(head)})
    return out


def member(info: "PackInfo", key: str) -> str:
    return f"{info.folder.name}|{key}"
