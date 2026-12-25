# Airportbuilder 0.14.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Region, Kachel und Landmarken einzeln auswählbar machen, den Port festhalten, Neustart, Liste leeren und drei Wege zu Claude ergänzen, und jede Version vor der Veröffentlichung vollständig über die echte Oberfläche testen.

**Architecture:** Zuerst entsteht eine Testumgebung, die das Programm mit nachgebildetem X-Plane-Ordner und nachgebildetem Netz in einem echten Browser bedient. Sie führt Buch über jedes Bedienelement und jeden Server-Aufruf. Danach kommt jeder Wunsch mit einem Test, der vorher rot ist. Der Release-Workflow veröffentlicht nur, wenn der vollständige Lauf unter Windows und Linux grün ist.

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

## Review Focus

1. **Port belegt durch ein fremdes Programm:** Der Airportbuilder startet trotzdem, nimmt für diesen Start den nächsten freien Port und sagt das. Test in Aufgabe 2.
2. **Airportbuilder läuft schon und wird noch einmal gestartet:** Die laufende Ausgabe kommt nach vorn, es entsteht keine zweite. Unter Windows dürfen nicht zwei Programme denselben Port teilen. Test in Aufgabe 2.
3. **Region untersucht, danach im Reiter „Landmarken“ einen anderen Bereich untersucht, dann zurück und erzeugen:** Die angekreuzten Landmarken der Region werden trotzdem gebaut. Test in Aufgabe 5.
4. **Kachel ohne Gelände oder ohne Luftbilder angeklickt (offenes Meer, fremdes Land):** Die Karte sagt sofort warum, statt erst nach dem Prüfen. Test in Aufgabe 4.
5. **Neustart während Orthos erzeugt werden oder mit ungespeichertem Flughafen:** Rückfrage vor dem Neustart, nichts geht still verloren. Test in Aufgabe 3.

## File Structure

| Datei | Zuständig für |
|---|---|
| Create `tests/e2e/conftest.py` | Fixtures: Programm im Testordner, Browser, Fehlerwächter |
| Create `tests/e2e/fakenet.py` | Nachgebildete Antworten für jeden Internetdienst |
| Create `tests/e2e/ledger.py` | Buch über gesehene und bediente Elemente und Server-Aufrufe |
| Create `tests/e2e/wishes.py` | Robins Wünsche mit dem Test, der sie nachweist |
| Create `tests/e2e/test_<bereich>.py` | Abläufe je Bereich |
| Create `airportbuilder/instance.py` | Fester Port, dauerhafter Schlüssel, laufende Ausgabe erkennen, Neustart |
| Create `airportbuilder/web/tilegrid.js` | Kachelgitter und Klick auf eine beliebige Kachel |
| Modify `airportbuilder/web/region.js` | Ergebnis der Region mit Checkboxen |
| Create `airportbuilder/claude_prompt.py` | Prompt zum Kopieren und Antwort einlesen |
| Create `airportbuilder/claude_desktop.py`, `airportbuilder/data/claude_desktop/` | Erweiterung für Claude Desktop |
| Modify `.github/workflows/release.yml`, `tests/check_program.py` | Sperre vor der Veröffentlichung |

## Reihenfolge und Modelle

0 → 1 → 1b → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9. Aufgabe 6 ist unabhängig und kann neben 4 laufen, sonst teilen sich die Aufgaben Dateien.

| Aufgabe | Umsetzung | Durchsicht |
|---|---|---|
| 0, 1, 2, 5, 9 | Opus 5.6 | Sonnet 5.6 |
| 1b, 3, 4, 6, 7, 8 | Sonnet 5.6 | Opus 5.6 |
| Testläufe, Screenshots | Haiku 5.5 | Opus 5.6 |

---

### Task 0: Mockup und Robins OK

**Files:** keine im Repo. Mockup als Artifact, Bilder nach `Vorschau-0.14.0/` im Projektordner.

- [ ] **Step 1:** Klickbares Mockup mit fünf Ansichten: Kachelgitter mit gewählter leerer Kachel, Region-Ergebnis mit Checkboxen, Leiste „1 Kachel, 3 Landmarken ausgewählt“, Knopf „Neu starten“ links neben „Änderungen“, Auswahl der drei Claude-Wege mit je einem Fenster.
- [ ] **Step 2:** Robin zeigen. Die Aufgaben 3 bis 7 beginnen erst nach dem OK, 1, 1b und 2 sind davon unabhängig.

