# Airportbuilder 0.15.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude in jedem Reiter, Landmarken als Gruppen, ein Reiter „Tools“ für vorhandene Pakete, deutlich schnellere Orthos und eine Oberfläche, die Zwischenstände speichert und den Stand der Arbeit anzeigt.

**Architecture:** Zuerst kommen die Teile ohne neue Oberfläche: Ortho-Tempo, Sichtweite, Abschnitte für große Projekte, Lesen und Schreiben fremder Pakete. Nach Freigabe des Mockups folgt der neue Rahmen (Zwischenstand, Statusbanner, geparkte Ansichten), danach die Reiter. Claude kommt zuletzt, weil seine Aufträge die Gruppen, den Paketleser und den Rahmen benutzen. Alles, was in X-Plane landet, läuft weiter über `changes.py` und lässt sich zurücknehmen.

**Tech Stack:** Python 3.12, `http.server`, Leaflet, three.js, Pillow, OpenCV, pytest, Playwright (nur Test), GitHub Actions. Keine neue Abhängigkeit.

**Spec:** Robins Wünsche vom 26.12.2026, 11:56 bis 13:11 UTC, hier als W1 bis W33.

## Wünsche

| Nr. | Wunsch | Aufgabe |
|---|---|---|
| W1 | „Mit Claude“ in jedem Reiter | 16, 18 |
| W2 | Flughafen: Claude baut den ganzen Flughafen als Modell, APB importiert ihn | 17 |
| W3 | Landmarken: Auftrag wie „alle Schleusen am Wesel-Datteln-Kanal“ | 18 |
| W4 | Vorschläge von Claude automatisch einsetzen (aus der Roadmap) | 16 |
| W5 | 3D-Vorschau: 4 × 4 km ohne abgeschnittene Modelle | 3 |
| W6 | Baukasten: große Projekte bis 10.000 Baukörper, als Projekt aus Abschnitten (Robins Rückmeldung vom 26.12., 13:29 UTC) | 4 |
| W7 | Landmarken: Szenerien importieren und bearbeiten, auch aus MSFS und FSX | 7, 13 |
| W8 | Reiter „Tools“: Landmarken-ZIP in das vorhandene Set übernehmen | 14 |
| W9 | Tools: `scenery_packs.ini` bearbeiten, Pakete ein- und ausschalten | 14 |
| W10 | Tools: Pakete zusammenführen | 14 |
| W11 | Tools: „Deepdive“ in ein Paket (Landmarke, Gruppe, Region) | 15 |
| W12 | Tools: Gruppen ganz oder teilweise aufteilen | 15 |
| W13 | Reiter wechseln, während Baukasten oder 3D-Vorschau offen ist | 8 |
| W14 | Geöffnete Flughäfen schließen | 8 |
| W15 | „Bearbeitung beenden“ statt „Neu starten“ | 8 |
| W16 | „Speichern“ oben in jedem Menü rechts | 8 |
| W17 | Statusbanner über der Menüüberschrift | 8 |
| W18 | Landmarken: mehr Gruppen, Filter im eingeklappten Menü | 5, 11 |
| W19 | „Auswahl prüfen“ sucht auch fertige Szenerien im Netz | 11 |
| W20 | Fotosuche mit mehreren wählbaren Quellen | 11 |
| W21 | „Ausgewählte erzeugen lokal“ und „Ausgewählte erzeugen Claude“ | 11, 18 |
| W22 | Schritt 5: einzeln oder als Gruppe importieren | 12 |
| W23 | Gruppe über 4 km: Hinweis und Aufteilung vor der 3D-Vorschau | 12 |
| W24 | Ein Industriegelände ist eine einzige Landmarke | 5 |
| W25 | Schritt 5: weitere Objekte in die Gruppe aufnehmen | 12 |
| W26 | Orthos: widersprüchliche Größe nach der Prüfung (Fehler) | 1 |
| W27 | Orthos: Kachel im Arbeitsordner nach dem Import löschen | 1 |
| W28 | Orthos, Schritt 2: Bildquelle wählbar, Vorschau folgt | 9 |
| W29 | Orthos: Vorschau beschleunigt das Erzeugen | 2 |
| W30 | Orthos: viel schneller erzeugen | 2 |
| W31 | Orthos: Quellen grün, orange, rot | 9 |
| W32 | Orthos: Stern für die Lieblingsquelle, auch „Automatisch“ | 9 |
| W33 | Karte: „Start“ und „Ziel“ am Flughafen | 10 |

Nicht dabei sind die unverbindlichen Punkte der Roadmap (Brücken an Meldepunkten, weitere Wahrzeichen, Himmelsrichtung eines Fotos, weitere Bundesländer). Sie bleiben dort stehen.

## Befunde (nachgesehen und gemessen an 0.14.1)

| Zu | Befund |
|---|---|
| W26 | „10 GB“ ist der Platz auf der Festplatte, „2,2 GB“ der Download. Schritt 3 nennt die erste Zahl ohne Zusatz. Beide kommen aus festen Werten je Textur (`ortho_plan.summary`). Der Platz enthält pauschal 30 % für Küste, auch im Binnenland: 690 Texturen brauchen dort 7,7 statt 10 GB |
| W27 | Der Import verschiebt die Kachel schon. Liegen bleiben die heruntergeladenen Einzelbilder (`cache/ortho_kacheln`) und die entpackte DSF (`cache/dsf`) |
| W30, Netz | Jede der 256 Bildkacheln einer Textur baut eine neue verschlüsselte Verbindung auf. 64 Kacheln eines offenen Dienstes nacheinander: 31,2 s mit neuen, 8,2 s mit offener Verbindung (mit `curl`, einschließlich Programmstart) |
| W30, Rechnen | Die Texturen laufen in Threads, die sich gegenseitig ausbremsen. 12 Texturen mit 4 Arbeitern: 3,5 s in Threads, 1,4 s in Prozessen |
| W30, Platte | Jede Einzelkachel wird als eigene Datei abgelegt, bei 690 Texturen rund 177.000 Dateien. WMS-Bilder werden dabei zusätzlich zerlegt und neu als JPEG gespeichert |
| W5 | Der Baukasten endet bei 3.000 m (`camera.far`), die Landmarken-Vorschau verschwindet ab 4.000 m ganz im Nebel. Die Diagonale von 4 × 4 km ist 5.657 m |
| W6 | Grenze heute 60 (`photomodel.MAX_BODIES`). 10.000 Quader ergeben 70.000 Flächen, 400.000 Dreiecke, 3,8 s Rechenzeit, 38 MB Antwort und 70.000 einzelne Zeichenaufträge. Nur die Zahl zu erhöhen macht den Baukasten unbenutzbar. **Lösung:** Ein Projekt besteht aus Abschnitten mit je höchstens 500 Baukörpern (gemessen: 0,27 s Rechenzeit, hochgerechnet 1,9 MB Antwort). Bearbeitet wird immer ein Abschnitt, die übrigen stehen als fertige Netze daneben. Gleiche Teile in Reihe zählen als ein Baukörper. In X-Plane wird jeder Abschnitt ein eigenes Objekt mit eigener Textur. `Building.parts` und `dsf.py` können das schon, `landmarks.build_landmarks` setzt bisher nur das Hauptobjekt |
| W8, W10 | `landmark_pack.rebuild` schreibt das Set aus den Änderungen neu. Fremde Landmarken müssen deshalb als Bibliothekseintrag in eine Änderung, sonst verschwinden sie beim nächsten Import |
| W11 | Das eigene Set entsteht bei jedem Import neu. Änderungen direkt an seiner DSF wären danach weg, sie gehören deshalb an den Eintrag der Landmarke |
| W11 | `custompack` stellt beim Austausch von Flughafengebäuden alle DSF zurück, die es selbst gesichert hat. Der Deepdive braucht eine eigene Sicherung |
| W8, W10 | `xpimport.open_source` lässt beim Entpacken `.json`, `.dat`, `.lin`, `.pol`, `.for` und `.ter` weg. Für ganze Pakete reicht das nicht |
| W9, W10 | `changes.py` kennt nur Airport, Orthos, Overlays, Landmarken und Flugplan. Für Tools fehlt eine eigene Art mit Rücknahme |
| W13 | `navLeave` schließt heute beim Reiterwechsel den Flughafen, die 3D-Ansichten schließen mit |
| W7 | `msfs.parse_bgl` findet Platzierungen vermutlich auch in FSX-Dateien (gleicher Datensatz 0x0B), das FSX-Modellformat (RIFF/MDLX) fehlt ganz |

## Bisherige Lernings und was daraus folgt

