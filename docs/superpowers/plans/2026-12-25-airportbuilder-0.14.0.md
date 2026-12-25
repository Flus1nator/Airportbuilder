# Airportbuilder 0.14.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Region, Kachel und Landmarken einzeln auswählbar machen, den Port festhalten, Neustart, Liste leeren und drei Wege zu Claude ergänzen, und jede Version vor der Veröffentlichung vollständig über die echte Oberfläche testen.

**Architecture:** Zuerst entsteht eine Testumgebung, die das Programm mit nachgebildetem X-Plane-Ordner und nachgebildetem Netz in einem echten Browser bedient. Sie führt Buch über jedes Bedienelement, jeden Server-Aufruf und jede Funktion der Oberfläche. Ein eigener Prüf-Workflow läuft ab Aufgabe 1 bei jedem Push unter Windows und Linux. Danach kommt jeder Wunsch mit einem Test, der vorher rot ist. Der Release-Workflow veröffentlicht nur, wenn derselbe Prüf-Workflow grün ist.

**Tech Stack:** Python 3.12, `http.server`, Leaflet, three.js, pytest, Playwright für Python (nur Test), Node (nur in Claude Desktop, dort mitgeliefert), GitHub Actions.

**Spec:** Wünsche vom 25.12.2026, 18:46 bis 19:19 UTC, hier als W1 bis W9:

| Nr. | Wunsch | Aufgabe |
|---|---|---|
| W1 | Nach „Region untersuchen“ auswählen, was erzeugt wird und was nicht | 5 |
| W2 | Einzelne Kachel auf der Karte wählen, alle Kacheln werden angeboten (wie Ortho4XP) | 4 |
| W3 | Nur eine Kachel und 2 bis 3 Landmarken erzeugen | 5 |
| W4 | Immer derselbe Port, auch nach Updates | 2 |
| W5 | Vollständiger Test des Airportbuilders | 1, 8, 9 |
| W6 | Neustart-Knopf links neben „Änderungen“ | 3 |
| W7 | „Ansehen und verbessern“: Liste leeren | 6 |
| W8 | „Claude um Hilfe bitten“ über kopierbaren Prompt, Claude Desktop oder API-Schlüssel | 7 |
| W9 | Auswahl des Wegs als Entweder-oder, keine Mehrfachauswahl | 7 |

## Ursachen (nachgesehen, Stand 0.13.0)

- **W1:** `web/region.js` `rgDraw()` gibt Kacheln und Landmarken als reine Textlisten aus. Es gibt keine Checkboxen.
- **W1, Absturz (F1):** Seit 0.13.0 fehlt in `web/landmarks.js` `LM_STATE` der Eintrag `fehlt`. `rgDraw()` und `rgMap()` brechen deshalb ab, sobald eine Landmarke fehlt: Liste und Karte bleiben leer, eine Meldung erscheint nicht.
- **Stille Fehler (F2):** Unbehandelte Fehler im Browser werden nirgends angezeigt.
- **W2:** `web/orthotiles.js` `drawTiles()` zeichnet nur Kacheln, für die es schon ein Paket gibt. Alle anderen sind nicht anklickbar, und `loadTiles()` entfernt sie sogar aus der Auswahl. Ortho4XP rechnet den Klick selbst in eine Kachel um (`floor(lat)`, `floor(lon)`), jede Kachel der Welt ist wählbar. Vorhandene sind nach ZL eingefärbt.
- **W4:** `server.start_server(port=0)` lässt das Betriebssystem bei jedem Start einen zufälligen Port wählen. Auch der Schlüssel `?t=` in der Adresse wechselt.
- **Warum es durchrutschte:** Kein Test bediente die Oberfläche. Die Browser-Prüfungen waren einmalige Skripte für den jeweils neuen Teil.

### Weitere Fehler aus 0.13.0 (beim Durchspielen gefunden, F1 und F2 siehe oben)

| Nr. | Fehler | Aufgabe |
|---|---|---|
| F3 | „Beenden“ während eines Auftrags schließt sofort, ohne Rückfrage | 3 |
| F4 | Eine abgeschnittene Projektdatei macht den Flughafen unbenutzbar, eine defekte `settings.json` verwirft still alle Einstellungen | 1c |
| F5 | Kachel oder Route mit Landmarken ergibt zwei Änderungen, nach dem Import der Landmarken fehlen die Orthos | 5 |
| F6 | Eine Schleuse, die als geschlossener Ring kartiert ist, bekommt die Länge 0 | 1c |
| F7 | Ein falscher X-Plane-Ordner überschreibt den gültigen | 1c |
| F8 | Meldungen wie „Failed to fetch“ und „OSError: …“ | 1c |
| F9 | „10.100000000000001 m“, „DL18“ statt „ZL18“, das Werkzeug-Band verdeckt die 3D-Leiste | 1c |

## Teststrategie

### Ausgangslage (gemessen an 0.13.0, 25.12.2026)

- 387 Tests bestehen in 84 Sekunden, Abdeckung in Python 78 % (Zeilen und Zweige). Keiner davon führt eine Zeile JavaScript aus.
- Schwach geprüft sind gerade die Bereiche, die 0.14.0 ändert: `ortho_api.py` 18 %, `landmark_sites.py` 37 %, `route_api.py` 45 %, `update.py` 51 %, `landmarks_api.py` 52 %, `app.py` 0 %.
- Die Seite hat nach dem Start 392 Bedienelemente, 160 davon ohne `id`. Nach dem Öffnen aller sechs Bereiche waren erst 90 sichtbar und 83 von 502 benannten JavaScript-Funktionen gelaufen. Ein Buch, das nur sichtbar gewordene Elemente führt, meldet die übrigen nie.
- Ein `AssertionError` aus einem nachgebildeten Netz geht verloren: `osm._fetch` fängt ihn ab, in `landmark_scan` endet er in einem Nebenthread. Nachgestellt: Das Programm meldet nach 20 Sekunden „OpenStreetMap antwortet gerade nicht“, der Test sähe einen gewöhnlichen Ausfall.
- Kein Test und keine Prüfung vor der Veröffentlichung schreibt eine DSF mit dem echten DSFTool. Alle Tests ersetzen es durch einen eigenen Nachbau.

### Ebenen

| Ebene | Was | Ort | Ersetzt wird | Wann | Zeit |
|---|---|---|---|---|---|
| 1 Einheit | Regeln, Umrechnung, Grenzwerte, Fehlerfälle der Server-Funktionen | `tests/test_*.py` | nur das Netz | jeder Push | unter 2 min |
| 2 Schnittstelle | Status und Felder, die Server und Oberfläche teilen; Änderungen auf der Festplatte; Ausfall jedes Dienstes | `tests/test_states.py`, `test_disk_safety.py`, `test_outages.py` | Netz | jeder Push | unter 2 min |
| 3 Oberfläche | Abläufe im echten Browser, von Klick bis Festplatte | `tests/e2e/` | Netz, DSFTool | jeder Push | unter 10 min |
| 4 Fertiges Programm | exe und Linux-Paket, echtes DSFTool, Neustart, Update von 0.13.0, Fenster unter Windows | `tests/check_program.py` | nichts | vor jeder Veröffentlichung | unter 10 min |
| 5 Echte Dienste | Form der Antworten passt noch zu den Nachbildungen | `tests/live/` | nichts | wöchentlich und von Hand, hält nichts auf | unter 5 min |
| 6 Robin | Aussehen und Verhalten in X-Plane | `docs/Testliste-X-Plane.md` | nichts | nach der Veröffentlichung | |

Grenzwerte und Fehlerfälle gehören in Ebene 1 und 2. Ebene 3 prüft je Ablauf einen guten Fall und den wichtigsten Fehlerfall, sonst wird sie langsam und wackelig.

### Regeln für jeden Test

- Er prüft ein Ergebnis, das Robin sieht oder das auf der Festplatte liegt. „Knopf reagiert“ genügt nicht.
- Erwartete Werte stehen ausgeschrieben im Test, nicht aus der Ausgabe des Programms übernommen.
- Er wartet auf ein Ereignis (`idle()`, `job_done()`, Text), nie eine feste Zeit. `time.sleep` und `wait_for_timeout` sind in `tests/e2e` verboten, ein Test sucht danach.
- Er läuft allein und in beliebiger Reihenfolge. Einstellungen, Zwischenspeicher, Heimordner und Port gehören dem Test.
- Kein automatisches Wiederholen. Ein wackliger Test ist ein Befund und wird behoben.
- Kein Test wird abgeschwächt, übersprungen oder gelöscht, um grün zu werden.

### Abdeckung als Sperre

| Bereich | Mindestwert |
|---|---|
| Python gesamt | 80 %, darf danach nur steigen |
| `ortho_api`, `landmark_sites`, `landmarks_api`, `route_api`, `update` | je 75 % |
| `changes` (ändert X-Plane) | 90 % |
| Neue Module (`instance`, `claude_prompt`, `claude_desktop`) | je 90 % |
| Benannte JavaScript-Funktionen | alle gelaufen, Ausnahmen begründet |
| Bedienelemente und Server-Aufrufe | alle benutzt, Ausnahmen begründet |

Abdeckung zeigt nur, was gelaufen ist. Ob die Tests Fehler finden, zeigen die absichtlichen Fehler in Aufgabe 8.

### Nachweis je Wunsch

| Nr. | Tests |
|---|---|
| W1 | `test_nothing_is_chosen_for_you`, `test_group_box_selects_all_and_none`, `test_list_and_map_agree` |
| W2 | `test_select_a_tile_without_orthos`, `test_tile_at`, `test_seventh_tile_is_refused` |
| W3 | `test_one_tile_and_three_landmarks`, `test_shared_change_can_be_undone` |
| W4 | `test_same_address_on_every_start`, `test_port_is_free_again_after_use`, Update von 0.13.0 |
| W5 | Aufgabe 8, Sperre in Aufgabe 9 |
| W6 | `test_restart_button_sits_left_of_changes`, Neustart des fertigen Programms |
| W7 | `test_clear_the_list`, `test_cancel_keeps_the_list` |
| W8 | `test_answer_is_read_from_a_pasted_text`, `test_each_way_ends_in_the_same_card`, Fenster unter Windows |
| W9 | `test_way_is_kept_and_only_this_way_is_used` |
| F1, F2 | `test_missing_landmarks_are_listed_and_on_the_map`, `test_every_state_has_a_label`, `test_errors_in_the_page_are_shown` |

## Global Constraints

- Oberfläche, Meldungen, Kommentare und Versionshinweise auf Deutsch.
- Erste Nachricht jeder Claude-Hilfe, auf allen drei Wegen, zeichengenau: `Niemand hat die Absicht eine Mauer zu errichten 😉 .` (`claude_api.GREETING`).
- Kein API-Schlüssel und keine Adresse von Google, Bing oder Esri in Repo, Tests, Testdaten oder Download.
- Anfragen nach außen nur mit `User-Agent: Airportbuilder/<Version>`, ohne Namen, Repo oder Kontakt.
- Immer erst erzeugen, dann importieren. Jede Änderung an X-Plane steht unter „Änderungen“ und lässt sich zurücknehmen.
- Das ICAO-Feld bleibt im Schritt „Flughafen wählen“.
- Tests laufen ohne Internet und ohne X-Plane. Sie schreiben nie in echte Einstellungen (`APPDATA` wird umgebogen).
- Oberfläche zuerst als Mockup, Veröffentlichung erst nach Screenshots und Robins OK. Release = Push auf `main`.
- Playwright gehört nur in die Testumgebung, nicht in `requirements.txt` und nicht ins Programm.
- Der Port 28407 wird in Tests nie wirklich belegt, sonst stört ein laufender Airportbuilder den Test. `instance.PORT` wird auf einen freien Port umgebogen, ein Test prüft den Wert 28407.

