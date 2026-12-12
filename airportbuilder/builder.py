"""Orchestrierung: Airport aus X-Plane lesen, OSM-Gebäude holen, Scenery-Paket schreiben."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .aptdat import Airport, extract_airport, global_apt_dat, write_apt_dat
from .buildings import Building, from_osm
from .dsf import compile_dsf, dsf_text, find_dsftool, group_by_tile, tile_relpath
from .geo import centroid, expand_bbox, point_in_ring
from .library import FacadeLibrary, load_library
from .osm import fetch_overpass, parse_overpass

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


def default_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    return Path(base) / "Airportbuilder" / "cache"


def _select_aerodrome(aerodromes, airport: Airport):
    lat, lon = airport.reference_point()
    for a in aerodromes:
        if a.tags.get("icao", "").upper() == airport.icao:
            return a
    for a in aerodromes:
        if point_in_ring((lon, lat), a.outer):
            return a
    return None


def build(opts: BuildOptions, log: Log = print) -> BuildResult:
    icao = opts.icao.strip().upper()
    root = Path(opts.xplane_root)
    apt_src = global_apt_dat(root)
    log(f"Lese {icao} aus {apt_src} …")
    airport = extract_airport(apt_src, icao)
    if airport is None:
        raise ValueError(f"Airport {icao} ist nicht in der X-Plane-Datenbank ({apt_src}).")
    c = airport.counts()
    log(f"  {airport.name}: {c['runways']} Runways, {c['taxiway_polygons']} Rollflächen, "
        f"{c['parking']} Parkpositionen, {c['lights_signs']} Lichter/Schilder")

    pts = airport.coordinates()
    s, w, n, e = expand_bbox([p[0] for p in pts], [p[1] for p in pts], opts.margin_m)

    if opts.overpass_data is not None:
        data = opts.overpass_data
    else:
        log("Lade Gebäude aus OpenStreetMap (Overpass) …")
        data = fetch_overpass(s, w, n, e, cache_dir=opts.cache_dir or default_cache_dir())
    feats, aerodromes = parse_overpass(data)
    log(f"  {len(feats)} OSM-Gebäude im Umkreis gefunden")

    aerodrome = _select_aerodrome(aerodromes, airport) if opts.only_inside_aerodrome else None
    if opts.only_inside_aerodrome and aerodrome is None:
        log("  Hinweis: keine OSM-Flughafengrenze gefunden, nutze alle Gebäude im Umkreis")

    buildings: list[Building] = []
    for f in feats:
        b = from_osm(f)
        if b is None:
            continue
        if aerodrome is not None and not point_in_ring(centroid(b.ring), aerodrome.outer):
            continue
        buildings.append(b)
    log(f"  {len(buildings)} Gebäude werden nachgebaut")

    lib: FacadeLibrary = load_library(root, opts.mapping_file)
    result_warnings: list[str] = []
    if not lib.facades:
        result_warnings.append("Keine Laminar-Facades gefunden (Resources/default scenery/*/library.txt).")
    for b in buildings:
        if b.category == "tower" and b.area_m2 < 150:
            # kleiner Grundriss: echter Tower aus der Library statt Kasten
            b.obj = lib.choose_object("tower", b.height_m if b.height_source != "schaetzung" else 8, b.osm_id)
        if not b.obj:
            b.facade = lib.choose(b.category, b.osm_id, b.width_m)
    missing = [b for b in buildings if not (b.facade or b.obj)]
    if missing:
        result_warnings.append(f"{len(missing)} Gebäude ohne passende Facade übersprungen.")

    out = Path(opts.output_dir) if opts.output_dir else root / "Custom Scenery" / f"Airportbuilder_{icao}"
    out.mkdir(parents=True, exist_ok=True)
    write_apt_dat(airport, out / "Earth nav data" / "apt.dat")
    log(f"apt.dat geschrieben: {out / 'Earth nav data' / 'apt.dat'}")

    result = BuildResult(output_dir=out, airport=airport, buildings=buildings, warnings=result_warnings)

    tiles, crossing = group_by_tile(b for b in buildings if b.facade or b.obj)
    if crossing:
        result_warnings.append(f"{len(crossing)} Gebäude liegen auf einer Kachelgrenze und wurden übersprungen.")
    excl_bbox = (s, w, n, e) if opts.exclude_autogen else None
    if aerodrome is not None and opts.exclude_autogen:
        lats = [p[1] for p in aerodrome.outer]
        lons = [p[0] for p in aerodrome.outer]
        excl_bbox = (min(lats), min(lons), max(lats), max(lons))

    dsftool = find_dsftool(opts.dsftool, root)
    if dsftool is None:
        result_warnings.append(
            "DSFTool nicht gefunden: Gebäude liegen nur als DSF-Text vor. DSFTool gibt es kostenlos bei "
            "Laminar (developer.x-plane.com/tools/xptools)."
        )
    text_dir = out / "dsf_text"
    for tile, blist in sorted(tiles.items()):
        txt = text_dir / f"{tile_relpath(tile).stem}.txt"
        txt.parent.mkdir(parents=True, exist_ok=True)
        txt.write_text(dsf_text(tile, blist, excl_bbox), encoding="utf-8", newline="\n")
        result.dsf_text_files.append(txt)
        if dsftool:
            dsf_path = out / tile_relpath(tile)
            compile_dsf(dsftool, txt, dsf_path)
            result.dsf_files.append(dsf_path)
            log(f"DSF kompiliert: {dsf_path}")
    result.compiled = bool(dsftool) and len(result.dsf_files) == len(tiles)

    _write_report(result, lib)
    for wmsg in result_warnings:
        log("WARNUNG: " + wmsg)
    log(f"Fertig: {out}")
    return result


def _write_report(result: BuildResult, lib: FacadeLibrary) -> None:
    out = result.output_dir
    report = {
        "generator": f"Airportbuilder {__version__}",
        "icao": result.airport.icao,
        "name": result.airport.name,
        "apt_source": result.airport.source,
        "facades_available": len(lib.facades),
        "warnings": result.warnings,
        "buildings": [
            {
                "osm_id": b.osm_id, "name": b.name, "category": b.category,
                "height_m": b.height_m, "height_source": b.height_source,
                "area_m2": b.area_m2, "length_m": b.length_m, "width_m": b.width_m,
                "facade": b.facade, "object": b.obj,
            }
            for b in result.buildings
        ],
    }
    (out / "airportbuilder_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "README_Airportbuilder.txt").write_text(
        f"{result.airport.icao} {result.airport.name}\n"
        f"Erzeugt mit Airportbuilder {__version__}.\n\n"
        "Layout (Runways, Taxiways, Parkpositionen, Beleuchtung): X-Plane Global Airports (Laminar Research / Gateway).\n"
        "Gebäudegrundrisse: © OpenStreetMap-Mitwirkende, ODbL 1.0 (openstreetmap.org/copyright).\n"
        "Gebäude werden mit X-Plane-Library-Facades dargestellt; es sind keine fremden Texturen enthalten.\n",
        encoding="utf-8",
    )
