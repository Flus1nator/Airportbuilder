"""Orchestrierung: Airport aus X-Plane lesen, Gebäude sammeln, Scenery-Paket schreiben."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from . import custompack, forests, trees, userlib
from .base import BaseScenery, Resolution, custom_packs, load_base, resolve
from .aptdat import Airport, extract_airport, global_apt_dat, replace_airport, write_apt_dat
from .buildings import Building
from .dsf import compile_dsf, dsf_text, find_dsftool, group_by_tile, tile_relpath
from .facades import choose_facade, place
from .geo import expand_bbox
from .imports import apply_imports, copy_imports, import_rings
from .layout import apply_edits, changed, transfer
from .library import FacadeLibrary, load_library
from .models import choose_model, is_object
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
    edits: Path | None = None               # vorhandenes Paket, für das output_dir nur die geänderten Dateien enthält
    own: Path | None = None                 # eigenes Paket, das dann doppelt stünde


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
        if b.subtype and (m := choose_model(b, lib)):
            if is_object(m):
                b.obj = m
            else:
                b.facade = m
            continue
        if b.category == "tower" and b.area_m2 < 150:
            b.obj = lib.choose_object("tower", b.height_m if b.height_source != "schaetzung" else 8, b.osm_id)
        if not b.obj:
            b.facade = choose_facade(b, lib)
    for b in buildings:
        place(b, lib)


@dataclass
class Prepared:
    """Alles, was gebaut bzw. in der Vorschau gezeigt wird."""
    buildings: list[Building]                       # erzeugte Gebäude
    imported: list[Building]
    replaced: set[str]                              # erzeugte Gebäude unter importierten Modellen
    import_dirs: list[tuple[dict, Path]]
    base: BaseScenery | None
    resolution: Resolution
    upgraded: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)    # Gebäude, deren Modell in der eigenen Bibliothek fehlt


def prepare(project: Project, root: Path, lib: FacadeLibrary, airport: Airport, log: Log = lambda m: None) -> Prepared:
    """Gebäude, Importe und Ausgangsszenerie zusammenführen (gleich für Vorschau und Bauen)."""
    buildings = [b for b in (pb.to_building() for pb in project.buildings if not pb.excluded) if b]
    buildings, imported, replaced, dirs = apply_imports(buildings, project.imports, default_cache_dir(), log,
                                                        **library_mapping_args(lib))
    base = load_base(root, airport, project.base, lib, log)
    res = resolve(base, project.base, buildings, {pb.id: pb.source for pb in project.buildings},
                  import_rings(project.imports, default_cache_dir()) if base else None)
    buildings = res.generated
    upgraded = upgrade_references(buildings, lib)
    lost = userlib.drop_missing(buildings, lib)
    assign_facades(buildings, lib)
    return Prepared(buildings, imported, replaced, dirs, base, res, upgraded, lost)


def tree_plan(project: Project, prep: Prepared, root: Path, lib: FacadeLibrary, airport: Airport, exclude_autogen: bool = True,
              log: Log = lambda m: None) -> trees.Plan:
    """Bäume um den Flughafen, gleich für Vorschau und Bauen."""
    base = prep.base
    custom = base.folder if base and base.kind == "custom" else None
    box = None if custom else building_bbox(prep, exclude_autogen)
    return trees.make_plan(root, airport, project.trees, forests.library(lib, root), trees.base_woods(prep.resolution.kept if base else []),
                           custom, default_output_dir(root, project.icao), [box] if box else [], log)


def building_bbox(prep: Prepared, exclude_autogen: bool) -> tuple[float, float, float, float] | None:
    """Bereich um alle Gebäude, in dem X-Plane keine eigenen Häuser und Wälder setzen soll."""
    rings = [b.ring for b in prep.buildings + prep.imported] + [b.ring for b in prep.resolution.kept if b.building]
    if not (exclude_autogen and rings):
        return None
    return expand_bbox([p[1] for r in rings for p in r], [p[0] for r in rings for p in r], 30.0)


def build_project(project: Project, xplane_root: Path, output_dir: Path | None = None,
                  dsftool: Path | None = None, exclude_autogen: bool = True,
                  mapping_file: Path | None = None, airport: Airport | None = None,
                  log: Log = print, stage: Path | None = None) -> BuildResult:
    """stage: Arbeitsordner. Dorthin kommt das Paket (bzw. die geänderten Dateien eines vorhandenen), X-Plane
    bleibt unberührt. Ohne stage wird direkt in output_dir oder Custom Scenery geschrieben (Kommandozeile)."""
    root = Path(xplane_root)
    airport = airport or load_airport(root, project.icao)
    edited = apply_edits(airport, project.layout_edits)

    lib = load_library(root, mapping_file)
    prep = prepare(project, root, lib, airport, log)
    buildings, imported, base = prep.buildings, prep.imported, prep.base
    if imported:
        log(f"{len(imported)} importierte Objekte, {len(prep.replaced)} erzeugte Gebäude dadurch ersetzt.")
    warnings: list[str] = []
    upgraded = prep.upgraded
    if base and base.problems:
        # Lieber nicht bauen, als dem Airport unbemerkt Gebäude zu nehmen
        raise ValueError("Ausgangsszenerie nicht lesbar: " + "; ".join(base.problems))
    if base:
        n = sum(1 for k, why in prep.resolution.dropped.items() if why in ("alternative", "entfernt")
                and k in prep.resolution.links)
        log(f"{base.title}: {n} Gebäude ausgetauscht oder entfernt, "
            f"{sum(b.building for b in prep.resolution.kept)} bleiben.")
    if upgraded:
        log(f"{len(upgraded)} veraltete X-Plane-Pfade auf XP12 umgestellt: " + ", ".join(upgraded[:5]))
    if not lib.facades:
        warnings.append("Keine Laminar-Facades gefunden (Resources/default scenery/*/library.txt).")
    if prep.lost:
        warnings.append(f"{len(prep.lost)} Modelle fehlen in der eigenen Bibliothek und wurden automatisch ersetzt: "
                        + ", ".join(prep.lost[:5]))
    missing = [b for b in buildings if not (b.facade or b.obj)]
    if missing:
        warnings.append(f"{len(missing)} Gebäude ohne passende Facade übersprungen.")

    out = Path(output_dir) if output_dir else default_output_dir(root, project.icao)
    if base and base.kind == "custom":
        plan = tree_plan(project, prep, root, lib, airport, log=log) if trees.wanted(project.trees) else None
        return _build_into_pack(prep, out, edited, project, dsftool, root, warnings, log, stage, plan)
    if stage:
        out = Path(stage) / out.name
    active = [p["name"] for p in custom_packs(root, project.icao) if p["enabled"]]
    if active and project.base:
        warnings.append(f"In Custom Scenery ist noch „{active[0]}“ für {project.icao} aktiv. Beide Pakete "
                        "zusammen zeigen Gebäude doppelt: eines in X-Plane deaktivieren oder das Paket als "
                        "Ausgangsszenerie wählen.")
    out.mkdir(parents=True, exist_ok=True)
    write_apt_dat(edited, out / "Earth nav data" / "apt.dat")
    log(f"apt.dat geschrieben: {out / 'Earth nav data' / 'apt.dat'}")

    copy_imports(prep.import_dirs, out)
    own = userlib.copy_used(buildings, out)
    if own:
        log(f"{own} Modelle aus der eigenen Bibliothek übernommen")
    result = BuildResult(output_dir=out, airport=edited, buildings=buildings, warnings=warnings)
    result.imported = imported
    custompack.switch_own_package(out, True)
    tiles, crossing = group_by_tile(b for b in buildings + imported if b.facade or b.obj)
    if crossing:
        warnings.append(f"{len(crossing)} Gebäude liegen auf einer Kachelgrenze und wurden übersprungen.")

    # Standard-Szenerie: eine eigene apt.dat schaltet deren 3D-Gebäude in X-Plane ab. Alles, was
    # bleiben soll, wird deshalb unverändert mit in die eigene DSF geschrieben.
    kept: dict = {}
    shutil.rmtree(out / forests.FOLDER, ignore_errors=True)
    plan = tree_plan(project, prep, root, lib, airport, exclude_autogen, log) if trees.wanted(project.trees) else None
    woods = trees.build_items(plan, out) if plan else {}
    if plan:
        warnings += plan.warnings
        log(f"Bäume: {len(trees.settings(project.trees)['areas'])} eigene Flächen, {len(plan.boxes)} Bereiche ohne X-Plane-Wald")
    for item in prep.resolution.kept:
        if plan and item.key in plan.replaced:
            continue                                # steht zerteilt in woods
        kept.setdefault(item.tile, []).append(item)
    for tile in {*kept, *woods, *(trees.tiles_of(plan.boxes) if plan else ())}:
        tiles.setdefault(tile, [])

    excl_bbox = building_bbox(prep, exclude_autogen)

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
        txt.write_text(dsf_text(tile, blist, excl_bbox, items=[k.item for k in kept.get(tile, [])] + woods.get(tile, []),
                                no_woods=plan.boxes if plan else ()), encoding="utf-8", newline="\n")
        result.dsf_text_files.append(txt)
        if tool:
            dsf_path = out / tile_relpath(tile)
            compile_dsf(tool, txt, dsf_path)
            result.dsf_files.append(dsf_path)
            log(f"DSF kompiliert: {dsf_path}")
    result.compiled = bool(tool) and len(result.dsf_files) == len(tiles)
    _write_report(result, lib, project.sources, base, len(prep.resolution.kept))
    for wmsg in warnings:
        log("WARNUNG: " + wmsg)
    log(f"Fertig: {out}  ({len(buildings)} Gebäude, {len(imported)} importierte Objekte)")
    return result


def _build_into_pack(prep: Prepared, own: Path, airport: Airport, project: Project, dsftool: Path | None,
                     root: Path, warnings: list[str], log: Log, stage: Path | None = None,
                     plan: trees.Plan | None = None) -> BuildResult:
    """Ausgewählte Gebäude direkt im vorhandenen Custom-Scenery-Paket austauschen."""
    folder = prep.base.folder
    tool = find_dsftool(dsftool, root)
    if tool is None:
        raise ValueError("Zum Austauschen von Gebäuden in einem Custom-Scenery-Paket wird DSFTool gebraucht "
                         "(kostenlos bei Laminar: developer.x-plane.com/tools/xptools). Das Paket wurde nicht "
                         "verändert.")
    for b in prep.imported:                         # eigener Ordnername, um nichts im Paket zu überschreiben
        if b.obj and b.obj.startswith("imports/"):
            b.obj = custompack.IMPORTS + b.obj[len("imports"):]
    add, crossing = group_by_tile(b for b in prep.buildings + prep.imported if b.facade or b.obj)
    if crossing:
        warnings.append(f"{len(crossing)} Gebäude liegen auf einer Kachelgrenze und wurden übersprungen.")
    keys = set(prep.resolution.dropped) | (plan.replaced if plan else set())
    drop = [b for b in prep.base.items if b.key in keys]
    pack = folder
    planted = trees.tiles_of(plan.boxes) | {t for w in plan.own for t in trees.tiles_of([w.box])} if plan else set()
    for t in planted:
        add.setdefault(t, [])
    if stage:
        folder = custompack.shadow(pack, Path(stage) / pack.name, {tile_relpath(b.tile).as_posix() for b in drop}
                                   | {tile_relpath(t).as_posix() for t in add} | {custompack.APT})
    woods = trees.build_items(plan, folder) if plan else {}
    warnings += plan.warnings if plan else []
    copy_imports(prep.import_dirs, folder, custompack.IMPORTS)
    userlib.copy_used(prep.buildings, folder)
    files = custompack.apply(folder, tool, airport.icao, drop, add, (woods, plan.boxes) if plan else None)
    if not stage and custompack.switch_own_package(own, False):
        warnings.append(f"Das eigene Paket „{own.name}“ wurde abgeschaltet, damit nichts doppelt steht. "
                        "Beim Bauen mit einer anderen Ausgangsszenerie wird es wieder aktiv.")
    if changed(project.layout_edits):
        warnings += _write_layout(folder, pack, airport, project.layout_edits)
    for w in warnings:
        log("WARNUNG: " + w)
    log(f"Fertig: {folder}  ({len(drop)} Elemente entfernt, {len(prep.buildings)} Gebäude eingesetzt). "
        f"Das Original liegt in {custompack.BACKUP}.")
    return BuildResult(output_dir=folder, airport=airport, buildings=prep.buildings, dsf_files=files,
                       compiled=True, warnings=warnings, imported=prep.imported,
                       edits=pack if stage else None, own=own)


def _write_layout(folder: Path, pack: Path, airport: Airport, edits: dict) -> list[str]:
    """Geändertes Layout in die apt.dat des Pakets schreiben. Das Original bleibt in der Sicherung."""
    whole: list[str] = []

    def make(src: Path) -> bytes:
        theirs = extract_airport(src, airport.icao)
        if theirs is None:
            raise ValueError(f"In der apt.dat von „{pack.name}“ steht kein Layout für {airport.icao}.")
        new, kinds = transfer(airport, theirs, edits)
        whole.extend(kinds)
        return replace_airport(src.read_bytes(), new)

    custompack.write_layout(folder, make)
    out = [f"Beleuchtung, Linien oder Schilder ändern die apt.dat von „{pack.name}“. Das Original liegt danach in "
           f"„{custompack.BACKUP}“, unter „Änderungen“ lässt es sich zurückholen."]
    if whole:
        names = {"lines": "Linien", "signs": "Schilder", "lights": "Lichter"}
        out.append(f"„{pack.name}“ hat ein anderes Layout als X-Plane. Diese Gruppen wurden dort ganz ersetzt: {', '.join(names[k] for k in whole)}.")
    return out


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


def _write_report(result: BuildResult, lib: FacadeLibrary, sources: list[str],
                  base: BaseScenery | None = None, kept: int = 0) -> None:
    out = result.output_dir
    report = {
        "generator": f"Airportbuilder {__version__}",
        "icao": result.airport.icao,
        "name": result.airport.name,
        "apt_source": result.airport.source,
        "sources": sources,
        "facades_available": len(lib.facades),
        "imported_objects": len(result.imported),
        "base_scenery": base.title if base else "",
        "base_kept": kept,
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
        + ("Der Ordner airportbuilder_library enthält Modelle und bearbeitete Texturen aus der eigenen Bibliothek. "
           "Vor einer Weitergabe prüfen, ob die Urheber der Originale das erlauben.\n"
           if (out / userlib.PREFIX).is_dir() else
           "Gebäude werden mit X-Plane-Library-Facades dargestellt; es sind keine fremden Texturen enthalten.\n")
        + (f"Der Ordner {forests.FOLDER} enthält gekürzte Kopien von Waldarten samt Texturen. Vor einer Weitergabe prüfen, "
           "ob die Urheber der Originale das erlauben.\n" if (out / forests.FOLDER).is_dir() else ""),
        encoding="utf-8",
    )
