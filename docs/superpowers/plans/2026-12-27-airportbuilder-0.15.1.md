# Airportbuilder 0.15.1: Umsetzungsplan

**Ziel:** Die am 27.12.2026 gemeldeten Fehler beheben. Dazu zeigt die 3D-Vorschau des Flughafens, was wirklich dort steht: Linien, Lichter, Schilder und Bäume.

**Technik:** wie bisher, keine neue Abhängigkeit. Jede Aufgabe beginnt mit einem roten Test, jeder Fehler steht zusätzlich in `tests/e2e/mutants.py`.

## Wünsche und Ursachen

| Nr. | Meldung | Ursache oder Umfang | Aufgabe |
|---|---|---|---|
| F1 | Route: Exportieren öffnet nur einen Zielordner | Die Datei entsteht, aber nur das Protokoll sagt es. Künftig „Speichern unter“ mit Dateiname, danach eine Bestätigung mit Pfad | 1 |
| F2 | Qualitätsstufen passen sich der Breite nicht an | Festes Raster mit zwei Spalten, Text bricht nicht um | 1 |
| F3 | Höhenprofil passt nicht zum Flug, Punkte fehlen | Am Zielflughafen galt die Platzhöhe als Flughöhe. Wegpunkte wurden nie gezeichnet | 1 |
| F4 | Bildquelle bei Routen nicht wählbar | Der Server kann es, die Oberfläche fehlt | 1 |
| F5 | `scenery_packs.ini` nach dem Import automatisch aufräumen | Eigener Eintrag unter „Änderungen“, damit es sich zurücknehmen lässt | 2 |
| F6 | Deepdive öffnet nur ZIP, Ordner nicht wählbar | Knopf für die Ordnerauswahl fehlt | 2 |
| F7 | Mehrfachauswahl von Objekten | Fehlt. Dazu „Extrahieren“ in ein eigenes Paket | 2 |
| F8 | „Gruppe aufteilen“ immer blass | Gesperrt ohne Begründung | 2 |
| F9 | Quickinfos an den Knöpfen | Fehlen | 2 |
| F10 | „X-Plane Gateway antwortet mit Fehler 403“ beim Prüfen | Alte Zeile: Das Protokoll wurde bei jeder Aktion von vorn gelesen | 1 |
| F11 | Texte und Protokoll kopieren, Protokoll als .txt speichern | Das Programmfenster verbietet die Textauswahl | 1 |
| F12 | 3D-Vorschau mit Lichtern, Schildern, Linien, veränderbar | neu | 3 |
| F13 | Bäume im Umkreis und in den Anflugschneisen | neu | 4 |
| F14 | Flächen mit eigenem Baumbestand und Höchsthöhe | neu | 5 |

## Aufgaben

- [x] 1 Route, Protokoll und Textauswahl
- [x] 2 Tools und Deepdive
- [x] 3 3D-Vorschau: Linien, Lichter, Schilder (nach Freigabe des Mockups)
- [x] 4 3D-Vorschau: Bäume und Hindernisfläche (nach Freigabe des Mockups)
- [x] 5 Eigene Baumflächen (nach Freigabe des Mockups)
- [x] 6 Voller Lauf, Screenshots, Freigabe, Version und Versionshinweise

## Offen

- Der Fehler 403 des Gateway ließ sich nicht nachstellen. Er wird einmal wiederholt und dann verständlich gemeldet.
- Wie Bäume und Baumflächen im Simulator wirken, lässt sich nur in X-Plane prüfen.