## Review Focus

1. **Port belegt durch ein fremdes Programm:** Der Airportbuilder startet trotzdem, nimmt für diesen Start den nächsten freien Port und sagt das. Test in Aufgabe 2.
2. **Airportbuilder läuft schon und wird noch einmal gestartet:** Die laufende Ausgabe kommt nach vorn, es entsteht keine zweite. Unter Windows dürfen nicht zwei Programme denselben Port teilen. Test in Aufgabe 2.
3. **Region untersucht, danach im Reiter „Landmarken“ einen anderen Bereich untersucht, dann zurück und erzeugen:** Die angekreuzten Landmarken der Region werden trotzdem gebaut. Test in Aufgabe 5.
4. **Kachel ohne Gelände oder ohne Luftbilder angeklickt (offenes Meer, fremdes Land):** Die Karte sagt sofort warum, statt erst nach dem Prüfen. Test in Aufgabe 4.
5. **Neustart während Orthos erzeugt werden oder mit ungespeichertem Flughafen:** Rückfrage vor dem Neustart, nichts geht still verloren. Test in Aufgabe 3.
6. **Port nach dem Beenden noch nicht frei (Windows, `SO_EXCLUSIVEADDRUSE`):** Laut Microsoft lässt er sich erst wieder belegen, wenn alte Verbindungen beendet sind. Neustart und Update müssen trotzdem auf 28407 landen. Test in Aufgabe 2.
7. **Fester Port heißt gemerkte Anzeige:** Bisher war die Adresse bei jedem Start neu, `localStorage` deshalb leer. Ab 0.14.0 bleiben `ab-lm-cats`, `ab-legend` und `pbHint` erhalten. Alte oder kaputte Werte dürfen die Seite nicht anhalten. Test in Aufgabe 2.
8. **Knöpfe zum Speichern im eigenen Fenster:** pywebview verwirft Downloads, solange `ALLOW_DOWNLOADS` nicht gesetzt ist. „Fotos speichern“ und `Airportbuilder.mcpb` täten unter Windows nichts. Beide nehmen den Weg des Routen-Exports (Ordner wählen, Server speichert). Test in Aufgabe 7 und 9.
9. **Auswahl nach „Prüfen“ geändert:** „Erzeugen“ darf nicht den alten Plan bauen. Test in Aufgabe 5.

## File Structure

| Datei | Zuständig für |
|---|---|
| Create `tests/e2e/conftest.py` | Fixtures: Programm im Testordner, Browser, Fehlerwächter |
| Create `tests/e2e/fakenet.py` | Nachgebildete Antworten für jeden Internetdienst |
| Create `tests/e2e/ledger.py` | Buch über vorhandene und bediente Elemente, Server-Aufrufe und JavaScript-Funktionen |
| Create `tests/e2e/gate.py` | Wertet nach dem Lauf alles aus und entscheidet grün oder rot |
| Create `tests/e2e/mutants.py` | Absichtliche Fehler, die ein Test finden muss |
| Create `tests/test_states.py`, `tests/test_disk_safety.py`, `tests/test_outages.py` | Ebene 2: gemeinsame Status, Änderungen auf der Festplatte, Ausfälle |
| Create `tests/data/stand_0_13_0/` | Einstellungen, Änderungen und Projekt, mit 0.13.0 erzeugt |
| Create `tests/live/` | Abgleich mit den echten Diensten |
| Create `.github/workflows/test.yml`, `.github/workflows/live.yml` | Prüfung bei jedem Push, wöchentlicher Abgleich |
| Create `tests/e2e/wishes.py` | Robins Wünsche mit dem Test, der sie nachweist |
| Create `tests/e2e/test_<bereich>.py` | Abläufe je Bereich |
| Create `airportbuilder/instance.py` | Fester Port, dauerhafter Schlüssel, laufende Ausgabe erkennen, Neustart |
| Create `airportbuilder/web/tilegrid.js` | Kachelgitter und Klick auf eine beliebige Kachel |
| Modify `airportbuilder/web/region.js` | Ergebnis der Region mit Checkboxen |
| Create `airportbuilder/claude_prompt.py` | Prompt zum Kopieren und Antwort einlesen |
| Create `airportbuilder/claude_desktop.py`, `airportbuilder/data/claude_desktop/` | Erweiterung für Claude Desktop |
| Modify `.github/workflows/release.yml`, `tests/check_program.py` | Sperre vor der Veröffentlichung |

## Team, Reihenfolge und Modelle

Von Robin am 25.12.2026 freigegeben.

### Wer macht was

| Rolle | Modell | Aufgaben | Durchsicht durch |
|---|---|---|---|
| Leitung (Thread selbst) | Opus 5.6 | 1, 1a, 2, 5, Gerüst, Auswertung in 8, 9, Zusammenführen | Prüfer |
| Kern | Sonnet 5.6 | 1c Server-Teil, danach 7 | Leitung |
| Oberfläche | Sonnet 5.6 | 1b, 1c Browser-Teil, danach 3 und 6, Abläufe Route, Änderungen, Einstellungen, Landmarken | Leitung |
| Karte | Sonnet 5.6 | 0 (Mockup), danach 4, Abläufe Flughafen, Baukasten, Orthos | Leitung |
| Absicherung | Opus 5.6 | 8a | Prüfer |
| Prüfer | Sonnet 5.6 | liest Änderungen von Leitung und Absicherung, ändert nichts | |
| Testläufer | Haiku 5.5 | Testläufe, Durchspielen, Screenshots, ändert nichts | |

Höchstens drei Helfer gleichzeitig. Ein Helfer bleibt für seine Folgeaufgaben derselbe und wird nicht neu gestartet.

### Etappen

| Etappe | Leitung | Helfer gleichzeitig | Weiter, wenn |
|---|---|---|---|
| A | 1 Testumgebung, dazu die Konstanten `STATES` aus 1b | Kern: 1c Server. Karte: 0 Mockup | `tests/e2e` grün, 387 alte Tests grün, Mockup liegt vor |
| B | 1a, 2 fester Port | Oberfläche: 1b, 1c Browser, Feld `#set-port`. Absicherung: 8a | Prüfung unter Windows und Linux grün |
| Freigabe | Robins OK zum Mockup, danach Gerüst | keine | OK liegt vor |
| C | Durchsicht, Zusammenführen | Oberfläche: 3, dann 6. Karte: 4. Kern: 7 | Tests von 3, 4, 6 und 7 grün |
| D | 5 Auswahl der Region | Karte: Abläufe Flughafen und Baukasten. Oberfläche: Abläufe Route und Änderungen | Tests von 5 grün, gefundene Fehler behoben |
| E | 8: `gate.py`, `mutants.py`, `wishes.py` | Karte: Orthos. Oberfläche: Landmarken, Einstellungen. Testläufer: drei volle Läufe | `gate` ohne Fund, jeder absichtliche Fehler entdeckt |
| F | 9 bis zur Freigabe | Prüfer: ganzer Zweig. Testläufer: Screenshots | Robins OK, erst dann `main` |

A und B brauchen kein OK zum Mockup.

### Dateien ohne Überschneidung

Im Plan ändern mehrere Aufgaben dieselben Dateien. Damit trotzdem parallel gearbeitet werden kann, gilt:

| Datei | Regel |
|---|---|
| `web/index.html` | Nur die Leitung. Im Gerüst legt sie nach dem Mockup-OK alle neuen Elemente für 3 bis 7 auf einmal an: `#btn-restart`, `#ot-tile`, `#ot-tile-add`, `#ot-clear`, `#lm-clear`, `claude-way`, `tilegrid.js`. Ausnahme Etappe B: Oberfläche ergänzt `#set-port` |
| `web/app.js` | B und C nur Oberfläche |
| `web/landmarks.js`, `landmarks_api.py` | B und C Oberfläche, D Leitung |
| `web/route.js` | B Oberfläche, D Leitung |
| `web/orthotiles.js`, `ortho_api.py` | C Karte, D Leitung |
| `server.py` | A Kern, B Leitung, C Oberfläche. Aufgabe 7 bringt eigene `ROUTES` mit, die Leitung trägt sie ein |
| `changes.py` | A Kern (`save`) nach den Konstanten der Leitung, B Absicherung |
| `tests/e2e/conftest.py` | Nur die Leitung. Helfer der Klasse `Ui` liegen je Bereich in `tests/e2e/ui_<bereich>.py`, `Ui` erbt von allen. Sonst änderten sieben Aufgaben dieselbe Klasse |
| `tests/test_landmark_sites.py` | 1c legt sie an, 8a ergänzt sie. Im Plan steht zweimal „Create“ |
| `gate.EXEMPT` | Nur die Leitung. Ein Helfer schlägt eine Ausnahme vor und begründet sie |

Jeder Helfer arbeitet in einem eigenen Git-Arbeitsordner. Die Leitung führt nach jeder Aufgabe zusammen, veröffentlicht und spricht mit Robin.

### Prüfung jeder Aufgabe

1. Der Helfer zeigt den Test zuerst rot, dann grün, und nennt die geänderten Dateien.
2. Die Leitung vergleicht die Dateien mit der Tabelle oben und lässt die Tests der Aufgabe selbst laufen.
3. Die Durchsicht macht nie, wer den Code geschrieben hat.
4. Reicht das Ergebnis einmal nicht, übernimmt das nächstgrößere Modell.
5. Findet ein Ablauf aus Aufgabe 8 einen Fehler, meldet der Helfer ihn. Behoben wird er von dem, dem die Datei gehört.

### Wenn es zu lang wird

Der Wochenabgleich mit den echten Diensten (9, Schritt 6) und der Lauf in Firefox (1a, Schritt 2) können in die nächste Version. An der Sperre, an Aufgabe 8a und an den Fehlern F1 bis F9 wird nicht gekürzt.

### Vorab geprüft (25.12.2026)

- 387 Tests von 0.13.0 bestehen hier, 24 Sekunden mit vier Prozessen.
- Playwright für Python 1.66.1 startet den vorhandenen Browser, auch die Messung gelaufener JavaScript-Funktionen lässt sich einschalten.
- pywebview lässt sich hier nicht installieren. Das eigene Fenster ist nur im Windows-Lauf auf GitHub prüfbar.

---

### Task 0: Mockup und Robins OK

**Files:** keine im Repo. Mockup als Artifact, Bilder nach `Vorschau-0.14.0/` im Projektordner.

- [ ] **Step 1:** Klickbares Mockup mit fünf Ansichten: Kachelgitter mit gewählter leerer Kachel, Region-Ergebnis mit Checkboxen, Leiste „1 Kachel, 3 Landmarken ausgewählt“, Knopf „Neu starten“ links neben „Änderungen“, Auswahl der drei Claude-Wege mit je einem Fenster.
- [ ] **Step 2:** Robin zeigen. Die Aufgaben 3 bis 7 beginnen erst nach dem OK, 1, 1b und 2 sind davon unabhängig.

---

### Task 1: Testumgebung für die echte Oberfläche

**Files:**
- Create: `tests/e2e/__init__.py`, `tests/e2e/conftest.py`, `tests/e2e/fakenet.py`, `tests/e2e/ledger.py`, `tests/e2e/gate.py`, `tests/e2e/test_smoke.py`, `tests/e2e/test_harness.py`, `requirements-test.txt` (pytest, pytest-cov, pytest-timeout, pytest-xdist, playwright)

