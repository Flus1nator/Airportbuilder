import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def own_settings_folder(tmp_path, monkeypatch):
    """Einstellungen und Änderungsprotokoll der Tests nie im echten Ordner ablegen."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
