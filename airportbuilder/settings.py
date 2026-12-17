"""X-Plane-Installation finden und Einstellungen speichern."""

from __future__ import annotations

import json
import os
from pathlib import Path


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "Airportbuilder" / "settings.json"


def load_settings() -> dict:
    p = settings_path()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


def is_xplane_root(path: os.PathLike | str) -> bool:
    p = Path(path)
    return (p / "Global Scenery" / "Global Airports").is_dir() or (p / "Resources" / "default scenery").is_dir()


def detect_xplane_roots() -> list[Path]:
    """X-Plane 12 schreibt seine Installationspfade nach %LOCALAPPDATA%/x-plane_install_12.txt."""
    roots: list[Path] = []
    bases = [os.environ.get("LOCALAPPDATA"), os.path.join(Path.home(), ".x-plane"),
             os.path.join(Path.home(), "Library", "Preferences")]
    for base in filter(None, bases):
        f = Path(base) / "x-plane_install_12.txt"
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line and is_xplane_root(line) and Path(line) not in roots:
                    roots.append(Path(line))
    for guess in (r"C:\X-Plane 12", r"D:\X-Plane 12", r"E:\X-Plane 12",
                  r"C:\Program Files (x86)\Steam\steamapps\common\X-Plane 12",
                  os.path.join(Path.home(), "X-Plane 12"),
                  os.path.join(Path.home(), ".local", "share", "Steam", "steamapps", "common", "X-Plane 12"),
                  os.path.join(Path.home(), ".steam", "steam", "steamapps", "common", "X-Plane 12")):
        if is_xplane_root(guess) and Path(guess) not in roots:
            roots.append(Path(guess))
    return roots