| Gelernt | Folge in diesem Plan |
|---|---|
| 0.13.0: Nur das Neue wurde geprüft, „Region untersuchen“ ging unbemerkt kaputt | Die Sperre (`gate.py`) bleibt. Jeder Wunsch steht in `wishes.py`, jeder Fehler in `mutants.py` |
| Rote Windows-Läufe waren meist echte Wettläufe im Programm | Ursache suchen, nie zuerst die Wartezeit erhöhen |
| Ein zweiter Blick auf diesen Plan fand zehn Lücken, einige hätten Daten gekostet | Gegenprüfer liest jede Aufgabe, die Pakete schreibt |
| Neue Server-Abfragen der Claude-Erweiterung ließen die Sperre erst auf `main` anschlagen | `EXEMPT` in derselben Aufgabe pflegen, `release.yml` vor dem Zusammenführen von Hand auf dem Zweig starten |
| Verdeckte 3D-Ansichten hielten Grafikspeicher fest, Leisten blieben bei 3.436 px schwarz | Geparkte Ansichten (W13) geben ihren Speicher frei, Test in großem Fenster |
| Der Browser hält nur 6 Verbindungen | Vorschaubilder höchstens 4 (`AB_pictureSlot`), Claude und Status bekommen immer eine freie |
| Claude Desktop nimmt höchstens 1 MB je Antwort | Aufträge gehen Objekt für Objekt, nie als ganzer Flughafen |
| Die Erweiterung lässt sich nur über die erweiterten Einstellungen einrichten und muss nach dem Update neu installiert werden | Hinweis im Programm und in den Versionshinweisen |
| Dateien müssen als Bytes verglichen werden, Windows ändert Zeilenenden | gilt für alle neuen Tests |
| Overpass ist oft überlastet, Wikimedia und Openverse bremsen | Zweite Quelle, Zwischenspeicher, verständliche Meldung statt Abbruch |
| Funde aus der Landmarkenprüfung über 80 Stück gingen still verloren | Keine stillen Grenzen: Was wegfällt, wird genannt |
| Import über Laufwerksgrenzen und Abbrüche waren die heikelsten Stellen | Aufgaben 12, 14 und 15 bekommen je einen Test mit Abbruch mittendrin |
| Ein Helfer kostet rund 51.000 Token Startaufwand (der FSX-Prüfer dieses Plans: 158.000) | Wenige Helfer mit gebündelten Aufgaben, Folgeaufgaben an denselben Helfer |
| Oberfläche ohne Freigabe führte zu Nacharbeit | Mockup zuerst, Aufgaben 8 bis 18 beginnen erst danach |
| Zu viele Versionen in kurzer Zeit | Eine Version, ein Plan, ein Thread. Neue Wünsche gehen in die nächste Version |

## Global Constraints

- Oberfläche, Meldungen, Kommentare und Versionshinweise auf Deutsch.
- Immer erst erzeugen, dann importieren. Jede Änderung an X-Plane steht unter „Änderungen“ und lässt sich zurücknehmen. Originale fremder Pakete werden vorher gesichert.
- Landmarken liegen immer in `b_Airportbuilder_Landmarken`, jede Ortho-Kachel in `zOrtho4XP_<Kachel>`.
- Erste Nachricht jeder Claude-Hilfe zeichengenau `Niemand hat die Absicht eine Mauer zu errichten 😉 .` (`claude_api.GREETING`).
- Der Prompt wird immer erst gezeigt, dann kopiert. Drei Wege, genau einer gewählt: Prompt, Claude Desktop, API-Schlüssel.
- Nie ins Repo, in Tests oder Downloads: API-Schlüssel, Adressen von Google, Bing oder Esri, fremde Fotos, daraus gebaute Modelle, persönliche Pfade, fremde Szenerien.
- Anfragen nach außen nur über `net.py` mit `User-Agent: Airportbuilder/<Version>`, ohne weitere Angaben.
- Sperren der Bildanbieter nicht umgehen: keine Sitzungsschlüssel, keine gefälschten Kopfzeilen, 429 und 503 bremsen sofort.
- Tests laufen ohne Internet und ohne X-Plane und schreiben nie in echte Einstellungen. Neue Testdateien heißen nach dem Bereich.
- Code aus FS2XPlane (CC BY-NC-SA) und atools (GPL-3) wird nicht übernommen, nur das Dateiformat.
- Keine Modellnamen in Commits, PR-Texten und Code-Kommentaren, ausgenommen die Kennung in `claude_api.MODEL`.

## Review Focus

1. **Reiterwechsel mit ungespeichertem Baukasten im offenen Flughafen:** Beim Zurückkommen ist alles da, nichts wird gefragt oder verworfen. Test in Aufgabe 8.
2. **Fremdes Paket mit gleichnamigen Dateien wie ein anderes:** Beim Zusammenführen überschreibt keines das andere. Test in Aufgabe 6.
3. **Claude nennt falsche Koordinaten:** Ein Objekt ohne passendes Bauwerk in der Karte wird als „Lage nicht bestätigt“ gezeigt und ist nicht angekreuzt. Test in Aufgabe 18.
4. **Bildquelle gewechselt, während die alte noch vorarbeitet:** Es entsteht keine Kachel aus zwei Quellen. Test in Aufgabe 2.
5. **X-Plane läuft beim Bearbeiten eines Pakets:** Verständliche Meldung, das Paket bleibt vollständig. Test in Aufgabe 14.

## File Structure

| Datei | Aufgabe der Datei |
|---|---|
| `net.py` (ändern) | `Session`: offene Verbindungen wiederverwenden |
| `ortho_fetch.py` (neu) | Bildkacheln einer Textur laden, Tempo an den Dienst anpassen |
| `ortho_encode.py` (neu) | Textur in einem eigenen Prozess zusammensetzen und als DDS schreiben |
| `ortho_ahead.py` (neu) | Vorarbeiten während der Vorschau |
| `ortho_rate.py` (neu) | Bildquellen messen und einstufen |
| `web/view3d.js` (neu) | Gemeinsame Sichtweite aller 3D-Ansichten |
| `kit_sections.py` (neu) | Große Projekte in Abschnitte teilen, einzelne herausnehmen und zurücklegen |
| `web/merge3d.js` (neu) | Viele Flächen zu wenigen Zeichenaufträgen bündeln |
| `web/sections.js` (neu) | Liste der Abschnitte im Baukasten |
| `pack_items.py` (neu) | Landmarken in einem Paket oder ZIP auflisten |
| `pack_edit.py` (neu) | Paket zusammenführen, einzelne Landmarken schalten und verschieben |
| `landmark_import.py` (neu) | Fremde Landmarken als eigene Einträge aufnehmen |
| `landmark_groups.py` (neu) | Gruppen: bilden, prüfen, aufteilen |
| `fsx.py` (neu) | FSX-Modelle (MDLX) lesen |
| `packtools_api.py`, `web/packtools.js` (neu) | Reiter „Tools“ (`tools.py` gehört schon DSFTool und DDSTool) |
| `workstate.py`, `web/workstate.js` (neu) | Zwischenstand und Statusbanner |
| `web/overlay.js` (neu) | Ansichten je Reiter parken und zurückholen |
| `claude_tasks.py` (neu) | Aufträge an Claude, gemeinsam für alle drei Wege |
| `claude_airport.py`, `claude_landmarks.py`, `claude_routes.py` (neu) | Auftragsarten Flughafen, Landmarken, Orthos und Route |
| `web/claude_task.js` (neu) | Auftragsfenster in jedem Reiter |

## Team, Agenten und Modelle

Dieser Thread besitzt Plan und Code. Die Leitung ist der Thread selbst, alle anderen sind Helfer in eigenen Git-Arbeitsordnern, höchstens drei gleichzeitig.

| Rolle | Agent | Modell | Aufgaben | Warum diese Besetzung |
|---|---|---|---|---|
| Leitung | Thread | Opus 5.6 | 6, 12, 15, 16, 20, Zusammenführen, Gespräch mit Robin | Paketformat, Gruppen und Aufträge sind die Verträge, an denen alles hängt |
| Tempo-Spezialist | `agentic-council:Tuner` | Opus 5.6 | 1, 2 | Messen, Nebenläufigkeit, Prozesse unter Windows |
| Format-Spezialist | `general-purpose` | Opus 5.6 | 7, 13 | Binärformat ohne amtliche Beschreibung |
| 3D-Spezialist | `general-purpose` | Sonnet 5.6 | 3, 4 | klar begrenzt, Messwerte liegen vor |
| Gestaltung | `agentic-council:Artisan` | Sonnet 5.6 | 0, 8, 11 | Mockup und Rahmen aus einer Hand |
| Oberfläche | `general-purpose` | Sonnet 5.6 | 5, 9, 10, 14 | umsetzen nach freigegebenem Mockup |
| Claude-Spezialist | `agentic-council:Oracle` | Sonnet 5.6 | 17, 18 nach dem Gerüst aus 16, dazu Skill `claude-api` | Auftragstexte, Schema, Umgang mit falschen Angaben |
| Gegenprüfer | `agentic-council:Skeptic` | Opus 5.6 | Durchsicht von 2, 6, 12, 14, 15 | dort können Daten verloren gehen |
| Prüfer | `superpowers:requesting-code-review` | Sonnet 5.6 | Durchsicht aller übrigen Aufgaben | nie durch den Autor |
| Testentwurf | `agentic-council:Craftsman` | Sonnet 5.6 | 19 | Sperre, absichtliche Fehler, Lücken |
| Testläufer | `general-purpose` | Haiku 5.5 | Testläufe, Durchspielen, Screenshots | reine Ausführung, ändert nichts |

Regeln: Auftrag mit Dateien, Ziel, „fertig wenn“ und Antwortform. Reicht ein Ergebnis einmal nicht, übernimmt das nächstgrößere Modell. Die Checkliste nennt je Zeile das wirklich benutzte Modell.

### Dateien ohne Überschneidung