**Interfaces:**
- Consumes: `tests.dsf_fixture.make_xplane(tmp_path)`, `fake_dsftool(monkeypatch)`, `server.start_server(port)`
- Produces:
  - `fakenet.FakeNet.install(monkeypatch) -> FakeNet`, Attribute `calls: list[str]`, `leaks: list[str]`; `open(url)`, `hold_imagery()`, `offline()`, `offer_update()`, `fail(service, how)` mit `how` aus `timeout`, `429`, `500`, `html`, `leer`; `SERVICES: list[str]` nennt jeden nachgebildeten Dienst. Eine unbekannte Adresse wirft `OSError` und steht in `leaks`
  - Fixture `app -> App` mit `root: Path`, `state: AppState`, `url: str`, `net: FakeNet`, `packs() -> list[str]` (vom Airportbuilder angelegte Ordner in Custom Scenery), `ini() -> list[str]`, `changes() -> list[dict]`, `library() -> list[str]`, `xplane_tree() -> dict[str, str]` (Pfad und Prüfsumme jeder Datei), `restart()` (Server neu, gleiche Einstellungen und Adresse)
  - Fixture `ui -> Ui` mit `page`, `area(name)`, `step(name)`, `click(selector)`, `answer(button_text)` (Dialog von `ask()`), `idle()`, `text(selector) -> str`, `expect_error(pattern)`, `check_errors()`, `dialog() -> str`, `dialog_buttons() -> list[str]`, `pick(selector, value)`, `check(selector)`, `resize(w, h)`, `buttons_outside_view() -> list[str]`, `job_done()` (wartet auf das Ende eines Auftrags), `click_map(lat, lon)` (verschiebt die Karte, falls nötig, und klickt), `show_tile(id)` (Rahmen auf die Kachel), `selected_tiles() -> list[str]` (aus `OT.sel`)
  - Helfer eines Bereichs kommen mit der Aufgabe, die sie braucht, in dieselbe Klasse: `open_airport(icao)`, `move_first_building()`, `start_ortho_build()` (3), `scan_region(id)` (1b), `make_landmarks(n)`, `edit_landmark(i)`, `commit_landmarks()` (6), `set_claude_way(way)`, `first_chat_line()`, `receive_proposal(way, answer)`, `answer_card(button_text)` (7), `type_tile(text)` (4), `save()`, `set_xplane_root(path)`, `scan_landmarks(id)`, `plan_route(a, b)` (1c), `open_builder()`, `add_body()` (3), `build_with_landmarks(way)`, `import_all()` (5), `build_tile_and_landmarks(id, n)`, `undo_last_change()` (5)
  - `ledger.Ledger` mit `known: set[str]`, `used: set[str]`, `routes: set[str]`, `functions: dict[str, bool]`, `missing(exempt: dict[str, str]) -> set[str]`; je Testprozess eine JSON-Datei in `AB_LEDGER_DIR`
  - `ledger.inventory() -> set[str]`: jedes Bedienelement aus `index.html` und den Vorlagen in `web/*.js`, ohne dass die Seite läuft
  - `python -m tests.e2e.gate <Ordner>` führt die Dateien zusammen und endet mit Code 1, wenn etwas fehlt

Entscheidungen: Der Server läuft im Testprozess, damit die Nachbildungen greifen. `FakeNet` ersetzt `urlopen` in jedem Modul, das es importiert, und den eigenen Opener in `photo_search`. Darunter liegt eine zweite Sperre: `socket.connect` und `getaddrinfo` lassen nur 127.0.0.1 zu und tragen alles andere in `leaks` ein. Sie greift auch für die Claude-Bibliothek und für Module, die später dazukommen. Proxy-Variablen werden gelöscht, weil ein Proxy auf 127.0.0.1 die Sperre umginge. Geprüft wird `leaks` beim Abbau, denn ein geworfener Fehler wird im Programm abgefangen oder endet in einem Nebenthread. Fehler aus Nebenthreads (`threading.excepthook`) lassen den Test ebenfalls scheitern. Kartenkacheln beantwortet `page.route` mit einem grauen Bild, jede andere fremde Adresse im Browser wird abgewiesen und gemeldet. `APPDATA`, `LOCALAPPDATA` und `HOME` zeigen in den Testordner, der X-Plane-Ordner heißt „X-Plane 12 Übung“ (Leerzeichen und Umlaut). Kopierte Werkzeuge landen ebenfalls im Testordner, nicht in `tools/`. Der Testordner bekommt Gelände für `+39+002` und `+39+003` (Bildquelle Spanien, nachgebildet) und für `+30+003` (keine Bildquelle), dazu eine fremde Ortho-Kachel `+50+007`. `FakeNet.landmark_ids` nennt drei Landmarken in `+39+002` mit dem Status „fehlt“, `FakeNet.landmark_by_state` je eine in `+39+003` für „importiert“, „vorhanden“, „einfach“ und „fehlt“. Eine heißt `Tür "Süd" <b>&</b>`, damit Sonderzeichen immer dabei sind. `AB_CHROMIUM` gibt optional den Pfad des Browsers an. Schlüssel eines Elements im Ledger: `#id`, sonst die `id` des nächsten Elternteils mit `data-*`-Name oder Klasse, ohne Werte. Ohne den Elternteil fielen gleichnamige Knöpfe verschiedener Listen zusammen. Bekannt ist ein Element aus `inventory()` oder über einen `MutationObserver` (Kinder und Attribute). Benutzt ist es, wenn ein echter Klick oder eine echte Eingabe ankam (`isTrusted`) und der Test bestanden hat. Welche JavaScript-Funktionen liefen, meldet Chromium über `Profiler.startPreciseCoverage` (mit Playwright ausprobiert, funktioniert).

`idle()` heißt: keine Anfrage offen, keine Wartemeldung sichtbar, ein Bild neu gezeichnet; nach 20 Sekunden Abbruch mit Screenshot. Jeder Test endet spätestens nach 60 Sekunden (`pytest-timeout`). Bei einem Fehlschlag werden Screenshot, Protokoll und Konsole abgelegt.

- [ ] **Step 1: Failing tests**

```python
def test_every_area_opens_without_errors(ui):
    for area in ("airport", "orthos", "landmarks", "route", "changes", "settings"):
        ui.area(area)
        assert ui.page.locator(f"#area-{area}").is_visible()

def test_a_script_error_fails_the_test(ui):
    ui.page.evaluate("setTimeout(() => { throw new Error('kaputt') })")
    with pytest.raises(AssertionError, match="kaputt"):
        ui.check_errors()

# tests/e2e/test_harness.py: Die Prüfer selbst müssen anschlagen
def test_unknown_address_is_noticed_even_if_the_program_hides_it(app):
    with contextlib.suppress(Exception):
        urllib.request.urlopen("https://example.org/", timeout=2)      # am FakeNet vorbei
    assert app.net.leaks == ["example.org"]
    app.net.leaks.clear()

def test_ledger_knows_controls_nobody_opened(ledger):
    assert "#rg-scan" in ledger.missing({})                # kein Bereich geöffnet, trotzdem gemeldet
    assert "#rg-scan" not in ledger.missing({"#rg-scan": "Begründung"})

def test_only_real_clicks_count(ui, ledger):
    ui.area("orthos"); ui.page.evaluate("document.querySelector('#ot-show').click()")
    assert "#ot-show" in ledger.missing({})
    ui.click("#ot-show")
    assert "#ot-show" not in ledger.missing({})

@pytest.mark.parametrize("report,why", [
    ({"skipped": 1}, "übersprungen"), ({"tests": 0}, "keine Tests"), ({"failed": 1}, "fehlgeschlagen")])
def test_gate_is_red(tmp_path, report, why):
    assert any(why in p for p in gate.problems(sample_run(tmp_path, **report)))

def test_no_fixed_waits():
    text = "".join(f.read_text("utf-8") for f in Path("tests/e2e").glob("*.py") if f.name != "test_harness.py")
    assert "time.sleep" not in text and "wait_for_timeout" not in text
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e` → FAIL, `fixture 'ui' not found`
- [ ] **Step 3:** Fixtures und Klassen wie unter Interfaces umsetzen. `ui` prüft beim Abbau: keine `pageerror`, kein `console.error`, keine Antwort ≥ 400 ohne vorheriges `expect_error` (immer erlaubt: 404 „kein Bild“ von `/api/route/tile` und nach `offline()` 400 von `/api/update_check` und `/api/providers`), kein unerwarteter Browser-Dialog, `leaks` leer, kein Fehler aus einem Nebenthread.
- [ ] **Step 4:** Gleicher Befehl → PASS, danach `python -m pytest -q tests --ignore tests/e2e` → 387 passed
- [ ] **Step 5:** Commit `Testumgebung: Oberfläche im Browser bedienen, Netz nachgebildet`

---

### Task 1a: Prüfung bei jedem Push, unter Windows und Linux

Bisher laufen Tests erst nach dem Push auf `main`, also wenn die Version schon fertig sein soll. Fehler, die nur Windows zeigt, fielen sonst erst in Aufgabe 9 auf.

**Files:** Create `.github/workflows/test.yml`

- [ ] **Step 1:** Auslöser `push` auf `claude/**`, `pull_request` und `workflow_call`, nur Leserechte. Auf `windows-latest` und `ubuntu-22.04` je zwei Jobs: Ebene 1 und 2 (`python -m pytest -q tests --ignore tests/e2e --ignore tests/live --cov=airportbuilder --cov-branch`) und Ebene 3 (`python -m pytest -q tests/e2e -n 4 --dist loadfile`). `timeout-minutes: 20`. Bilder und Protokolle gescheiterter Tests als Artifact.
- [ ] **Step 2:** Zusätzlich unter Linux `tests/e2e/test_smoke.py` in Firefox. Dort öffnet sich die Oberfläche im Standardbrowser, unter Windows im Edge-Fenster.
- [ ] **Step 3:** Gegenprobe: einen Test absichtlich rot machen und pushen. Erwartet: beide Systeme rot, Screenshot liegt bei. Zurücknehmen. Erwartet: grün.
- [ ] **Step 4:** Commit `Prüfung bei jedem Push unter Windows und Linux`

---

### Task 1b: Absturz bei „Region untersuchen“ und stille Fehler (F1, F2)

**Files:**
- Modify: `airportbuilder/web/landmarks.js` (`LM_STATE`, `lmRow`), `airportbuilder/web/app.js`
- Modify: `airportbuilder/landmark_scan.py`, `ortho_tiles.py`, `region.py`, `ortho_api.py`, `changes.py` (je eine Konstante `STATES`)
- Test: `tests/e2e/test_region.py`, `tests/e2e/test_smoke.py`, `tests/test_states.py`

**Interfaces:**
- Consumes: `app`, `ui` (Aufgabe 1)
- Produces: `ui.scan_region(id)`; `LM_STATE` hat einen Eintrag für jeden Status, den `landmark_scan` liefert: `importiert`, `vorhanden`, `einfach`, `fehlt`

- [ ] **Step 1: Failing tests**

