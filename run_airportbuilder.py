"""Startpunkt für die Windows-exe (PyInstaller). Entspricht `python -m airportbuilder`."""
import multiprocessing
import os
import sys

from airportbuilder.cli import main


def system_libraries(env) -> None:
    """Fremde Programme (Browser, /bin/sh) sollen die Bibliotheken des Systems laden, nicht die mitgelieferten.

    PyInstaller stellt unter Linux den Programmordner in LD_LIBRARY_PATH voran. Auf Arch fand /bin/sh dort eine
    ältere readline und brach ab, der Browser öffnete sich nicht. LD_LIBRARY_PATH_ORIG bleibt für update.py stehen."""
    before = env.get("LD_LIBRARY_PATH_ORIG")
    if before is None:
        env.pop("LD_LIBRARY_PATH", None)
    else:
        env["LD_LIBRARY_PATH"] = before


if __name__ == "__main__":
    multiprocessing.freeze_support()     # Rechenprozesse für „Gebäude aus Fotos“ in der fertigen exe
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        system_libraries(os.environ)
    sys.exit(main())
