"""Finden die Tests Fehler? Baut in einer Kopie nacheinander absichtliche Fehler ein: `python -m tests.e2e.mutants [Filter]`.

Jeder muss den genannten Test rot machen. Bleibt einer unbemerkt, wird der Test verbessert, nicht die Liste gekürzt.
Meldet Robin einen Fehler, kommt er hier dazu."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# (Was kaputtgeht, Datei in airportbuilder/, alter Text, neuer Text, Test)
MUTANTS: list[tuple[str, str, str, str, str]] = [
    ("Route kommt beim Importieren nicht ins FMS", "web/route.js", "route: tiles ? null : withPlan(), ", "",
     "tests/e2e/test_route_build.py::test_build_and_import_unchecked"),
    ("Flugplan ohne Namensregel", "route_export.py", 'PREFIX = "APB_"', 'PREFIX = ""',
     "tests/test_route_api.py::test_plan_lands_where_the_fms_finds_it"),
    ("F1 Status „fehlt“ ohne Beschriftung", "web/landmarks.js", ', fehlt: ["ch-back", "fehlt"] }', " }",
     "tests/e2e/test_region_flow.py::test_every_state_has_a_label"),
    ("F2 Fehler der Seite bleiben stumm", "web/app.js", 'window.addEventListener("error", (e) => showUiError(e.error, e.message));', "",
     "tests/e2e/test_region_flow.py::test_errors_in_the_page_are_shown"),
    ("F4 beschädigte Einstellungen ohne Hinweis", "server.py", "        if broken_file:\n", "        if False:\n",
     "tests/test_settings_api.py::test_broken_settings_are_reported"),
    ("F6 Schleuse als Ring ohne Länge", "landmark_sites.py", "chambers = lines + [_ring_axis(s) for s in chambers", "chambers = lines + [s for s in chambers",
     "tests/test_landmark_sites.py"),
    ("F7 falscher X-Plane-Ordner wird übernommen", "server.py", "and not is_xplane_root(root):", "and False:",
     "tests/test_settings_api.py::test_wrong_folder_keeps_the_valid_one"),
    ("W4 Port wechselt bei jedem Start", "instance.py", "    return range(first, min(first + TRIES, 65536))",
     "    return range(first + secrets.randbelow(5), first + TRIES)", "tests/test_instance.py::test_same_address_on_every_start"),
    ("W4 Schlüssel wechselt bei jedem Start", "instance.py", '        _save({**data, "token": key})\n', "",
     "tests/test_instance.py::test_same_address_on_every_start"),
    ("Fremde Seite kommt an den Schlüssel", "server.py", "            if not self._local():\n", "            if False:\n",
     "tests/test_instance.py::test_permanent_key_does_not_leak"),
    ("Windows weist gleichzeitige Verbindungen ab", "server.py", "request_queue_size = 128", "request_queue_size = 5",
     "tests/test_instance.py::test_page_may_open_many_connections_at_once"),
    ("W1 Funde der Region gehen mit der nächsten Untersuchung verloren", "landmarks_api.py", " or st.region_marks.get(ident)", "",
     "tests/test_region.py::test_finds_of_the_region_survive_another_scan"),
    ("F5 Landmarken landen in einer eigenen Änderung", "web/landmarks.js", "{ ids, lib, xp, change: LM.change }", "{ ids, lib, xp }",
     "tests/e2e/test_region_choice.py::test_orthos_and_landmarks_share_one_change"),
    ("Klick beim Erzeugen verwirft die Frage nach den Landmarken", "web/route.js", "tileLandmarks(r.change, RT.jobTiles)",
     "tilePlan() && tileLandmarks(r.change, RT.jobTiles)", "tests/e2e/test_region_choice.py::test_landmark_question_survives_a_click_while_building"),
    ("W2 Kachel ohne Paket fliegt aus der Auswahl", "web/orthotiles.js", "  tileSummary();\n  drawTiles();\n}\nfunction tileSummary() {",
     "  for (const id of [...OT.sel]) if (!otMain(id)) OT.sel.delete(id);\n  tileSummary();\n  drawTiles();\n}\nfunction tileSummary() {",
     "tests/e2e/test_orthos.py::test_selection_survives_a_reload_of_the_tiles"),
    ("W2 Kachelnamen auf der Südhalbkugel", "web/tilegrid.js", "Math.min(89, Math.floor(p.lat))", "Math.min(89, Math.trunc(p.lat))",
     "tests/e2e/test_orthos.py::test_tile_at"),
    ("„Erzeugen“ importiert sofort", "web/route.js", "if (r && RT.autoImport) await importBuilt();", "if (r) await importBuilt();",
     "tests/e2e/test_orthos.py::test_build_and_import_exactly_one_tile"),
    ("F3 Neustart bricht einen Auftrag ohne Rückfrage ab", "web/app.js", "...(job.busy ? [job.busy, L.job,", "...(false ? [job.busy, L.job,",
     "tests/e2e/test_restart.py::test_no_way_out_cuts_off_a_job"),
    ("Rückgängig lässt den Eintrag in der scenery_packs.ini stehen", "scenery_ini.py", "    if len(left) == len(lines):\n        return False\n    write(root, left)",
     "    return False\n    write(root, left)", "tests/test_disk_safety.py::test_undo_restores_every_byte"),
    ("Knopf „Auswahl aufheben“ ohne Wirkung", "web/tilegrid.js", '$("#ot-clear").addEventListener("click", () => {', "void (() => {",
     "tests/e2e/test_orthos.py::test_typed_tile_and_clear_button"),
    ("Doppelklick startet zwei Programme", "instance.py", "        while not (held := _lock(f)) and time.monotonic() < end:", "        while not (held := True):",
     "tests/test_instance.py::test_double_click_starts_only_one"),
    ("„Tor nach links“ bleibt mittig", "claude_api.py", "    x0 = left if left >= 0 else (", "    x0 = (", "tests/test_claude_api.py::test_gate_can_stand_at_the_left_corner"),
    ("W8 „Verwerfen“ setzt den Vorschlag ein", "web/claude.js", 'button("Verwerfen", "btn", () => decide(false))', 'button("Verwerfen", "btn", () => decide(true))',
     "tests/e2e/test_claude.py::test_each_way_ends_in_the_same_card"),
    ("3D-Ansicht nimmt ohne Grafikkarte die Rechenzeit weg", "web/frames.js", "Math.max(REST, last.cost * 4)", "REST",
     "tests/e2e/test_frames.py::test_slow_pictures_leave_time_for_the_program"),
    ("Verdeckte Ansichten belegen den Grafikspeicher", "web/style.css", ".viewer:not(.texedit) { visibility: hidden; }", ".viewer:not(.texedit) { }",
     "tests/e2e/test_big_window.py::test_side_panels_are_drawn_down_to_the_bottom"),
    ("Claude erfährt den Standort nicht", "web/claude.js", "recipe, place: placeNow(), id: C.bridge", "recipe, id: C.bridge",
     "tests/e2e/test_claude.py::test_desktop_gets_place_photos_and_views"),
    ("Neue Fotos erreichen Claude Desktop nicht", "web/claude.js", "[r.bodies, r.photos,", "[r.bodies, [],",
     "tests/e2e/test_claude.py::test_desktop_gets_place_photos_and_views"),
    ("Protokollabfragen stauen sich", "web/app.js", "() => polling || pollLog()", "readLog",
     "tests/e2e/test_restart.py::test_slow_log_requests_do_not_pile_up"),
    ("Vorschaubilder belegen alle Verbindungen", "web/route.js", "{ most: 4,", "{ most: 40,",
     "tests/e2e/test_restart.py::test_slow_preview_pictures_leave_room_for_the_buttons"),
    ("Aufgeklappte Gruppe im Archiv klappt zu", "web/changes.js", 'CH.open[d.open ? "add" : "delete"](d.dataset.key)', "d",
     "tests/e2e/test_changes.py::test_archive"),
    ("Schlüssel wird doppelt gespeichert", "web/claude.js", "if (!key || key === savingKey)", "if (!key)",
     "tests/e2e/test_claude.py::test_key_is_saved_once_when_test_follows_at_once"),
    ("Mehr als 80 Funde fallen beim Prüfen weg", "web/landmarks.js", "i < ids.length; i += 80", "i < 80; i += 80",
     "tests/e2e/test_landmarks_find.py::test_every_ticked_find_is_checked_even_more_than_eighty"),
    ("Vorschau der Landmarke verdeckt den nächsten Bereich", "web/landmarks3d.js", 'if (!inArea("landmarks")) close();', "",
     "tests/e2e/test_landmarks_view.py::test_leaving_the_area_closes_the_preview"),
    ("3D-Ansicht des Flughafens verdeckt den nächsten Bereich", "web/viewer.js", "if (V.area && V.area !== NAV.area) close();", "",
     "tests/e2e/test_airport_3d.py::test_3d_does_not_cover_the_next_area"),
    ("Herkunft der Höhe veraltet nach einer Änderung", "web/app.js", "showHeightSource(b); refreshFacadeChoices(b);", "refreshFacadeChoices(b);",
     "tests/e2e/test_airport_buildings.py"),
    ("Neues Foto fehlt in der Auswahl", "web/fotobau.js", "renderFace(); renderPhotos(); buttons(); drawPane();", "renderPhotos(); buttons(); drawPane();",
     "tests/e2e/test_builder.py::test_photo_cuts_on_a_wall"),
    ("Zwei Threads schreiben dieselbe Zwischendatei", "safefile.py", 'f"{path.name}.{threading.get_ident()}.neu"', 'f"{path.name}.neu"',
     "tests/test_safefile.py::test_two_threads_store_the_same_file"),
    ("Seite startet, bevor alle Skripte da sind", "web/app.js", "  await scriptsReady;\n", "", "tests/e2e/test_messages.py::test_start_waits_for_all_scripts"),
    ("Flughafen ohne Antwort von OpenStreetMap wird leer gespeichert", "server.py", "            if not failed:  ", "            if True:  ",
     "tests/test_outages.py::test_failed_openstreetmap_is_not_saved"),
    ("Doppelter Eintrag verschwindet auch ohne Haken", "scenery_ini.py", 'if ("doppelt", r[2]) not in todo:', "if False:",
     "tests/test_v11.py::test_second_entry_stays_without_its_check_mark"),
    ("Ausgefallener Bilddienst wird für jede Bildkachel neu gefragt", "ortho_sources.py", "PAUSE_S = 120", "PAUSE_S = 0",
     "tests/test_ortho_api.py::test_failed_service_is_left_alone_for_a_while"),
    ("Funktion ersetzt eine gleichnamige aus einem anderen Skript", "web/tilegrid.js", "function drawGrid() {", "function drawTiles() {}\nfunction drawGrid() {",
     "tests/test_web_names.py"),
]


def stale() -> list[str]:
    """Einträge, deren Textstelle es so nicht mehr genau einmal gibt."""
    return [name for name, file, old, _, _ in MUTANTS if (ROOT / "airportbuilder" / file).read_text(encoding="utf-8").count(old) != 1]


def survives(mutant: tuple[str, str, str, str, str]) -> str | None:
    """None, wenn der Test den Fehler findet, sonst was stattdessen geschah."""
    name, file, old, new, test = mutant
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        copy = Path(d) / "kopie"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "build", "dist", "__pycache__", ".pytest_cache"))
        f = copy / "airportbuilder" / file
        f.write_text(f.read_text(encoding="utf-8").replace(old, new), encoding="utf-8", newline="\n")
        env = {k: v for k, v in os.environ.items() if k not in ("AB_LEDGER_DIR", "PYTHONPATH")}
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", test], cwd=copy, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    end = r.stdout.rstrip().rpartition("\n")[2]              # „1 passed, 1 error“: Der Test lief, die Kontrolle danach fand Fehler der Seite
    if r.returncode == 1 and (" failed" in end or " passed" in end and " error" in end):        # 2 bis 5: gar nicht erst gelaufen
        return None
    return f"{name}: {test} endete mit Code {r.returncode}\n" + "\n".join(r.stdout.splitlines()[-5:])


def main(only: str = "") -> int:
    gone = stale()
    if gone:
        print("Textstelle nicht mehr eindeutig:", *gone, sep="\n  ")
        return 1
    todo = [m for m in MUTANTS if only in m[0]]
    with ThreadPoolExecutor(3) as pool:
        bad = [x for x in pool.map(survives, todo) if x]
    print("\n".join(bad) if bad else f"Alle {len(todo)} absichtlichen Fehler gefunden.")
    return 1 if bad or not todo else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