---

### Task 1: Testumgebung für die echte Oberfläche

**Files:**
- Create: `tests/e2e/__init__.py`, `tests/e2e/conftest.py`, `tests/e2e/fakenet.py`, `tests/e2e/ledger.py`, `tests/e2e/test_smoke.py`, `requirements-test.txt`

**Interfaces:**
- Consumes: `tests.dsf_fixture.make_xplane(tmp_path)`, `fake_dsftool(monkeypatch)`, `server.start_server(port)`
- Produces:
  - `fakenet.FakeNet.install(monkeypatch) -> FakeNet`, Attribut `calls: list[str]`; `open(url)`, `hold_imagery()`; unbekannte Adresse wirft `AssertionError("Unerwarteter Abruf: <host>")`
  - Fixture `app -> App` mit `root: Path`, `state: AppState`, `url: str`, `net: FakeNet`, `packs() -> list[str]` (vom Airportbuilder angelegte Ordner in Custom Scenery), `ini() -> list[str]`, `changes() -> list[dict]`, `library() -> list[str]`
  - Fixture `ui -> Ui` mit `page`, `area(name)`, `step(name)`, `click(selector)`, `answer(button_text)` (Dialog von `ask()`), `idle()`, `text(selector) -> str`, `expect_error(pattern)`, `check_errors()`, `dialog() -> str`, `dialog_buttons() -> list[str]`, `pick(selector, value)`, `check(selector)`, `resize(w, h)`, `buttons_outside_view() -> list[str]`, `job_done()` (wartet auf das Ende eines Auftrags), `click_map(lat, lon)` (verschiebt die Karte, falls nötig, und klickt), `show_tile(id)` (Rahmen auf die Kachel), `selected_tiles() -> list[str]` (aus `OT.sel`)
  - Helfer eines Bereichs kommen mit der Aufgabe, die sie braucht, in dieselbe Klasse: `open_airport(icao)`, `move_first_building()`, `start_ortho_build()` (3), `scan_region(id)` (1b), `make_landmarks(n)`, `edit_landmark(i)`, `commit_landmarks()` (6), `set_claude_way(way)`, `open_builder()`, `first_chat_line()` (7)
  - `ledger.Ledger` mit `seen: set[str]`, `used: set[str]`, `routes: set[str]`, `missing(exempt: dict[str, str]) -> set[str]`

Entscheidungen: Der Server läuft im Testprozess, damit die Nachbildungen greifen. `FakeNet` ersetzt `urlopen` in jedem Modul, das es importiert, und den eigenen Opener in `photo_search`. Kartenkacheln beantwortet `page.route` mit einem grauen Bild. Der Testordner bekommt Gelände für `+39+002` und `+39+003` (Bildquelle Spanien, nachgebildet) und für `+30+003` (keine Bildquelle), dazu eine fremde Ortho-Kachel `+50+007`. `FakeNet.landmark_ids` nennt drei Landmarken in `+39+002`. `AB_CHROMIUM` gibt optional den Pfad des Browsers an. Schlüssel eines Elements im Ledger: `#id`, sonst `data-*`-Name oder Klasse, ohne Werte. Ein `MutationObserver` meldet jedes sichtbar gewordene Bedienelement, ein Klick- und Änderungs-Horcher jedes bediente.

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

def test_unknown_address_is_refused(app):
    with pytest.raises(AssertionError, match="Unerwarteter Abruf"):
        app.net.open("https://example.org/")