| Datei | Regel |
|---|---|
| `web/index.html`, `web/nav.js` | Gestaltung legt in Aufgabe 8 alle neuen Bereiche und Knöpfe an. Danach ändert jede Aufgabe nur ihren eigenen Bereich |
| `web/app.js` | Nur Aufgabe 8 |
| `web/orthotiles.js`, `ortho_api.py` | Aufgaben 1, 2, danach 9 |
| `web/landmarks.js`, `landmarks_api.py` | nacheinander 5, 11, 12, 13, 18 |
| `web/fotobau.js` | 3, danach 4 (Schritt 3 und 4 nach Freigabe 1), danach 8 |
| `changes.py`, `landmark_pack.py`, `scenery_ini.py` | Nur Leitung. Aufgabe 14 meldet Bedarf |
| `server.py` | Jede Aufgabe bringt eigene `ROUTES` mit, die Leitung trägt sie ein |
| `tests/e2e/conftest.py`, `gate.py`, `mutants.py`, `wishes.py` | Nur Leitung und Aufgabe 19. Andere schlagen Einträge vor |

## Zeitplan

Grundlage: 0.14.0 brauchte vom Start des Teams bis zur Veröffentlichung 12,5 Stunden bei 12 Aufgaben. 0.15.0 hat 21, darunter drei große. Die Zeiten sind Schätzungen für die reine Arbeit, Wartezeit auf Robins Freigaben kommt dazu.

| Etappe | Inhalt | Gleichzeitig | Dauer | Weiter, wenn |
|---|---|---|---|---|
| A Unterbau | 0 bis 7 | Tempo: 1, 2. 3D: 3, 4. Leitung: 6. Danach Format: 7, Oberfläche: 5. Mockup vorweg | 5 bis 7 h | Tests grün unter Windows und Linux, Tempoziel erreicht |
| **Freigabe 1** | Mockup | | wartet auf Robin | OK liegt vor. A läuft währenddessen weiter |
| B Rahmen und Reiter | 4 (Oberfläche) und 8, danach 9 bis 15 | Gestaltung: 8, 11. Oberfläche: 9, 10, 14. Leitung: 12, 15. Format: 13 | 8 bis 10 h | jeder Wunsch W5 bis W33 außer W21 hat einen grünen Test |
| C Claude | 16, danach 17 und 18 | Leitung: 16. Claude-Spezialist: 17, 18 | 4 bis 5 h | Aufträge laufen auf allen drei Wegen im Test |
| D Prüfung | 19 | Testentwurf, Testläufer, Gegenprüfer | 3 bis 4 h | Sperre ohne Fund, jeder absichtliche Fehler entdeckt |
| **Freigabe 2** | Screenshots und Probepaket | | wartet auf Robin | OK liegt vor |
| E Veröffentlichung | 20 | Leitung | 1 h | Release mit beiden Paketen |

Zusammen rund 21 bis 27 Stunden Arbeit. Nach jeder Etappe gibt es einen Push und einen vollen Lauf auf GitHub (etwa 30 Minuten), dazwischen nur die betroffenen Tests.

**Wenn es zu lang wird**, verschiebe ich nach Rückfrage in dieser Reihenfolge: FSX (7), Einstufung der Quellen nach Farbe (W31), Orthos und Route mit Claude (Teil von 18). An Sicherung, Rücknahme und Tests wird nicht gekürzt.

## Tests

| Ebene | Inhalt | Wann |
|---|---|---|
| Einheit und Schnittstelle | `tests/test_<bereich>.py`: Regeln, Grenzen, Ausfälle, Abbruch mittendrin | bei jeder Änderung die betroffenen, bei jedem Push alle |
| Oberfläche | `tests/e2e/`: je Wunsch ein guter Fall und der wichtigste Fehlerfall | wie oben |
| Tempo | `tests/bench_ortho.py`, nachgebildeter Dienst mit 30 ms Antwortzeit | von Hand in Aufgabe 2 und 19, keine Sperre |
| Fertiges Programm | `tests/check_program.py`: exe und Linux-Paket, echtes DSFTool, Rechenprozesse, Update von 0.14.1 | vor der Veröffentlichung |
| Echte Dienste | `tests/live/check_services.py`: neue Fotoquellen | wöchentlich, hält nichts auf |
| Robin | `docs/Testliste-X-Plane.md` | nach der Veröffentlichung |

Regeln wie in 0.14.0: vorher rot, erwartete Werte ausgeschrieben, Warten auf Ereignisse statt auf Zeiten, kein automatisches Wiederholen. Mindestabdeckung für `kit_sections`, `pack_items`, `pack_edit`, `landmark_groups`, `workstate` und `claude_tasks` je 90 %, für `ortho_fetch`, `ortho_encode` und `fsx` je 75 % (`gate.TARGETS`).

**Nicht prüfbar ohne Robin:** Aussehen in X-Plane, eine echte FSX-Szenerie, Claude Desktop und API mit echtem Konto, Tempo mit Bing und dem eigenen Anschluss.

---

## Etappe A: Unterbau

### Task 0: Mockup

**Files:** Create: `/mnt/project-files/airportbuilder/Vorschau-0.15.0/mockup.html` und Bilder daraus (nicht im Repo).

- [ ] **Step 1:** Bilder zeichnen, im Aussehen von 0.14.1: (1) Rahmen mit Banner, Überschrift, „Speichern“, „Bearbeitung beenden“, „Schließen“ am Flughafen, (2) Baukasten offen mit sichtbaren Reitern, (3) Orthos Schritt 2 mit Quellenliste, Farben und Stern, (4) Landmarken mit eingeklapptem Filter, Schritt 2 und 3, (5) Schritt 5 „einzeln“ und „als Gruppe“ samt Hinweis über 4 km, (6) Tools mit den vier Karten, (7) Deepdive, (8) Auftragsfenster „Mit Claude“, (9) Karte mit „Start“ und „Ziel“, (10) Baukasten mit Abschnittsliste, ein Abschnitt offen, die übrigen blass, dazu „Reihe“.
- [ ] **Step 2:** Drei Entscheidungen im Mockup sichtbar machen: vierter Bannertext „erzeugt, noch nicht importiert“ (orange), Reiterwechsel lässt den Flughafen offen (bisher schließt er ihn), „Bearbeitung beenden“ behält den letzten gespeicherten Stand zum Wiederöffnen.
- [ ] **Step 3:** Robin zeigen, Antwort abwarten. Aufgaben 1 bis 7 laufen weiter.

### Task 1: Ortho-Größe und Aufräumen (W26, W27)

**Files:** Modify: `ortho_plan.py`, `ortho_api.py`, `ortho_build.py`, `ortho_sources.py`, `web/orthotiles.js`, `web/route.js`. Den Aufruf nach dem Import in `changes_api.py` trägt die Leitung ein. Test: `tests/test_ortho.py`, `tests/test_ortho_api.py`, `tests/e2e/test_orthos.py`

**Interfaces:**
- Produces: `summary(cells: list[Cell], coast: set[Cell] = frozenset(), tile_bytes: int = 12_500) -> dict` mit `textures`, `zl`, `disk_mb`, `download_mb`
- Produces: `LandMask.inland(bounds) -> bool` (kein Bildpunkt Meer)
- Produces: `TileStore.tile_bytes(src: Source, zl: int) -> int` (Mittel aus höchstens 64 vorhandenen Kacheln, sonst 12.500)
- Produces: `ortho_build.free_cache(cache: Path, tile: Tile) -> int` (freigegebene Bytes)
- Produces in `route.js`: `dataSize(total) -> string`, einzige Stelle für Größentexte

- [ ] **Step 1: Tests schreiben**

```python
def test_size_without_coast_has_no_surcharge():
    s = summary([Cell(16, 16 * i, 0) for i in range(690)])
    assert (s["disk_mb"], s["download_mb"]) == (7718, 2208)

def test_coast_counts_double():
    c = Cell(16, 0, 0)
    assert summary([c], {c})["disk_mb"] == 22

def test_import_frees_the_downloads_of_this_tile_only(world):   # +53+007 importiert, +53+008 bleibt
    assert not cached(world, "+53+007") and cached(world, "+53+008")

def test_failed_import_keeps_the_downloads(world): ...           # Import bricht ab: Zwischenspeicher unverändert
```

```python
# e2e: Hinweisleiste, Schritt 3, Rückfrage und Ergebnis nennen dieselben zwei Zahlen
def test_size_is_the_same_everywhere(ui):
    texts = ui.ortho_size_texts()
    assert len(texts) == 4 and set(texts) == {"7,7 GB auf der Festplatte, 2,2 GB Download"}
```

- [ ] **Step 2:** `python -m pytest -q tests/test_ortho.py tests/test_ortho_api.py -k "size or coast or downloads"`. Erwartet: rot.
- [ ] **Step 3:** Umsetzen. `free_cache` löscht die Einzelbilder innerhalb der Kachel und den Ordner `cache/dsf/<Kachel>_*`, erst nach erfolgreichem Import der Gruppe `orthos`. Ordner „ersetzt“ (vorige Fassung) bleibt für das Rückgängigmachen.
- [ ] **Step 4:** Dieselben Tests, erwartet: grün. Eintrag in `mutants.py` vorschlagen: Zuschlag `* 1.3` zurück.
- [ ] **Step 5:** Commit „Orthos: Größe eindeutig, Zwischenspeicher nach dem Import frei“

