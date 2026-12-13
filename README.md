# Airportbuilder

Erzeugt Custom-Scenery-Airports für **X-Plane 12** aus den Daten, die schon in X-Plane stecken, plus amtlichen bzw. freien Gebäudedaten. Mit Kartenansicht zum Prüfen und Bearbeiten.

## Funktionen

- **Airport-Layout aus X-Plane:** Runways, Rollflächen, Markierungslinien, Taxi-Routing mit Rollweg-Bezeichnungen, Schilder, Lichter und Parkpositionen werden aus der `apt.dat` deiner Installation gelesen und auf der Karte angezeigt.
- **Luftbilder:** Deine Ortho4XP-Kacheln (`Custom Scenery/zOrtho4XP_*` bzw. Einträge in `scenery_packs.ini`) liegen als Kartenhintergrund unter dem Layout.
- **Gebäudedaten:**
  - In NRW das amtliche **3D-Gebäudemodell LoD2** von Geobasis NRW: exakte Grundrisse, gemessene Höhe, Dachform und Nutzungsart (Datenlizenz Deutschland – Zero 2.0).
  - Sonst **OpenStreetMap**. OSM-Namen und -Typen (Hangar, Terminal, Tower) werden auch auf LoD2-Gebäude übertragen.
- **Gebäude-Editor:** Gebäude auswählen, Form ändern, verschieben, löschen oder neu einzeichnen. Typ (Hangar, Terminal, Büro, Zweckbau, Lager, Haus, Garage, Tower), Höhe und X-Plane-Facade sind wählbar, mit Texturvorschau aus der X-Plane-Library.
- **Beleuchtung:** Runway-Randbefeuerung, Mittellinie, Anflugbefeuerung, TDZ und REIL je Runway. PAPI, Windsack und Beacon lassen sich setzen und verschieben. „Beleuchtung vorschlagen“ ergänzt Fehlendes.
- **Ausgabe:** Ordner in `Custom Scenery` mit `apt.dat`, DSF-Overlay (Gebäude als Laminar-Facades, Tower als Library-Objekt, Ausschlusszonen für Autogen) und Bericht. Ein bereits umbenannter Ordner (z. B. `a_Airportbuilder_EDLB`) wird weiterverwendet.

> Ein eigenes Airport-Paket ersetzt den Standard-Airport mit derselben ID, inklusive dessen Gateway-3D-Gebäuden.

## Voraussetzungen

