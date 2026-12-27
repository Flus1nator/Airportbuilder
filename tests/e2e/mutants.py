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
    ("F5 Landmarken landen in einer eigenen Änderung", "web/landmarks.js", "{ ids, lib, xp, change: LM.change, ", "{ ids, lib, xp, ",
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
    ("Vorschau der Landmarke verdeckt den nächsten Bereich", "web/landmarks3d.js", 'registerOverlay(NAV.area === "tools" ? "tools" : "landmarks", ', 'void (',
     "tests/e2e/test_landmarks_view.py::test_leaving_the_area_closes_the_preview"),
    ("3D-Ansicht des Flughafens verdeckt den nächsten Bereich", "web/viewer.js", 'registerOverlay("airport", ', 'void (',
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
    # 0.15.0
    ("Größe nennt den Zuschlag für Küste auch im Binnenland", "ortho_plan.py", "clear * DDS_ALPHA) / 1e6)", "clear * DDS_ALPHA) * 1.3 / 1e6)",
     "tests/test_ortho.py::test_size_without_coast_has_no_surcharge"),
    ("Tempo sinkt nicht, wenn der Dienst absagt", "ortho_fetch.py", "self.width // 2)", "self.width)",
     "tests/test_ortho_speed.py::test_overloaded_service_halves_the_pace_and_recovers"),
    ("Grenze für langsame Quellen verschoben", "ortho_rate.py", "ms is None or ms > SLOW_MS", "ms is None or ms >= SLOW_MS", "tests/test_ortho_rate.py::test_every_limit"),
    ("Wahl in Schritt 2 ohne Wirkung", "ortho_api.py", '"ortho_source": source}', '"ortho_source": st.settings.get("ortho_source")}',
     "tests/test_ortho_rate.py::test_choice_of_step_two_overrides_the_star"),
    ("FSX nimmt die gröbste Stufe", "fsx.py", "max(data.levels)", "min(data.levels)", "tests/test_fsx.py::test_highest_level_wins"),
    ("Gruppe darf 5 km lang sein", "landmark_groups.py", "MAX_SPAN_M = 4000.0", "MAX_SPAN_M = 5000.0", "tests/test_landmark_groups.py::test_span_limit_is_four_kilometres"),
    ("Gruppe aus einer Landmarke", "landmark_groups.py", "if len(rest) < 2:", "if len(rest) < 1:", "tests/test_landmark_groups.py::test_split_leaves_no_group_of_one"),
    ("Überschreiben verliert Gruppen", "changes.py", '("icao", "landmarks", "landmark_groups")', '("icao", "landmarks")',
     "tests/test_landmark_groups.py::test_group_survives_overwriting_an_archived_change"),
    ("Herausgelöste bleiben in der Gruppe", "landmark_pack.py", "if i in mine and i not in alone]", "if i in mine]", "tests/test_packtools.py::test_split_all_locks_apart"),
    ("Globale Airports abschaltbar", "packtools_api.py", 'if rows[key]["fixed"]:', "if False:",
     "tests/test_packtools.py::test_global_airports_stay_on_and_unknown_entries_are_refused"),
    ("Flughafenobjekte vorausgewählt", "landmark_import.py", "AIRPORT_M = 2500.0", "AIRPORT_M = 0.0",
     "tests/test_landmark_import.py::test_xplane_is_recognised_and_only_outside_airports_ticked"),
    ("Maßstab wirkt nicht aufs Modell", "objscale.py", "if not factor or abs(factor - 1) < 1e-6:", "if True:", "tests/test_landmark_import.py::test_scale_is_written_into_the_model"),
    ("Rückgängig löscht ein Paket, dessen vorige Fassung fehlt", "changes.py", 'and not os.path.lexists(i["replaced"]):', "and False:",
     "tests/test_packtools.py::test_undo_stops_when_the_old_version_is_out_of_reach"),
    ("Gescheiterter Import gilt als unterbrochen", "changes.py", '                    it.pop("begun")\n                    change.save()\n                    raise', "                    raise",
     "tests/test_packtools.py::test_a_failed_import_leaves_nothing_to_take_back"),
    ("Aktualisieren nimmt den Nachbarn", "packtools_api.py", "            if i.key not in out:\n                home =", "            if i.key not in out and not i.on:\n                home =", "tests/test_packtools.py::test_update_does_not_take_the_neighbour"),
    ("Gebäude auf der Piste geht durch", "claude_airport.py", "        if area := _on_surface(", "        if area := None and _on_surface(",
     "tests/test_claude_airport.py::test_buildings_on_runway_or_taxiway_are_rejected"),
    ("Halbes bleibt in der Bibliothek", "claude_airport.py", '                _delete(st, [i["id"] for i in items])', "                pass",
     "tests/test_claude_airport.py::test_a_failure_leaves_nothing_in_the_library"),
    ("Unbestätigte Lage ist angekreuzt, wenn der Kartendienst ausfällt", "claude_landmarks.py", "if not found:", "if found is False:",
     "tests/test_claude_landmarks.py::test_map_service_down_flags_instead_of_failing"),
    ("Gruppe von Claude wächst einzeln nicht", "claude_landmarks.py", "if e.get(\"claude_group\") == name]", "if e.get(\"claude_group\") == name and e[\"name\"] in {o[\"name\"] for o in objs}]",
     "tests/test_claude_landmarks.py::test_group_grows_when_taken_one_by_one"),
    ("Quelle ohne Bilder für die Kachel geht durch", "claude_routes.py", "if not src.covers(", "if False and not src.covers(",
     "tests/test_claude_routes.py::test_source_must_cover_every_tile"),
    ("Rückgängig lässt die Kachelwahl stehen", "web/claude_map.js", "return () => otSet(before);", "return () => {};",
     "tests/e2e/test_claude_tasks.py::test_orthos_are_preselected_and_nothing_starts"),
    ("Fremde Datei wird überschrieben", "changes.py", "if (f.is_file() and _sha(f)) != (want or False):", "if False:",
     "tests/test_disk_safety.py::test_foreign_pack_changed_or_gone_since_making_is_not_touched"),
    ("Zwischenspeicher wird vor dem Import gelöscht", "ortho_api.py", " or group[\"state\"] != changes.ACTIVE or ", " or ",
     "tests/test_ortho_api.py::test_failed_import_keeps_the_downloads"),
    ("Gruppe ist nach der Rücknahme verloren", "landmark_groups.py", "(changes.READY, changes.SAVED, changes.ACTIVE)", "(changes.READY, changes.ACTIVE)",
     "tests/test_landmark_groups.py::test_group_survives_import_undo_and_reimport"),
    ("0.15.1 F1 Export ohne Bestätigung", "web/route.js", '  await showSaved(d, "Flugplan gespeichert");', "",
     "tests/e2e/test_route.py::test_export_is_saved_and_confirmed"),
    ("0.15.1 F2 Qualitätsstufen passen sich der Breite nicht an", "web/style.css", "repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 8px; margin-bottom: 8px;", "repeat(2, 260px); gap: 8px; margin-bottom: 8px;",
     "tests/e2e/test_route_build.py::test_quality_buttons_follow_the_width"),
    ("0.15.1 F3 Platzhöhe gilt als Flughöhe", "ortho_plan.py", "opt.cruise_ft if p.airport or i in (0, len(pts) - 1) else ", "",
     "tests/test_ortho.py::test_field_elevation_is_not_the_flight_altitude"),
    ("0.15.1 F3 Höhenprofil ohne Wegpunkte", "web/route.js", "    drawMarks(end, top);\n", "",
     "tests/e2e/test_route_build.py::test_profile_shows_the_waypoints"),
    ("0.15.1 F4 Bildquelle der Route fest", "web/route.js", "renew: [...RT.renew], source: sourceOf(RT.src),", "renew: [...RT.renew],",
     "tests/e2e/test_route_build.py::test_source_can_be_chosen_for_a_route"),
    ("0.15.1 F5 scenery_packs.ini nach dem Import nicht aufgeräumt", "changes_api.py", "        if before == after:\n            return\n", "        return\n",
     "tests/test_packtools.py::test_list_is_tidied_after_an_import_and_can_be_taken_back"),
    ("0.15.1 F6 gewählter Ordner öffnet sich nicht", "web/packtools.js", '$("#pt-dive-path").addEventListener("ab-picked", ptOpenPath);\n', "",
     "tests/e2e/test_packtools.py::test_folder_is_chosen_and_opened"),
    ("0.15.1 F7 keine Mehrfachauswahl im Deepdive", "web/packtools.js", "function ptMark(key, e, all) {\n", "function ptMark(key, e, all) {\n  return false;\n",
     "tests/e2e/test_packtools.py::test_several_are_picked_switched_and_extracted"),
    ("0.15.1 F8 „Gruppe aufteilen“ sagt nicht, woran es liegt", "web/packtools.js", '    const v = await ask("Gruppe aufteilen", ', '    const v = await ((...a) => "")("Gruppe aufteilen", ',
     "tests/e2e/test_packtools.py::test_split_explains_itself_and_opens_the_own_set"),
    ("0.15.1 F9 Knöpfe ohne Quickinfo", "web/packtools.js", 'data-do="${what}" title="${PT_TIPS[what]}"', 'data-do="${what}"',
     "tests/e2e/test_packtools.py::test_every_button_says_what_it_does"),
    ("0.15.1 F10 alte Meldungen erscheinen noch einmal", "server.py", "        self.start += len(self)\n", "",
     "tests/test_log.py::test_old_lines_never_come_back"),
    ("0.15.1 F11 Texte lassen sich nicht markieren", "web/style.css", "body { user-select: text; }", "body { user-select: none; }",
     "tests/e2e/test_log.py::test_text_can_be_marked"),
    ("0.15.1 F12 Änderung am Schild kommt nicht an", "web/field.js", "    else Object.assign(pointEdit(item.id), values);\n", "",
     "tests/e2e/test_airfield.py::test_sign_is_clicked_changed_moved_and_removed"),
    ("0.15.1 F12 Linien aus einer anderen Szenerie fehlen", "web/field.js", "  le.taken = d.taken;\n", "",
     "tests/e2e/test_airfield.py::test_take_lines_and_signs_from_another_scenery"),
    ("0.15.1 F12 Lichter in 3D nicht zu sehen", "web/airfield3d.js", "  drawLights(groups.lights, f);\n", "",
     "tests/e2e/test_airfield.py::test_line_and_lights_are_changed_in_3d"),
    ("0.15.1 geschlossene 3D-Vorschau lädt weiter", "web/viewer.js", "  for (const stop of [...V.waiting]) stop(); ", "  ",
     "tests/e2e/test_claude_airport.py::test_closed_view_stops_loading"),
    ("0.15.1 Abbruch bei der letzten Ortho-Textur geht verloren", "ortho_build.py", "        if stop.is_set():                           # Abbruch, als", "        if False:                                   # Abbruch, als",
     "tests/test_ortho_speed.py::test_cancel_at_the_last_texture_is_not_lost"),
    ("0.15.1 F13 Bäume in 3D nicht zu sehen", "web/airfield3d.js", "    groups.trees.add(m);\n", "",
     "tests/e2e/test_airfield.py::test_toggles_radius_and_trees"),
    ("0.15.1 F13 Hindernis nicht rot", "trees.py", "    for s in surfaces:\n        out = np.minimum(out, s.limit(x, y))\n", "",
     "tests/test_trees.py::test_trees_through_the_surface_are_marked"),
    ("0.15.1 F14 Höchsthöhe wird nicht gebaut", "forests.py", "factor = min(1.0, max_h / read_forest(src).top)", "factor = 1.0",
     "tests/test_trees.py::test_build_writes_area_exclusions_and_shorter_forest"),
    ("0.15.1 F14 X-Plane pflanzt in der Fläche weiter", "dsf.py", '            out += [f"PROPERTY sim/exclude_{kind} {w', '            out += [] and [f"PROPERTY sim/exclude_{kind} {w',
     "tests/test_trees.py::test_build_writes_area_exclusions_and_shorter_forest"),
    ("0.16 G1 numpy-Werte brechen die Antwort", "server.py", "isinstance(v, (np.generic, np.ndarray))", "isinstance(v, np.ndarray)",
     "tests/test_work.py::test_numpy_values_do_not_break_an_answer"),
    ("0.16 G3 Abbrechen hat keine Wirkung", "work.py", "    if w.stop.is_set():\n        raise Cancelled", "    if False:\n        raise Cancelled",
     "tests/test_deepdive.py::test_reading_can_be_cancelled_and_leaves_no_change"),
    ("0.16 G13 Verfeinertes Netz bekommt Lücken", "dsf_heights.py", "for i in range(0, len(tris), 85):", "for i in range(85, len(tris), 85):",
     "tests/test_bridges.py::test_finer_mesh_has_no_gaps"),
    ("0.16 G13 Höhen im neuen Netz gehen verloren", "dsf_heights.py", "            rows[k][2] = h\n", "            pass\n",
     "tests/test_bridges.py::test_heights_change_only_at_the_bridge"),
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