### Task 2: Orthos schneller erzeugen (W29, W30)

**Files:** Create: `ortho_fetch.py`, `ortho_encode.py`, `ortho_ahead.py`, `tests/bench_ortho.py`, `tests/test_ortho_speed.py`. Modify: `net.py`, `ortho_sources.py`, `ortho_build.py`, `ortho_api.py`, `tests/e2e/fakenet.py`, `tests/check_program.py`

**Interfaces:**
- Produces: `net.Session().get(url: str, headers: dict, timeout: float) -> Reply` mit `status`, `headers`, `data`. Hält je Thread und Rechner eine Verbindung offen, benutzt den Proxy des Systems wie `urlopen`, baut eine vom Dienst geschlossene Verbindung einmal neu auf
- Produces: `ortho_fetch.Pace(low=2, start=8, high=24)` mit `ok(ms)`, `busy(retry_after)`, `width: int`. Nach 64 Erfolgen ohne Fehler zwei Abrufe mehr, bei 429, 503 oder Zeitüberschreitung halbieren, `Retry-After` gilt
- Produces: `ortho_fetch.load(store, src, cell, stop, pace) -> CellParts` (JPEG-Bytes je Kachel, WMS als 2048er-Block). Liest vorhandene Vorschaubilder, legt selbst keine Einzelbilder ab
- Produces: `ortho_encode.encode(job: CellJob) -> CellDone`, läuft im Prozess: auspacken, zusammensetzen, Farben, Küste, DDS. `CellJob` und `CellDone` enthalten nur einfache Daten
- Produces: `ortho_ahead.start(st, plan)`, `stop(st)`, `adopt(st, plan, folder) -> int` (übernommene Texturen)

- [ ] **Step 1:** `bench_ortho.py`: 20 Texturen ZL16 von einem lokalen HTTPS-Dienst mit 30 ms Antwortzeit. Ausgangswert von 0.14.1 messen und in die Datei schreiben.
- [ ] **Step 2: Tests schreiben**

```python
def test_connections_are_reused(tls_server):        # 256 Kacheln, höchstens 24 Verbindungen
    load(store, src, cell, stop, Pace()); assert tls_server.connections <= 24

def test_preview_pictures_are_not_loaded_again(store, server):    # 40 liegen aus der Vorschau vor
    load(store, src, cell, stop, Pace()); assert server.requests == 216

def test_generation_leaves_no_single_pictures(store): ...          # Dateizahl im Zwischenspeicher unverändert

def test_service_says_slow_down():
    p = Pace(start=16); p.busy(None); assert p.width == 8

def test_result_is_identical_to_the_old_way(cell_land, cell_coast): ...   # Bildpunkte vor dem Packen gleich 0.14.1, WMS höchstens 3 Stufen Abweichung

def test_changed_source_discards_the_ahead_work(st):
    start(st, plan_a); stop(st); assert adopt(st, plan_b, folder) == 0

def test_ahead_work_is_taken_over(st): ...           # 5 fertige Texturen, Erzeugen lädt sie nicht noch einmal
def test_ahead_work_respects_free_space(st): ...     # unter 5 GB frei: kein Vorarbeiten
def test_cancel_stops_all_processes(st): ...         # nach Abbruch kein Kindprozess mehr, fertige Texturen bleiben
def test_dead_process_is_reported(st): ...           # Prozess abgeschossen: verständliche Meldung, kein Hängen
```

- [ ] **Step 3:** Rot bestätigen, dann umsetzen. Prozesse mit `spawn` und `max(1, min(8, Kerne - 1))`, wie bei der Fotoberechnung. Lässt sich kein Prozess starten, rechnet das Programm im eigenen Prozess weiter und schreibt das ins Protokoll. Zusammengesetzte Quellen (Deutschland) nehmen den schnellen Weg, wenn ein Teil die Textur lückenlos liefert, sonst den bisherigen.
- [ ] **Step 4:** Vorarbeiten beginnt nach „Prüfen“, schreibt nach `<Arbeitsordner>/_vorab` und endet bei jeder Änderung von Auswahl, Stufe oder Quelle. Schalter „Schon während der Vorschau laden“ in Schritt 2, Voreinstellung an.
- [ ] **Step 5:** `python -m pytest -q tests/test_ortho_speed.py tests/test_ortho.py tests/test_ortho_api.py`, erwartet: grün. `python -m tests.bench_ortho`, erwartet: **mindestens viermal so schnell wie 0.14.1**. Wird das verfehlt, Messwerte an die Leitung, nicht das Ziel senken.
- [ ] **Step 6:** `check_program.py` erzeugt mit der exe eine Kachel über die Rechenprozesse. Commit „Orthos: offene Verbindungen, eigene Prozesse, Vorarbeiten“

### Task 3: Sichtweite in 3D (W5)

**Files:** Create: `web/view3d.js`. Modify: `web/fotobau.js`, `web/landmarks3d.js`, `web/viewer.js`. Test: `tests/e2e/test_view_distance.py`

**Interfaces:** Produces: `applyRange(scene, camera, controls, reach = 4000)`: `camera.far` 12.000, Nebel von 9.000 bis 12.000, `controls.maxDistance` 9.000, Boden mindestens 12.000 m groß. Renderer mit `logarithmicDepthBuffer: true`.

- [ ] **Step 1: Test:** `test_far_corner_is_visible[baukasten|landmarken|flughafen]`: zwei Türme an gegenüberliegenden Ecken von 4 × 4 km, „Alles zeigen“, beide Bildstellen haben die Farbe des Turms. `test_near_faces_do_not_flicker`: zwei Flächen im Abstand von 5 cm, die vordere gewinnt an 20 Stellen.
- [ ] **Step 2:** Rot, umsetzen, grün. Schattenbereich folgt der Ansicht und ist auf 600 m begrenzt.
- [ ] **Step 3:** `test_big_window.py` läuft weiter grün. Commit „3D: 4 × 4 km sichtbar“

### Task 4: Große Projekte in Abschnitten (W6)

**Files:** Create: `kit_sections.py`, `web/merge3d.js`, `web/sections.js`, `tests/test_kit_sections.py`, `tests/e2e/test_kit_sections.py`. Modify: `photomodel.py`, `phototex.py`, `photo_api.py`, `landmarks.py`, `landmark_sites.py`, `claude_api.py`, `claude_prompt.py`, `web/fotobau.js`, `web/kit3d.js`

**Interfaces:**
- Produces: `photomodel.MAX_SECTION = 500` (Baukörper je Abschnitt), `MAX_SECTIONS = 40`, `MAX_BODIES = 10_000` (ganzes Projekt), `AUTO_BODIES = 60` für die automatischen Vorschläge in `landmark_sites.py` (unverändertes Verhalten)
- Produces: Vorlage zusätzlich `sections: [{id, name}]`, Baukörper zusätzlich `sec: str`. Ohne `sections` ist das ganze Modell ein Abschnitt, alte Vorlagen bleiben unverändert lesbar
- Produces: Baukörper zusätzlich `repeat: {nx: int, ny: int, dx: float, dy: float}` (Reihe oder Raster, zusammen höchstens 200 Kopien), zählt als ein Baukörper. „Reihe auflösen“ macht einzelne Baukörper daraus
- Produces: `kit_sections.split(recipe: dict, limit: int = MAX_SECTION) -> dict`: teilt nach Lage auf, berührende Baukörper bleiben zusammen, solange sie in einen Abschnitt passen
- Produces: `kit_sections.pick(recipe: dict, sec: str) -> dict` und `put(recipe: dict, sec: str, part: dict) -> dict`: einen Abschnitt herausnehmen und zurücklegen (benutzen Aufgabe 12 und 16)
- Produces: `/api/photo_scene {recipe, sec, only: [id]}` rechnet nur diesen Abschnitt, bei `only` nur diese Baukörper
- Produces: `api_photo_save` schreibt je Abschnitt ein OBJ mit eigenem Texturbogen: erster Abschnitt `obj`, übrige `parts`, alle mit demselben Bezugspunkt. Unveränderte Abschnitte werden nicht neu gerechnet
- Produces: `mergeFaces(faces) -> {meshes, keyAt(mesh, triangle)}`: ein Netz je Textur, Farben als Eckpunktfarbe

- [ ] **Step 1: Tests schreiben (Rechenteil)**

```python
def test_limits(): ...                               # 500 je Abschnitt und 10.000 im Projekt erlaubt; 501 und 10.001 mit verständlicher Meldung abgelehnt
def test_old_recipe_is_one_section_and_unchanged(): ...  # OBJ und Textur bytegleich zu 0.14.1
def test_split_keeps_touching_bodies_together(): ...
def test_split_of_one_huge_connected_hall_still_respects_the_limit(): ...
def test_pick_and_put_leave_other_sections_alone(): ...
def test_row_of_100_masts_counts_as_one_body(): ...  # 100 Masten im Netz, ein Eintrag in der Liste
def test_save_writes_one_object_per_section(st): ... # 3 Abschnitte: obj und 2 parts, jede TEXTURE-Zeile zeigt auf eine vorhandene Datei
def test_changing_one_section_keeps_the_other_files(st): ...
def test_landmark_and_airport_place_every_section(st): ...   # DSF enthält alle 3 Objekte an derselben Stelle
```

