# Airportbuilder: Arbeitsregeln

Desktop-Programm (Windows und Linux), das Szenerien für X-Plane 12 erzeugt: Flughäfen, Orthos, Landmarken und Routen.
Ziel der nächsten Version, Reihenfolge und Zuständigkeit stehen in [docs/ROADMAP.md](docs/ROADMAP.md). Vor jeder Arbeit dort nachsehen.

## Wo was steht

| Ort | Inhalt |
|---|---|
| `docs/ROADMAP.md` | Ziel der nächsten Version, Freigabekriterien, danach Geplantes, offene Prüfungen |
| `docs/superpowers/plans/` | Ein Umsetzungsplan je Version, `JJJJ-MM-TT-airportbuilder-<Version>.md` |
| `releases/<Version>.md` | Versionshinweise, zugleich Text des GitHub-Release |
| `README.md` | Anleitung für Nutzer, wird mit dem Programm ausgeliefert |

Fast jede Datei in `airportbuilder/` und `airportbuilder/web/` beginnt mit einem Satz zu ihrer Aufgabe.

| Bereich | Python | Oberfläche (`web/`) |
|---|---|---|
| Rahmen | `app`, `server`, `settings`, `update`, `net`, `tools`, `workstate`, `work`, `savefile` | `app.js`, `nav.js`, `legend.js`, `overlay.js`, `workstate.js` |
| Flughafen | `builder`, `base`, `layout`, `project`, `facades`, `library*`, `custompack` | `airports.js`, `library.js`, `replace.js`, `drafts.js` |
| Rollfeld und Bäume | `airfield`, `airfield_api`, `layout`, `trees`, `forests` | `airfield3d.js`, `field.js`, `trees.js`, `viewer.js` |
| Import | `msfs`, `fsx`, `imports`, `objmap`, `objscale`, `xpimport` | `xpimport.js` |
| Baukasten und Fotos | `photo*`, `auto*`, `vision`, `refine`, `claude_*` | `fotobau.js`, `kit3d.js`, `view3d.js`, `autobau.js`, `photos.js`, `claude.js` |
| Orthos | `ortho_*`, `ortho4xp_import`, `provider_file`, `region` | `orthotiles.js`, `region.js` |
| Mit Claude | `claude_tasks`, `claude_airport`, `claude_landmarks`, `claude_routes`, `claude_bridges`, `dsf_heights` | `claude_task.js`, `claude_airport.js`, `claude_map.js` |
| Landmarken | `landmark*`, `landmesh` | `landmarks.js`, `lmgroups.js`, `landmarks3d.js` |
| Route | `route*`, `navdata` | `route.js`, `route3d.js` |
| Tools | `pack_items`, `pack_edit`, `pack_groups`, `pack_check`, `pack_collect`, `packtools_api` | `packtools.js`, `packs3d.js` |
| Änderungen | `changes*`, `links`, `scenery_ini` | `changes.js` |

## Ablauf einer Version

1. Neue Wünsche und Fehler kommen in die Roadmap, nicht direkt in den Code.
2. Für die Version gibt es genau einen Plan. Ein Arbeitszweig setzt ihn um.
3. Änderungen an der Oberfläche beginnen mit einem Mockup und dessen Freigabe.
4. Jede Aufgabe beginnt mit einem Test, der vorher rot ist. Jeder behobene Fehler bekommt einen Test.
5. Freigabekriterien der Roadmap prüfen, Screenshots zeigen, auf die Freigabe warten.
6. Version in `airportbuilder/__init__.py` und `pyproject.toml` erhöhen, `releases/<Version>.md` schreiben, auf `main` bringen.

**Achtung:** Jeder Push auf `main` mit neuer Versionsnummer veröffentlicht sofort ein Release, das installierte Programme als Update anbieten.

## Feste Regeln

- Oberfläche, Meldungen, Kommentare und Versionshinweise auf Deutsch.
- Immer erst erzeugen, dann importieren. Jede Änderung an X-Plane steht unter „Änderungen“ und lässt sich zurücknehmen. Originaldateien bleiben unverändert oder werden vorher gesichert.
- Das Repo ist öffentlich und muss es bleiben, weil das Selbst-Update die Releases liest. Nie hinein: API-Schlüssel, Adressen von Google, Bing oder Esri, fremde Fotos, daraus gebaute Modelle, persönliche Pfade.
- Neue Anfragen nach außen nur über `net.py`, mit `User-Agent: Airportbuilder/<Version>` ohne weitere Angaben.
- Landmarken liegen immer im selben Paket, jede Ortho-Kachel in einem eigenen Ordner nach Ortho4XP-Muster (`zOrtho4XP_+53+007`).

## Tests

```
python -m pip install -r requirements.txt pytest
python -m pytest -q tests
```

Die Tests laufen ohne Internet und ohne X-Plane und schreiben nie in echte Einstellungen. Der Release-Workflow führt sie auch unter Windows aus: Dateien als Bytes vergleichen, nicht als Text (Zeilenenden).
Neue Testdateien heißen nach dem Bereich (`test_ortho.py`), nicht nach der Version.