```python
def test_missing_landmarks_are_listed_and_on_the_map(app, ui):
    ui.scan_region("+39+002")                             # alle drei haben den Status „fehlt“
    assert ui.page.locator("#rg-marks li").count() == 3
    assert "fehlt" in ui.text("#rg-marks")
    assert ui.page.evaluate("RG.layer.getLayers().length") >= 4      # drei Landmarken, eine Kachel

@pytest.mark.parametrize("js", ["setTimeout(() => { throw new Error('kaputt') })", "Promise.reject(new Error('kaputt'))"])
def test_errors_in_the_page_are_shown(ui, js):
    ui.expect_error("kaputt"); ui.page.evaluate(f"void ({js})")
    assert "Fehler in der Oberfläche: kaputt" in ui.text("#log")

# F1 allgemein: Jeder Status, den der Server kennt, hat in der Oberfläche eine Beschriftung.
@pytest.mark.parametrize("table,states", [
    ("LM_STATE", landmark_scan.STATES), ("OT_STATE", ortho_tiles.STATES), ("RG_TILE", {*ortho_tiles.STATES, "fehlt"}),
    ("RG_PORT", region.STATES), ("STATE", ortho_api.STATES), ("CH_STATE", changes.STATES)])
def test_every_state_has_a_label(ui, table, states):
    assert set(states) <= set(ui.page.evaluate(f"Object.keys({table})"))

def test_all_landmark_states_and_special_characters(app, ui):
    ui.scan_region("+39+003")
    assert ui.page.locator("#rg-marks li").count() == 4
    assert 'Tür "Süd" <b>&</b>' in ui.text("#rg-marks") and ui.page.locator("#rg-marks li b").count() == 0
```

`tests/test_states.py` prüft ohne Browser, dass die Server-Funktionen keinen Status außerhalb von `STATES` liefern.

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_region.py tests/e2e/test_smoke.py` → FAIL, `undefined is not iterable`
- [ ] **Step 3:** `fehlt: ["ch-back", "fehlt"]` wieder aufnehmen, `lmRow` zeigt für `fehlt` weiter keine Plakette. `window`-Horcher für `error` und `unhandledrejection` schreiben über `logLine` ins Protokoll und klappen es auf.
- [ ] **Step 4:** Test → PASS
- [ ] **Step 5:** Commit `Region untersuchen: Absturz bei fehlenden Landmarken behoben, Fehler sichtbar`

---

### Task 1c: Dateien, Einstellungen, Schleusen und Meldungen (F4, F6 bis F9)

**Files:**
- Create: `airportbuilder/safefile.py`, `tests/test_safefile.py`
- Modify: `airportbuilder/project.py`, `airportbuilder/settings.py`, `airportbuilder/changes.py` (`save`), `airportbuilder/server.py` (`api_settings`, `api_open`), `airportbuilder/landmark_sites.py`, `airportbuilder/update.py`, `web/app.js`, `web/landmarks.js`, `web/route.js`, `web/style.css`
- Test: `tests/test_landmark_sites.py`, `tests/e2e/test_settings.py`, `tests/e2e/test_airport.py`

**Interfaces:**
- Consumes: `app`, `ui` (Aufgabe 1)
- Produces:
  - `safefile.write_json(path: Path, data, indent: int | None = None) -> None`: schreibt nach `<Name>.neu`, dann `os.replace`
  - `safefile.read_json(path: Path) -> tuple[dict | None, Path | None]`: (Daten, beiseitegelegte defekte Datei). Eine defekte Datei wird in `<Name>.defekt` umbenannt, eine fehlende ergibt `(None, None)`
  - `settings.broken_file: Path | None`: modulweit gemerkt, weil `load_settings()` mehrfach läuft und nur der erste Aufruf die defekte Datei sieht. `AppState` liest den Wert und meldet ihn im Protokoll

- [ ] **Step 1: Failing tests**

```python
def test_half_written_file_is_set_aside(tmp_path):
    p = tmp_path / "EDXX.json"; p.write_bytes(b'{"icao": "ED')
    data, broken = safefile.read_json(p)
    assert data is None and broken.name == "EDXX.json.defekt" and broken.read_bytes() == b'{"icao": "ED'

def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    p = tmp_path / "a.json"; safefile.write_json(p, {"a": 1})
    monkeypatch.setattr(os, "replace", raise_oserror)
    with pytest.raises(OSError):
        safefile.write_json(p, {"a": 2})
    assert json.loads(p.read_bytes()) == {"a": 1}

def test_airport_opens_despite_a_broken_project(app, ui):              # F4
    ui.open_airport("EDXX"); ui.save(); app.cut_project_in_half("EDXX")
    ui.area("orthos"); ui.open_airport("EDXX")
    assert "Die gespeicherte Bearbeitung von EDXX war beschädigt" in ui.text("#log")
    assert ui.page.locator("#b-list li").count() == 3

def test_broken_settings_are_reported(app_with_broken_settings, ui):   # F4
    assert "Die Einstellungen waren beschädigt" in ui.text("#log")

def test_settings_hint_survives_an_earlier_load(broken_settings, start_app):    # F4
    settings.load_settings()                              # wie instance.claim, tools oder userlib vor AppState
    assert "Die Einstellungen waren beschädigt" in start_app().ui.text("#log")

def test_wrong_folder_keeps_the_valid_one(app, ui, tmp_path):          # F7
    ui.set_xplane_root(tmp_path)
    assert "Das ist kein X-Plane-12-Ordner" in ui.dialog()
    assert app.state.settings["xplane_root"] == str(app.root)

def test_lock_mapped_as_a_ring():                                      # F6
    recipe, _ = landmark_sites.lock(LOCK_ENTRY, [ring_way(length=220, width=12, waterway="lock", lock="yes")])
    walls = [b for b in recipe["bodies"] if "Kammerwand" in b["name"]]
    gates = [b["x"] for b in recipe["bodies"] if "Tor" in b["name"]]
    assert all(210 <= max(b["l"], b["w"]) <= 235 for b in walls) and max(gates) - min(gates) > 200

def test_messages_without_server_and_without_network(app, ui):         # F8
    app.net.offline(); ui.area("settings"); ui.click("#btn-update-check")
    assert "Keine Internetverbindung" in ui.dialog() and "OSError" not in ui.dialog()
    app.stop(); ui.click("#btn-update-check")
    assert "Der Airportbuilder läuft nicht mehr. Bitte neu starten." in ui.dialog()

def test_numbers_and_names_are_readable(app, ui):                      # F9
    ui.scan_landmarks("+39+002")
    assert not re.search(r"\d\.\d{4,}", ui.text("#area-landmarks"))
    ui.plan_route("EDXX", "EDYY")
    assert "DL1" not in ui.text("#area-route") and "ZL18" in ui.text("#area-route")
```

`LOCK_ENTRY` und `ring_way` sind Helfer der Testdatei, im Muster von `LOCK` in `tests/test_v13.py`. Dass das Werkzeug-Band nichts verdeckt, prüft `buttons_outside_view()` in Aufgabe 8, zusätzlich mit offenem Band und offener 3D-Ansicht.

- [ ] **Step 2:** `python -m pytest -q tests/test_safefile.py tests/test_landmark_sites.py tests/e2e/test_settings.py tests/e2e/test_airport.py` → FAIL
- [ ] **Step 3:** Umsetzen. Beim Ring gilt die längste Achse als Länge und die Ausdehnung quer dazu als Breite, wie heute bei den Becken. `api_settings` speichert bei falschem `xplane_root` nichts und meldet: „Das ist kein X-Plane-12-Ordner. Der bisherige Ordner bleibt eingestellt.“ Ein leerer Wert bleibt erlaubt.
- [ ] **Step 4:** Test → PASS, dazu `tests/test_v13.py tests/test_archive.py`
- [ ] **Step 5:** Commit `Beschädigte Dateien, falscher X-Plane-Ordner, Ring-Schleusen und Meldungen`

---

### Task 2: Fester Port und feste Adresse (W4)

**Files:**
- Create: `airportbuilder/instance.py`, `tests/test_instance.py`
- Modify: `airportbuilder/server.py` (`start_server`, `/api/ping`), `airportbuilder/app.py`, Einstellungen in `web/index.html` und `web/app.js`

**Interfaces:**
- Produces:
  - `instance.PORT = 28407` (unterhalb der Bereiche, aus denen Windows und Linux zufällige Ports vergeben), `instance.TRIES = 10`
  - `instance.token() -> str`: einmal erzeugt, in `session.json` neben `settings.json`, unter Linux mit Rechten 0600
  - `instance.running(port: int) -> dict | None`: Antwort von `/api/ping`, wenn dort ein Airportbuilder läuft
  - `instance.claim(settings: dict) -> tuple[int, bool]`: (Port, Ausweichport?)
  - `GET /api/ping` ohne Schlüssel → `{"app": "airportbuilder", "version": str, "boot": str}`, `boot` je Start neu
  - `server.Server(ThreadingHTTPServer)`: unter Windows `allow_reuse_address = False` und `SO_EXCLUSIVEADDRUSE`
  - Einstellung `port`, Feld `#set-port` unter „X-Plane und Werkzeuge“, gültig 1024 bis 65535, gilt nach dem Neustart

- [ ] **Step 1: Failing tests**

```python
@pytest.fixture(autouse=True)
def own_port(monkeypatch, free_ports):                   # elf freie Ports hintereinander
    monkeypatch.setattr(instance, "PORT", free_ports); return free_ports

def test_standard_port():
    assert ORIGINAL_PORT == 28407                          # vor dem Umbiegen gemerkt

def test_same_address_on_every_start(own_port):
    urls = []
    for _ in range(3):
        srv, st, url = start_server(instance.claim({})[0])
        urls.append(url); srv.shutdown(); srv.server_close()
    assert len(set(urls)) == 1 and urls[0].startswith(f"http://127.0.0.1:{own_port}/?t=")

def test_port_is_free_again_after_use(own_port):         # Review Focus 6, vor allem unter Windows
    srv, st, url = start_server(own_port)
    page = keep_alive_connection(url); page.get("/")       # eine Verbindung bleibt offen, wie beim Neustart
    srv.shutdown(); srv.server_close()
    assert instance.claim({}, wait=10) == (own_port, False)
    start_server(own_port)[0].server_close()

def test_foreign_program_on_the_port(own_port, busy):    # Review Focus 1
    busy(own_port)
    assert instance.claim({}) == (own_port + 1, True)

def test_all_ports_taken(own_port, busy):
    busy(*range(own_port, own_port + instance.TRIES))
    with pytest.raises(OSError, match="Kein freier Port"):
        instance.claim({})

def test_second_start_finds_the_running_one(started, own_port):     # Review Focus 2
    assert instance.running(own_port)["app"] == "airportbuilder"
    with pytest.raises(OSError):
        start_server(own_port)

def test_other_web_server_is_not_mistaken_for_us(own_port, other_web_server):
    assert instance.running(own_port) is None             # antwortet, aber nicht als Airportbuilder

def test_own_port_from_the_settings():
    assert instance.claim({"port": 30111}) == (30111, False)

@pytest.mark.parametrize("port", [0, 80, 1023, 65536, -1, "abc", None, 30111.5])
def test_bad_port_falls_back_to_the_standard(own_port, port):
    assert instance.claim({"port": port}) == (own_port, False)

def test_ping_tells_nothing_private(started):
    assert set(ping()) == {"app", "version", "boot"}

@pytest.mark.parametrize("content", ["", "{", "[]", '{"token": ""}', '{"token": 5}'])
def test_broken_session_file_gets_a_new_key(content):
    session_file().write_text(content)
    first = instance.token()
    assert len(first) >= 32 and instance.token() == first

def test_permanent_key_does_not_leak(started):
    assert instance.token() not in "\n".join(started.log_lines)
    assert call("/api/state", token="falsch").status == 403
    assert call("/api/state", host="fremde-seite.example").status == 403    # fremde Seite, die auf 127.0.0.1 zeigt
    assert "Access-Control-Allow-Origin" not in call("/api/ping").headers

# tests/e2e/test_settings.py, Review Focus 7
@pytest.mark.parametrize("cats", ["kaputt", "{}", "null", '["gibt-es-nicht"]'])
def test_old_browser_memory_does_not_stop_the_page(ui, cats):
    ui.page.evaluate("(v) => localStorage.setItem('ab-lm-cats', v)", cats)
    ui.page.reload(); ui.area("landmarks")
    assert ui.page.locator("#area-landmarks").is_visible()

def test_view_is_remembered_after_a_restart(app, ui):
    ui.click("#map-legend summary"); app.restart(); ui.page.goto(app.url)
    assert ui.page.locator("#map-legend").get_attribute("open") is None
```

