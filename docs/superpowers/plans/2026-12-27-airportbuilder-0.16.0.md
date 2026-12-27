# Airportbuilder 0.16.0: Umsetzungsplan

**Ziel:** Der Deepdive wird zum Werkzeug, mit dem sich die ganze Custom Scenery ordnen, prüfen und reparieren lässt. Dazu die am 27.12.2026 gemeldeten Fehler.

**Technik:** wie bisher, keine neue Abhängigkeit. Robin hat auf ein Mockup verzichtet („mache alles direkt“), Screenshots gibt es vor der Freigabe.

| Nr. | Wunsch oder Meldung | Ursache oder Umfang |
|---|---|---|
| G1 | Bäume in der 3D-Vorschau „nicht lesbar“ | `/api/trees` lieferte einen numpy-Wahrheitswert, den JSON nicht kennt (fehler.log). Der Server wandelt numpy-Werte jetzt immer um |
| G2 | Deepdive hängt bei `simHeaven_X-World_Europe-4-extras` | 1.586 Kacheln, 2,3 GB, allein `+51+007` hat 293.000 Objekte. Große Pakete öffnen nur den Kartenausschnitt, höchstens 20.000 Objekte. Die Liste der Pakete liest nur noch den Kopf der DSF |
| G3 | Abbrechen, Laufzeitfehler | `work.py`: Abbrechen-Knopf, Abbruch von selbst nach zwei Minuten ohne Fortschritt |
| G4 | apt.dat überschreiben | Änderungen kommen in die apt.dat des Custom-Pakets, Original in `airportbuilder_backup`, Hinweis bleibt |
| G5 | Mehr Schildertypen | Vorlagen: Haltepunkt, CAT I bis III, ILS, Einfahrt verboten, Richtung, Entfernung … |
| G6 | Overlays immer in `yAirportbuilder_Overlays` | Neue Kacheln kommen in das vorhandene Paket, `_2`, `_3` … lassen sich zusammenführen. Straßen bleiben erhalten, weil die Kacheldateien unverändert übernommen werden |
| G7 | Mehrere Pakete und Mehrfachauswahl in 3D | Deepdive öffnet beliebig viele Pakete, Auswahl gemeinsam in 3D |
| G8 | Hierarchie wählbar | Bis zu vier Ebenen: Region, Bereich, Paket, Gruppe, Art |
| G9 | Objekte immer gruppiert | Ohne eigene Gruppe gilt die Art (Gebäude, Fahrzeuge, Licht …) |
| G10 | Neue Gruppe aus mehreren Paketen, in ein Zielpaket | Nur gruppieren, ins Landmarken-Set oder in ein neues Paket |
| G11 | Prüfregeln zum Ankreuzen | Dateien, Texturen, defekte Daten, Duplikate, andere Pakete, Kollisionen, unter Orthos |
| G12 | Reparieren, vergleichen, deaktivieren, löschen | Vorschläge je Fund, Vergleich in zwei 3D-Fenstern |
| G13 | Brücken und Geländehöhen mit Claude | Auftrag für den Kartenausschnitt, an der Brücke wird das Geländenetz der Ortho-Kachel verfeinert und in der Höhe angepasst |

## Aufgaben

- [x] 1 G1 bis G3
- [x] 2 G4 bis G6
- [x] 3 G7 bis G12
- [x] 4 G13
- [ ] 5 Voller Lauf, Screenshots, Freigabe, Version und Versionshinweise
