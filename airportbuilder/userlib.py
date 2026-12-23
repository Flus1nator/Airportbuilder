"""Eigene Gebäudebibliothek: gespeicherte Gebäude und Modelle, an jedem Airport wiederverwendbar.

Je Eintrag ein Ordner mit item.json. Modelle aus der X-Plane-Library werden nur als Verweis gespeichert;
Modelle aus Paketen, Importe und alles mit bearbeiteter Textur liegen als vollständige Kopie dabei. Die
Originale bleiben dadurch immer unverändert. Im Projekt heißen solche Modelle
"airportbuilder_library/<id>/<datei>", und genau dorthin werden sie beim Bauen ins Paket kopiert."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from .settings import load_settings, settings_path

if TYPE_CHECKING:
    from .buildings import Building
    from .library import FacadeLibrary

PREFIX = "airportbuilder_library"
RECIPE = "vorlage.json"         # Vorlage und Fotos eines Gebäudes aus Fotos (gehören nicht ins Szeneriepaket)
_REF = re.compile(rf"^{PREFIX}/([A-Za-z0-9_-]+)/([^/\\]+)$")
_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def default_dir() -> Path:
    return settings_path().parent / "library"


def base_dir() -> Path:
    d = str(load_settings().get("library_dir") or "").strip()
    return Path(d) if d else default_dir()


def check_dir(path: str) -> Path:
    """Gewählten Ordner prüfen (anlegen, beschreibbar?)."""
    p = Path(path.strip().strip('"')) if path.strip() else default_dir()
    if not p.is_absolute():
        raise ValueError("Bitte den vollständigen Pfad des Bibliotheksordners angeben.")
    try:
        p.mkdir(parents=True, exist_ok=True)
        test = p / f".schreibtest_{uuid.uuid4().hex[:6]}"
        test.write_text("", encoding="utf-8")
        test.unlink()
    except OSError as ex:
        raise ValueError(f"In den Bibliotheksordner {p} lässt sich nicht schreiben ({ex.strerror or ex}).") from ex
    return p


def new_id() -> str:
    return "m" + uuid.uuid4().hex[:10]


def item_dir(iid: str, base: Path | None = None) -> Path:
    if not _ID.match(iid or ""):
        raise ValueError("Ungültiger Bibliothekseintrag.")
    return (base or base_dir()) / iid


def ref(iid: str, name: str) -> str:
    return f"{PREFIX}/{iid}/{name}"


def ref_id(path: str | None) -> str | None:
    m = _REF.match(path or "")
    return m.group(1) if m else None


def load_item(iid: str) -> dict:
    try:
        return json.loads((item_dir(iid) / "item.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise ValueError("Der Eintrag ist in der eigenen Bibliothek nicht (mehr) vorhanden.") from ex


def items() -> list[dict]:
    out = []
    try:
        dirs = [d for d in base_dir().iterdir() if d.is_dir() and _ID.match(d.name)]
    except OSError:
        return out
    for d in dirs:
        try:
            it = json.loads((d / "item.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(it, dict) and it.get("ring"):
            it["id"] = d.name                       # Ordner könnte von Hand kopiert worden sein
            for k in ("facade", "obj"):
                it[k] = _own(it.get(k), d.name)
            it["parts"] = [_own(p, d.name) for p in it.get("parts") or []]
            out.append(it)
    return sorted(out, key=lambda i: str(i.get("name", "")).lower())


def _own(path: str | None, iid: str) -> str | None:
    m = _REF.match(path or "")
    return ref(iid, m.group(2)) if m else path


def write_item(folder: Path, item: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "item.json.neu"
    tmp.write_text(json.dumps(item, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, folder / "item.json")


def commit(item: dict, staging: Path | None) -> dict:
    """Fertigen Eintrag übernehmen. staging: Ordner mit den kopierten Dateien (oder None bei Verweisen).
    Ein vorhandener Eintrag gleicher ID wird erst ersetzt, wenn der neue vollständig ist."""
    target = item_dir(item["id"])
    item.setdefault("created", time.strftime("%Y-%m-%d %H:%M"))
    if staging is None:
        write_item(target, item)
        return item
    write_item(staging, item)
    old = target.with_name(target.name + "~alt")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)
    try:
        staging.rename(target)
    except OSError:
        if old.exists():
            old.rename(target)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return item


def staging_dir(iid: str) -> Path:
    d = base_dir() / f"{iid}~neu"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    return d


def rename(iid: str, name: str, category: str | None = None, subtype: str | None = None) -> dict:
    it = load_item(iid)
    it["name"] = name.strip() or it["name"]
    if category is not None:
        it["category"], it["subtype"] = category, subtype or ""
    write_item(item_dir(iid), it)
    return it


def delete(iid: str) -> None:
    d = item_dir(iid)
    if (d / "item.json").is_file():
        shutil.rmtree(d)


def copy_all(src: Path, dst: Path) -> int:
    """Einträge in einen neuen Bibliotheksordner kopieren; schon vorhandene bleiben unberührt."""
    n = 0
    if not src.is_dir() or src.resolve() == dst.resolve():
        return 0
    for d in sorted(src.iterdir()):
        if _ID.match(d.name) and (d / "item.json").is_file() and not (dst / d.name).exists():
            shutil.copytree(d, dst / d.name)
            n += 1
    return n


# ------------------------------------------------------------------ Verwendung

def register(lib: "FacadeLibrary") -> None:
    """Dateien der eigenen Bibliothek auffindbar machen (ohne sie bei der automatischen Wahl anzubieten)."""
    for k in [k for k in lib.real_paths if k.startswith(PREFIX + "/")]:
        del lib.real_paths[k]
    lib.assets = None
    try:
        dirs = [d for d in base_dir().iterdir() if d.is_dir() and _ID.match(d.name) and (d / "item.json").is_file()]
    except OSError:
        return
    for d in dirs:
        for f in d.iterdir():
            if f.suffix.lower() in (".obj", ".fac", ".agp"):
                lib.real_paths[ref(d.name, f.name)] = [f]


def drop_missing(buildings: list["Building"], lib: "FacadeLibrary") -> list[str]:
    """Modelle, die in der eigenen Bibliothek fehlen: wieder automatisch wählen lassen."""
    lost = []
    for b in buildings:
        main = b.obj or b.facade
        if ref_id(main) and main not in lib.real_paths:
            b.obj = b.facade = None
            b.parts = []
            lost.append(b.name or b.osm_id)
    return lost


def copy_used(buildings: Iterable["Building"], out: Path) -> int:
    """Verwendete eigene Modelle ins Szeneriepaket kopieren; Reste früherer Bauten verschwinden."""
    ids = {i for b in buildings for p in (b.obj, b.facade, *b.parts) if (i := ref_id(p))}
    target = out / PREFIX
    if target.is_dir():
        shutil.rmtree(target)
    for i in sorted(ids):
        shutil.copytree(item_dir(i), target / i, ignore=shutil.ignore_patterns("item.json", RECIPE, "foto_*"))
    return len(ids)
