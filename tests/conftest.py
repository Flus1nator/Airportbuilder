import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    if shard := os.environ.get("AB_SHARD"):              # „2/4“: dieser Rechner macht jeden vierten Test ab dem zweiten
        n, of = map(int, shard.split("/"))
        items[:] = items[n - 1::of]


@pytest.fixture(autouse=True)
def own_settings_folder(tmp_path, monkeypatch):
    """Einstellungen und Änderungsprotokoll der Tests nie im echten Ordner ablegen."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
