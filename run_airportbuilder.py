"""Startpunkt für die Windows-exe (PyInstaller). Entspricht `python -m airportbuilder`."""
import multiprocessing
import sys

from airportbuilder.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()     # Rechenprozesse für „Gebäude aus Fotos“ in der fertigen exe
    sys.exit(main())
