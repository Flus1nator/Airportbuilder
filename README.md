# Airportbuilder

Erzeugt Custom-Scenery-Airports für **X-Plane 12** aus Daten, die schon in X-Plane stecken, plus freien OpenStreetMap-Gebäudedaten.

## Was die App macht

1. **Layout:** Runways, Taxiways, Parkpositionen, Beleuchtung und Schilder werden für den gewünschten ICAO-Code aus der `apt.dat` deiner Installation gelesen (`Global Scenery/Global Airports`).
2. **Gebäude:** Grundrisse kommen aus OpenStreetMap (Overpass API). Die Höhe stammt aus den OSM-Tags `height` bzw. `building:levels`, sonst aus einer Schätzung nach Gebäudetyp und Grundfläche.
3. **Darstellung:** Jedes Gebäude wird mit einer passenden **Laminar-Library-Facade** gebaut (Terminal, Hangar, Industrie, Büro …). Die App liest dafür die `library.txt`-Dateien unter `Resources/default scenery` und nutzt nur, was X-Plane mitbringt.
4. **Ausgabe:** Ordner `Custom Scenery/Airportbuilder_<ICAO>` mit `apt.dat`, DSF-Overlay (Gebäude und Ausschlusszonen für Autogen/Bäume) und einem Bericht `airportbuilder_report.json`. Das Paket lässt sich in WorldEditor (WED) öffnen und weiter bearbeiten.

> Hinweis: Ein eigenes Airport-Paket ersetzt den Standard-Airport mit derselben ID, inklusive dessen Gateway-3D-Gebäuden. Die App ist daher vor allem für Airports gedacht, die in X-Plane noch keine oder wenig 3D-Gebäude haben.

## Voraussetzungen

- Windows mit **Python 3.10+** ([python.org](https://www.python.org/downloads/), beim Installieren „Add to PATH“ anhaken). Es werden keine weiteren Pakete benötigt.
- **DSFTool** von Laminar (kostenlos, Teil der [XPTools](https://developer.x-plane.com/tools/xptools/)). `DSFTool.exe` einfach in den Ordner `tools` dieser App legen oder in der Oberfläche auswählen. Ohne DSFTool entsteht nur das Layout, die Gebäude liegen dann als Text in `dsf_text`.
- Internetverbindung für die OSM-Abfrage (Ergebnisse werden 30 Tage zwischengespeichert).

## Starten

- Doppelklick auf `Start.bat` öffnet die Oberfläche.
- Oder auf der Kommandozeile:

```
python -m airportbuilder EDDK --xplane "D:\X-Plane 12"
python -m airportbuilder --help
```

Danach X-Plane starten. Der neue Ordner steht in `Custom Scenery` und wird automatisch vor `Global Airports` geladen.

## Facade-Zuordnung anpassen

Mit `--mapping eigene.json` lassen sich Facades je Kategorie festlegen, z. B.:

```json
{
  "hangar": ["lib/airport/…/hangar_xyz.fac"],
  "terminal": "lib/airport/Modern_Airports/Terminal_kit/term_building_Levels_01.fac"
}
```

Kategorien: `terminal`, `hangar`, `industrial`, `commercial`, `residential`, `small`, `tower`, `generic`.

## Datenquellen und Lizenzen

- Airport-Layout: X-Plane Global Airports (Laminar Research / X-Plane Scenery Gateway), wird nur lokal aus deiner Installation kopiert.
- Gebäude: © OpenStreetMap-Mitwirkende, [ODbL 1.0](https://www.openstreetmap.org/copyright). Beim Weitergeben eines Pakets bitte die Quellenangabe beibehalten.
- Google-Maps-Luftbilder werden bewusst **nicht** verwendet: Die Google-Nutzungsbedingungen verbieten das automatische Auslesen und Ableiten von Daten.

## Entwicklung

```
python -m pytest tests
```

Ein Windows-Programm (`.exe`) lässt sich mit `build_exe.bat` (PyInstaller) erzeugen.

## Geplante Ausbaustufen

- Kartenvorschau mit Luftbild (Esri/Bing) zum Kontrollieren und Nachjustieren von Höhen und Facades
- Bessere Höhenschätzung (z. B. aus Schattenlängen in Luftbildern)
- Objekte wie Tower, Jetways und Bodenfahrzeuge aus der Laminar-Library
- Optional: Airport-Layout direkt vom X-Plane Scenery Gateway laden
