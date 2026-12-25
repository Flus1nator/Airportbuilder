"""Robins Wünsche und gemeldete Fehler, je mit dem Test, der sie nachweist: (Wunsch, „datei::test“)."""

WISHES: list[tuple[str, str]] = [
    ("W4 Feste Adresse", "test_settings.py::test_view_is_remembered_after_a_restart"),
    ("F1 Absturz bei „Region untersuchen“", "test_region_flow.py::test_missing_landmarks_are_listed_and_on_the_map"),
    ("F2 Stille Fehler", "test_region_flow.py::test_errors_in_the_page_are_shown"),
    ("F4 Beschädigte Dateien", "test_messages.py::test_broken_settings_are_reported"),
    ("F7 Falscher X-Plane-Ordner", "test_messages.py::test_wrong_folder_is_refused_with_a_message"),
    ("F8 Rohe Meldungen", "test_messages.py::test_messages_without_server_and_without_network"),
    ("F9 Anzeige", "test_messages.py::test_building_height_is_readable"),
    ("W6 Knopf „Neu starten“", "test_restart.py::test_restart_button_sits_left_of_changes"),
    ("W7 Liste leeren", "test_landmarks_list.py::test_clear_the_list"),
    ("F3 Beenden bricht Arbeit ab", "test_restart.py::test_no_way_out_cuts_off_a_job"),
    ("W1 Einzelne Kacheln nach der Untersuchung", "test_region_choice.py::test_one_tile_and_three_landmarks"),
    ("W2 Jede Kachel wählbar", "test_orthos.py::test_select_a_tile_without_orthos"),
    ("W3 Einzelne Landmarken nach der Untersuchung", "test_region_choice.py::test_landmarks_without_orthos"),
    ("F5 Orthos und Landmarken in einer Änderung", "test_region_choice.py::test_orthos_and_landmarks_share_one_change"),
]
