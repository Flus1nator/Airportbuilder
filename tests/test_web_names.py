"""Doppelte Namen: In den Skripten der Oberfläche ersetzt eine gleichnamige Funktion still die erste."""
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "airportbuilder" / "web"


def _twice(files, pattern) -> dict[str, list[str]]:
    found = defaultdict(list)
    for f in files:
        for name in re.findall(pattern, f.read_text(encoding="utf-8"), re.M):
            found[name].append(f.name)
    return {n: where for n, where in found.items() if len(where) > 1}


def test_no_script_replaces_a_function_of_another():
    """0.13.0: drawSelection aus orthotiles.js ersetzte die des Textur-Editors, dessen Auswahl blieb unsichtbar."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    scripts = [WEB / n for n in re.findall(r'<script src="/static/([\w.-]+\.js)"', page)]        # Module haben eigene Namen
    assert len(scripts) > 10
    assert _twice(scripts, r"^(?:async )?function\*? (\w+)") == {}


def test_no_helper_of_the_browser_tests_replaces_another():
    assert _twice(sorted((ROOT / "tests" / "e2e").glob("ui_*.py")), r"^    def (?!__init__)(\w+)") == {}
