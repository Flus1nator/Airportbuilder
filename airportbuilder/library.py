"""Findet Laminar-Library-Facades (library.txt) und ordnet sie Gebäudetypen zu."""

from __future__ import annotations

import json
import os
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

EXPORT_KEYWORDS = {"EXPORT", "EXPORT_EXTEND", "EXPORT_RATIO", "EXPORT_BACKUP"}

# Facades, die keine Gebäude sind
NON_BUILDING = re.compile(
    r"fence|wall|jetway|bridge|joint|roof_|railing|barrier|hedge|curb|sign|light|"
    r"marking|blast|pipe|column|entrance|canopy|tent|parking|road|tank|cone",
    re.IGNORECASE,
)

# Pro Kategorie: geordnete Liste regulärer Ausdrücke; die erste Liste mit Treffern gewinnt.
DEFAULT_PREFERENCES: dict[str, list[str]] = {
    "terminal": [r"Terminal_kit/.*term_building_(Levels|Tall|BigHall|Slab)", r"terminal"],
    "hangar": [r"hangar", r"industrial", r"warehouse"],
    "industrial": [r"industrial|warehouse|cargo|factory", r"hangar"],
    "commercial": [r"office|commercial|shop", r"Terminal_kit/.*term_building_Ground"],
    "residential": [r"house|residential|apartment", r"Terminal_kit/.*term_building_Ground"],
    "small": [r"shed|garage|small|hut", r"Terminal_kit/.*term_building_Ground"],
    "tower": [r"Terminal_kit/.*term_building_Tall", r"tower"],
    "generic": [r"Terminal_kit/.*term_building_Ground", r"building|office|industrial|hangar|terminal"],
}


@dataclass
class FacadeLibrary:
    facades: list[str] = field(default_factory=list)
    preferences: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_PREFERENCES))
    overrides: dict[str, list[str]] = field(default_factory=dict)

    def building_facades(self) -> list[str]:
        return [f for f in self.facades if not NON_BUILDING.search(f.rsplit("/", 1)[-1])]

    def candidates(self, category: str) -> list[str]:
        if self.overrides.get(category):
            return list(self.overrides[category])
        pool = self.building_facades()
        for pattern in self.preferences.get(category, []) + self.preferences["generic"]:
            rx = re.compile(pattern, re.IGNORECASE)
            hits = sorted(f for f in pool if rx.search(f))
            if hits:
                return hits
        return []

    def choose(self, category: str, seed: str | int) -> str | None:
        """Deterministische Auswahl, damit gleiche Gebäude bei jedem Lauf gleich aussehen."""
        cands = self.candidates(category)
        if not cands:
            return None
        return cands[zlib.crc32(str(seed).encode()) % len(cands)]


def parse_library_txt(path: os.PathLike | str) -> list[str]:
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            tok = line.split()
            if len(tok) >= 3 and tok[0] in EXPORT_KEYWORDS:
                virt = tok[2] if tok[0] == "EXPORT_RATIO" and len(tok) >= 4 else tok[1]
                if virt.lower().endswith(".fac"):
                    out.append(virt)
    return out


def scan_xplane_library(xplane_root: os.PathLike | str) -> list[str]:
    base = Path(xplane_root) / "Resources" / "default scenery"
    found: set[str] = set()
    if base.is_dir():
        for lib in base.glob("*/library.txt"):
            found.update(parse_library_txt(lib))
    return sorted(found)


def load_library(xplane_root: os.PathLike | str, mapping_file: os.PathLike | str | None = None) -> FacadeLibrary:
    lib = FacadeLibrary(facades=scan_xplane_library(xplane_root))
    if mapping_file and Path(mapping_file).is_file():
        data = json.loads(Path(mapping_file).read_text(encoding="utf-8"))
        lib.overrides = {k: (v if isinstance(v, list) else [v]) for k, v in data.items()}
    return lib