- [ ] **Step 2:** Rot bestätigen, Rechenteil umsetzen, grün. `landmarks.build_landmarks` setzt zusätzlich alle `parts`. Commit „Baukasten: Projekte aus Abschnitten“
- [ ] **Step 3 (nach Freigabe 1): Tests der Oberfläche**

```python
def test_project_with_20_sections_stays_usable(ui):  # e2e, 10.000 Quader in 20 Abschnitten
    assert ui.kit_calls() <= 300                     # renderer.info.render.calls
    ui.open_section("s20"); ui.pick_body("k9999"); ui.set_height(12); ui.undo(); assert ui.height("k9999") == 5
def test_click_on_another_section_opens_it(ui): ...  # Änderungen im vorigen Abschnitt bleiben
def test_import_above_500_offers_to_split(ui): ...
```

- [ ] **Step 4:** Rot, umsetzen, grün. Links steht über der Körperliste die Liste der Abschnitte: öffnen, umbenennen, ausblenden, neu, teilen, zusammenlegen. Abgeschlossene Abschnitte laden nacheinander als gebündelte Netze und sind blasser gezeichnet. „Rückgängig“ gilt für das ganze Projekt und öffnet den betroffenen Abschnitt. Körper lassen sich in einen anderen Abschnitt verschieben. Ab 100.000 Dreiecken je Abschnitt erscheint ein Hinweis auf die Bildrate in X-Plane. Commit „Baukasten: Abschnitte in der Oberfläche“

### Task 5: Mehr Gruppen, Gelände als eine Landmarke (W18 Server, W24)

**Files:** Modify: `landmark_scan.py`, `landmark_sites.py`, `landmarks_api.py`, `web/landmarks.js`. Test: `tests/test_landmark_sites.py`, `tests/test_landmarks_api.py`

**Interfaces:**
- Produces: `CATS` zusätzlich `"attraction": "Sehenswürdigkeiten"`, `"church": "Kirchen"`, `"heliport": "Heliports"`; `/api/landmarks` liefert `cats: [{id, title, color}]`, `landmarks.js` führt keine eigene Liste mehr
- Produces: `landmark_sites.church(e, near)`, `heliport(e, near)` mit derselben Signatur wie `lock`
- Produces: `landmark_scan.fold(items: list[Entry]) -> list[Entry]`: Funde im Umriss einer Anlage gehen in ihr auf (`contains: [Namen]`)

- [ ] **Step 1: Tests:** Kraftwerk mit zwei Kühltürmen, Schornstein und Halle ergibt **einen** Fund und **eine** Vorlage mit allen vier Bauten. Eine Kirche neben dem Zaun bleibt eigener Fund. Kirche: Schiff mit Satteldach und Turm, Turmhöhe aus der Karte, sonst als geschätzt gekennzeichnet. Heliport: Platte mit H und Windsack, kein `apt.dat`. `MAX_PARTS` 400; fällt etwas weg, steht die Zahl in den Hinweisen.
- [ ] **Step 2:** Rot, umsetzen, grün. Burgen, Schlösser, Denkmäler und `tourism=attraction` mit Gebäudeumriss zählen als Sehenswürdigkeit.
- [ ] **Step 3:** Commit „Landmarken: Kirchen, Heliports, Sehenswürdigkeiten; Gelände als eine Landmarke“

### Task 6: Fremde Pakete lesen und schreiben (Grundlage für W7 bis W12)

**Files:** Create: `pack_items.py`, `pack_edit.py`, `landmark_import.py`, `tests/test_pack_items.py`, `tests/test_pack_edit.py`. Modify: `landmarks.py`, `landmark_pack.py`, `xpimport.py`, `changes.py`, `scenery_ini.py`

**Interfaces:**
- Produces: `PackItem(key: str, name: str, path: str, lat: float, lon: float, heading: float, tile: Tile, landmark: str, group: str, on: bool)`; `key` = `"<DSF>:<Nummer>"`
- Produces: `pack_items.read(source: Path, st) -> PackInfo(folder, title, own: bool, items, groups: dict[str, str], notes: list[str])`, benutzt `read_dsf` und `xpimport.open_source(source, cache, everything=True)`: gleiche Prüfung von Pfaden und Größe, aber alle Dateien. Liest immer das Original, wenn eine Sicherung vorliegt, damit abgeschaltete Einträge und ihre `key` bleiben
- Produces: `pack_edit.merge(packs: list[Path], out: Path, tool: Path, log) -> MergeReport(items: int, doubled: list[str], notes: list[str])`
- Produces: `pack_edit.rewrite(pack: Path, out: Path, off: set[str], moved: dict[str, tuple[float, float, float]], tool: Path) -> list[Path]` (geänderte DSF). Geht immer vom Original aus. Eine DSF ohne Änderung wird als Original zurückkopiert, nicht neu übersetzt. Gepackte DSF laufen vorher durch `dsf_bytes`
- Produces: `landmark_import.take(st, info: PackInfo, keys: list[str], group: str = "") -> list[Entry]`: Modell in die eigene Bibliothek, Eintrag mit `item`, Lage und Kurs. Facades, AGP und Bibliotheksobjekte kommen als `raw: list[dict]` mit, `landmarks.build_landmarks` setzt sie, auch mehrere je Eintrag. Ausschlusszonen fremder Objekte gelten nur für ihre Grundfläche
- Produces: Änderungsart `packs` in `changes.py` („Pakete“): `set_packs(change: Change, ini_before: list[str], ini_after: list[str], merges: list[tuple[Path, Path]])` (neue Fassung, Paket), mit Protokoll je Schritt wie `set_merge`. Rücknahme ändert nur die eigenen Zeilen der `scenery_packs.ini`
- Produces: `landmarks.load_state()["edits"][id] = {"off": bool, "lat": float, "lon": float, "heading": float}`, angewendet in `build_pack`, damit Änderungen am eigenen Set jeden neuen Import überstehen
- Produces: `landmarks.MAX_TRIANGLES = 500_000`

- [ ] **Step 1: Tests schreiben**

```python
def test_same_file_names_do_not_overwrite_each_other(tmp_path): ...  # beide Pakete haben objects/turm.obj, beide Türme kommen an, bytegleich
def test_textures_are_found_after_merging(tmp_path): ...             # jede TEXTURE-Zeile zeigt auf eine vorhandene Datei
def test_same_landmark_twice_is_kept_once(tmp_path): ...             # gleiches Modell, unter 5 m Abstand: doubled == ["Turm"]
def test_exclusions_of_all_packs_survive(tmp_path): ...
def test_library_pack_is_refused(tmp_path): ...                      # library.txt: „bleibt ein eigenes Paket“
def test_airport_pack_is_refused(tmp_path): ...                      # apt.dat
def test_switched_off_item_is_gone_and_comes_back(tmp_path): ...     # DSF nach aus und ein bytegleich zum Original
def test_taken_landmark_survives_the_next_rebuild(st): ...           # nach Import einer weiteren Landmarke noch im Set
def test_zip_with_paths_outside_is_refused(tmp_path): ...
def test_facade_survives_a_rebuild(st): ...                          # raw-Eintrag nach zweitem Import noch da
def test_edit_of_the_own_set_survives_the_next_import(st): ...       # aus und verschoben bleibt
def test_mesh_or_ortho_pack_is_refused(tmp_path): ...                # DSF ohne Overlay
def test_own_and_ortho_packs_are_locked(tmp_path): ...               # b_Airportbuilder_Landmarken als Quelle, zOrtho4XP_*, yAutoOrtho
def test_sources_with_the_same_folder_name(tmp_path): ...            # quellen/Turm und quellen/Turm_2
def test_library_references_stay(tmp_path): ...                      # nur Pfade, die im Paket liegen, bekommen den Vorsatz
def test_packed_dsf_is_read(tmp_path): ...                           # 7z
def test_linked_pack_is_never_written(tmp_path): ...                 # Verknüpfung: Meldung, Ziel unverändert
def test_undo_of_a_switch_keeps_foreign_lines(st): ...
```

- [ ] **Step 2:** Rot, umsetzen, grün. `merge` legt jedes Paket vollständig unter `quellen/<Name>/` ab und stellt den Pfad in der DSF voran, aber nur bei Dateien, die im Paket liegen. So bleiben Texturpfade und Bibliotheksverweise gültig. `scenery_ini.switch` trägt fehlende Pakete heute als Ortho ein, der Platz wird ein Parameter.
- [ ] **Step 3:** Gegenprüfer liest. Commit „Fremde Pakete lesen, zusammenführen, umschreiben“

### Task 7: FSX-Modelle lesen (Teil von W7)

**Files:** Create: `fsx.py`, `tests/fsx_fixture.py`, `tests/test_fsx.py`. Modify: `msfs.py`

**Interfaces:** Produces: `fsx.parts(blob: bytes) -> tuple[list[MeshPart], list[str]]` (Teile, Hinweise), `fsx.is_mdlx(blob) -> bool`. `msfs.convert_package` benutzt sie, wenn ein Modell kein GLB ist.

Format (alles Little Endian, Abschnitt = `4 Zeichen, u32 Länge, Daten`), nachgelesen am Leser FS2XPlane und im FSDeveloper-Wiki:

