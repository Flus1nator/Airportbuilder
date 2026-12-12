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
    r"marking|blast|pipe|column|entrance|canopy|tent|parking|road|tank|cone|sidewalk|beam|"
    r"speed_bump|guardrail|wire|pier|door|parts|side_shed",
    re.IGNORECASE,
)

# Pro Kategorie: geordnete Liste regulärer Ausdrücke; die erste Liste mit Treffern gewinnt.
# Die Pfade entsprechen der X-Plane-12-Library (Resources/default scenery/*/library.txt).
DEFAULT_PREFERENCES: dict[str, list[str]] = {
    "terminal": [r"Terminal_kit/term_building_(Levels|Tall|BigHall|Slab)", r"Modern_Airports/Facades/terminal_",
                 r"terminal"],
    "hangar": [r"lib/airport/hangars/flat/[a-z]+_\d+\.fac", r"Common_Elements/Hangars/", r"hangar"],
    "industrial": [r"lib/airport/buildings/warehouses/(flat|cargo)/", r"Misc_Buildings/.*Warehouse",
                   r"industrial|warehouse"],
    "office": [r"lib/airport/buildings/offices/", r"Misc_Buildings/White_Office", r"office"],
    "commercial": [r"lib/airport/buildings/utility/flat_building_", r"lib/buildings/facades/commercial/low_",
                   r"commercial"],
    "residential": [r"lib/buildings/facades/commercial/low_", r"lib/airport/buildings/utility/flat_building_"],
    "small": [r"lib/airport/buildings/utility/flat_building_", r"garage"],
    "tower": [r"lib/airport/buildings/offices/", r"Terminal_kit/term_building_Tall"],
    "generic": [r"lib/airport/buildings/utility/flat_building_", r"Terminal_kit/term_building_Ground",
                r"building|office|industrial|hangar|terminal"],
}

# Facade-Familien mit fester Spannweite im Pfad: passende Größe zum Grundriss wählen.
SIZED_FACADES: dict[str, str] = {
    "hangar": r"lib/airport/hangars/gabled/uni_(\d+)m/",
    "small": r"lib/airport/buildings/utility/garage/(\d+)m/",
}
# Objekte (OBJ) für Kategorien, die besser als Einzelobjekt dargestellt werden; Zahl = Höhe in m.
SIZED_OBJECTS: dict[str, list[str]] = {
    "tower": [r"lib/airport/European_Airports/towers/Germany_(\d+)m\.obj$",
              r"lib/airport/European_Airports/towers/(\d+)m\.obj$"],
}


def _pick_sized(paths: list[str], pattern: str, target: float, seed: str | int, tolerance: float = 1.15) -> str | None:
    """Wählt aus einer Familie (Größe im Pfad) die größte Größe <= target*tolerance, sonst die kleinste."""
    rx = re.compile(pattern, re.IGNORECASE)
    by_size: dict[int, list[str]] = {}
    for p in paths:
        m = rx.search(p)
        if m:
            by_size.setdefault(int(m.group(1)), []).append(p)
    if not by_size:
        return None
    fitting = [s for s in by_size if s <= target * tolerance]
    size = max(fitting) if fitting else min(by_size)
    variants = sorted(by_size[size])
    return variants[zlib.crc32(str(seed).encode()) % len(variants)]


@dataclass
class FacadeLibrary:
    facades: list[str] = field(default_factory=list)
    objects: list[str] = field(default_factory=list)
    preferences: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_PREFERENCES))
    overrides: dict[str, list[str]] = field(default_factory=dict)

    def building_facades(self) -> list[str]:
        return [f for f in self.facades if not NON_BUILDING.search(f)]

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

    def choose_object(self, category: str, size: float, seed: str | int) -> str | None:
        if self.overrides.get(category + "_object"):
            return self.overrides[category + "_object"][0]
        for pattern in SIZED_OBJECTS.get(category, []):
            pick = _pick_sized(self.objects, pattern, size, seed, tolerance=1.0)
            if pick:
                return pick
        return None

    def choose(self, category: str, seed: str | int, width_m: float | None = None) -> str | None:
        """Deterministische Auswahl, damit gleiche Gebäude bei jedem Lauf gleich aussehen."""
        if width_m and category in SIZED_FACADES and not self.overrides.get(category):
            pick = _pick_sized(self.building_facades(), SIZED_FACADES[category], width_m, seed)
            if pick:
                return pick
        cands = self.candidates(category)
        if not cands:
            return None
        return cands[zlib.crc32(str(seed).encode()) % len(cands)]


def parse_library_txt(path: os.PathLike | str, ext: str = ".fac") -> list[str]:
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            tok = line.split()
            if len(tok) >= 3 and tok[0] in EXPORT_KEYWORDS:
                virt = tok[2] if tok[0] == "EXPORT_RATIO" and len(tok) >= 4 else tok[1]
                if virt.lower().endswith(ext):
                    out.append(virt)
    return out


def scan_xplane_library(xplane_root: os.PathLike | str, ext: str = ".fac") -> list[str]:
    base = Path(xplane_root) / "Resources" / "default scenery"
    found: set[str] = set()
    if base.is_dir():
        for lib in base.glob("*/library.txt"):
            found.update(parse_library_txt(lib, ext))
    return sorted(found)


def load_library(xplane_root: os.PathLike | str, mapping_file: os.PathLike | str | None = None) -> FacadeLibrary:
    lib = FacadeLibrary(facades=scan_xplane_library(xplane_root), objects=scan_xplane_library(xplane_root, ".obj"))
    if mapping_file and Path(mapping_file).is_file():
        data = json.loads(Path(mapping_file).read_text(encoding="utf-8"))
        lib.overrides = {k: (v if isinstance(v, list) else [v]) for k, v in data.items()}
    return lib
