# Testliste für 0.14.0

Zehn Punkte, die kein automatischer Test prüfen kann, weil sie X-Plane, Windows oder ein eigenes Konto brauchen. Reihenfolge nach Wichtigkeit. Alles lässt sich unter *Änderungen* zurücknehmen.

| Nr. | Aktion | Erwartetes Ergebnis |
|---|---|---|
| 1 | Aus 0.13.0 heraus das Update einspielen | 0.14.0 startet, Einstellungen, Änderungen und Bibliothek sind da |
| 2 | *Orthos*: Kachel ohne Orthos auf der Karte anklicken, prüfen, erzeugen, importieren, in X-Plane hinfliegen | Luftbild liegt richtig, keine sichtbaren Nähte zur Nachbarkachel, Straßen und Autogen nicht doppelt |
| 3 | Dieselbe Änderung löschen, X-Plane neu starten | Gelände sieht aus wie vorher |
| 4 | *Region untersuchen*, eine Kachel und einen Leuchtturm ankreuzen, erzeugen, importieren | Eine einzige Änderung mit beidem, der Leuchtturm steht in X-Plane am richtigen Platz |
| 5 | Schleuse Hünxe erzeugen und importieren | Becken und Tore liegen auf dem Kanal, Höhe der Tortürme glaubhaft (geschätzt) |
| 6 | Flughafen öffnen, ein Gebäude im Baukasten ändern, importieren | In X-Plane steht das neue Gebäude, das alte ist weg |
| 7 | Orthos mit „Verknüpfen“ statt „Verschieben“ aktivieren (Windows, anderes Laufwerk) | X-Plane zeigt die Kachel, der Ordner im Backup bleibt liegen |
| 8 | *Claude um Hilfe bitten*: Prompt kopieren, bei Claude einfügen, Antwort zurück ins Programm, dazu *Fotos speichern* | Vorschlag erscheint und lässt sich einsetzen, Fotos liegen im gewählten Ordner |
| 9 | In den Einstellungen *Claude Desktop* wählen, Erweiterung speichern und dort installieren (Erweiterungen, Erweiterte Einstellungen), ein Gebäude mit Fotos öffnen und nachbauen lassen | Claude nennt Flughafen und Umriss, sieht Fotos und Luftbild, prüft seinen Vorschlag mit `gebaeude_ansicht`, der Vorschlag erscheint im Baukasten |
| 10 | *Route*: eigenen SimBrief-Plan laden | Strecke stimmt mit SimBrief überein |

Wenn etwas anders ist: Screenshot und *Protokoll* (unten rechts) genügen.
