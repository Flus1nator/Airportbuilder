"""Projekt = ein Airport mit bearbeiteten Gebäuden und Layout-Änderungen (als JSON gespeichert)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import safefile
from .aptdat import Airport
from .buildings import Building, DEFAULT_HEIGHTS, categorize, estimate_height, from_osm, refine_category
from .geo import centroid, clean_ring, expand_bbox, oriented_dims, point_in_ring, signed_area_m2
from .net import reason
from .osm import fetch_overpass, parse_overpass
from . import nrw

# Für die Oberfläche: Typen, die man beim Einzeichnen wählen kann
CATEGORY_LABELS = {
    "hangar": "Hangar / Halle",
    "terminal": "Terminal",
    "office": "Bürogebäude",
    "commercial": "Zweckbau / Vereinsheim",
    "industrial": "Lager / Industrie",
    "residential": "Haus",
    "small": "Garage / Schuppen",
    "tower": "Tower",
    "generic": "Sonstiges",
}

Log = Callable[[str], None]


@dataclass
class ProjectBuilding:
    id: str
    ring: list[list[float]]           # [[lon, lat], ...] CCW, ohne Schlusspunkt
    category: str
    height_m: float
    source: str = "manual"            # osm | nrw | manual
    name: str = ""
    facade: str | None = None         # None = automatisch wählen
    height_source: str = "manual"
    roof: str = ""
    excluded: bool = False            # beim Bauen weglassen
    subtype: str = ""                 # Unterkategorie (subtypes.py)
    obj: str | None = None            # fertiges Modell (.obj/.agp) statt Facade
    parts: list[str] = field(default_factory=list)       # weitere OBJ-Dateien desselben Modells
    heading: float | None = None      # Ausrichtung; None = Längsachse des Grundrisses
    offset: list[float] | None = None # Modellursprung neben dem Grundriss-Mittelpunkt (Meter bei Kurs 0)
    instead: list[str] = field(default_factory=list)     # was dieses Gebäude ersetzt (siehe replace.py)

    def to_building(self) -> Building | None:
        ring = clean_ring([tuple(p) for p in self.ring])
        if len(ring) < 3:
            return None
        length, width, heading = oriented_dims(ring)
        b = Building(osm_id=self.id, ring=ring, category=self.category, height_m=float(self.height_m),
                     height_source=self.height_source, area_m2=round(abs(signed_area_m2(ring)), 1),
                     name=self.name, length_m=round(length, 1), width_m=round(width, 1),
                     heading_deg=round(heading, 1))
        b.facade = None if self.obj else self.facade
        b.subtype, b.obj, b.parts, b.direction = self.subtype, self.obj, list(self.parts or []), self.heading
        if self.heading is not None:
            b.heading_deg = round(float(self.heading) % 360, 1)
        if self.obj and self.offset:
            from .models import place_ring
            b.pos = place_ring([tuple(self.offset)], centroid([tuple(p) for p in self.ring]), b.heading_deg)[0]
        return b


@dataclass
class Project:
    icao: str
    buildings: list[ProjectBuilding] = field(default_factory=list)
    layout_edits: dict[str, Any] = field(default_factory=lambda: {"runways": {}, "points": [], "added": []})
    sources: list[str] = field(default_factory=list)
    version: int = 1
    imports: list[dict[str, Any]] = field(default_factory=list)   # umgewandelte Fremd-Szenerien
    # Ausgangsszenerie (siehe base.py): {"kind": "none"|"default"|"custom", "pack": Ordnername,
    # "fill_gaps": bool, "choices": {Schlüssel: "alt"|"removed"}}; leer = noch nicht gewählt
    base: dict[str, Any] = field(default_factory=dict)
    # Bäume (siehe trees.py): {"radius_km", "trim", "areas": [{"id", "name", "ring", "kind", "density", "max_h"}]}
    trees: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "Project":
        names = set(ProjectBuilding.__dataclass_fields__)
        blds = [ProjectBuilding(**{k: v for k, v in b.items() if k in names}) for b in data.get("buildings", [])]
        return cls(icao=data["icao"], buildings=blds,
                   layout_edits=data.get("layout_edits") or {"runways": {}, "points": [], "added": []},
                   sources=data.get("sources", []), version=data.get("version", 1),
                   imports=dedupe_imports(data.get("imports") or []), base=data.get("base") or {},
                   trees=data.get("trees") or {})


def _import_keys(e: dict) -> set:
    keys = set()
    src = str(e.get("source") or "").replace("\\", "/").rstrip("/").lower()
    if src:
        keys.add("src:" + src)
    if e.get("title"):
        keys.add("title:" + str(e["title"]).strip().lower())
    return keys


def add_import(imports: list[dict], entry: dict) -> list[dict]:
    """Neuen Import anhängen. Ein früherer Import desselben Pakets (gleicher Pfad oder Titel)
    wird dabei ersetzt, sonst stünden alle Modelle doppelt in Szenerie und Vorschau.
    Bearbeitungen und Schalter des alten Eintrags werden übernommen, solange die Modellzahl
    gleich ist (die Nummern in "edits" zeigen dann auf dieselben Objekte)."""
    keys = _import_keys(entry)
    old = [e for e in imports if _import_keys(e) & keys]
    entry = dict(entry)
    if old:
        prev = old[-1]
        for flag in ("enabled", "replace_generated", "use_library"):
            if flag in prev:
                entry[flag] = prev[flag]
        same = ((prev.get("summary") or {}).get("converted")
                == (entry.get("summary") or {}).get("converted"))
        if same and prev.get("edits") and not entry.get("edits"):
            entry["edits"] = prev["edits"]
    return [e for e in imports if e not in old] + [entry]


def dedupe_imports(imports: list[dict]) -> list[dict]:
    """Doppelte Importe desselben Pakets (aus 0.4.1: Neu-Import hing einen zweiten Eintrag an)
    auf den neuesten reduzieren."""
    out: list[dict] = []
    for e in imports:
        out = add_import(out, e)
    return out


def projects_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    return Path(base) / "Airportbuilder" / "projects"


def save_project(project: Project, directory: Path | None = None) -> Path:
    d = directory or projects_dir()
    p = d / f"{project.icao}.json"
    safefile.write_json(p, project.to_json(), indent=1)
    return p


def load_project(icao: str, directory: Path | None = None,
                 on_broken: Callable[[Path], None] = lambda p: None) -> Project | None:
    """on_broken erfährt, wohin eine beschädigte Datei gelegt wurde; das Ergebnis ist dann None."""
    data, broken = safefile.read_json((directory or projects_dir()) / f"{icao.upper()}.json")
    if broken:
        on_broken(broken)
    return None if data is None else Project.from_json(data)


def _from_lod2(b: nrw.Lod2Building, idx: int) -> list[ProjectBuilding]:
    base = nrw.category_for_function(b.function)
    if base is None:
        return []
    out = []
    for n, ring in enumerate(b.ground_rings):
        r = clean_ring(ring)
        if len(r) < 3:
            continue
        area = abs(signed_area_m2(r))
        if area < 10:
            continue
        length, width, _ = oriented_dims(r)
        cat = refine_category(base, area, length, width, len(r))
        if b.measured_height:
            # Satteldach-Hallen: Facade baut das Dach selbst, daher Traufhöhe verwenden
            if cat == "hangar" and b.roof_type not in ("1000", "") and b.eave_height:
                height, src = b.eave_height, "nrw-traufe"
            else:
                height, src = b.measured_height, "nrw-gemessen"
        else:
            height, src = estimate_height({}, cat, area, width)
        out.append(ProjectBuilding(
            id=f"nrw:{b.gml_id}" + (f"#{n}" if n else ""), ring=[list(p) for p in r], category=cat,
            height_m=round(max(2.5, height), 1), source="nrw", height_source=src,
            roof=nrw.ROOF_TYPES.get(b.roof_type, ""),
        ))
    return out


def _from_osm_feature(f) -> ProjectBuilding | None:
    b = from_osm(f)
    if b is None:
        return None
    return ProjectBuilding(id=f"osm:{f.osm_id}", ring=[list(p) for p in b.ring], category=b.category,
                           height_m=b.height_m, source="osm", name=b.name, height_source=b.height_source)


def collect_buildings(airport: Airport, cache_dir: Path, margin_m: float = 400.0,
                      only_inside_aerodrome: bool = True, use_nrw: bool = True,
                      overpass_data: dict | None = None, log: Log = print, failed: list[bool] | None = None) -> tuple[list[ProjectBuilding], list[str]]:
    """Sammelt Gebäude aus NRW-LoD2 (falls in NRW) und OSM. OSM liefert Namen/Typen für LoD2-Gebäude."""
    pts = airport.coordinates()
    s, w, n, e = expand_bbox([p[0] for p in pts], [p[1] for p in pts], margin_m)
    sources: list[str] = []

    data = overpass_data
    if data is None:
        log("Lade OpenStreetMap-Daten …")
        try:
            data = fetch_overpass(s, w, n, e, cache_dir=cache_dir)
        except Exception as ex:  # noqa: BLE001
            log(f"  {ex}" if isinstance(ex, RuntimeError) else f"  Die Gebäude ließen sich nicht laden: OpenStreetMap {reason(ex)}")
            data = {"elements": []}
            if failed is not None:
                failed.append(True)
    osm_feats, aerodromes = parse_overpass(data)

    lat0, lon0 = airport.reference_point()
    boundary = None
    if only_inside_aerodrome:
        for a in aerodromes:
            if a.tags.get("icao", "").upper() == airport.icao or point_in_ring((lon0, lat0), a.outer):
                boundary = a.outer
                break

    def inside(ring) -> bool:
        return boundary is None or point_in_ring(centroid([tuple(p) for p in ring]), boundary)

    result: list[ProjectBuilding] = []
    if use_nrw and nrw.in_nrw(lat0, lon0):
        log("Lade amtliche 3D-Gebäude (Geobasis NRW, LoD2) …")
        try:
            lod2 = nrw.load_buildings(s, w, n, e, cache_dir, log=log)
            for i, b in enumerate(lod2):
                result.extend(pb for pb in _from_lod2(b, i) if inside(pb.ring))
            sources.append("Geobasis NRW LoD2 (dl-de/zero-2-0)")
            log(f"  {len(result)} Gebäude aus NRW-LoD2")
        except Exception as ex:  # noqa: BLE001
            log(f"  NRW-LoD2 nicht verfügbar: Der Server {reason(ex)} Nutze OSM.")
            result = []

    if result:
        # OSM-Namen und eindeutige Typen auf die amtlichen Grundrisse übertragen
        for f in osm_feats:
            tags = f.tags
            osm_cat = categorize(tags)
            if not tags.get("name") and osm_cat == "generic":
                continue
            for pb in result:
                c = centroid([tuple(p) for p in pb.ring])
                if point_in_ring(c, f.outer):
                    pb.name = pb.name or tags.get("name", "")
                    if osm_cat in ("hangar", "terminal", "tower") and pb.category != osm_cat:
                        pb.category = osm_cat
        sources.append("© OpenStreetMap-Mitwirkende (ODbL)")
    else:
        for f in osm_feats:
            pb = _from_osm_feature(f)
            if pb and inside(pb.ring):
                result.append(pb)
        sources.append("© OpenStreetMap-Mitwirkende (ODbL)")
        log(f"  {len(result)} Gebäude aus OSM")
    return result, sources


def new_manual_building(ring: list[list[float]], category: str, height_m: float | None = None,
                        name: str = "", seq: int = 0) -> ProjectBuilding:
    r = clean_ring([tuple(p) for p in ring])
    area = abs(signed_area_m2(r))
    _, width, _ = oriented_dims(r)
    if height_m is None:
        height_m, _ = estimate_height({}, category, area, width)
    return ProjectBuilding(id=f"manual:{seq}", ring=[list(p) for p in r], category=category,
                           height_m=round(float(height_m), 1), source="manual", name=name)


def default_height(category: str) -> float:
    return DEFAULT_HEIGHTS.get(category, 5.0)