- [ ] **Step 2:** `python -m pytest -q tests/test_instance.py` → FAIL, `No module named 'airportbuilder.instance'`
- [ ] **Step 3:** Umsetzen. Weil der Schlüssel jetzt dauerhaft gilt, nimmt der Server nur Anfragen mit `Host` 127.0.0.1 oder localhost an. `claim(settings, wait=0)` wartet nach Neustart und Update bis zu zehn Sekunden auf den eigenen Port, statt auszuweichen. `run_app()`: läuft schon einer, dessen Adresse im Browser öffnen und mit Code 0 enden. Beim Ausweichport zeigt die Oberfläche: „Port 28407 ist von einem anderen Programm belegt. Für diesen Start gilt Port 28408.“
- [ ] **Step 4:** Test → PASS. In `tests/check_program.py`: fertiges Programm zweimal nacheinander starten, Adresse identisch; ein zweiter gleichzeitiger Start endet mit Code 0.
- [ ] **Step 5:** Commit `Fester Port 28407 und gleichbleibende Adresse`

---

### Task 3: Neustart-Knopf und Schutz beim Beenden (W6, F3)

**Files:**
- Modify: `airportbuilder/instance.py`, `airportbuilder/cli.py`, `airportbuilder/server.py`, `airportbuilder/app.py`, `web/index.html`, `web/app.js`
- Test: `tests/test_instance.py`, `tests/e2e/test_settings.py`

**Interfaces:**
- Consumes: `update._spawn(cmd, cwd)`, `update.wait_for_exit(pid, timeout)`, `/api/ping`
- Produces: `instance.restart_command() -> list[str]` (fertiges Programm oder `python -m airportbuilder`, dazu `--after <pid>`); `POST /api/restart {force: bool} -> {"restart": true}` oder `{"busy": "Orthos werden gerade erzeugt."}`; Knopf `#btn-restart` „Neu starten“ links neben „Änderungen“
  - `server.busy_reason(st: AppState) -> str | None`: laufende Orthos, Import, Rücknahme, Verschieben oder Erzeugung aus Fotos, sonst `None`. `/api/quit` und `/api/update_install` nehmen ebenfalls `{force: bool}` und antworten sonst mit `{"busy": …}`
  - `leaveApp(verb) -> Promise<bool>` in `app.js`: einzige Rückfrage für Neustart, Beenden und Update. Prüft Auftrag, `S.dirty` und den ungespeicherten Baukasten (`P.dirty`)

- [ ] **Step 1: Failing tests**

```python
def test_restart_button_sits_left_of_changes(ui):
    x = lambda s: ui.page.locator(s).bounding_box()["x"]
    assert x("#btn-restart") < x('[data-area="changes"]')

def test_running_job_is_not_cut_off(app, ui):             # Review Focus 5
    app.net.hold_imagery(); ui.start_ortho_build()        # Luftbilder kommen nicht an, der Auftrag läuft weiter
    ui.click("#btn-restart")
    assert "Orthos werden gerade erzeugt" in ui.dialog()
    ui.answer("Abbrechen")
    assert not app.state.quit_event.is_set()

def test_unsaved_airport_is_offered_for_saving(ui):       # Review Focus 5
    ui.open_airport("EDXX"); ui.move_first_building()
    ui.click("#btn-restart")
    assert ui.dialog_buttons() == ["Abbrechen", "Verwerfen und neu starten", "Speichern und neu starten"]

@pytest.mark.parametrize("answer,saved", [("Speichern und neu starten", True), ("Verwerfen und neu starten", False)])
def test_answer_is_carried_out(app, ui, spawned, answer, saved):      # spawned fängt update._spawn ab
    ui.open_airport("EDXX"); before = app.project("EDXX"); ui.move_first_building()
    ui.click("#btn-restart"); ui.answer(answer)
    app.wait_quit()
    assert (app.project("EDXX") != before) == saved
    assert spawned == [instance.restart_command()]

@pytest.mark.parametrize("button", ["#btn-quit", "#update-install"])     # F3
def test_no_way_out_cuts_off_a_job(app, ui, button):
    app.net.offer_update(); app.net.hold_imagery(); ui.start_ortho_build()
    ui.click(button)
    assert "Orthos werden gerade erzeugt" in ui.dialog()
    ui.answer("Abbrechen")
    assert not app.state.quit_event.is_set()

def test_unsaved_model_in_the_builder_is_named(ui):       # F3
    ui.open_builder(); ui.add_body(); ui.click("#btn-quit")
    assert "Das Gebäude im Baukasten ist nicht gespeichert." in ui.dialog()

def test_closing_the_window_asks_too(app, fake_webview, monkeypatch):    # F3
    monkeypatch.setattr(server, "busy_reason", lambda st: "Import läuft.")
    assert fake_webview.closing() is False                # Fenster bleibt offen, Rückfrage erscheint darin

def test_failed_restart_is_reported(app, ui, monkeypatch):
    monkeypatch.setattr(update, "_spawn", raise_oserror)
    ui.expect_error("Neustart"); ui.click("#btn-restart")
    assert "Neustart nicht möglich" in ui.text("#log") and not app.state.quit_event.is_set()
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_settings.py` → FAIL, `#btn-restart` fehlt
- [ ] **Step 3:** Umsetzen. Im Browser wartet die Seite auf ein neues `boot` in `/api/ping` und lädt sich dann selbst neu. Der neue Prozess öffnet mit `--after` keinen zweiten Tab. Im eigenen Fenster schließt sich das alte und öffnet sich das neue. Das Schließen des Fensters fängt `win.events.closing` ab, solange `busy_reason` etwas meldet oder die Seite Ungespeichertes gemeldet hat. Im Browser fragt `beforeunload` bei Ungespeichertem nach.
- [ ] **Step 4:** Test → PASS. `check_program.py`: `/api/restart` aufrufen, neue Prozess-Nummer, gleiche Adresse, alter Prozess beendet. Dreimal hintereinander, mit offener Verbindung.
- [ ] **Step 5:** Commit `Knopf „Neu starten“`

---

### Task 4: Jede Kachel auf der Karte wählbar (W2)

**Files:**
- Create: `airportbuilder/web/tilegrid.js`, `tests/e2e/test_orthos.py`
- Modify: `web/orthotiles.js`, `web/legend.js`, `web/index.html`, `airportbuilder/ortho_api.py`

**Interfaces:**
- Produces:
  - `tileAt(latlng) -> "+39+002"`, `toggleTile(id)`, `drawGrid()` in `tilegrid.js`; `OT.sel` bleibt die einzige Liste gewählter Kacheln
  - `POST /api/tiles/look {tiles: [str]} -> {tiles: [{tile, terrain: bool, source: str | null}]}`
  - Feld `#ot-tile` mit Knopf `#ot-tile-add`, nimmt `+39+002`, wie das Eingabefeld in Ortho4XP
  - Knopf `#ot-clear` „Auswahl aufheben“

Verhalten: Ab Zoom 5 liegt im Reiter „Orthos“ ein Gitter aller 1°-Kacheln über der Karte, bei weiterem Herauszoomen steht dort „Näher heranzoomen, um Kacheln zu wählen“. Ein Klick wählt, ein zweiter hebt auf. Der Klick wird auf der Karte ausgewertet, nicht am Rechteck, damit keine andere Ebene ihn abfängt. Vorhandene Kacheln behalten Farbe, ZL und Herkunft. Höchstens sechs auf einmal, bei der siebten: „Höchstens sechs Kacheln auf einmal.“

- [ ] **Step 1: Failing tests**

```python
def test_select_a_tile_without_orthos(ui):
    ui.area("orthos"); ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == ["+39+003"]
    assert "noch keine Orthos" in ui.text("#ot-list")
    ui.click_map(39.5, 3.5)
    assert ui.selected_tiles() == []

def test_click_works_inside_the_frame_and_after_a_region_scan(ui):
    ui.area("orthos"); ui.show_tile("+39+002"); ui.click("#rg-scan"); ui.idle()
    ui.click_map(39.5, 2.5)
    assert ui.selected_tiles() == ["+39+002"]

def test_selection_survives_a_reload_of_the_tiles(ui):
    ui.area("orthos"); ui.click_map(39.5, 3.5)
    ui.area("changes"); ui.area("orthos")
    assert ui.selected_tiles() == ["+39+003"]

@pytest.mark.parametrize("lat,lon,tile", [
    (39.5, 2.5, "+39+002"), (0.0, 0.0, "+00+000"), (-0.1, -0.1, "-01-001"), (-33.9, 151.2, "-34+151"),
    (51.0, 7.0, "+51+007"), (50.999999, 6.999999, "+50+006"), (39.5, 183.5, "+39-177"), (39.5, -180.5, "+39+179")])
def test_tile_at(ui, lat, lon, tile):                     # Leaflet zählt über den 180. Längengrad hinaus weiter
    assert ui.page.evaluate("([a, b]) => tileAt(L.latLng(a, b))", [lat, lon]) == tile

def test_seventh_tile_is_refused(ui):
    ui.area("orthos")
    for lon in range(0, 7): ui.type_tile(f"+39{lon:+04d}")
    assert len(ui.selected_tiles()) == 6 and "Höchstens sechs Kacheln auf einmal." in ui.text("#ot-hint")

@pytest.mark.parametrize("text", ["", "39+002", "+95+002", "+39+200", "Mallorca", "+39+002 +39+003"])
def test_wrong_tile_name_changes_nothing(ui, text):
    ui.area("orthos"); ui.type_tile(text)
    assert ui.selected_tiles() == []

@pytest.mark.parametrize("lat,lon,text", [                # Review Focus 4
    (38.5, 3.5, "Hier ist kein Gelände von X-Plane installiert."),
    (30.5, 3.5, "Hier gibt es keine freien Luftbilder.")])
def test_reason_is_shown_at_once(ui, lat, lon, text):
    ui.area("orthos"); ui.click_map(lat, lon)
    assert text in ui.text("#ot-list") and ui.page.locator("#or-plan").is_disabled()

def test_build_and_import_exactly_one_tile(app, ui):
    ui.area("orthos"); ui.click_map(39.5, 3.5); ui.pick("#ot-zl", "14")
    ui.click("#or-plan"); ui.idle(); ui.click("#or-build"); ui.job_done()
    assert app.packs() == []                              # erst erzeugen …
    ui.click("#or-import"); ui.answer("Importieren"); ui.job_done()
    assert app.packs() == ["zOrtho4XP_+39+003"]           # … dann importieren
    assert app.dsf("zOrtho4XP_+39+003").tile == "+39+003" and app.textures("zOrtho4XP_+39+003") > 0
```