| Abschnitt | Aufbau |
|---|---|
| Modell | `RIFF`, Länge, `MDLX`; darin `MDLN` (Name), `MDLD` (Behälter der folgenden) |
| `TEXT` | n × 64 Zeichen |
| `MATE` | n × 120 B: `9u32` (Schalter 1, Schalter 2, Texturnummern: Farbe, Detail, Normal, Glanz, Leuchten, Spiegelung, Fresnel), `16f`, `3u32`, `2f` |
| `INDE` / `VERB` > `VERT` | `u16[]` / n × `8f`: Lage, Normale, u, v |
| `TRAN` / `AMAP` | n × 4 × 4 `f32`, Zeilenvektor, Verschiebung in 12 bis 14 / n × (`u32` Art, `u32` Nummer) |
| `SCEN` | n × `4i16`: Kind, Geschwister, Versatz in `AMAP` (÷ 8), unbekannt |
| `LODT` > `LODE` > `PART` | `u32` Stufe, dann `9u32`: Art, Knoten, Material, Puffer, Eckpunkt ab, Anzahl, Index ab, Anzahl, unbekannt |

- [ ] **Step 1: Tests** mit selbst erzeugten Bytes: Quader mit verschobenem Elternknoten landet an der erwarteten Stelle. Höchste Stufe gewinnt. Alpha- und Leuchttextur kommen an. „Extended BMP“ mit DXT1 wird gelesen. FS9 (`MDL9`) und FS2002 werden abgelehnt mit `FS2004- und FS2002-Modelle lassen sich nicht übernehmen.` Bewegte Teile stehen in Ruhelage, der Hinweis nennt sie. Eine FSX-BGL mit Platzierung (0x0B) liefert Lage, Kurs und Maßstab. Abgeschnittene Datei: Meldung statt Absturz. Fehlende Texturen und Modelle aus der FSX-Bibliothek werden gezählt und genannt.
- [ ] **Step 2:** Rot, umsetzen, grün. `fix_up_axis` gilt für MDLX nicht. Ob Texturen senkrecht gespiegelt sind, ist ungeklärt: Regel `v' = 1 - v`, in einer Konstante, Prüfung an einer echten FSX-Szenerie steht auf der Testliste.
- [ ] **Step 3:** Commit „FSX-Modelle übernehmen“

---

## Etappe B: Rahmen und Reiter (nach Freigabe 1)

### Task 8: Rahmen mit Zwischenstand und Banner (W13 bis W17)

**Files:** Create: `workstate.py`, `web/workstate.js`, `web/overlay.js`, `tests/test_workstate.py`, `tests/e2e/test_workstate.py`, `tests/e2e/test_overlay.py`. Modify: `web/index.html`, `web/nav.js`, `web/app.js`, `web/style.css`, `web/fotobau.js`, `web/viewer.js`, `web/landmarks3d.js`, `web/route3d.js`, `server.py`, `instance.py`, `tests/e2e/test_restart.py`, `tests/test_restart_process.py`, `tests/test_instance.py`, `tests/check_program.py`

**Interfaces:**
- Produces: `/api/stand_save {area, data}`, `/api/stand_load {area} -> {data, saved_at}`; Dateien `stand/<area>.json` neben den Einstellungen über `safefile.write_json`
- Produces in `workstate.js`: `registerArea(area, {ready(): bool, dump(): object, load(data): Promise, phase(): "leer"|"offen"|"erzeugt"|"importiert"})`, `touch(area)` nach jeder Änderung, `finishAll()`
- Produces in `overlay.js`: `registerOverlay(area, {root, suspend(), resume()})`

| Reiter | „Speichern“ wird aktiv, sobald | Gespeichert wird |
|---|---|---|
| Flughafen | ein Flughafen offen ist | Projekt wie bisher, dazu offener Schritt |
| Orthos | eine Kachel gewählt ist | Kacheln, Stufe, Bereich, Quelle, zugehörige Änderung |
| Landmarken | ein Fund ausgewählt ist | Rahmen, Funde, Auswahl, Erzeugtes, Gruppen |
| Route | Start und Ziel stehen | Route, Qualität, zugehörige Änderung |
| Tools | ein Paket geöffnet ist | Paket und vorgemerkte Änderungen |

| Zustand | Banner | Farbe |
|---|---|---|
| nichts begonnen | keines | |
| Änderungen seit dem Speichern | `nicht gespeichert` | orange |
| gespeichert | `gespeichert aber nicht erzeugt` | orange |
| erzeugt (Vorschlag, siehe Mockup) | `erzeugt, noch nicht importiert` | orange |
| importiert | `Import abgeschlossen` | grün |

- [ ] **Step 1: Tests (Oberfläche)**

```python
def test_banner_follows_the_work(ui):          # Orthos, eine Kachel: alle vier Texte in dieser Reihenfolge
def test_save_button_waits_for_the_needed_steps(ui): ...   # je Reiter gesperrt, nach dem Schritt aktiv
def test_saved_state_is_back_after_a_restart(ui): ...      # Landmarken: Auswahl, Erzeugtes und Gruppen
def test_switching_tabs_parks_the_builder(ui):             # Flughafen offen, Baukasten mit ungespeichertem Quader
    ui.area("landmarks"); assert not ui.sees("#fotobau") and not ui.dialog_open()
    ui.area("airport"); assert ui.sees("#fotobau") and ui.body_count() == 2
def test_parked_view_frees_graphics_memory(ui): ...        # 3436 px breit, fünf Wechsel, keine schwarze Leiste
def test_airport_can_be_closed(ui): ...                    # fragt bei Ungespeichertem, danach Schritt 1 leer
def test_finish_resets_every_tab(ui):                      # alle Schritte offen, Karte leer, X-Plane und Änderungen unverändert
def test_finish_asks_while_a_job_runs(ui): ...
def test_broken_state_file_does_not_stop_the_page(ui): ...
```

- [ ] **Step 2:** Rot, umsetzen, grün. Reiterwechsel schließt den Flughafen nicht mehr, seine Kartenebenen werden nur ausgeblendet. „Bearbeitung beenden“ steht an der Stelle von „Neu starten“. Der letzte gespeicherte Stand bleibt und wird im leeren Reiter als „Letzten Stand öffnen“ angeboten.
- [ ] **Step 3:** `/api/restart`, `restart_command`, `restart_folder` und `awaitRestart` entfernen, das Update benutzt sie nicht. `--after` in `cli.py` nur entfernen, wenn es danach niemand mehr aufruft. Die Tests für „Neu starten“ gehen in Tests für „Bearbeitung beenden“ über, der Schutz laufender Aufträge bleibt geprüft.
- [ ] **Step 4:** Commit „Rahmen: Speichern, Status, Ansichten bleiben beim Reiterwechsel“

### Task 9: Bildquelle in Schritt 2 (W28, W31, W32)

**Files:** Create: `ortho_rate.py`, `tests/test_ortho_rate.py`. Modify: `ortho_api.py`, `ortho_sources.py`, `web/orthotiles.js`. Test: `tests/e2e/test_orthos.py`

**Interfaces:**
- Produces: `/api/ortho_rate {tiles, zl} -> {items: [{key, title, level, why, ms, zl, date, share}]}` mit `level` `gut`, `mittel`, `schlecht`
- Produces: `/api/tiles/plan` nimmt `source: str` (leer = Automatisch), `/api/ortho_star {key}` setzt `settings["ortho_source"]`

| Stufe | Bedingung an 9 Stellen der Kachel |
|---|---|
| grün | überall Bilder, volle Auflösung der gewählten Stufe, unter 300 ms im Mittel, bekannte Aufnahme höchstens 5 Jahre alt |
| rot | unter 50 % Bilder, nicht erreichbar, über 1.500 ms oder über 10 Jahre alt |
| orange | alles dazwischen |

- [ ] **Step 1: Tests:** jede Grenze der Tabelle einzeln. Unbekanntes Alter wertet nicht ab, `why` sagt „Aufnahmedatum unbekannt“. Ein ausgefallener Dienst hält die anderen nicht auf. Oberfläche: neue Quelle lädt die Vorschau neu und zeigt neue Größe, Farbe steht zusätzlich als Wort, Stern überlebt den Neustart und steht genauso in den Einstellungen, „Automatisch“ lässt sich mit Stern versehen.
- [ ] **Step 2:** Rot, umsetzen, grün. Eigene Auswahlliste statt `<select>`, bedienbar mit Tastatur. Messwerte gelten einen Tag je Kachel und Quelle.
- [ ] **Step 3:** Commit „Orthos: Bildquelle wählen, einstufen, merken“

### Task 10: „Start“ und „Ziel“ auf der Karte (W33)

**Files:** Modify: `web/airports.js`, `web/route.js`. Test: `tests/e2e/test_route.py`

- [ ] **Step 1: Test:** `test_popup_fills_start_and_destination`: EDDL „Start“, EDLW „Ziel“, danach stehen beide im Routenplaner und die Route ist gezeichnet. Ein Klick wechselt nur beim zweiten der beiden in den Reiter „Route“. Der Flugplatz ohne ICAO übergibt seine Kennung.
- [ ] **Step 2:** Rot, umsetzen, grün. Commit „Karte: Start und Ziel übernehmen“

### Task 11: Landmarken-Filter, Fotoquellen, fertige Szenerien (W18 bis W21)

