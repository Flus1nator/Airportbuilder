# Testliste für 0.16.0

Punkte, die kein automatischer Test prüfen kann, weil sie X-Plane, Windows oder ein eigenes Konto brauchen. Reihenfolge nach Wichtigkeit. Schon bestätigt (26.12.2026): Orthos als Kachel und über die Route, Landmarken in X-Plane, SimBrief. Alles lässt sich unter *Änderungen* zurücknehmen.

| Nr. | Aktion | Erwartetes Ergebnis |
|---|---|---|
| 1 | Aus 0.15.1 heraus das Update einspielen | 0.16.0 startet, Einstellungen, Änderungen und Bibliothek sind da |
| 2 | *Orthos*: Kachel ohne Orthos auf der Karte anklicken, prüfen, erzeugen, importieren, in X-Plane hinfliegen | Luftbild liegt richtig, keine sichtbaren Nähte zur Nachbarkachel, Straßen und Autogen nicht doppelt |
| 3 | Dieselbe Änderung löschen, X-Plane neu starten | Gelände sieht aus wie vorher |
| 4 | *Region untersuchen*, eine Kachel und einen Leuchtturm ankreuzen, erzeugen, importieren | Eine einzige Änderung mit beidem, der Leuchtturm steht in X-Plane am richtigen Platz |
| 5 | Schleuse Hünxe erzeugen und importieren | Becken und Tore liegen auf dem Kanal, Höhe der Tortürme glaubhaft (geschätzt) |
| 6 | Flughafen öffnen, ein Gebäude im Baukasten ändern, importieren | In X-Plane steht das neue Gebäude, das alte ist weg |
| 7 | Orthos mit „Verknüpfen“ statt „Verschieben“ aktivieren (Windows, anderes Laufwerk) | X-Plane zeigt die Kachel, der Ordner im Backup bleibt liegen |
| 8 | *Claude um Hilfe bitten*: Prompt kopieren, bei Claude einfügen, Antwort zurück ins Programm, dazu *Fotos speichern* | Vorschlag erscheint und lässt sich einsetzen, Fotos liegen im gewählten Ordner |
| 9 | In den Einstellungen *Claude Desktop* wählen, Erweiterung speichern und dort installieren (Erweiterungen, Erweiterte Einstellungen), ein Gebäude mit Fotos öffnen und nachbauen lassen | Claude nennt Flughafen und Umriss, sieht Fotos und Luftbild, prüft seinen Vorschlag mit `gebaeude_ansicht`, der Vorschlag erscheint im Baukasten |
| 10 | *Route*: *Erzeugen + importieren*, danach in X-Plane im FMS den Flugplan `APB_…` laden | Der Flugplan steht in der Liste, die Strecke stimmt |
| 11 | *Tools*: ein fremdes Landmarken-Paket als ZIP ins eigene Set übernehmen, importieren, danach unter *Änderungen* zurücknehmen | Die Landmarken stehen einmal in X-Plane, nach der Rücknahme ist alles wie vorher |
| 12 | *Landmarken*, *Szenerie importieren*: ein FSX-Paket | Modell steht richtig herum, Texturen sind nicht gespiegelt oder auf dem Kopf (an echten Paketen nie geprüft) |
| 13 | *Landmarken*, *Mit Claude*: „Erstelle alle Schleusen am Wesel-Datteln-Kanal als Landmarken“, ansehen, als Gruppe importieren | Die Schleusen liegen auf dem Kanal, Hinweise bei unsicherer Lage |
| 14 | *Flughafen*, *Mit Claude*: einen kleinen Platz nachbauen lassen und importieren | Gebäude stehen auf ihren Grundrissen, nichts steht auf Piste oder Rollweg |
| 15 | *Orthos*: dieselbe Kachel wie früher noch einmal erzeugen | Deutlich schneller als mit 0.14.1, Bild unverändert |
| 16 | *Flughafen*, *Umgebung*: Baumfläche mit Nadelwald, höchstens 5 m, zeichnen, erzeugen, importieren | In X-Plane stehen dort niedrige Nadelbäume, die bisherigen Bäume sind weg, ringsum ist alles wie vorher |
| 17 | *Bäume in den Anflugschneisen automatisch kürzen*, erzeugen, importieren, anfliegen | Kein Baum ragt in den Anflug, die gekürzten sehen glaubhaft aus |
| 18 | *3D-Vorschau*: ein Schild umschreiben, eine Linie verschieben, importieren | Beides steht in X-Plane so wie in der Vorschau |
| 19 | *Route*, *Exportieren* und *Protokoll*, *Als .txt speichern* | Windows fragt nach Ordner und Name, danach steht der Pfad im Programm |
| 20 | *Tools*: Karte auf eine Brücke in einer Ortho-Kachel, *Brücken mit Claude anpassen*, übernehmen, importieren, hinfliegen | Auffahrten schließen an die Brücke an, darunter ist Platz, im Gelände sind keine Risse oder Löcher |
| 21 | *Deepdive*: Objekte aus zwei Paketen als Gruppe ins Landmarken-Set übernehmen, importieren | Jedes Objekt steht einmal in X-Plane, an derselben Stelle wie vorher |
| 22 | *Eigene Overlays zusammenlegen*, importieren | Straßen, Leitungen und Autogen sind in allen betroffenen Kacheln noch da |
| 23 | Schild mit Vorlage *Halt: CAT II* in ein vorhandenes Custom-Scenery-Paket bauen | Das Schild steht richtig in X-Plane, der Rest des Flughafens ist unverändert |

Wenn etwas anders ist: Screenshot und *Protokoll* (unten rechts) genügen.