def test_ledger_reports_unused_controls(ui, ledger):
    ui.area("orthos")
    assert "#rg-scan" in ledger.missing({})
    assert "#rg-scan" not in ledger.missing({"#rg-scan": "Begründung"})
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e` → FAIL, `fixture 'ui' not found`
- [ ] **Step 3:** Fixtures und Klassen wie unter Interfaces umsetzen. `ui` prüft beim Abbau: keine `pageerror`, kein `console.error`, keine Antwort ≥ 400 ohne vorheriges `expect_error`, kein unerwarteter Browser-Dialog.
- [ ] **Step 4:** Gleicher Befehl → PASS, danach `python -m pytest -q tests --ignore tests/e2e` → 387 passed
- [ ] **Step 5:** Commit `Testumgebung: Oberfläche im Browser bedienen, Netz nachgebildet`

---

### Task 1b: Absturz bei „Region untersuchen“ und stille Fehler (F1, F2)

**Files:**
- Modify: `airportbuilder/web/landmarks.js` (`LM_STATE`, `lmRow`), `airportbuilder/web/app.js`
- Test: `tests/e2e/test_region.py`, `tests/e2e/test_smoke.py`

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
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_region.py tests/e2e/test_smoke.py` → FAIL, `undefined is not iterable`
- [ ] **Step 3:** `fehlt: ["ch-back", "fehlt"]` wieder aufnehmen, `lmRow` zeigt für `fehlt` weiter keine Plakette. `window`-Horcher für `error` und `unhandledrejection` schreiben über `logLine` ins Protokoll und klappen es auf.
- [ ] **Step 4:** Test → PASS
- [ ] **Step 5:** Commit `Region untersuchen: Absturz bei fehlenden Landmarken behoben, Fehler sichtbar`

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
def test_same_address_on_every_start(own_settings_folder):
    urls = []
    for _ in range(3):
        srv, st, url = start_server(instance.claim({})[0])
        urls.append(url); srv.shutdown(); srv.server_close()
    assert len(set(urls)) == 1 and urls[0].startswith("http://127.0.0.1:28407/?t=")

def test_foreign_program_on_the_port(busy_port):          # Review Focus 1
    assert instance.claim({}) == (28408, True)

def test_second_start_finds_the_running_one(started):     # Review Focus 2
    assert instance.running(28407)["app"] == "airportbuilder"
    with pytest.raises(OSError):
        start_server(28407)

def test_own_port_from_the_settings():
    assert instance.claim({"port": 30111}) == (30111, False)

def test_ping_tells_nothing_private(started):
    assert set(ping()) == {"app", "version", "boot"}
```

- [ ] **Step 2:** `python -m pytest -q tests/test_instance.py` → FAIL, `No module named 'airportbuilder.instance'`
- [ ] **Step 3:** Umsetzen. `run_app()`: läuft schon einer, dessen Adresse im Browser öffnen und mit Code 0 enden. Beim Ausweichport zeigt die Oberfläche: „Port 28407 ist von einem anderen Programm belegt. Für diesen Start gilt Port 28408.“
- [ ] **Step 4:** Test → PASS. In `tests/check_program.py`: fertiges Programm zweimal nacheinander starten, Adresse identisch; ein zweiter gleichzeitiger Start endet mit Code 0.
- [ ] **Step 5:** Commit `Fester Port 28407 und gleichbleibende Adresse`

---

### Task 3: Neustart-Knopf (W6)

**Files:**
- Modify: `airportbuilder/instance.py`, `airportbuilder/cli.py`, `airportbuilder/server.py`, `web/index.html`, `web/app.js`
- Test: `tests/test_instance.py`, `tests/e2e/test_settings.py`

**Interfaces:**
- Consumes: `update._spawn(cmd, cwd)`, `update.wait_for_exit(pid, timeout)`, `/api/ping`
- Produces: `instance.restart_command() -> list[str]` (fertiges Programm oder `python -m airportbuilder`, dazu `--after <pid>`); `POST /api/restart {force: bool} -> {"restart": true}` oder `{"busy": "Orthos werden gerade erzeugt."}`; Knopf `#btn-restart` „Neu starten“ links neben „Änderungen“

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
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_settings.py` → FAIL, `#btn-restart` fehlt
- [ ] **Step 3:** Umsetzen. Im Browser wartet die Seite auf ein neues `boot` in `/api/ping` und lädt sich dann selbst neu. Der neue Prozess öffnet mit `--after` keinen zweiten Tab. Im eigenen Fenster schließt sich das alte und öffnet sich das neue.
- [ ] **Step 4:** Test → PASS. `check_program.py`: `/api/restart` aufrufen, neue Prozess-Nummer, gleiche Adresse.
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
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_orthos.py` → FAIL, keine Kachel gewählt
- [ ] **Step 3:** Umsetzen; `loadTiles()` darf Kacheln ohne Paket nicht mehr aus `OT.sel` entfernen. Negative Breiten und Längen über `Math.floor`.
- [ ] **Step 4:** Test → PASS, dazu `tests/test_ortho.py tests/test_v112.py`
- [ ] **Step 5:** Commit `Orthos: jede Kachel auf der Karte wählbar`

---

### Task 5: Auswahl nach „Region untersuchen“ (W1, W3)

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
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_region.py` → FAIL, `.rg-tile` fehlt
- [ ] **Step 3:** Umsetzen. Schlägt eine Landmarke fehl, bleiben die Orthos erhalten und die Meldung nennt die Landmarke.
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
```

- [ ] **Step 2:** `python -m pytest -q tests/e2e/test_landmarks.py -k "clear or drafts or keep"` → FAIL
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
- **Prompt:** enthält Aufgabe, Maße und Achsen aus `SYSTEM`, das JSON-Schema aus `TOOL`, das aktuelle Gebäude und den Wunsch. Verlangt genau einen JSON-Block als Antwort. Knöpfe „Prompt kopieren“, „Fotos speichern“, „Antwort einfügen“.
- **Claude Desktop:** Erweiterung mit Servertyp `node` (bringt Claude Desktop mit), ohne weitere Pakete, zwei Werkzeuge `gebaeude_lesen` und `gebaeude_aendern`. Sie liest Port und Schlüssel aus `session.json`. Der Chat läuft in Claude Desktop, der Vorschlag erscheint im Baukasten. Anthropic nennt für solche Erweiterungen Windows und macOS; unter Linux steht das beim Weg dabei.
- **Alle Wege** enden in derselben Vorschlagskarte mit „Einsetzen“ und „Verwerfen“.

- [ ] **Step 1: Failing tests**

```python
def test_prompt_is_complete(hall):
    p = claude_prompt.make(hall, "Tor nach links")
    assert "Tor nach links" in p and '"bodies"' in p and '"remove"' in p

