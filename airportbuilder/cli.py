"""Kommandozeile:  python -m airportbuilder EDDK --xplane "D:\\X-Plane 12"
Ohne Argumente startet die grafische Oberfläche."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .builder import BuildOptions, build
from .settings import detect_xplane_roots, load_settings


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 3 and argv[0] == "--finish-update":
        from .update import finish_update
        return finish_update(argv[1], argv[2])
    if len(argv) == 3 and argv[0] == "--self-check":
        from .selfcheck import self_check
        return self_check(argv[1], argv[2])
    if len(argv) == 2 and argv[0] == "--net-check":
        from .selfcheck import net_check
        return net_check(argv[1])
    if len(argv) == 2 and argv[0] == "--after":        # „Neu starten“: erst, wenn das alte Programm beendet ist
        from .app import run_app
        from .update import wait_for_exit
        wait_for_exit(int(argv[1]))
        run_app(wait=10, reopen=False)
        return 0
    if argv in ([], ["--restarted"]):
        from .app import run_app
        run_app(wait=10 if argv else 0)      # nach Neustart oder Update gibt das alte Programm den Port gleich frei
        return 0

    ap = argparse.ArgumentParser(prog="airportbuilder", description="Erzeugt X-Plane-12-Custom-Scenery für einen Airport.")
    ap.add_argument("icao", help="ICAO-Code bzw. X-Plane-Airport-ID, z. B. EDDK")
    ap.add_argument("--xplane", help="X-Plane-12-Ordner (Standard: automatisch erkannt)")
    ap.add_argument("--out", help="Ausgabeordner (Standard: Custom Scenery/Airportbuilder_<ICAO>)")
    ap.add_argument("--dsftool", help="Pfad zu DSFTool(.exe)")
    ap.add_argument("--margin", type=float, default=400.0, help="Suchrand um den Airport in Metern")
    ap.add_argument("--all-buildings", action="store_true", help="auch Gebäude außerhalb der OSM-Flughafengrenze")
    ap.add_argument("--no-exclusion", action="store_true", help="Autogen/Bäume am Airport nicht ausblenden")
    ap.add_argument("--mapping", help="JSON-Datei: Kategorie -> Facade-Pfad(e)")
    ap.add_argument("--no-nrw", action="store_true", help="keine amtlichen NRW-Gebäudedaten verwenden")
    args = ap.parse_args(argv)

    root = args.xplane or load_settings().get("xplane_root")
    if not root:
        found = detect_xplane_roots()
        if not found:
            ap.error("X-Plane-12-Ordner nicht gefunden, bitte mit --xplane angeben")
        root = str(found[0])

    dsftool = args.dsftool or load_settings().get("dsftool")
    opts = BuildOptions(
        xplane_root=Path(root),
        icao=args.icao,
        output_dir=Path(args.out) if args.out else None,
        dsftool=Path(dsftool) if dsftool else None,
        margin_m=args.margin,
        only_inside_aerodrome=not args.all_buildings,
        exclude_autogen=not args.no_exclusion,
        mapping_file=Path(args.mapping) if args.mapping else None,
        use_nrw=not args.no_nrw,
    )
    try:
        build(opts)
    except Exception as e:  # noqa: BLE001
        print(f"FEHLER: {e}", file=sys.stderr)
        return 1
    return 0