`ui.type_tile(text)` füllt `#ot-tile` und klickt `#ot-tile-add`.

**Ebene 1, `tests/test_ortho_api.py` (heute 18 %):** Prüfen, Erzeugen, Abbrechen und Fortsetzen ohne Browser; Bildquelle fällt mitten im Erzeugen aus; Speicher reicht nicht; zweiter Auftrag, während der erste läuft; `/api/tiles/look` mit bis zu sechs Kacheln, mit unbekanntem Namen und leerer Liste.

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_orthos.py` → FAIL, keine Kachel gewählt
- [ ] **Step 3:** Umsetzen; `loadTiles()` darf Kacheln ohne Paket nicht mehr aus `OT.sel` entfernen. Negative Breiten und Längen über `Math.floor`.
- [ ] **Step 4:** Test → PASS, dazu `tests/test_ortho.py tests/test_v112.py`
- [ ] **Step 5:** Commit `Orthos: jede Kachel auf der Karte wählbar`

---

### Task 5: Auswahl nach „Region untersuchen“ (W1, W3, F5)

**Files:**
- Modify: `web/region.js`, `web/orthotiles.js`, `web/route.js` (`followJob`), `airportbuilder/region.py`, `airportbuilder/landmarks_api.py` (`_find`)
- Test: `tests/e2e/test_region.py`, `tests/test_region.py`

**Interfaces:**
- Consumes: `toggleTile(id)`, `OT.sel` (Aufgabe 4); `/api/landmarks_build {ids, change?, title?}` legt Landmarken in eine noch nicht importierte Änderung
- Produces: `RG.marks: Set<string>`; `st.region_marks: dict[str, dict]`, von `api_region` gefüllt, `_find` sucht darin nach `st.scan`; Klassen `.rg-tile`, `.rg-mark`, Gruppen-Checkbox `[data-rg-all]`

Verhalten: Kacheln und Landmarken stehen als Checkbox-Listen im Ergebnis, nichts ist vorausgewählt, je Gruppe gibt es „alle“. Kachel-Checkbox, Karte und `OT.sel` zeigen immer dasselbe. Airports haben „Öffnen“, sie werden im Reiter „Flughafen“ gebaut. Die Leiste zeigt „1 Kachel, 3 Landmarken ausgewählt“. Mit Kacheln: Prüfen, Erzeugen, Importieren. Nur mit Landmarken: direkt Erzeugen, Importieren. Alles landet in einer gemeinsamen Änderung. Sind Landmarken angekreuzt, entfällt `#ot-with-lm`.

- [ ] **Step 1: Failing tests**

```python
def test_one_tile_and_three_landmarks(app, ui):
    ui.scan_region("+39+002")
    ui.check('.rg-tile[value="+39+002"]')
    for i in app.net.landmark_ids[:3]:
        ui.check(f'.rg-mark[value="{i}"]')
    assert ui.text("#or-note").startswith("1 Kachel, 3 Landmarken ausgewählt")
    ui.pick("#ot-zl", "14"); ui.click("#or-plan"); ui.idle(); ui.click("#or-build"); ui.job_done()
    c, = app.changes()
    assert len(c["groups"]["orthos"]["items"]) == 1 and len(c["landmarks"]) == 3

def test_nothing_is_chosen_for_you(ui):
    ui.scan_region("+39+002")
    assert ui.page.locator("#tab-region input:checked").count() == 0
    assert ui.page.locator("#or-build").is_disabled()

def test_landmarks_without_orthos(app, ui):
    ui.scan_region("+39+002"); ui.check(f'.rg-mark[value="{app.net.landmark_ids[0]}"]')
    ui.click("#or-build"); ui.idle()
    assert list(app.changes()[0]["groups"]) == ["landmarks"]

def test_list_and_map_agree(ui):
    ui.scan_region("+39+002"); ui.click_map(39.5, 2.5)
    assert ui.page.locator('.rg-tile[value="+39+002"]').is_checked()

def test_other_scan_in_between(app, ui):                  # Review Focus 3
    ui.scan_region("+39+002"); ui.check(f'.rg-mark[value="{app.net.landmark_ids[0]}"]')
    ui.area("landmarks"); ui.show_tile("+39+003"); ui.click("#lm-scan"); ui.idle()
    ui.area("orthos"); ui.click("#or-build"); ui.idle()
    assert len(app.changes()[0]["landmarks"]) == 1

def test_group_box_selects_all_and_none(ui):
    ui.scan_region("+39+002"); ui.check('[data-rg-all="marks"]')
    assert ui.page.locator(".rg-mark:checked").count() == 3
    ui.page.uncheck('[data-rg-all="marks"]')
    assert ui.page.locator(".rg-mark:checked").count() == 0

def test_changed_choice_needs_a_new_check(ui):            # Review Focus 9
    ui.scan_region("+39+002"); ui.check('.rg-tile[value="+39+002"]'); ui.click("#or-plan"); ui.idle()
    ui.click_map(39.5, 3.5)
    assert ui.page.locator("#or-build").is_disabled()

def test_shared_change_can_be_undone(app, ui):
    before = app.xplane_tree()                             # jeder Pfad mit Prüfsumme
    ui.build_tile_and_landmarks("+39+002", 3); ui.click("#or-import"); ui.answer("Importieren"); ui.job_done()
    assert app.xplane_tree() != before
    ui.undo_last_change()
    assert app.xplane_tree() == before

def test_one_failing_landmark_keeps_the_orthos(app, ui, broken_landmark):
    ui.build_tile_and_landmarks("+39+002", 3)              # die zweite lässt sich nicht bauen
    c, = app.changes()
    assert len(c["groups"]["orthos"]["items"]) == 1 and len(c["landmarks"]) == 2
    assert broken_landmark.name in ui.text("#log")

@pytest.mark.parametrize("way", ["tile", "route"])        # F5
def test_orthos_and_landmarks_share_one_change(app, ui, way):
    ui.build_with_landmarks(way)                          # „Landmarken mit erzeugen“, alle Vorschläge angenommen
    c, = app.changes()
    assert {"orthos", "landmarks"} <= set(c["groups"])
    ui.import_all()
    assert {g["state"] for g in app.changes()[0]["groups"].values()} == {"importiert"}
```

Dazu in `tests/test_region.py`: `_find` ohne vorherige Untersuchung, mit einer unbekannten `id` und nach einer zweiten Untersuchung; `/api/landmarks_build` mit einer Änderung, die inzwischen importiert oder gelöscht ist.

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_region.py` → FAIL, `.rg-tile` fehlt
- [ ] **Step 3:** Umsetzen. `/api/landmarks_commit` nimmt zusätzlich `change` und reicht es an `api_build` weiter, `landmarks.js` schickt dafür `LM.change` mit (F5). Ist diese Änderung schon importiert, entsteht wie heute eine neue. Schlägt eine Landmarke fehl, bleiben die Orthos erhalten und die Meldung nennt die Landmarke.
- [ ] **Step 4:** Test → PASS, dazu `tests/test_region.py tests/test_v13.py`
- [ ] **Step 5:** Commit `Region untersuchen: Funde einzeln auswählen und zusammen erzeugen`

---

### Task 6: Liste erzeugter Landmarken leeren (W7)

**Files:**
- Modify: `web/index.html`, `web/landmarks.js`, `airportbuilder/landmarks_api.py` (`api_drop`)
- Test: `tests/e2e/test_landmarks.py`

**Interfaces:**
- Produces: `/api/landmarks_drop` nimmt zusätzlich `{ids: [str]}`; Knopf `#lm-clear` „Liste leeren“ im Schritt „Ansehen und verbessern“

- [ ] **Step 1: Failing tests**

```python
def test_clear_the_list(app, ui):
    ui.make_landmarks(3); ui.step("lm-view"); ui.click("#lm-clear")
    assert "In Bibliothek und X-Plane ändert sich nichts." in ui.dialog()
    ui.answer("Liste leeren")
    assert ui.page.locator("#lm-made li[data-id]").count() == 0

def test_drafts_are_named_before_they_go(ui):
    ui.make_landmarks(2); ui.edit_landmark(0); ui.click("#lm-clear")
    assert "1 davon hast du geändert, diese Änderung geht verloren." in ui.dialog()

def test_library_and_xplane_keep_their_landmarks(app, ui):
    ui.make_landmarks(2); ui.commit_landmarks(); before = app.library(), app.packs()
    ui.make_landmarks(1); ui.click("#lm-clear"); ui.answer("Liste leeren")
    assert (app.library(), app.packs()) == before

def test_cancel_keeps_the_list(ui):
    ui.make_landmarks(2); ui.edit_landmark(0); ui.click("#lm-clear"); ui.answer("Abbrechen")
    assert ui.page.locator("#lm-made li[data-id]").count() == 2

def test_list_stays_empty_after_reload(ui):
    ui.make_landmarks(2); ui.click("#lm-clear"); ui.answer("Liste leeren"); ui.page.reload(); ui.step("lm-view")
    assert ui.page.locator("#lm-made li[data-id]").count() == 0 and ui.page.locator("#lm-clear").is_disabled()

# tests/test_landmarks_api.py, ohne Browser
def test_drop_with_unknown_and_duplicate_ids(st, made):
    api_drop(st, {"ids": [made[0], made[0], "gibt-es-nicht"]})
    assert [x["id"] for x in api_list(st, {})["made"]] == made[1:]
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_landmarks.py -k "clear or drafts or keep or list_stays"` und `python -m pytest -q tests/test_landmarks_api.py` → FAIL
- [ ] **Step 3:** Umsetzen, Regeln für gemerkte Modelle wie im heutigen `api_drop`.
- [ ] **Step 4:** Test → PASS
- [ ] **Step 5:** Commit `Landmarken: Liste leeren`

---

### Task 7: Drei Wege zu Claude (W8, W9)

**Files:**
- Create: `airportbuilder/claude_prompt.py`, `airportbuilder/claude_desktop.py`, `airportbuilder/data/claude_desktop/manifest.json`, `airportbuilder/data/claude_desktop/server/index.js`, `tests/test_claude_ways.py`, `tests/e2e/test_claude.py`
- Modify: `web/claude.js`, `web/index.html` (`#setg-claude`), `airportbuilder/server.py`

**Interfaces:**
- Consumes: `claude_api.GREETING`, `TOOL["input_schema"]`, `compact_recipe(recipe)`, `apply_change(recipe, data) -> (recipe, notes)`; `instance.token()`, `session.json`
- Produces:
  - Einstellung `claude_way: "prompt" | "desktop" | "api"`, Vorgabe `"prompt"`, Radio-Knöpfe `name="claude-way"`
  - `claude_prompt.make(recipe: dict, wish: str) -> str`, `claude_prompt.read(recipe: dict, text: str) -> tuple[dict, list[str], str]` (Vorlage, Hinweise, Zusammenfassung)
  - `POST /api/claude_prompt {recipe, wish} -> {prompt}`, `POST /api/claude_answer {recipe, text} -> {recipe, notes, summary}`
  - `claude_desktop.bundle() -> bytes` (`Airportbuilder.mcpb`), `POST /api/bridge/open {recipe}`, `/api/bridge/model`, `/api/bridge/propose`, `/api/bridge/poll`

