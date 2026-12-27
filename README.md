<p align="center"><img src="airportbuilder/web/logo.png" width="128" alt="Airportbuilder-Logo"></p>

# Airportbuilder

Erzeugt Custom-Scenery-Airports für **X-Plane 12** aus den Daten, die schon in X-Plane stecken, plus amtlichen bzw. freien Gebäudedaten. Mit Kartenansicht zum Prüfen und Bearbeiten.

## Funktionen

- **Airport-Layout aus X-Plane:** Runways, Rollflächen, Markierungslinien, Taxi-Routing mit Rollweg-Bezeichnungen, Schilder, Lichter und Parkpositionen werden aus der `apt.dat` deiner Installation gelesen und auf der Karte angezeigt.
- **Luftbilder:** Deine Ortho4XP-Kacheln (`Custom Scenery/zOrtho4XP_*` bzw. Einträge in `scenery_packs.ini`) liegen als Kartenhintergrund unter dem Layout.
- **Gebäudedaten:**
  - In NRW das amtliche **3D-Gebäudemodell LoD2** von Geobasis NRW: exakte Grundrisse, gemessene Höhe, Dachform und Nutzungsart (Datenlizenz Deutschland – Zero 2.0).
  - Sonst **OpenStreetMap**. OSM-Namen und -Typen (Hangar, Terminal, Tower) werden auch auf LoD2-Gebäude übertragen.
- **Gebäude-Editor:** Gebäude auswählen, Form ändern, verschieben, löschen oder neu einzeichnen. Typ (Hangar, Terminal, Büro, Zweckbau, Lager, Haus, Garage, Tower), Höhe und X-Plane-Facade sind wählbar, mit Texturvorschau aus der X-Plane-Library.
- **Flughäfen auf der Karte:** Alle Flughäfen deiner X-Plane-Installation sind markiert. Ein Klick zeigt einen Steckbrief, von dort lässt sich der Airport direkt öffnen. Dazu gibt es eine Luftfahrtkarte als alternative Grundkarte.
- **Unterkategorien und Modellwahl:** Zu jedem Gebäudetyp gibt es Arten mit passenden Modellen, z. B. Garage, Kaserne, Tank oder Wasserturm und neun Arten von Towern.
- **Kopieren und eigene Bibliothek:** Gebäude kopieren, drehen und an jedem Airport wiederverwenden.
- **Gebäude aus Fotos:** Eigene Fotos auf Wände legen und Gebäude realitätsnah nachbauen, offline im Programm.
- **Austausch in 3D:** Gebäude in der 3D-Vorschau anklicken und durch ein Gebäude aus der Bibliothek ersetzen.
- **Route und Orthos:** Flugplan öffnen, fehlende Orthos entlang der Route ansehen, erzeugen und in X-Plane einbinden, auf Wunsch mit Overlays.
- **Textur-Editor:** Werbung, Flugzeuge und andere Störungen aus Gebäudetexturen entfernen, ohne die Originaldateien zu ändern.
- **Beleuchtung:** Runway-Randbefeuerung, Mittellinie, Anflugbefeuerung, TDZ und REIL je Runway. PAPI, Windsack und Beacon lassen sich setzen und verschieben. „Beleuchtung vorschlagen“ ergänzt Fehlendes.
- **Austausch einzelner Gebäude:** Der X-Plane-Standard bzw. ein vorhandenes Custom-Scenery-Paket wird geladen und in 3D gezeigt; je Gebäude entscheidest du, ob das Original bleibt oder das erzeugte Gebäude eingesetzt wird.
- **Update-Funktion:** Neue Versionen werden beim Start erkannt und auf Wunsch installiert.
- **Szenerie-Suche:** Beim Öffnen eines Airports sucht der Airportbuilder nach fertigen X-Plane-Szenerien (*Flughafen*, Schritt 1, *Fertige Szenerien im Netz*): X-Plane Scenery Gateway (kostenlos) sowie simMarket (Payware). Jeder Fund wird mit dem verglichen, was schon installiert ist (Standard-Airport, Pakete in Custom Scenery); nur echte Verbesserungen erscheinen, kostenlose zuerst. X-Plane.to, X-Plane.org, flightsim.to und Aerosoft lassen sich nicht automatisch abfragen und sind als Suchlinks dabei.
- **Ausgabe:** Ordner in `Custom Scenery` mit `apt.dat`, DSF-Overlay (Gebäude als Laminar-Facades, Tower als Library-Objekt, Ausschlusszonen für Autogen) und Bericht. Ein bereits umbenannter Ordner (z. B. `a_Airportbuilder_EDLB`) wird weiterverwendet.

> Ein eigenes Airport-Paket ersetzt den Standard-Airport mit derselben ID, inklusive dessen Gateway-3D-Gebäuden. Der Airportbuilder schreibt deshalb alle Standard-Gebäude und -Objekte, die du behältst, mit in das Paket.

## Download und Voraussetzungen