- Windows mit **Python 3.10+** ([python.org](https://www.python.org/downloads/), beim Installieren „Add to PATH“ anhaken).
- Beim ersten Start installiert `Start.bat` automatisch **pywebview** (eigenes Fenster über Edge WebView2) und **Pillow** (Luftbilder und Vorschauen). Ohne pywebview öffnet sich die Oberfläche im Standardbrowser.
- **DSFTool** von Laminar (kostenlos, Teil der [XPTools](https://developer.x-plane.com/tools/xptools/)). `DSFTool.exe` in den Ordner `tools` legen oder in den Einstellungen angeben.
- Internet für OSM und NRW-LoD2 (beides wird zwischengespeichert: `%LOCALAPPDATA%\Airportbuilder\cache`).

## Bedienung

1. `Start.bat` doppelklicken.
2. Beim ersten Mal unter **Einstellungen** den X-Plane-12-Ordner prüfen.
3. ICAO-Code eingeben und **Öffnen**. Gebäude werden automatisch geladen und als Projekt gespeichert (`%APPDATA%\Airportbuilder\projects`).
4. Gebäude, Beleuchtung und Rollwege prüfen und anpassen, dann **Szenerie bauen**.

Kommandozeile ohne Oberfläche:

```
python -m airportbuilder EDLB --xplane "D:\X-Plane 12"
python -m airportbuilder --help
```

## Facade-Zuordnung

- Hallen bekommen Satteldach-Hangars (`lib/airport/hangars/gabled`) mit der Spannweite, die der Grundrissbreite am nächsten kommt.
- Kleine Gebäude werden Garagen bzw. Schuppen passender Breite, Zweckbauten flache Betriebsgebäude.
- Satteldach-Hangars und Garagen sind in X-Plane *Linien-Facades* (`RING 0`): Sie werden als Linie aus zwei Punkten entlang der Längsachse gesetzt, ihre Breite und Höhe sind im Modell fest. Der Builder liest dafür die `.fac`-Dateien aus X-Plane aus. Passt ein Grundriss nicht (zu breit, L-förmig), nimmt er stattdessen eine Flachdach-Halle, die den Grundriss exakt übernimmt.
- Bei Facades mit Stockwerken wählt der Builder die, deren Höhe der gewünschten am nächsten kommt.
- Die Höhe in der DSF wird immer an die tatsächliche Modellhöhe der Facade angeglichen. Liegt sie darunter, zeigt X-Plane das Gebäude sonst teilweise oder gar nicht an.
- Schneller testen: X-Plane offen lassen, im Builder neu bauen und in X-Plane im Menü *Developer → Reload scenery* wählen. Das lädt nur die Szenerie neu, ohne Neustart.
- Die Kartenebene „So baut X-Plane (Vorschau)“ zeigt gestrichelt, welche Fläche X-Plane tatsächlich bebaut; im Gebäude-Editor steht dazu Breite und Höhe.
- Kleine Tower werden als Tower-Objekt platziert.
- Im Editor kann jedes Gebäude eine beliebige Facade aus der X-Plane-Library bekommen.

Mit `--mapping eigene.json` (Kommandozeile) lassen sich Facades je Kategorie festlegen:

```json
{ "hangar": ["lib/airport/hangars/gabled/uni_30m/white_1.fac"], "tower_object": ["lib/airport/European_Airports/towers/Germany_16m.obj"] }
```

## Szenerien aus anderen Simulatoren (Import)

Im Reiter **Import** lässt sich ein MSFS-2020/2024-Szeneriepaket übernehmen: den Paketordner aus `Community`
oder eine ZIP-Datei angeben und auf *Importieren* klicken.

- Eigene 3D-Modelle des Pakets (glTF in den BGL-Dateien) werden zu X-Plane-Objekten (OBJ8), DDS-Texturen zu PNG.
- Positionen, Ausrichtung und Maßstab werden aus den Platzierungen übernommen und in die DSF geschrieben.
- Objekte aus der MSFS-eigenen Bibliothek (Autos, Menschen, Standardgebäude) gibt es in X-Plane nicht; sie werden gezählt, aber ausgelassen.
- Importierte Gebäudemodelle ersetzen die automatisch erzeugten Gebäude an derselben Stelle (abschaltbar).
- Verschlüsselte Marketplace-Pakete lassen sich nicht lesen. Bitte nur Szenerien verwenden, die du nutzen darfst; die umgewandelten Dateien sind für den eigenen Gebrauch.

## Datenquellen und Lizenzen

- Airport-Layout: X-Plane Global Airports (Laminar Research / X-Plane Scenery Gateway), nur lokal gelesen.
- Gebäude NRW: © Geobasis NRW, [Datenlizenz Deutschland – Zero 2.0](https://www.govdata.de/dl-de/zero-2-0).
- Gebäude sonst: © OpenStreetMap-Mitwirkende, [ODbL 1.0](https://www.openstreetmap.org/copyright).
- Luftbilder: nur deine lokalen Ortho4XP-Kacheln, sie werden nicht weitergegeben. Online-Grundkarte: © OpenStreetMap.
- Google-Maps-Bilder werden bewusst nicht verwendet (Nutzungsbedingungen).
- Mitgeliefert: [Leaflet](https://leafletjs.com) (BSD-2), [Leaflet-Geoman](https://geoman.io) (MIT).

## Entwicklung

```
python -m pytest tests
```

`build_exe.bat` erzeugt mit PyInstaller eine `.exe`.