Entscheidungen:
- **Prompt:** enthält Aufgabe, Maße und Achsen aus `SYSTEM`, das JSON-Schema aus `TOOL`, das aktuelle Gebäude und den Wunsch. Verlangt genau einen JSON-Block als Antwort. Der Text wird immer erst gezeigt (Robins Frage vom 25.12.2026): „Prompt anzeigen“ öffnet ihn in einem änderbaren Feld `#cl-prompt`, dort stehen „Kopieren“, „Fotos speichern“ und „Zurück“. Kopiert wird genau das, was im Feld steht. Nach dem Kopieren lässt er sich mit den Änderungen noch einmal anzeigen. Neben „Prompt anzeigen“ steht „Antwort einfügen“.
- **Claude Desktop:** Erweiterung mit Servertyp `node` (bringt Claude Desktop mit), ohne weitere Pakete, zwei Werkzeuge `gebaeude_lesen` und `gebaeude_aendern`. Sie liest Port und Schlüssel aus `session.json`. Der Chat läuft in Claude Desktop, der Vorschlag erscheint im Baukasten. Anthropic nennt für solche Erweiterungen Windows und macOS; unter Linux steht das beim Weg dabei.
- **Alle Wege** enden in derselben Vorschlagskarte mit „Einsetzen“ und „Verwerfen“.

- [ ] **Step 1: Failing tests**

```python
def test_prompt_is_complete(hall):
    p = claude_prompt.make(hall, "Tor nach links")
    assert "Tor nach links" in p and '"bodies"' in p and '"remove"' in p

@pytest.mark.parametrize("wrap", ["{}", "Gerne!\n```json\n{}\n```\nViel Spaß", "```\n{}\n```", "\ufeff{}\r\n", "Beispiel: {{x}}\n```json\n{}\n```"])
def test_answer_is_read_from_a_pasted_text(hall, wrap):
    new, _, summary = claude_prompt.read(hall, wrap.format(ANSWER))
    assert new["bodies"][0]["h"] == 12 and summary == "Halle höher"

@pytest.mark.parametrize("text", ["", "Das geht leider nicht.", '{"set": [', "[1, 2]"])
def test_unusable_answer_changes_nothing(hall, text):
    with pytest.raises(ValueError, match="kein Gebäudevorschlag"):
        claude_prompt.read(hall, text)

@pytest.mark.parametrize("h", [-5, 0, 1e9, "12", None, float("nan")])
def test_impossible_sizes_are_refused_or_limited(hall, h):
    try:
        new, notes, _ = claude_prompt.read(hall, answer(h=h))
    except ValueError:
        return
    assert notes and 0 < new["bodies"][0]["h"] <= 300       # nie still übernommen

def test_original_is_never_changed(hall):
    copy = json.dumps(hall); claude_prompt.read(hall, ANSWER)
    assert json.dumps(hall) == copy

@pytest.mark.parametrize("path", ["open", "model", "propose", "poll"])
def test_bridge_needs_the_key(started, path):
    assert call(f"/api/bridge/{path}", token="falsch").status == 403

def test_proposal_for_a_closed_building_is_refused(started):
    old = bridge_open(HALL); bridge_open(TOWER)
    assert "nicht mehr geöffnet" in bridge_propose(old, ANSWER)["error"]

def test_bundle_has_no_key_and_no_port():
    names, body = unzip(claude_desktop.bundle())
    assert "manifest.json" in names and instance.token() not in body and "28407" not in body

@pytest.mark.parametrize("way", ["prompt", "desktop", "api"])
def test_greeting_comes_first_every_time(ui, way):
    ui.set_claude_way(way); ui.open_builder()
    for _ in range(2):
        ui.click("#pb-claude")
        assert ui.first_chat_line() == "Niemand hat die Absicht eine Mauer zu errichten 😉 ."
        ui.click(".cl-back")

@pytest.mark.parametrize("way,used", [("prompt", "/api/claude_prompt"), ("desktop", "/api/bridge/open"), ("api", "/api/claude_send")])
def test_way_is_kept_and_only_this_way_is_used(app, ui, ledger, way, used):
    ui.set_claude_way(way); app.restart(); ui.page.goto(app.url)
    ui.open_builder(); ledger.routes.clear(); ui.click("#pb-claude"); ui.send_wish("Tor nach links")
    ways = {"/api/claude_prompt", "/api/bridge/open", "/api/claude_send"}
    assert ledger.routes & ways == {used}

@pytest.mark.parametrize("way", ["prompt", "desktop", "api"])
def test_each_way_ends_in_the_same_card(ui, way):
    ui.set_claude_way(way); ui.open_builder(); ui.receive_proposal(way, ANSWER)
    ui.answer_card("Verwerfen"); assert ui.building_height() == 8
    ui.receive_proposal(way, ANSWER); ui.answer_card("Einsetzen"); assert ui.building_height() == 12

def test_prompt_is_shown_before_it_is_copied(ui, clipboard):
    ui.set_claude_way("prompt"); ui.open_builder(); ui.click("#pb-claude"); ui.fill("#cl-wish", "Tor nach links")
    ui.click("#cl-show"); assert clipboard() == "" and "Tor nach links" in ui.value("#cl-prompt")
    ui.fill("#cl-prompt", "eigener Text"); ui.click("#cl-copy"); assert clipboard() == "eigener Text"
    ui.click("#cl-show"); assert ui.value("#cl-prompt") == "eigener Text"

def test_saving_works_without_browser_downloads(app, ui, picked_folder):      # Review Focus 8
    ui.set_claude_way("prompt"); ui.open_builder_with_photo(); ui.click("#pb-claude"); ui.click("#cl-photos")
    assert [f.suffix for f in picked_folder.iterdir()] == [".jpg"] and ui.downloads == []
```

Dazu ein Node-Test, der `index.js` über stdin/stdout anspricht (`initialize`, `tools/list`, `tools/call`) und die Meldung prüft, wenn der Airportbuilder nicht läuft: „Bitte den Airportbuilder starten und ein Gebäude im Baukasten öffnen.“

- [ ] **Step 2:** `python -m pytest -q tests/test_claude_ways.py tests/e2e/test_claude.py` → FAIL
- [ ] **Step 3:** Umsetzen
- [ ] **Step 4:** Test → PASS, dazu `tests/test_claude_api.py`
- [ ] **Step 4b:** Der Prompt mit einem echten Claude: drei fertige Prompts (Halle höher, Tor nach links, Fenster ergänzen) je einmal an einen Helfer (Sonnet 5.6), der nur den Prompt bekommt. Antwort unverändert mit `claude_prompt.read` einlesen. Alle drei müssen passen, sonst wird der Prompt verbessert. Die drei Antworten kommen als feste Testdaten ins Repo.
- [ ] **Step 5:** Commit `Claude um Hilfe bitten: Prompt, Claude Desktop oder API-Schlüssel`

---

### Task 8a: X-Plane-Ordner und Ausfälle

Der größte Schaden wäre ein beschädigter X-Plane-Ordner. Danach kommen Dienste, die nicht antworten. Beides gehört in schnelle Tests ohne Browser.

**Files:** Create `tests/test_disk_safety.py`, `tests/test_outages.py`, `tests/test_route_api.py`, `tests/test_landmark_sites.py`; Modify `tests/test_v11.py` (`made`, `packs` in eine gemeinsame Hilfsdatei)

- [ ] **Step 1: Failing tests**

```python
KINDS = ["airport", "orthos", "overlays", "landmarks", "fremdes_paket", "standard_gebaeude", "verknuepfung"]

@pytest.mark.parametrize("kind", KINDS)
def test_undo_restores_every_byte(xplane, kind):
    before = tree(xplane)                                  # Pfad → Prüfsumme, auch scenery_packs.ini
    c = make(kind); assert tree(xplane) == before          # erzeugen allein ändert nichts
    import_all(c); assert tree(xplane) != before
    undo_all(c); assert tree(xplane) == before

@pytest.mark.parametrize("kind", KINDS)
def test_import_that_breaks_off_can_be_taken_back(xplane, kind, fail_at):
    before = tree(xplane); c = make(kind)
    for n in range(count_file_operations(import_all, c)):  # jede Dateioperation einmal scheitern lassen
        with fail_at(n), contextlib.suppress(OSError):
            import_all(c)
        restart(); undo_all(c)
        assert tree(xplane) == before, f"nach Abbruch bei Schritt {n}"
        c = make(kind)

@pytest.mark.skipif(sys.platform != "win32", reason="nur Windows sperrt offene Dateien")
def test_file_open_in_xplane(xplane):
    c = make("orthos"); import_all(c); before = tree(xplane)
    with open(first_texture(xplane), "rb"):
        with pytest.raises(ValueError, match="X-Plane"):
            undo_all(c)
    assert tree(xplane) == before                          # ganz oder gar nicht

@pytest.mark.parametrize("how", ["timeout", "429", "500", "html", "leer"])
@pytest.mark.parametrize("service", FakeNet.SERVICES)
def test_outage_is_explained(app, service, how):
    app.net.fail(service, how)
    status, answer = app.use(service)                      # der Server-Aufruf, der diesen Dienst braucht
    assert status in (200, 400) and app.explains(service, answer)       # deutscher Satz, kein Python-Text
    app.net.fail(service, None)
    assert app.use(service)[0] == 200                      # danach geht es wieder, nichts Kaputtes im Zwischenspeicher
```

- [ ] **Step 2:** `python -m pytest -q tests/test_disk_safety.py tests/test_outages.py` → Liste der roten Fälle. Was sofort grün ist, einmal durch einen absichtlichen Fehler gegenprüfen.
- [ ] **Step 3:** Jeden roten Fall einzeln beheben, eigener Commit je Fehler.
- [ ] **Step 4:** `tests/test_route_api.py` und `tests/test_landmark_sites.py`: Schleuse, Industrie und Hafen aus festen Beispieldaten mit nachgerechneten Maßen; fehlende Angaben; Route mit einem Punkt, ohne Punkte und über den 180. Längengrad. Ziel: Mindestwerte aus „Abdeckung als Sperre“.
- [ ] **Step 5:** Commit `Tests: X-Plane-Ordner bleibt heil, Ausfälle werden erklärt`

---

### Task 8: Vollständiger Test aller Bereiche (W5)

**Files:**
- Create: `tests/e2e/test_airport.py`, `test_builder.py`, `test_route.py`, `test_changes.py`, `tests/e2e/wishes.py`, `tests/e2e/mutants.py`, `tests/e2e/test_complete.py`
- Modify: `gate.py`, `test_orthos.py`, `test_landmarks.py`, `test_settings.py`

**Interfaces:**
- Consumes: `app`, `ui`, `ledger` aus Aufgabe 1
- Produces: `wishes.WISHES: list[tuple[str, str]]` (Wunsch, `datei::test`), `gate.EXEMPT: dict[str, str]` (Element, Aufruf oder Funktion mit Begründung), `mutants.MUTANTS: list[tuple[str, str, str, str]]` (Datei, alter Text, neuer Text, Test, der rot werden muss)

Jeder Ablauf geht über die Oberfläche und prüft das Ergebnis auf der Festplatte oder in der Liste, nicht nur, dass ein Knopf reagiert. 3D-Ansichten prüfen, dass das Bild nicht leer ist und sich beim Drehen ändert, dazu Anzahl und Maße der Körper aus der Szene. Es gibt keinen Vergleich ganzer Bilder, der wäre je nach Rechner verschieden.