**Files:** Modify: `web/landmarks.js`, `web/index.html` (nur Bereich Landmarken), `photo_search.py`, `scenery_search.py`, `landmarks_api.py`, `server.py` (Einstellungen). Test: `tests/test_photo_search.py`, `tests/e2e/test_landmarks_find.py`, `tests/live/check_services.py`

**Interfaces:**
- Produces: `photo_search.SOURCES` zusätzlich `panoramax` (ohne Schlüssel), `mapillary` und `geograph` (eigener kostenloser Schlüssel), jede einzeln schaltbar
- Produces: `scenery_search.search_landmark(name: str, region: str, cache_dir: Path, log) -> {results, links}`

- [ ] **Step 1: Tests:** Filter ist eingeklappt und nennt die Zahl gewählter Gruppen. Eine Fotoquelle ohne Schlüssel zeigt „Schlüssel fehlt“ und hält die anderen nicht auf. Urheber und Lizenz jeder neuen Quelle stehen in `LIESMICH.txt` des Pakets. „Auswahl prüfen“ zeigt je Landmarke fertige Szenerien. „Ausgewählte erzeugen lokal“ verhält sich wie der bisherige Knopf, „Ausgewählte erzeugen Claude“ öffnet ab Aufgabe 18 den Auftrag und ist bis dahin gesperrt.
- [ ] **Step 2:** Rot, umsetzen, grün. X-Plane.to, flightsim.to und X-Plane.org bieten keine offene Abfrage, sie erscheinen als Suchlinks. Nur simMarket wird wie bei den Flughäfen ausgewertet. Adressen für neue Fotos gelten nur, wenn sie aus der Antwort der gewählten Quelle stammen.
- [ ] **Step 3:** Nutzungsbedingungen von Mapillary lesen. Verbieten sie die Verwendung als Textur, entfällt die Quelle. Commit „Landmarken: Filter, Fotoquellen, fertige Szenerien“

### Task 12: Gruppen (W22, W23, W25)

**Files:** Create: `landmark_groups.py`, `tests/test_landmark_groups.py`. Modify: `landmarks.py`, `landmarks_api.py`, `landmark_pack.py`, `changes.py`, `web/landmarks.js`, `web/landmarks3d.js`. Test: `tests/e2e/test_landmark_groups.py`

**Interfaces:**
- Produces: `Group = {"id": str, "name": str, "members": [Landmarken-id]}`, gespeichert in `load_state()["groups"]`, `change["landmark_groups"]` und `airportbuilder_landmarken.json`
- Produces: `span_m(entries) -> float`, `make(name, entries) -> Group`, `split(group, take: list[str] | None) -> tuple[Group | None, list[str]]` (`None` = alles; bleibt nur ein Mitglied übrig, gibt es keine Gruppe mehr)
- Produces: `/api/landmarks_group`, `/api/landmarks_group_split`, `/api/landmarks_add_objects {source | item, group}`

- [ ] **Step 1: Tests schreiben**

```python
def test_split_one_out_of_four():
    rest, single = split(group("a", "b", "c", "d"), ["b"])
    assert rest["members"] == ["a", "c", "d"] and single == ["b"]

def test_split_leaves_no_group_of_one(): ...
def test_span_limit_is_four_kilometres(): ...              # 4.000 m erlaubt, 4.001 m nicht
def test_group_survives_import_undo_and_reimport(st): ...
def test_old_pack_without_groups_is_read(st): ...
def test_group_survives_overwriting_an_archived_change(st): ...    # changes.merge nimmt landmark_groups mit
def test_crash_while_importing_a_group(st): ...            # Paket danach vollständig alt oder vollständig neu
```

Oberfläche: „einzeln“ ergibt je Landmarke eine Zeile, „als Gruppe“ eine Zeile und einen Marker. Beide landen in `b_Airportbuilder_Landmarken`. Über 4 km erscheint vor der 3D-Vorschau `Die Gruppe ist 41 km lang. Für die Vorschau wird sie in einzelne Landmarken aufgeteilt.` mit „Aufteilen“ und „Abbrechen“. Ein ZIP aus einer anderen Claude-Sitzung kommt in die Gruppe und steht danach im Set.
- [ ] **Step 2:** Rot, umsetzen, grün. Eine Gruppe bis 4 km öffnet im Baukasten als ein Projekt, jede Landmarke ist mindestens ein Abschnitt (Aufgabe 4). Beim Speichern gehen die Baukörper an ihre Landmarken zurück.
- [ ] **Step 3:** Gegenprüfer liest. Commit „Landmarken: Gruppen“

### Task 13: Szenerien in „Landmarken“ importieren (W7)

**Files:** Modify: `landmarks_api.py`, `landmark_import.py`, `msfs.py`, `web/landmarks.js`. Test: `tests/test_landmark_import.py`, `tests/e2e/test_landmark_import.py`

**Interfaces:** Consumes: `pack_items.read`, `landmark_import.take`, `msfs.read_package`, `fsx.parts`. Produces: `/api/landmarks_import_scan {source}`, `/api/landmarks_import_take {source, keys, group}`

- [ ] **Step 1: Tests:** Die Art wird selbst erkannt (X-Plane, MSFS, FSX) und genannt. Auswahl je Objekt, nur außerhalb von Flughäfen vorausgewählt. Übernommene Objekte lassen sich verschieben, drehen, skalieren, neu texturieren, weglassen und durch ein eigenes Modell ersetzen, das Original liegt dabei als Schatten im Baukasten. Verschlüsselte MSFS-Pakete: verständliche Meldung.
- [ ] **Step 2:** Rot, umsetzen, grün. Grenze offen nennen: Ein fertiges fremdes Netz wird nicht in Baukörper zerlegt.
- [ ] **Step 3:** Commit „Landmarken: Szenerien aus X-Plane, MSFS und FSX“

### Task 14: Reiter „Tools“ (W8, W9, W10)

**Files:** Create: `packtools_api.py`, `web/packtools.js`, `tests/test_packtools.py`, `tests/e2e/test_packtools.py`. Modify: `web/changes.js` (Szenerie-Check zieht um)

**Interfaces:** Consumes: `pack_items.read`, `pack_edit.merge`, `landmark_import.take`, `scenery_ini.switch`, `scenery_ini.check`, Änderungsart `packs`. Produces: `/api/packs`, `/api/packs_switch {names, on}`, `/api/packs_order {name, before}`, `/api/packs_merge {sources, target: "set" | "neu", name}`, `/api/packs_open {source}`

- [ ] **Step 1: Tests:** ZIP ins Set: Landmarken stehen im Set, die vorhandenen bleiben, eine Änderung, Rücknahme stellt den Ordner bytegleich her. Zwei Pakete zusammenführen: als neues Paket oder ins Set, die Quellen werden abgeschaltet, nicht gelöscht. Ein- und Ausschalten mehrerer Pakete ist eine Änderung mit „Rückgängig“ (behebt zugleich die bekannte Kleinigkeit der Roadmap). Reihenfolge ändern: Das Paket steht danach vor dem genannten, alle anderen Zeilen bleiben in ihrer Folge. Unbekannte Zeilen der `scenery_packs.ini` bleiben Zeichen für Zeichen. X-Plane läuft: Meldung, nichts halb geändert. Laufwerk voll mitten im Zusammenführen: Zustand wie vorher.
- [ ] **Step 2:** Rot, umsetzen, grün. Gegenprüfer liest. Commit „Tools: Pakete prüfen, schalten, zusammenführen“

### Task 15: Deepdive und Aufteilen (W11, W12)

**Files:** Modify: `pack_edit.py`, `packtools_api.py`, `web/packtools.js`, `landmark_pack.py`, `changes.py`. Test: `tests/test_packtools.py`, `tests/e2e/test_packtools.py`

**Interfaces:** Consumes: `pack_edit.rewrite`, `landmark_groups.split`, `landmarks.load_state()["edits"]` (eigenes Set), Änderungsart `packs` mit eigener Sicherung `airportbuilder_tools_backup` (fremde Pakete). Produces: `/api/packs_apply {source, off, on, moved, split}`

- [ ] **Step 1: Tests:** Baum aus Region, Gruppe und Landmarke, jede Ebene lässt sich mit einem Haken schalten. Eine Landmarke eines fremden Pakets aus- und wieder einschalten ergibt die Original-DSF bytegleich. „Prüfen“ nennt fehlende Modelle und Texturen, doppelte Stellen und Objekte unter Orthos ohne Overlay. „Aktualisieren“ nimmt eine neuere Fassung aus Ordner oder ZIP und behält Schalter und Verschiebungen. „Bearbeiten“ öffnet eigene Landmarken im Baukasten, fremde mit Verschieben, Drehen, Textur und Ersetzen. Ein vorher ausgetauschtes Flughafengebäude im selben Paket bleibt nach dem Deepdive ausgetauscht und umgekehrt. Aufteilen: alle Schleusen einzeln, oder zwei heraus und der Rest bleibt Gruppe. Wurde das Paket inzwischen vom Hersteller geändert, gilt die neue Datei als Original. Absturz zwischen zwei DSF: beim nächsten Start vollständig alt oder neu.
- [ ] **Step 2:** Rot, umsetzen, grün. Gegenprüfer liest. Commit „Tools: Deepdive, Gruppen aufteilen“