@pytest.mark.parametrize("wrap", ["{}", "Gerne!\n```json\n{}\n```\nViel Spaß", "```\n{}\n```"])
def test_answer_is_read_from_a_pasted_text(hall, wrap):
    new, _, summary = claude_prompt.read(hall, wrap.format(ANSWER))
    assert new["bodies"][0]["h"] == 12 and summary == "Halle höher"

@pytest.mark.parametrize("text", ["", "Das geht leider nicht.", '{"set": [', "[1, 2]"])
def test_unusable_answer_changes_nothing(hall, text):
    with pytest.raises(ValueError, match="kein Gebäudevorschlag"):
        claude_prompt.read(hall, text)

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

def test_only_one_way_at_a_time(ui):
    ui.set_claude_way("desktop")
    assert ui.page.locator('[name="claude-way"]:checked').count() == 1
```

Dazu ein Node-Test, der `index.js` über stdin/stdout anspricht (`initialize`, `tools/list`, `tools/call`) und die Meldung prüft, wenn der Airportbuilder nicht läuft: „Bitte den Airportbuilder starten und ein Gebäude im Baukasten öffnen.“

- [ ] **Step 2:** `python -m pytest -q tests/test_claude_ways.py tests/e2e/test_claude.py` → FAIL
- [ ] **Step 3:** Umsetzen
- [ ] **Step 4:** Test → PASS, dazu `tests/test_claude_api.py`
- [ ] **Step 5:** Commit `Claude um Hilfe bitten: Prompt, Claude Desktop oder API-Schlüssel`

---

### Task 8: Vollständiger Test aller Bereiche (W5)

**Files:**
- Create: `tests/e2e/test_airport.py`, `test_builder.py`, `test_route.py`, `test_changes.py`, `tests/e2e/wishes.py`, `tests/e2e/test_zz_complete.py`
- Modify: `test_orthos.py`, `test_landmarks.py`, `test_settings.py`

**Interfaces:**
- Consumes: `app`, `ui`, `ledger` aus Aufgabe 1
- Produces: `wishes.WISHES: list[tuple[str, str]]` (Wunsch, `datei::test`), `test_zz_complete.EXEMPT: dict[str, str]` (Element, Begründung)

Jeder Ablauf geht über die Oberfläche und prüft das Ergebnis auf der Festplatte oder in der Liste, nicht nur, dass ein Knopf reagiert.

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

```python
@pytest.mark.skipif(not os.environ.get("AB_E2E_FULL"), reason="nur im vollständigen Lauf")
def test_every_control_was_used(ledger):
    assert ledger.missing(EXEMPT) == set()

