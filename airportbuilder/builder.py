"""Orchestrierung: Airport aus X-Plane lesen, Gebäude sammeln, Scenery-Paket schreiben."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .aptdat import Airport, extract_airport, global_apt_dat, write_apt_dat
from .buildings import Building
from .dsf import compile_dsf, dsf_text, find_dsftool, group_by_tile, tile_relpath
from .facades import choose_facade, place
from .geo import expand_bbox
from .imports import apply_imports, copy_imports
from .layout import apply_edits
from .library import FacadeLibrary, load_library
from .project import Project, collect_buildings

Log = Callable[[str], None]


@dataclass
class BuildOptions:
    xplane_root: Path
    icao: str
    output_dir: Path | None = None          # Standard: <X-Plane>/Custom Scenery/Airportbuilder_<ICAO>
    dsftool: Path | None = None
    margin_m: float = 400.0
    only_inside_aerodrome: bool = True
    exclude_autogen: bool = True
    use_nrw: bool = True
    mapping_file: Path | None = None
    cache_dir: Path | None = None
    overpass_data: dict | None = None       # zum Testen/Offline: fertige Overpass-Antwort


@dataclass
class BuildResult:
    output_dir: Path
    airport: Airport
    buildings: list[Building]
    dsf_files: list[Path] = field(default_factory=list)
    dsf_text_files: list[Path] = field(default_factory=list)
    compiled: bool = False
    warnings: list[str] = field(default_factory=list)
    imported: list[Building] = field(default_factory=list)


def default_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    return Path(base) / "Airportbuilder" / "cache"


def load_airport(xplane_root: Path, icao: str) -> Airport:
    src = global_apt_dat(xplane_root)
    ap = extract_airport(src, icao)
    if ap is None:
        raise ValueError(f"Airport {icao.upper()} ist nicht in der X-Plane-Datenbank ({src}).")
    return ap


def default_output_dir(xplane_root: Path, icao: str) -> Path:
    cs = Path(xplane_root) / "Custom Scenery"
    # vom Nutzer umbenannten Ordner (z. B. "a_Airportbuilder_EDLB") weiterverwenden
    if cs.is_dir():
        for d in cs.iterdir():
            if d.is_dir() and d.name.lower().endswith(f"airportbuilder_{icao.lower()}"):
                return d
    return cs / f"Airportbuilder_{icao.upper()}"


def library_mapping_args(lib: FacadeLibrary) -> dict:
    """Zuordnung der MSFS-Bibliotheksobjekte (eigene Tabelle, Namen aus MSFS, XP12-Objekte)."""
    from .objmap import load_map, load_name_index
    return {"user_map": load_map(), "names": load_name_index(default_cache_dir() / "msfs_names.json"),
            "objects": lib.current_objects(), "xp12": lib.xp12_path}


def upgrade_references(buildings: list[Building], lib: FacadeLibrary) -> list[str]:
    """Selbst gewählte Facades/Objekte, die es in XP12 nicht mehr (öffentlich) gibt, ersetzen."""
    if not lib.facades and not lib.objects:
        return []
    changed = []
    for b in buildings:
        for attr in ("facade", "obj"):
            v = getattr(b, attr)
            if not v or v.startswith("imports/"):
                continue
            # nur bekannte veraltete Pfade; fremde Libraries (z. B. simHeaven) bleiben unberührt
            if v not in lib.deprecated:
                continue
            new = lib.xp12_path(v)
            if new and new != v:
                setattr(b, attr, new)
                changed.append(f"{v.rsplit('/', 1)[-1]} → {new.rsplit('/', 1)[-1]}")
    return changed


def assign_facades(buildings: list[Building], lib: FacadeLibrary) -> None:
    for b in buildings:
        if b.facade or b.obj:
            continue
        if b.category == "tower" and b.area_m2 < 150:
            b.obj = lib.choose_object("tower", b.height_m if b.height_source != "schaetzung" else 8, b.osm_id)
        if not b.obj:
            b.facade = choose_facade(b, lib)
    for b in buildings:
        place(b, lib)


def build_project(project: Project, xplane_root: Path, output_dir: Path | None = None,
                  dsftool: Path | None = None, exclude_autogen: bool = True,
                  mapping_file: Path | None = None, airport: Airport | None = None,
                  log: Log = print) -> BuildResult:
    root = Path(xplane_root)
    airport = airport or load_airport(root, project.icao)
    edited = apply_edits(airport, project.layout_edits)

    buildings = [b for b in (pb.to_building() for pb in project.buildings if not pb.excluded) if b]
    lib = load_library(root, mapping_file)
    buildings, imported, replaced, import_dirs = apply_imports(
        buildings, project.imports, default_cache_dir(), log, **library_mapping_args(lib))
    if imported:
        log(f"{len(imported)} importierte Objekte, {len(replaced)} erzeugte Gebäude dadurch ersetzt.")
    warnings: list[str] = []
    upgraded = upgrade_references(buildings, lib)
    if upgraded:
        log(f"{len(upgraded)} veraltete X-Plane-Pfade auf XP12 umgestellt: " + ", ".join(upgraded[:5]))
    if not lib.facades:
        warnings.append("Keine Laminar-Facades gefunden (Resources/default scenery/*/library.txt).")
    assign_facades(buildings, lib)
    missing = [b for b in buildings if not (b.facade or b.obj)]
    if missing:
        warnings.append(f"{len(missing)} Gebäude ohne passende Facade übersprungen.")

    out = Path(output_dir) if output_dir else default_output_dir(root, project.icao)
    out.mkdir(parents=True, exist_ok=True)
    write_apt_dat(edited, out / "Earth nav data" / "apt.dat")
    log(f"apt.dat geschrieben: {out / 'Earth nav data' / 'apt.dat'}")

    copy_imports(import_dirs, out)
    result = BuildResult(output_dir=out, airport=edited, buildings=buildings, warnings=warnings)
    result.imported = imported
    tiles, crossing = group_by_tile(b for b in buildings + imported if b.facade or b.obj)
    if crossing:
        warnings.append(f"{len(crossing)} Gebäude liegen auf einer Kachelgrenze und wurden übersprungen.")

    excl_bbox = None
    if exclude_autogen and (buildings or imported):
        lats = [p[1] for b in buildings + imported for p in b.ring]
        lons = [p[0] for b in buildings + imported for p in b.ring]
        excl_bbox = expand_bbox(lats, lons, 30.0)

    tool = find_dsftool(dsftool, root)
    if tool is None:
        warnings.append("DSFTool nicht gefunden: Gebäude liegen nur als DSF-Text vor. DSFTool gibt es kostenlos "
                        "bei Laminar (developer.x-plane.com/tools/xptools).")
    # alte DSFs entfernen, damit gelöschte Kacheln nicht liegen bleiben
    end = out / "Earth nav data"
    for old in end.glob("*/*.dsf"):
        old.unlink()
    text_dir = out / "dsf_text"
    if text_dir.is_dir():
        for old in text_dir.glob("*.txt"):
            old.unlink()
    for tile, blist in sorted(tiles.items()):
        txt = text_dir / f"{tile_relpath(tile).stem}.txt"
        txt.parent.mkdir(parents=True, exist_ok=True)
        txt.write_text(dsf_text(tile, blist, excl_bbox), encoding="utf-8", newline="\n")
        result.dsf_text_files.append(txt)
        if tool:
            dsf_path = out / tile_relpath(tile)
            compile_dsf(tool, txt, dsf_path)
            result.dsf_files.append(dsf_path)
            log(f"DSF kompiliert: {dsf_path}")
    result.compiled = bool(tool) and len(result.dsf_files) == len(tiles)
    _write_report(result, lib, project.sources)
    for wmsg in warnings:
        log("WARNUNG: " + wmsg)
    log(f"Fertig: {out}  ({len(buildings)} Gebäude, {len(imported)} importierte Objekte)")
    return result


def build(opts: BuildOptions, log: Log = print) -> BuildResult:
    """Alles in einem Schritt (Kommandozeile): Gebäude automatisch sammeln und bauen."""
    root = Path(opts.xplane_root)
    airport = load_airport(root, opts.icao)
    c = airport.counts()
    log(f"{airport.icao} {airport.name}: {c['runways']} Runways, {c['taxiway_polygons']} Rollflächen, "
        f"{c['parking']} Parkpositionen, {c['lights_signs']} Lichter/Schilder")
    blds, sources = collect_buildings(airport, opts.cache_dir or default_cache_dir(), opts.margin_m,
                                      opts.only_inside_aerodrome, opts.use_nrw, opts.overpass_data, log)
    project = Project(icao=airport.icao, buildings=blds, sources=sources)
    return build_project(project, root, opts.output_dir, opts.dsftool, opts.exclude_autogen,
                         opts.mapping_file, airport, log)


def _write_report(result: BuildResult, lib: FacadeLibrary, sources: list[str]) -> None:
    out = result.output_dir
    report = {
        "generator": f"Airportbuilder {__version__}",
        "icao": result.airport.icao,
        "name": result.airport.name,
        "apt_source": result.airport.source,
        "sources": sources,
        "facades_available": len(lib.facades),
        "imported_objects": len(result.imported),
        "warnings": result.warnings,
        "buildings": [
            {"id": b.osm_id, "name": b.name, "category": b.category, "height_m": b.height_m,
             "height_source": b.height_source, "area_m2": b.area_m2, "length_m": b.length_m,
             "width_m": b.width_m, "facade": b.facade, "object": b.obj,
             "placement": b.placement, "shown_height_m": b.model_height_m, "dsf_height": b.dsf_height}
            for b in result.buildings
        ],
    }
    (out / "airportbuilder_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    src_lines = "\n".join(f"- {s}" for s in sources) or "- keine externen Gebäudedaten"
    (out / "README_Airportbuilder.txt").write_text(
        f"{result.airport.icao} {result.airport.name}\n"
        f"Erzeugt mit Airportbuilder {__version__}.\n\n"
        "Layout (Runways, Taxiways, Parkpositionen, Beleuchtung): X-Plane Global Airports (Laminar Research / Gateway).\n"
        f"Gebäudedaten:\n{src_lines}\n"
        "Gebäude werden mit X-Plane-Library-Facades dargestellt; es sind keine fremden Texturen enthalten.\n",
        encoding="utf-8",
    )