- Jede Version steht unter **Releases** auf GitHub als `Airportbuilder-<Version>-windows.zip` bereit. ZIP entpacken und `Airportbuilder.exe` starten. Python wird dafür nicht gebraucht.
- **Linux:** `Airportbuilder-<Version>-linux-x86_64.tar.gz` entpacken (`tar xzf …`) und `Airportbuilder/Airportbuilder` starten. Die Oberfläche öffnet sich im Standardbrowser; beendet wird über „Beenden“ oben rechts. Die Adresse bleibt immer gleich (Port 28407, änderbar unter *Einstellungen*, *Programm*). X-Plane wird über `~/.x-plane/x-plane_install_12.txt` bzw. den Steam-Ordner gefunden, sonst in den Einstellungen angeben.
- Windows 10/11 mit **Edge WebView2** (ist meist schon installiert). Fehlt es, öffnet sich die Oberfläche im Standardbrowser.
- **DSFTool** von Laminar (kostenlos, Teil der [XPTools](https://developer.x-plane.com/tools/xptools/)). Beim Start prüft der Airportbuilder, ob `DSFTool` und `DDSTool` im Ordner `tools` liegen. Fehlende kopiert er aus deinem X-Plane-Ordner, falls sie dort irgendwo liegen. X-Plane 12 selbst bringt sie nicht mit; findet er nichts, lädt *Von Laminar laden* sie direkt vom Hersteller. Ein eigener Pfad lässt sich weiterhin in den Einstellungen angeben.
- Internet für OSM und NRW-LoD2 (beides wird zwischengespeichert: `%LOCALAPPDATA%\Airportbuilder\cache`).

## Bedienung

1. `Airportbuilder.exe` doppelklicken.
2. Beim ersten Mal unter **Einstellungen** den X-Plane-12-Ordner prüfen.
3. Unter **Flughafen** den ICAO-Code eingeben und **Öffnen**. Gebäude werden automatisch geladen und als Projekt gespeichert (`%APPDATA%\Airportbuilder\projects`).
4. Gebäude, Rollwege und Beleuchtung prüfen und anpassen, dann unten **Erzeugen** und danach **Importieren**.

Oben stehen die Bereiche **Flughafen**, **Orthos**, **Landmarken**, **Route** und **Tools**, rechts **Bearbeitung beenden**, **Änderungen** und **Einstellungen**. Jeder Bereich hat nummerierte Schritte. Ein Klick auf den Namen klappt einen Schritt auf und zu, ein Klick auf die Nummer hakt ihn ab. Beim Wechsel des Bereichs bleibt alles offen: Der Flughafen ist nur ausgeblendet, Baukasten und 3D-Vorschau warten im Hintergrund, geschlossen wird er mit **Flughafen schließen**. **Speichern** rechts neben der Überschrift merkt sich den Zwischenstand des Bereichs, der Streifen darüber zeigt den Stand (nicht gespeichert, gespeichert aber nicht erzeugt, erzeugt aber noch nicht importiert, Import abgeschlossen). **Bearbeitung beenden** setzt alle Bereiche auf Anfang, **Letzten Stand öffnen** holt den gespeicherten zurück. X-Plane und *Änderungen* bleiben dabei, wie sie sind. Die Schritte unter *Flughafen*: 1 Flughafen wählen, 2 Gebäude, 3 Rollwege und Runways, 4 Beleuchtung, 5 Umgebung (Overlays und Orthos rund um den Airport), 6 Speichern und importieren. Geänderte Gebäude sind bis dahin nur gemerkt und gehen in Schritt 6 zusammen mit dem Flughafen in Bibliothek und X-Plane.

Kommandozeile ohne Oberfläche (aus dem Quellcode):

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

Unter *Flughafen*, Schritt 2 *Gebäude*, Ansicht **Szenerie importieren** lässt sich ein Szeneriepaket aus MSFS 2020/2024 oder FSX übernehmen: den Paketordner aus `Community`
(bei FSX den Ordner mit `scenery` und `texture`) oder eine ZIP-Datei angeben und auf *Importieren* klicken. Modelle aus FS2004 und FS2002 gehen nicht.

- Eigene 3D-Modelle des Pakets (glTF in den BGL-Dateien) werden zu X-Plane-Objekten (OBJ8). Positionen,
  Ausrichtung und Maßstab kommen aus den Platzierungen.
- **Texturen für X-Plane 12 aufbereiten** (Standard): Viele Pakete haben kleine, stark komprimierte Texturen
  (256–512 px, oft noch aus FSX-Zeiten). Der Builder rechnet sie auf bis zu 2048 px hoch (wie die XP12-Texturen),
  glättet die Kompressionsblöcke, schärft nach und erzeugt eine Normal-/Material-Map im XP12-Format
  (`NORMAL_METALNESS`, Glanz und Metallanteil aus dem MSFS-Material). Vorhandene Normal-Maps werden umgerechnet.
  Neue Details, die im Original fehlen, kann das nicht erfinden: wirkt ein Modell trotzdem zu grob, ersetze es
  durch ein Airportbuilder-Gebäude (siehe unten).
- **Importierte Modelle bearbeiten:** Auf der Karte oder in der Liste anklicken. Dann lässt sich das Modell
  *entfernen*, *verschieben*, *drehen* oder *durch ein Airportbuilder-Gebäude ersetzen*. Beim Ersetzen erscheint
  das erzeugte Gebäude (NRW/OSM) an dieser Stelle wieder; gibt es keines, wird aus dem Grundriss des Modells ein
  neues angelegt, das in der Ansicht *Auf der Karte* wie jedes andere anpassbar ist (Typ, Höhe, Facade).
- **MSFS-Bibliotheksobjekte zuordnen:** Autos, Anhänger, Segelflugzeuge usw. liegen nicht im Paket, sondern in
  MSFS selbst. In der Liste je Objekttyp ein X-Plane-Objekt wählen (z. B. `airside_operations/car_01.obj`), auf
  Wunsch mit „Varianten mischen“ (car_01, car_02 … abwechselnd) und Drehung. Die Zuordnung gilt für alle Importe
  (`%APPDATA%\Airportbuilder\msfs_library_map.json`). „Zeigen“ markiert alle Platzierungen des Typs auf der Karte.
- Ist MSFS installiert, liest *MSFS-Bibliothek lesen* die Modellnamen (z. B. „Car_Sedan“) und schlägt passende
  XP12-Objekte vor.
- **Veraltete X-Plane-Pfade:** Zuordnungen oder Facades, die X-Plane 12 nur noch als veraltet führt
  (`DEPRECATED` in der `library.txt`), werden beim Bauen auf ein aktuelles XP12-Objekt mit ähnlichem Namen umgestellt.
- Importierte Gebäudemodelle ersetzen die automatisch erzeugten Gebäude an derselben Stelle (abschaltbar).
- Verschlüsselte Marketplace-Pakete lassen sich nicht lesen. Bitte nur Szenerien verwenden, die du nutzen darfst;
  die umgewandelten Dateien sind für den eigenen Gebrauch.

## Flughäfen auf der Karte

- Die Markierungen kommen aus der `apt.dat` deiner Installation. Beim ersten Start wird sie einmal durchsucht. Große Flughäfen erscheinen zuerst, kleine beim Hineinzoomen. Die Farbe steht für die Klasse (Legende unten rechts auf der Karte), ein grüner Ring für installierte Custom Scenery.
- Der Steckbrief zeigt Kennung, Name, Nutzung (zivil, Militär oder beides), Runways, Parkplätze, Höhe, Tower-Frequenz, installierte Pakete und wo es Szenerien gibt.
- *Geeignet für* ist aus Runwaylänge, Belag und Parkpositionen in den X-Plane-Daten abgeleitet. Das ist keine amtliche Zulassung.
- **Luftfahrtkarte:** oben rechts auf der Karte umschalten. Die Karte von [open flightmaps](https://www.openflightmaps.org) deckt vor allem Europa ab und erscheint ab Zoomstufe 7. Für die weltweite Karte von [openAIP](https://www.openaip.net) trägst du in den Einstellungen einen kostenlosen Schlüssel ein. Beide sind nicht für die echte Navigation gedacht.

## X-Plane-Szenerie importieren

1. Airport öffnen, im Schritt *Gebäude* auf *Szenerie importieren*, Ordner oder ZIP einer Custom Scenery angeben und *Importieren*.
2. In der Liste auswählen, was übernommen werden soll. Eigene Modelle des Pakets sind schon angekreuzt.
3. *Übernehmen*. Die Modelle liegen mit Texturen in der Bibliothek und stehen an ihrer Stelle im Projekt. Gebäude der
   Karte an derselben Stelle werden weggelassen. Beim Bauen werden sie Teil deines Airport-Pakets.

Das Originalpaket bleibt unverändert. Liegt es noch in *Custom Scenery*, schalte es ab, sonst stehen die Gebäude doppelt.
Zäune, Linien, Wälder, Bodenflächen und Gelände werden nicht übernommen. Für eine Weitergabe brauchst du die Erlaubnis des Autors.

## Gebäude kopieren und eigene Bibliothek

- **Kopieren:** Gebäude auswählen, *Kopieren* oder Strg+C, dann mit einem Klick auf die Karte setzen (Strg+V für weitere Kopien). R dreht vor dem Setzen um 15°, Umschalt+Klick setzt mehrere. Das geht auch, nachdem ein anderer Airport geöffnet wurde.
- **Modell einsetzen:** Typ und Art wählen und auf die Karte klicken.
- **In Bibliothek speichern:** im Gebäude-Editor oder in der 3D-Vorschau, dort auch für Originale der Ausgangsszenerie und importierte Modelle. Die Ansicht *Bibliothek* im Schritt *Gebäude* zeigt alle Einträge mit Bild.
- Modelle aus der X-Plane-Library speichert die Bibliothek nur als Verweis. Modelle aus Paketen und Importen werden mit allen Texturen kopiert.
- Den Ordner der Bibliothek wählst du in den Einstellungen (Standard: `%APPDATA%\Airportbuilder\library`). Beim Wechsel lassen sich vorhandene Einträge mitnehmen.
- Beim Bauen landen verwendete eigene Modelle im Ordner `airportbuilder_library` des Pakets.

## Gebäude aus Fotos

Das Programm erzeugt aus Fotos selbst ein 3D-Gebäude mit Texturen. Das läuft auf deinem Rechner, die Fotos werden dabei
nicht hochgeladen. *Fotos im Web suchen* findet freie Bilder bei Wikimedia Commons, Openverse und Panoramax, mit eigenem
kostenlosem Schlüssel auch bei Mapillary und Geograph (*Einstellungen*, *Fotoquellen*). Übertragen werden nur Suchbegriff und Standort. Nach jedem Erzeugen erscheint die 3D-Vorschau mit einer Liste, was besser werden soll (Höhe,
Dachform, Fenster und Tore, Farben, Details, Umriss). *Erneut generieren* macht daraus den nächsten Vorschlag, frühere bleiben
anklickbar.

**Baukasten:** *Gebäude ändern* öffnet für neue und vorhandene Gebäude dasselbe Werkzeug. Körper lassen sich mit der Maus
verschieben, drehen, in der Höhe ziehen und an ihren Ecken verformen.

**Claude um Hilfe bitten:** Claude schlägt Änderungen am Modell vor, du setzt sie ein oder verwirfst sie. Unter
*Einstellungen*, *Claude* wählst du einen von drei Wegen:

- **Prompt kopieren** (Vorgabe, ohne Schlüssel): Wunsch eintippen, den fertigen Text ansehen und bei Bedarf ändern, kopieren, bei
  Claude einfügen und die Antwort zurück in den Baukasten kopieren. Das Programm sendet dabei nichts. *Fotos speichern* legt die
  Fotos des Gebäudes in einen Ordner, damit du sie bei Claude anhängen kannst.
- **Claude Desktop** (Windows und macOS): *Erweiterung speichern*, dann in Claude Desktop unter *Einstellungen*, *Erweiterungen*,
  *Erweiterte Einstellungen* auf *Erweiterung installieren* klicken und `Airportbuilder.mcpb` wählen. Ein Doppelklick reicht nicht.
  Danach schreibst du dort, was sich ändern soll, und der Vorschlag erscheint im Baukasten. Claude bekommt dabei Modell, Standort,
  Umriss, Fotos und ein Luftbild und kann sich seinen Vorschlag von allen Seiten ansehen. Nach einem Update des Airportbuilders die
  Erweiterung noch einmal speichern und installieren.
- **API-Schlüssel:** Chat direkt im Baukasten mit deinem eigenen Schlüssel von Anthropic. Er bleibt auf deinem Rechner, die Nutzung
  wird bei Anthropic nach Verbrauch abgerechnet. Nachricht, Modell, Standort und auf Wunsch die Fotos gehen dabei an Anthropic.

**Mit Claude:** Der Knopf oben in *Flughafen*, *Orthos*, *Landmarken* und *Route* gibt Claude einen ganzen Auftrag, zum Beispiel
„Erstelle alle Schleusen am Wesel-Datteln-Kanal als Landmarken“. Er nutzt denselben Weg wie der Baukasten. Die Ergebnisse
erscheinen einzeln als Liste mit 3D-Ansicht, *Übernehmen* setzt die angekreuzten ein, *Rückgängig* nimmt sie zurück. Erzeugt und
importiert wird danach wie gewohnt.

- *Flughafen:* Claude bekommt Pisten, Rollwege, Vorfelder, alle Gebäude mit Umriss und Höhe, Luftbilder und vorhandene Fotos und baut die Gebäude als Modelle. Was auf Piste oder Rollweg stünde, wird abgelehnt.
- *Landmarken:* Jede Lage wird mit der Karte verglichen. Steht dort kein Bauwerk, heißt es *Lage nicht bestätigt* und der Eintrag ist nicht angekreuzt.
- *Orthos* und *Route:* Claude schlägt Kacheln, Detailstufe und Quelle oder eine Strecke vor. Gestartet wird nichts.

1. Gebäude auf der Karte auswählen und *Aus Fotos bauen*, oder in der 3D-Vorschau anklicken und *Aus Fotos bauen*.
   Grundriss, Höhe und Standort kommen dann von der Karte. Ohne Karte geht es in der Ansicht *Bibliothek* mit
   *＋ Gebäude aus Fotos*, dort trägst du die ungefähren Maße ein.
2. Angebaute Gebäude ankreuzen, die auf den Fotos mit zu sehen sind und dazugehören, zum Beispiel ein Tower an der Halle.
3. Fotos hinzufügen und *Gebäude erzeugen*. Je nach Rechner und Anzahl der Fotos dauert das einige Minuten.
4. Ergebnis prüfen: Die roten Linien müssen auf dem Gebäude liegen. Falsch erkannte Fotos abwählen oder
   *Anderer Vorschlag* probieren, die Texturen entstehen dann in Sekunden neu.
5. *Speichern und Gebäude ersetzen*. Das Gebäude liegt in der eigenen Bibliothek und steht an seiner Stelle.

Am besten sind 3 bis 8 scharfe Fotos vom Boden aus, die das Gebäude möglichst ganz und mit etwas Himmel zeigen, aus
verschiedenen Richtungen. Was das Programm kann und was nicht:

- Es passt Höhen, Dachneigung und eine Tower-Kanzel an und findet den Standort jeder Kamera. Der Grundriss bleibt der von der Karte.
- Autos, Personen, Bäume und Zäune vor der Wand werden entfernt, soweit sie erkannt werden.
- Wände, die auf keinem Foto zu sehen sind, bekommen nur die passende Farbe.
- Luftbilder und Ausschnitte ohne Gebäudekanten werden meist nicht erkannt. Antennen und andere Kleinteile fehlen.

*Im Editor nachbearbeiten* oder *Lieber von Hand bauen* öffnet den Editor: Baukörper (Quader, Rundbau, Tower-Kanzel,
Umlauf mit Geländer, Zylinder, Mast), Fotoausschnitte mit vier Eckpunkten, Fenster, Tore, Türen, Schriften und Materialien.
Verwende für veröffentlichte Szenerien nur eigene Fotos oder solche mit Erlaubnis.

Die Bilderkennung nutzt ein kleines Netz des MIT CSAIL (ADE20K, BSD-Lizenz, siehe `airportbuilder/data`).

*Als ZIP* legt einen Eintrag in den Download-Ordner, *ZIP aufnehmen* holt ihn auf einem anderen Rechner in die Bibliothek.
Die ZIP-Datei enthält auch die Originalfotos, damit sich das Gebäude weiter bearbeiten lässt. In gebaute Szenerien kommen
die Originalfotos nicht.

## Route und Orthos

1. Bereich *Route*, Schritt 1 *Route planen*: Start und Ziel (ICAO) eingeben und *Planen*, die Route einzeichnen, einen Flugplan öffnen (.fms, .lnmpln, .gpx, .kml, .pln) oder den letzten Plan aus SimBrief laden.
2. Punkte auf der Karte ziehen oder anklicken und löschen, mit ＋ einfügen, per Rechtsklick einen der drei nächsten Flugplätze als Ziel wählen. *Optimieren* sucht bei IFR den Weg über Luftstraßen und ordnet bei VFR die Punkte.
3. *In das FMS von X-Plane laden* speichert die Route in `Output/FMS plans`, *Exportieren* fragt nach Ordner und Dateiname und schreibt .fms, .lnmpln, .pln, .fpl, .gpx oder .kml. Der Name besteht aus `APB_`, Start, Ziel und Tag (`APB_LEPALEIB20261226`), am selben Tag folgt `_2`.
4. In Schritt 2 *Qualität und Umfang* die Qualitätsstufe wählen und unten *Prüfen*. *Flugprofil optimiert* (Vorgabe bei IFR) senkt die Detailstufe mit steigender Flughöhe, *Sehr hoch* (ZL19), *Hoch*, *Mittel* und *Niedrig* gelten für die ganze Route. Danach steht bei jeder Stufe die Datenmenge, und in Schritt 3 *Ergebnis ansehen* lassen sich die neuen Luftbilder auf der Karte und in 3D ansehen, samt Landmarken.
5. *Erzeugen* schreibt die Pakete in den Arbeitsordner, erst *In X-Plane importieren* ändert den Simulator. *Erzeugen + importieren* macht beides nacheinander. Der Flugplan der Route kommt beim Importieren mit in das FMS von X-Plane.
6. Jede Kachel bekommt einen eigenen Ordner, benannt wie bei Ortho4XP (`zOrtho4XP_+53+007`). Liegt in Custom Scenery schon einer mit diesem Namen, hebt der Import ihn auf; beim Rückgängigmachen kommt er zurück.

- **Kachel wählen:** Im Reiter *Orthos* lässt sich jede Kachel auf der Karte anklicken, auch ohne vorhandene Orthos. *Prüfen* nennt Bildquelle und Datenmenge.
- **Vorhandene Kacheln:** grün = aktiv, orange = inaktiv oder im Backup, durchgezogen = vom Airportbuilder, gestrichelt = schon vorher da. Im Reiter *Orthos* lassen sie sich nach dem Anklicken schalten, in einer anderen Detailstufe neu erzeugen (unten *Prüfen*, *Erzeugen*, *Importieren*) und auf Landmarken prüfen.
- **Backup:** Beim Aktivieren aus dem Backup fragt das Programm, ob es die Orthos nur verknüpfen (sie bleiben auf der Backup-Platte) oder verschieben soll. Beim Deaktivieren einer verknüpften Kachel verschwinden nur Verknüpfung und Eintrag.
- **Bildquellen:** amtliche Luftbilder für Deutschland (alle Bundesländer), Spanien, Österreich, die Schweiz, die Niederlande, Frankreich, Flandern und Tschechien. In den Einstellungen lassen sie sich einzeln abschalten, eine lässt sich mit dem Stern bevorzugen. An Landesgrenzen ergänzen sie sich. In Schritt 2 ist die Quelle für die gewählten Kacheln wählbar: grün = fein, aktuell und schnell, orange = gröber, älter oder langsamer, rot = lückenhaft oder sehr langsam.
- **Weitere Anbieter:** Der Airportbuilder liefert nur freie Dienste mit. Andere lädt er beim ersten Start im Hintergrund aus dem Projekt [Ortho4XP](https://github.com/oscarpilote/Ortho4XP) auf GitHub und übernimmt später Änderungen dort (höchstens eine Abfrage am Tag, abschaltbar zusammen mit der Suche nach neuen Versionen). Unter *Einstellungen*, *Bildquellen für neue Orthos*, *Anbieter laden* geht es auch aus dem eigenen Ortho4XP-Ordner oder aus einer eigenen Datei, dann ersetzt GitHub sie nicht. Ohne Pfad lädt der Knopf von GitHub. Die Anbieter liegen in `Bildanbieter.json` neben den Einstellungen (Aufbau in `airportbuilder/provider_file.py`). Sie sind aus, bis man sie einschaltet, und füllen dann nur Lücken. Als bevorzugte Quelle liefern sie die ganze Kachel. Die Bedingungen des Anbieters gelten: Google, Bing und Esri untersagen das Speichern der Bilder und können den Abruf sperren. Nicht übernommen werden Anbieter, die fremde Schlüssel oder eine vorgetäuschte Herkunft brauchen.
- **Navigationsdaten:** aus deiner X-Plane-Installation (`Custom Data` vor `Resources/default data`). Nur für den Simulator, nicht für echte Flüge.
- **Detailstufe:** bei *Flugprofil optimiert* nach Höhe über Grund, 18 an Start und Ziel, 14 ab etwa FL100.
- **Landmarken:** bei *VFR* entlang der ganzen Route, bei *IFR* nur im Umkreis von 15 km um Start und Ziel.
- **Breite:** Abseits der Route sinkt die Stufe mit dem Abstand.
- **Gelände:** Netz, Höhen und Wasser stammen aus deiner X-Plane-Standardszenerie, nur die Texturen werden ersetzt. Die Pakete enthalten deshalb Daten von Laminar und dürfen nicht weitergegeben werden.
- **Overlays:** Straßen, Wälder und Autogen der Standardszenerie als `yAirportbuilder_Overlays`. Sie entstehen nur, wo Orthos liegen und kein anderes Overlay-Paket die Kachel abdeckt.
- **Gebiete:** Spanien, Österreich, Schweiz, Niederlande, Frankreich.

## Region untersuchen

Im Reiter *Orthos* prüft *Region untersuchen* alles im Kartenrahmen auf einmal und zeigt es auf der Karte und in der Liste:

- **Orthos:** aktive, inaktive und fehlende Kacheln mit Detailstufe
- **Airports:** eigene Szenerie, Standard mit oder ohne 3D-Gebäude (Hubschrauber- und Wasserplätze nur mit eigener Szenerie)
- **Landmarken:** vorhandene und fehlende

Kacheln und Landmarken lassen sich einzeln ankreuzen, in der Liste oder auf der Karte, und unten zusammen erzeugen. Sie stehen dann in einer gemeinsamen Änderung.

Darüber stehen Vorschläge, zum Beispiel Kacheln einschalten, fehlende Orthos erzeugen, Detailstufe erhöhen, Overlays ergänzen oder einen Airport ausbauen. Der Knopf am Vorschlag öffnet den passenden Schritt; in X-Plane ändert sich dabei noch nichts.

## Landmarken

Der Reiter *Landmarken* arbeitet ohne Flughafen. Untersucht wird, was im Rahmen auf der Karte liegt.

1. *Bereich untersuchen:* Karte so verschieben und zoomen, dass das Gebiet im Rahmen liegt, und wählen, unter *Gruppen filtern* wählen, wonach gesucht wird: Schleusen, Wahrzeichen, Sehenswürdigkeiten, Kirchen, Stadien, Industrie und Kraftwerke, Häfen, Heliports. *Szenerie importieren* nimmt statt dessen Objekte aus einem Paket für X-Plane, MSFS oder FSX auf. Quellen sind der eigene Katalog, OpenStreetMap und Wikidata. Zugleich wird geprüft, was die eingeschalteten Pakete dort schon enthalten. Mit *Bauwerk auf der Karte wählen* nimmst du ein einzelnes Gebäude dazu.
2. *Funde auswählen:* nach Gruppen sortiert ankreuzen und *Auswahl prüfen*.
3. *Prüfen, was sich bauen lässt:* zeigt je Fund die Bauteile, die in der Karte stehen, freie Fotos aus der Nähe und fertige Szenerien im Netz. Ausgewählte Fotos geben die Wandfarben vor. Dann *Ausgewählte erzeugen lokal* oder *Ausgewählte erzeugen Claude*.
4. *Ansehen und verbessern:* 3D-Vorschau, *Landmarke ändern* im Baukasten oder *Aus Fotos bauen*.
5. *Speichern und importieren:* das ganze Set zusammen in die Bibliothek (Kategorie *Landmarken*) und in X-Plane übernehmen, einzeln oder als Gruppe mit einem Eintrag und einem Marker. Eine Gruppe über 4 km Länge wird für die 3D-Vorschau aufgeteilt. DSFTool ist nötig.

- In X-Plane stehen alle Landmarken in einem Ordner (`b_Airportbuilder_Landmarken`). Neue kommen dort dazu, schon importierte werden aktualisiert.
- Schleusen, Stadien, Industrieanlagen und Häfen entstehen aus den Umrissen und Höhen in OpenStreetMap. Fehlende Höhen, zum Beispiel von Tortürmen, sind geschätzt. Wie genau ein Modell wird, hängt von den Kartendaten ab. Wasser liegt auf Geländehöhe, denn das Gelände selbst wird nicht verändert.
- Der Katalog liegt in `airportbuilder/data/landmarks.json`. Geschätzte Höhen sind gekennzeichnet und änderbar.

## Änderungen und Backup

Jede Erzeugung bekommt unter *Änderungen* (oben rechts) einen Eintrag, zum Beispiel „Region Mallorca_2026-12-25“, mit Gruppen für Airport, Orthos, Overlays, Landmarken und Flugplan. Angekreuzte Gruppen lassen sich importieren, *in das Backup verschieben* oder *endgültig löschen*. Aus dem Backup geht es ohne neues Erzeugen zurück in den Simulator. Backup-Verzeichnis und Schalter stehen in den Einstellungen.

**Archiv:** Markierte Änderungen lassen sich archivieren. Sie stehen dann unten nach Region, Typ oder Airport gruppiert und lassen sich von dort weiter rückgängig machen. Gibt es zum selben Ziel schon einen Archiveintrag, fragt das Programm, ob er überschrieben werden soll. Beim Überschreiben wird die ältere Fassung samt ihrem Backup gelöscht.

**Reihenfolge:** Nach jedem Import räumt das Programm die `scenery_packs.ini` selbst auf (Reihenfolge, doppelte und fehlende Einträge). Das steht als eigene Änderung in der Liste und lässt sich zurücknehmen.

## Tools

1. *Szenerie-Check:* prüft die `scenery_packs.ini` auf falsche Reihenfolge, doppelte, fehlende und neue Pakete und schlägt Korrekturen vor. Die vorige Fassung bleibt als `.bak` erhalten.
2. *Pakete ein- und ausschalten:* Haken und Reihenfolge der `scenery_packs.ini`. Weiter oben gewinnt.
3. *Pakete zusammenführen:* ein Landmarken-Paket (Ordner oder ZIP) in das eigene Set übernehmen oder mehrere zu einem neuen Paket verbinden. Die Quellen werden ausgeschaltet, nie gelöscht. Enthält eine Quelle auch Wälder, Bodenflächen oder Straßen, bleibt sie an und nur ihre übernommenen Objekte gehen aus. Flughäfen, Bibliotheken und Gelände bleiben eigene Pakete. *Eigene Overlays zusammenlegen* führt alle Ordner `yAirportbuilder_Overlays_2`, `_3` … in den einen Ordner `yAirportbuilder_Overlays` zusammen.
4. *Deepdive:* ein Paket öffnen (aus der Liste, als Ordner oder als ZIP) und nach Region, Gruppe und Landmarke ansehen, einzelne Objekte ausschalten, verschieben und prüfen, eigene Gruppen aufteilen oder eine neuere Fassung einspielen. Mit Strg oder Umschalt lassen sich mehrere Objekte zugleich auswählen, ein- und ausschalten oder in ein eigenes Paket extrahieren. Ausgeschaltetes und Verschobenes bleibt dabei erhalten.
   - *Mehrere Pakete …* und *Alles im Kartenausschnitt* öffnen Pakete gemeinsam. Sehr große Pakete zeigen nur den Kartenausschnitt.
   - *Ebenen* legt fest, wie die Liste gegliedert ist: Region, Bereich, Paket, Gruppe, Art.
   - *Prüfen* sucht nach den angekreuzten Prüfregeln, *Reparieren …* schlägt Schritte vor, *Vergleichen* zeigt doppelte und kollidierende Objekte nebeneinander in 3D.
   - *Gruppe bilden …* fasst eine Auswahl zusammen: nur im Deepdive, im Landmarken-Set oder in einem neuen Paket.
5. *Brücken mit Claude anpassen* (oben im Reiter): Karte auf höchstens etwa 10 × 10 km zoomen. Claude bekommt die Brücken aus OpenStreetMap mit ihrem Höhenprofil und nennt passende Geländehöhen. Geändert wird das Gelände deiner Ortho-Kachel, das Gelände von X-Plane selbst bleibt unverändert.

Jeder Schritt steht unter *Änderungen* und lässt sich zurücknehmen. Fremde Dateien sind danach wieder Byte für Byte wie vorher.

## Texturen bearbeiten

1. *Textur bearbeiten* im Gebäude-Editor, in der Bibliothek oder in der 3D-Vorschau. Aus der 3D-Vorschau öffnet sich die Textur genau an der angeklickten Stelle.
2. Störende Stelle mit Rechteck oder Lasso markieren und *Entfernen und Umgebung ergänzen* wählen. Passt das Ergebnis nicht, *Andere Variante* probieren. Außerdem möglich: mit Farbe füllen, ein eigenes Bild einsetzen oder mit dem Stempel nachbessern.
3. Speichern. Es entsteht ein eigenes Modell mit eigener Texturdatei in der Bibliothek, das Gebäude verwendet es sofort. Auf Wunsch gilt es für alle gleichen Gebäude des Airports.

Die Originaldateien werden nur gelesen. An geänderten Stellen werden auch Relief und Nachtlicht angepasst (abschaltbar), damit ein entferntes Schild nicht als Prägung oder Leuchtfleck sichtbar bleibt. Bearbeitete Fremdtexturen sind für den eigenen Gebrauch; vor einer Weitergabe die Lizenz des Originals prüfen.

## Vorhandene Gebäude austauschen

1. Airport öffnen. In Schritt 1 *Flughafen wählen* steht unter *Ausgangsszenerie*, was geladen wurde: ein aktives Custom-Scenery-Paket mit diesem Airport, sonst der X-Plane-Standard. *Keine, nur erzeugte Gebäude* ignoriert beides.
2. *In 3D vergleichen und austauschen* öffnen und ein Gebäude anklicken. *Alternative* setzt das erzeugte Gebäude ein, *Original* nimmt den Tausch zurück, *Entfernen* lässt den Platz leer. *Im Editor bearbeiten* öffnet das erzeugte Gebäude mit Typ, Höhe und Facade.
3. Unten *Erzeugen*, danach *Importieren*.

- Gibt es zu einem Original kein amtliches oder OSM-Gebäude, entsteht die Alternative aus dem Grundriss des Originals.
- Teile wie Tore und Dachaufbauten verschwinden mit ihrem Gebäude.
- **Custom Scenery:** Das vorhandene Paket wird direkt geändert (nur die DSF mit den Platzierungen, Modelle und apt.dat bleiben unberührt). Die Originaldatei liegt in `airportbuilder_backup` im Paket; *Paket zurücksetzen* stellt sie wieder her. Ein eigenes `Airportbuilder_<ICAO>`-Paket wird dabei abgeschaltet, damit nichts doppelt steht. DSFTool ist dafür nötig.
- Stecken in einem Paket mehrere Gebäude in einem einzigen Modell, lassen sie sich nur gemeinsam austauschen.

## Updates

Beim Start fragt der Airportbuilder auf GitHub nach der neuesten Version. *Jetzt aktualisieren* lädt sie, vergleicht die Prüfsumme, tauscht die Programmdateien aus und startet neu; `tools` (DSFTool), Projekte und Einstellungen bleiben. Beim Start aus dem Quellcode oder ohne Schreibrechte im Programmordner führt der Knopf zur Release-Seite. In den Einstellungen abschaltbar.

## 3D-Vorschau

Gebäude anklicken und *Aus Bibliothek ersetzen …* wählen: Zur Auswahl stehen die eigene Bibliothek und alle X-Plane-Modelle
mit Vorschaubild. Das neue Gebäude übernimmt Lage und Ausrichtung und lässt sich dort drehen und schieben. *Original
zurückholen* und *Rückgängig* machen den Tausch rückgängig. Das geht mit erzeugten Gebäuden, der Ausgangsszenerie und Importen.

*3D-Vorschau* unten im Bereich *Flughafen* zeigt das Projekt so, wie X-Plane es bauen würde, ohne X-Plane zu starten:

- Erzeugte Gebäude mit der echten Geometrie und Textur der gewählten X-Plane-Facade (Länge, Breite, Höhe wie im Sim).
- Tower, zugeordnete Bibliotheksobjekte und importierte Modelle als OBJ mit ihren Texturen.
- Darunter deine Ortho4XP-Luftbilder.
- Linke Maustaste dreht, rechte verschiebt, Mausrad zoomt. Ein Klick wählt ein Gebäude aus, *Im Editor öffnen*
  springt zur Bearbeitung. „In 3D zeigen“ im Editor fliegt direkt hin.
- Markierungslinien, Lichter, Schilder, PAPI, Windsack und Leuchtfeuer aus der `apt.dat`. Anklicken öffnet ein Feld zum Ändern, Verschieben und Entfernen.
- Bäume aus deinen Szenerien bis zum eingestellten *Umkreis* (1 bis 8 km), in den Anflugschneisen bis 3 km vor der Schwelle. Rot sind Bäume, die in eine Anflugfläche nach ICAO Annex 14 ragen. Gerechnet wird mit ebenem Gelände, wo genau ein Baum steht, entscheidet X-Plane.
- Nicht dargestellt: Bodenflächen der Ausgangsszenerie, Leuchtwirkung bei Nacht, Zusatzobjekte an Facades (Türgriffe, Lüfter), Gelände-Höhen.

## Linien, Schilder und Bäume

- **Neu setzen:** *Flughafen*, Schritt 3 *Rollwege und Runways*: *Schild* mit Vorlagen (Standort, Richtung, CAT I bis III …) und *Linie zeichnen*. Darunter steht alles Geänderte, Entfernte und Neue und lässt sich einzeln zurücknehmen.
- **Übernehmen:** *Aus anderer Szenerie übernehmen* holt Linien, Schilder oder Lichter aus einer installierten Szenerie desselben Flughafens. Sie selbst bleibt unverändert, *Zurück zum Original* verwirft das Übernommene.
- **Baumflächen:** Schritt 5 *Umgebung*, *Baumfläche zeichnen*. Eine Fläche ersetzt die Bäume, die X-Plane dort sonst selbst setzt: Laub-, Nadel- oder Mischwald, Büsche, eine Waldart aus der Bibliothek oder kein Bewuchs, mit Dichte und größter Baumhöhe. Das Programm nennt die Höhe, die unter der Anflugfläche noch möglich ist.
- **Anflug frei halten:** *Bäume in den Anflugschneisen automatisch kürzen* ersetzt zu hohe Bäume durch niedrigere, wo nötig bleibt es frei.
- Gekürzte Bäume wechseln ihr Aussehen nicht mit der Jahreszeit. Wird direkt in ein vorhandenes Custom-Scenery-Paket gebaut, kommen Bäume, Linien, Schilder und Lichter dort hinein. Die bisherige `apt.dat` wird vorher gesichert.

## Datenquellen und Lizenzen

- Airport-Layout: X-Plane Global Airports (Laminar Research / X-Plane Scenery Gateway), nur lokal gelesen.
- Gebäude NRW: © Geobasis NRW, [Datenlizenz Deutschland – Zero 2.0](https://www.govdata.de/dl-de/zero-2-0).
- Gebäude sonst: © OpenStreetMap-Mitwirkende, [ODbL 1.0](https://www.openstreetmap.org/copyright).
- Luftbilder: nur deine lokalen Ortho4XP-Kacheln, sie werden nicht weitergegeben. Online-Grundkarte: © OpenStreetMap.
- Luftfahrtkarten: © open flightmaps, © openAIP (CC BY-NC 4.0).
- Google-Maps-Bilder sind nicht eingebaut (Nutzungsbedingungen).
- Mitgeliefert: [Leaflet](https://leafletjs.com) (BSD-2), [Leaflet-Geoman](https://geoman.io) (MIT), [three.js](https://threejs.org) (MIT), [Liberation Sans](https://github.com/liberationfonts/liberation-fonts) (SIL OFL 1.1).
- **Luftbilder für neue Orthos:** PNOA CC-BY 4.0 scne.es (Spanien), basemap.at (CC BY 4.0), © swisstopo, Beeldmateriaal.nl/PDOK (CC BY 4.0), © IGN BD ORTHO (Licence Ouverte 2.0), Digitaal Vlaanderen, ČÚZK (CC BY 4.0) und die Landesvermessungen der deutschen Bundesländer (Nachweise je Land in `airportbuilder/ortho_sources.py`).

## Entwicklung

Ziel der nächsten Version und offene Prüfungen: [Roadmap](https://github.com/Flus1nator/Airportbuilder/blob/main/docs/ROADMAP.md). Arbeitsregeln und Aufbau des Codes: [CLAUDE.md](https://github.com/Flus1nator/Airportbuilder/blob/main/CLAUDE.md).

```
python -m pytest tests
```

Aus dem Quellcode starten: `Start.bat` (installiert pywebview, Pillow und certifi beim ersten Mal, braucht Python 3.10+).

`build_exe.bat` baut lokal `dist\Airportbuilder\Airportbuilder.exe`.

**Releases:** Bei jedem Push auf `main` baut GitHub Actions (`.github/workflows/release.yml`) die Windows-exe und das Linux-Programm und veröffentlicht `Airportbuilder-<Version>-windows.zip` und `Airportbuilder-<Version>-linux-x86_64.tar.gz` als Release `v<Version>`. Fehlt einem bestehenden Release eine der beiden Dateien, wird sie ergänzt. Die Version steht in `airportbuilder/__init__.py`, die Release-Notizen in `releases/<Version>.md`.