@pytest.mark.skipif(not os.environ.get("AB_E2E_FULL"), reason="nur im vollständigen Lauf")
def test_every_server_call_was_used(ledger):
    assert all_routes() - ledger.routes - set(EXEMPT) == set()

def test_every_wish_has_a_test():
    assert [t for _, t in WISHES if t not in collected_tests()] == []

def test_exemptions_are_explained():
    assert all(len(why) > 20 for why in EXEMPT.values())

@pytest.mark.parametrize("size", [(1500, 950), (1000, 650)])
def test_action_buttons_are_reachable(ui, size):
    ui.resize(*size)
    for area in AREAS:
        ui.area(area); assert ui.buttons_outside_view() == []
```

- [ ] **Step 2:** `AB_E2E_FULL=1 python -m pytest -q tests/e2e` → FAIL mit der Liste aller noch nie bedienten Elemente (heute 231 Schaltflächen in der Seite)
- [ ] **Step 3:** Abläufe der Tabelle schreiben, bis die Liste leer ist. In `EXEMPT` nur, was außerhalb des Programms endet (Ordnerdialog des Systems, externer Browser, echtes Update).
- [ ] **Step 4:** `WISHES` mit allen Wünschen seit 0.10.0 füllen, auch W1 bis W9.
- [ ] **Step 5:** Jeden gefundenen Fehler einzeln beheben: Test rot, Fehler behoben, Test grün, eigener Commit.
- [ ] **Step 6:** Schritt 2 wiederholen → PASS. Commit `Vollständiger Test aller Bereiche`

---

### Task 9: Sperre vor der Veröffentlichung, Release

**Files:**
- Modify: `.github/workflows/release.yml`, `tests/check_program.py`, `airportbuilder/__init__.py`, `pyproject.toml`, `README.md`
- Create: `releases/0.14.0.md`, `docs/Testliste-X-Plane.md`

- [ ] **Step 1:** In beiden Bau-Jobs vor dem Bauen: `pip install -r requirements-test.txt`, `python -m playwright install chromium` (Linux mit `--with-deps`), `AB_E2E_FULL=1 python -m pytest -q tests`. Ein Fehlschlag verhindert `publish`, die Bilder der gescheiterten Tests werden als Artifact abgelegt.
- [ ] **Step 2:** `check_program.py` bedient das fertige Programm (nicht den Quellcode): Start, jeder Bereich öffnet sich fehlerfrei, eine Kachel wählen, Neustart, gleiche Adresse. Dazu ein Update von einer Kopie mit niedrigerer Versionsnummer, danach gleiche Adresse.
- [ ] **Step 3:** Workflow auf dem Arbeitszweig mit einem absichtlich roten Test starten. Dafür `publish` auf `github.ref == 'refs/heads/main'` begrenzen. Erwartet: rot, kein Release. Test zurücknehmen, erneut starten. Erwartet: grün, kein Release.
- [ ] **Step 4:** `docs/Testliste-X-Plane.md`: höchstens zehn Punkte, die nur Robin prüfen kann, darunter Kachel und Nähte in X-Plane, Leuchtturm, Schleuse, Verknüpfen unter Windows, echter SimBrief-Plan, Claude mit echtem Schlüssel und Claude Desktop.
- [ ] **Step 5:** Durchsicht des ganzen Zweigs, Screenshots nach `Vorschau-0.14.0/`, Robin um das OK bitten.
- [ ] **Step 6:** Nach dem OK Version 0.14.0, Push auf `main`, beide Pakete prüfen und ablegen.

## Grenzen des Tests

- X-Plane selbst läuft in keiner Testumgebung. Ob Orthos und Modelle im Sim gut aussehen, zeigt nur Robins Testliste.
- Die Internetdienste sind nachgebildet. Fällt ein echter Dienst aus oder ändert er sich, merkt das der Test nicht.
- Das Ledger findet unbediente Elemente. Fehlende Funktionen findet nur die Wunschliste, deshalb kommt jeder neue Wunsch zuerst dort hinein.
