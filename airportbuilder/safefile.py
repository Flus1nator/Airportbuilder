"""JSON-Dateien so speichern, dass nie eine halbe liegen bleibt, und beschädigte beiseitelegen."""

from __future__ import annotations

import json
import os
import threading
from itertools import count
from pathlib import Path

_lock = threading.RLock()      # der Server schreibt aus mehreren Threads in dieselbe .neu-Datei


def write_json(path: Path, data, indent: int | None = None, private: bool = False) -> None:
    """Erst vollständig nach <Name>.neu schreiben, dann in einem Schritt an die Stelle der alten Datei.
    private: unter Linux nur für den eigenen Nutzer lesbar."""
    content = json.dumps(data, ensure_ascii=False, indent=indent).encode("utf-8")
    tmp = path.with_name(path.name + ".neu")
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if private:
                tmp.unlink(missing_ok=True)      # die Rechte gelten nur für eine neu angelegte Datei
            with open(tmp, "wb", opener=lambda p, flags: os.open(p, flags, 0o600 if private else 0o666)) as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise


def read_json(path: Path) -> tuple[dict | None, Path | None]:
    """(Daten, beiseitegelegte defekte Datei). Fehlt die Datei, ist beides None.
    Eine defekte Datei wird nie gelöscht, sondern in <Name>.defekt (.defekt2, …) umbenannt."""
    with _lock:
        try:
            content = path.read_bytes()
        except FileNotFoundError:
            return None, None
        try:
            data = json.loads(content.decode("utf-8"))
        except ValueError:
            data = None
        if isinstance(data, dict):
            return data, None
        aside = next(p for n in count(1)
                     if not (p := path.with_name(f"{path.name}.defekt{n if n > 1 else ''}")).exists())
        os.replace(path, aside)
        return None, aside
