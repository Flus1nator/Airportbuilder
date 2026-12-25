"""Statuslisten: Der Server vergibt keinen Status, der nicht in STATES steht (die Oberfläche beschriftet genau diese)."""
import re
from pathlib import Path

import pytest

from airportbuilder import landmark_scan, ortho_api, ortho_tiles, region

PACKAGE = Path(landmark_scan.__file__).parent


@pytest.mark.parametrize("files,pattern,states", [
    (("landmark_scan.py", "landmarks_api.py"), r'"status": ([^,}]*(?:"\w+"[^,}]*)+)', landmark_scan.STATES),
    (("ortho_tiles.py",), r'(?:here = \[|stored\.append|\bst = )(.*)', ortho_tiles.STATES),
    (("region.py",), r'\bstate = (.*)', region.STATES),
    (("ortho_api.py",), r'(?:\.state = |TilePlan\(t, )("\w+")', ortho_api.STATES)])
def test_no_status_outside_the_list(files, pattern, states):
    found = set()
    for name in files:
        for hit in re.findall(pattern, (PACKAGE / name).read_text(encoding="utf-8")):
            hit = re.sub(r'(?<=\w)\["\w+"\]', "", hit)      # Schlüssel wie a["has3d"] sind kein Status
            found |= set(re.findall(r'"([a-z0-9_]+)"', hit))
    assert found and found <= set(states), found - set(states)