---

## Etappe C: Claude

### Task 16: Aufträge auf allen drei Wegen (W1, W4)

**Files:** Create: `claude_tasks.py`, `web/claude_task.js`, `tests/test_claude_tasks.py`, `tests/e2e/test_claude_tasks.py`. Modify: `claude_api.py`, `claude_prompt.py`, `claude_desktop.py`, `data/claude_desktop/manifest.json`, `data/claude_desktop/server/index.js`, `web/claude.js`, `web/index.html`

**Interfaces:**
- Produces:

```python
class Kind(Protocol):
    key: str                                            # "airport", "landmarks", "orthos", "route"
    def context(self, st, ref: dict) -> dict: ...       # Angaben für Claude, höchstens 200 KB je Seite
    def schema(self) -> dict: ...                       # ein Objekt
    def check(self, st, ref: dict, obj: dict) -> tuple[dict, list[str]]: ...    # bereinigt, Hinweise; ValueError = abgelehnt
    def apply(self, st, ref: dict, objs: list[dict]) -> dict: ...

def register(kind: Kind) -> None
```

- Produces: `/api/task_open {kind, ref, wish}`, `/api/task_answer`, `/api/task_poll`, `/api/task_apply {ids}`, `/api/task_stop`; für die Erweiterung `/api/bridge/task`, `/api/bridge/object`, `/api/bridge/done`
- Produces: Werkzeuge der Erweiterung `auftrag_lesen`, `karte_suchen`, `auftrag_objekt`, `auftrag_ansicht`, `auftrag_fertig`. Die drei `gebaeude_…` bleiben
- Produces: Einstellung `claude_auto` (Voreinstellung aus): Geprüfte Vorschläge werden sofort eingesetzt, je Vorschlag ein Schritt „Rückgängig“

- [ ] **Step 1: Tests:** Derselbe Auftrag ergibt auf allen drei Wegen dieselben Objekte. Die Begrüßung kommt zeichengenau zuerst. Der Prompt ist sichtbar, bevor er kopiert wird. Eine Antwort in zwei Teilen wird zusammengesetzt, eine abgeschnittene behält die vollständigen Objekte und nennt den Rest. Werkzeugantwort höchstens 950.000 Bytes. Ein ungültiges Objekt fällt mit Grund weg, die übrigen bleiben. „Abbrechen“ beendet auch die Anfrage. Automatisch einsetzen: an, aus, Rückgängig, nie bei Objekten mit Hinweis. Reiterwechsel während des Auftrags verliert nichts. Alte Erweiterung: Hinweis zum Neuinstallieren.
- [ ] **Step 2:** Skill `claude-api` lesen, dann umsetzen. Beim API-Weg zeigt das Fenster verbrauchte Token, nach 40 Runden fragt es nach. Texte aus Karte und Szenerien stehen im Auftrag ausdrücklich als Daten. Claude bekommt immer den offenen Abschnitt vollständig und die übrigen als Übersicht. Bei großen Aufträgen arbeitet Claude Abschnitt für Abschnitt.
- [ ] **Step 3:** `EXEMPT` für die drei `bridge`-Aufrufe ergänzen. Commit „Claude: Aufträge für jeden Reiter“

### Task 17: Ganzer Flughafen (W2)

**Files:** Create: `claude_airport.py`, `tests/test_claude_airport.py`. Modify: `web/airports.js`, `web/claude_task.js`. Test: `tests/e2e/test_claude_tasks.py`

**Interfaces:** Consumes: `Kind`, `photo_api.api_photo_save`, `userlib`. Ein Objekt = ein Gebäude: `{name, category, lon, lat, heading, bodies, replaces: [Gebäude-id]}`.

- [ ] **Step 1: Tests:** Der Auftrag enthält Name, ICAO, Pisten, Rollwege, Vorfelder, jeden Umriss mit Höhe und Quelle, vorhandene Fotos und ein Luftbild, sofern eine offene Quelle da ist. Gebäude auf einer Piste oder einem Rollweg werden abgelehnt mit Namen der Fläche. Mehr als 3 km vom Platz: abgelehnt. Nach „Übernehmen“ stehen alle Gebäude im 3D-Fenster des Flughafens, ersetzte sind ausgeschlossen, ein „Rückgängig“ nimmt den ganzen Satz zurück. Danach läuft der normale Weg: erzeugen, importieren.
- [ ] **Step 2:** Rot, umsetzen, grün. Pisten, Rollwege und Lichter bleiben aus den X-Plane-Daten, Claude baut Gebäude und Anlagen. Die Fortschrittszeile nennt „Gebäude 7 von 32“.
- [ ] **Step 3:** Commit „Flughafen mit Claude bauen“

### Task 18: Landmarken, Orthos und Route (W3, W21, Rest von W1)

**Files:** Create: `claude_landmarks.py`, `claude_routes.py`, `tests/test_claude_landmarks.py`, `tests/test_claude_routes.py`. Modify: `landmarks_api.py`, `web/landmarks.js`, `web/orthotiles.js`, `web/route.js`. Test: `tests/e2e/test_claude_tasks.py`

**Interfaces:** Consumes: `Kind`, `landmark_scan`, `landmark_groups.make`. Landmarke: `{name, cat, lat, lon, osm: str, height, bodies | null}` (`null` = APB baut aus der Karte), dazu `group: str`. Orthos: `{tiles, zl, source}`. Route: `{start, goal, points: [{name, lat, lon}], rule: "VFR" | "IFR"}`.

- [ ] **Step 1: Tests:** „Alle Schleusen entlang des Wesel-Datteln-Kanals“ mit nachgebildeter Karte und Antwort ergibt sechs Schleusen in einer Gruppe. Eine erfundene siebte ohne Bauwerk im Umkreis von 150 m trägt `Lage nicht bestätigt` und ist nicht angekreuzt. „Ausgewählte erzeugen Claude“ gibt Umriss, Höhe, Fotos und die lokale Vorlage je Fund mit. Orthos: unbekannte Kacheln und Stufen außerhalb 14 bis 19 werden abgelehnt. Route: unbekannte Kennung wird abgelehnt, die Strecke erscheint zuerst als Vorschlag.
- [ ] **Step 2:** Rot, umsetzen, grün. Der Bereich kommt aus dem Rahmen der Karte, für benannte Gewässer über `karte_suchen`. Beim Weg „Prompt“ stehen die Funde des Rahmens gleich im Text.
- [ ] **Step 3:** Commit „Landmarken, Orthos und Route mit Claude“

---

## Etappe D und E: Prüfung und Veröffentlichung

### Task 19: Vollständige Prüfung

**Files:** Modify: `tests/e2e/gate.py`, `mutants.py`, `wishes.py`, `test_complete.py`, `tests/check_program.py`, `tests/live/check_services.py`, `docs/Testliste-X-Plane.md`

- [ ] **Step 1:** `wishes.py`: W1 bis W33 je mit Test. `mutants.py`: je Aufgabe mindestens ein absichtlicher Fehler, darunter „fremde Datei überschrieben“, „Zwischenspeicher vor dem Import gelöscht“, „Gruppe nach Rücknahme verloren“, „unbestätigte Lage angekreuzt“.
- [ ] **Step 2:** Rücknahme eines Pakets mit dem echten DSFTool bytegleich (`check_program.py`). Update von 0.14.1 mit dem fertigen Programm: Einstellungen, Projekte, Änderungen, Landmarkenset und Bibliothek bleiben, das Set lässt sich danach neu schreiben.
- [ ] **Step 3:** Durchspielen von Hand auf Linux: ein Durchgang je Reiter, einmal quer mit Wechseln mitten im Auftrag. Funde werden vom Besitzer der Datei behoben, mit Test.
- [ ] **Step 4:** `AB_WAIT=60 python -m pytest -q tests -n 4`, danach `release.yml` von Hand auf dem Zweig. Erwartet: „Alles bedient, alles bestanden.“, alle absichtlichen Fehler entdeckt, beide Pakete gebaut.
- [ ] **Step 5:** Gegenprüfer liest den ganzen Zweig.

### Task 20: Freigabe und Veröffentlichung

- [ ] **Step 1:** Screenshots und Probepakete (Windows, Linux) in die Projektdateien, Robin um Freigabe bitten.
- [ ] **Step 2:** Nach dem OK: Version 0.15.0 in `airportbuilder/__init__.py` und `pyproject.toml`, `releases/0.15.0.md`, `README.md`, Modulliste in `CLAUDE.md`, Roadmap. Hinweis in den Versionshinweisen: Erweiterung für Claude Desktop neu speichern und installieren.
- [ ] **Step 3:** Auf `main` bringen. Der Push veröffentlicht. Danach Pakete prüfen, in die Projektdateien legen, 0.14.1 ins Archiv, Notizen kürzen.

### Freigabekriterien

- [ ] W1 bis W33 je mit bestandenem Test unter Windows und Linux.
- [ ] Orthos mindestens viermal so schnell wie 0.14.1 (gleicher Rechner, gleicher Dienst).
- [ ] Jede Änderung an fremden Paketen lässt sich bytegleich zurücknehmen.
- [ ] Sperre ohne Fund, jeder absichtliche Fehler entdeckt.
- [ ] Update von 0.14.1 geprüft, Screenshots gezeigt, Robins OK liegt vor.