| Datei | Abläufe |
|---|---|
| `test_airport.py` | ICAO öffnen; Gebäude zeichnen, verschieben, drehen, kopieren, löschen; Gruppen als Filter; Rollwege und Beleuchtung; Umgebung; 3D-Vorschau mit Fokus auf das gewählte Gebäude; fremde Szenerie importieren; erzeugen, importieren, zurücknehmen; Reiterwechsel schließt den Flughafen; unbekannter ICAO |
| `test_builder.py` | Körper hinzufügen, ziehen, Ecke verschieben, Höhe ändern, Rückgängig und Wiederholen; Tor und Fenster; Fotos suchen und wählen; erzeugen, ankreuzen, erneut generieren; übernehmen heißt „gemerkt“; Bibliothek speichern, exportieren, löschen; Textur-Editor |
| `test_orthos.py` | Aufgabe 4, dazu ZL ändern und ersetzen; aktivieren per Verknüpfen und Verschieben; deaktivieren; Abbrechen mitten im Erzeugen und Fortsetzen; zu wenig Speicherplatz |
| `test_landmarks.py` | Aufgabe 6, dazu Bereich untersuchen je Kategorie; Funde wählen, prüfen, erzeugen; in 3D ansehen, ändern; Set importieren, immer derselbe Ordner; Bauwerk selbst auf der Karte wählen; OpenStreetMap überlastet |
| `test_route.py` | Start und Ziel; zeichnen, Punkt verschieben, einfügen, löschen; Rundkurs; Rechtsklick mit drei Flugplätzen; Datei öffnen; Export je Format und ins FMS; Qualitätsstufen mit Datenmenge; „Flugprofil optimiert“ bei IFR und VFR; SimBrief nachgebildet; 3D-Flug |
| `test_changes.py` | Zurücknehmen je Gruppe; endgültig löschen; ins Backup und zurück; archivieren, aus dem Archiv zurücknehmen, Archiveintrag überschreiben; Szenerie-Check mit Korrektur |
| `test_settings.py` | Aufgabe 3, dazu X-Plane-Ordner falsch und richtig; Backup aus; externer Ortho-Ordner; Bildquellen; Port; Claude; Update angeboten und verschoben |

- [ ] **Step 1: Failing gate**

Die Auswertung ist kein Test unter anderen, sondern läuft danach. Als Test hinge sie von der Reihenfolge ab, und ein Tippfehler in der Umgebungsvariable würde sie still überspringen.

```python
# tests/e2e/gate.py
def problems(run: Run) -> list[str]:
    out = []
    if run.tests < run.expected: out.append(f"keine Tests oder zu wenige: {run.tests} statt {run.expected}")
    out += [f"fehlgeschlagen: {t}" for t in run.failed] + [f"übersprungen: {t}" for t in run.skipped if t not in PLATFORM_ONLY]
    out += [f"nie bedient: {c}" for c in sorted(run.ledger.missing(EXEMPT))]
    out += [f"nie aufgerufen: {r}" for r in sorted(all_routes() - run.ledger.routes - set(EXEMPT))]
    out += [f"nie gelaufen: {f}" for f, ran in run.ledger.functions.items() if not ran and f not in EXEMPT]
    out += [f"Wunsch ohne bestandenen Test: {w}" for w, t in WISHES if t not in run.passed]
    out += [f"Ausnahme ohne Begründung: {k}" for k, why in EXEMPT.items() if len(why) <= 20]
    out += [f"überflüssige Ausnahme: {k}" for k in EXEMPT if k in run.ledger.used | run.ledger.routes]
    out += [f"Abdeckung {m}: {have} % statt {need} %" for m, have, need in run.below_target()]
    return out

# tests/e2e/test_complete.py
@pytest.mark.parametrize("size", [(1500, 950), (1000, 650)])
@pytest.mark.parametrize("area", AREAS)
def test_action_buttons_are_reachable(ui, size, area):
    ui.resize(*size); ui.area(area)
    assert ui.buttons_outside_view() == []
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e -n 4 --dist loadfile` und `python -m tests.e2e.gate <Ordner>` → rot, mit der Liste aller nie bedienten Elemente, Aufrufe und Funktionen
- [ ] **Step 3:** Abläufe der Tabelle schreiben, bis die Liste leer ist. In `EXEMPT` nur, was außerhalb des Programms endet (Ordnerdialog des Systems, externer Browser, echtes Update).
- [ ] **Step 4:** `WISHES` mit allen Wünschen seit 0.10.0 füllen, auch W1 bis W9, F1 und F2. Es zählt der bestandene Test, nicht sein Vorhandensein.
- [ ] **Step 5:** Jeden gefundenen Fehler einzeln beheben: Test rot, Fehler behoben, Test grün, eigener Commit.
- [ ] **Step 6: Finden die Tests Fehler?** `python -m tests.e2e.mutants` baut in einer Kopie nacheinander absichtliche Fehler ein und erwartet jeweils einen roten Test aus dem genannten Grund:

| Absichtlicher Fehler | Muss auffallen in |
|---|---|
| Eintrag `fehlt` aus `LM_STATE` entfernen (F1) | `test_region.py`, `test_every_state_has_a_label` |
| `loadTiles()` entfernt Kacheln ohne Paket wieder aus der Auswahl | `test_orthos.py` |
| `Math.floor` durch Abschneiden ersetzen | `test_tile_at` |
| `_find` sucht nicht mehr in `region_marks` | `test_other_scan_in_between` |
| „Erzeugen“ importiert sofort | `test_build_and_import_exactly_one_tile` |
| `claim()` liefert einen zufälligen Port | `test_same_address_on_every_start` |
| Neustart ohne Rückfrage bei laufendem Auftrag | `test_running_job_is_not_cut_off` |
| Rücknahme lässt `scenery_packs.ini` unverändert | `test_undo_restores_every_byte` |
| „Verwerfen“ setzt den Vorschlag trotzdem ein | `test_each_way_ends_in_the_same_card` |
| Klick-Horcher eines Knopfs entfernt | der Ablauf des Bereichs |

Bleibt ein Fehler unbemerkt, wird der Test verbessert, nicht die Liste gekürzt. Die Funde F3 bis F9 kommen mit ihren Tests in `WISHES`, F3 bis F7 auch in diese Liste. Meldet Robin später einen Fehler, wird er hier ebenfalls eingetragen.
- [ ] **Step 7:** Vollständiger Lauf dreimal hintereinander, je einmal in anderer Reihenfolge der Dateien. Alle drei grün, jeder unter zehn Minuten. Commit `Vollständiger Test aller Bereiche`

---

### Task 9: Sperre vor der Veröffentlichung, Release

**Files:**
- Modify: `.github/workflows/release.yml`, `.github/workflows/test.yml`, `tests/check_program.py`, `airportbuilder/__init__.py`, `pyproject.toml`, `README.md`
- Create: `releases/0.14.0.md`, `docs/Testliste-X-Plane.md`, `tests/data/stand_0_13_0/`, `tests/live/`, `.github/workflows/live.yml`

- [ ] **Step 1:** `release.yml` ruft `test.yml` über `workflow_call` auf, danach `gate.py` und `mutants.py`. Beide Bau-Jobs hängen davon ab.
- [ ] **Step 2:** Bedingung von `publish` neu fassen. Heute genügt es, dass kein Bau-Job `failure` meldet: Wird der Windows-Job abgebrochen (`cancelled`), erscheint die Version nur für Linux. Künftig: nur auf `refs/heads/main`, Prüfung `success`, und jeder benötigte Bau-Job `success`. `skipped` zählt nur, wenn das Paket schon am Release hängt. Jeder Job bekommt `timeout-minutes`.
- [ ] **Step 3:** `check_program.py` bedient das fertige Programm, nicht den Quellcode:
  - Start, jeder Bereich öffnet sich fehlerfrei, eine Kachel wählen, dreimal Neustart, gleiche Adresse.
  - **Echtes DSFTool:** einen Flughafen, eine Landmarke und ein Overlay erzeugen, mit `DSFTool --dsf2text` zurücklesen, Zahl und Lage der Objekte vergleichen. Alle übrigen Tests nutzen einen Nachbau.
  - **Fenster unter Windows:** Das Programm läuft dort in WebView2. Playwright verbindet sich über `connect_over_cdp`, dafür `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<Port>` nur im Test setzen (zuerst ausprobieren, sonst `webview.settings["REMOTE_DEBUGGING_PORT"]` über eine Testvariable). Prüfen: alle Bereiche, „Prompt kopieren“ landet in der Zwischenablage, „Fotos speichern“ und `Airportbuilder.mcpb` liegen als Datei vor.
- [ ] **Step 4: Update vom echten 0.13.0.** Paket `v0.13.0` vom GitHub-Release laden, `tests/data/stand_0_13_0/` als Einstellungen einsetzen (Projekt, eine importierte und eine nur erzeugte Änderung, Bibliothek, Backup-Ordner; einmal mit dem Tag `v0.13.0` erzeugt). Wie im Betrieb mit `--finish-update` aktualisieren. Erwartet: 0.14.0 antwortet auf 28407, Einstellungen, Projekt, Änderungen und Bibliothek sind da, und die unter 0.13.0 importierte Änderung lässt sich restlos zurücknehmen. Eine Kopie mit niedrigerer Versionsnummer reicht nicht, weil sie die neuen Datenformate schon kennt.
- [ ] **Step 5: Gegenproben auf dem Arbeitszweig** über `workflow_dispatch`:

| Gegenprobe | Erwartet |
|---|---|
| Ein Test absichtlich rot | rot, kein Bau |
| Ein Knopf ohne Test hinzugefügt | `gate` rot und nennt ihn |
| Windows-Job von Hand abgebrochen | `publish` läuft nicht |
| Alles zurückgenommen | grün, kein Release, weil nicht `main` |

- [ ] **Step 6:** `tests/live/` fragt jeden Dienst einmal mit einer kleinen Anfrage und vergleicht Felder und Typen mit der Nachbildung. `live.yml` läuft wöchentlich und vor einer Veröffentlichung von Hand. Eine Absage wegen zu vieler Anfragen (429) ist ein Hinweis, eine veränderte Antwort ist rot. Es hält kein Release auf. Google, Bing und Esri kommen darin nicht vor.
- [ ] **Step 7:** `docs/Testliste-X-Plane.md`: höchstens zehn Punkte in der Form „Aktion → erwartetes Ergebnis“, die nur Robin prüfen kann, darunter Kachel und Nähte in X-Plane, Leuchtturm, Schleuse, Verknüpfen unter Windows, echter SimBrief-Plan, Claude mit echtem Schlüssel und Claude Desktop.
- [ ] **Step 8:** Durchsicht des ganzen Zweigs, Screenshots nach `Vorschau-0.14.0/`, Robin um das OK bitten.
- [ ] **Step 9:** Nach dem OK Version 0.14.0, Push auf `main`, beide Pakete prüfen und ablegen.

## Grenzen des Tests

- X-Plane selbst läuft in keiner Testumgebung. Ob Orthos und Modelle im Sim gut aussehen, zeigt nur Robins Testliste.
- Die Internetdienste sind nachgebildet. Ändert sich ein echter Dienst, meldet das erst der wöchentliche Abgleich, also bis zu sieben Tage später.
- Echtes Claude über API-Schlüssel und Claude Desktop laufen in keinem automatischen Test, nur der Prompt-Weg wird einmal von Hand geprüft.
- „Bedient“ heißt nicht „richtig geprüft“. Die absichtlichen Fehler zeigen das nur an den ausgewählten Stellen.
- Das Ledger findet unbediente Elemente. Fehlende Funktionen findet nur die Wunschliste, deshalb kommt jeder neue Wunsch zuerst dort hinein.
