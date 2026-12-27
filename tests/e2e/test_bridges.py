"""Brücken und Gelände mit Claude im Reiter „Tools“: Auftrag, Vorschlag, einsetzen und zurücknehmen."""
import pytest

from airportbuilder import claude_bridges, scenery_ini

from ..terrain_fixture import REL, ortho_pack, way
from .test_claude_tasks import answer, keyed  # noqa: F401

BRIDGE = {"name": "Kanalbrücke", "id": "b7", "start_m": 106, "end_m": 106, "under_m": 96, "reason": "Die Rampen fehlen."}


@pytest.fixture
def tile(app, monkeypatch):
    monkeypatch.setattr(claude_bridges, "_ask", lambda st, query, wait=60: {"elements": [way()]})
    pack = ortho_pack(app.root / "Custom Scenery")
    scenery_ini.register(app.root, [pack], "bottom")
    return pack / REL


def propose(ui) -> None:
    ui.set_claude_way("prompt")
    ui.area("tools")
    ui.look_at(51.54, 7.451, 15)
    ui.task_open("tools")
    assert "1 Brücke mit Höhenprofil" in ui.text("#ct-parts")
    ui.task_start("Bitte die Kanalbrücke anpassen")
    ui.task_read(answer(BRIDGE))
    ui.task_wait(1)
    ui.page.locator("#ct-list .ct-name").first.click()
    ui.task_take()


def test_bridge_changes_the_terrain_after_the_import(app, ui, tile):
    before = tile.read_bytes()
    propose(ui)
    assert tile.read_bytes() == before
    ui.tool_import()
    ui.idle()
    assert tile.read_bytes() != before
    change, = [c for c in app.changes() if c["title"].startswith("Gelände")]
    ui.click("#ct-close")
    ui.tool_undo(change["id"])
    assert tile.read_bytes() == before


def test_proposal_can_be_taken_back_before_the_import(app, ui, tile):
    before = tile.read_bytes()
    propose(ui)
    ui.answer("Später")
    ui.idle()
    ui.task_undo()
    ui.idle()
    assert tile.read_bytes() == before and not [c for c in app.changes() if c["title"].startswith("Gelände")]
