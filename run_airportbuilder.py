"""Startpunkt für die Windows-exe (PyInstaller). Entspricht `python -m airportbuilder`."""
import sys

from airportbuilder.cli import main

if __name__ == "__main__":
    sys.exit(main())
