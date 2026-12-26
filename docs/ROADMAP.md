# Roadmap

Stand: 26.12.2026, veröffentlicht ist 0.14.1.

## Zuletzt veröffentlicht: 0.14.0 „Zuverlässig bedienbar“

**Ziel:** Jede vorhandene Funktion lässt sich ohne Abbruch benutzen, und keine Version erscheint mehr, ohne dass ein Test die ganze Oberfläche bedient hat.

Von 0.4.1 bis 0.13.0 kamen in acht Tagen 16 Versionen heraus, jede mit neuen Funktionen. Geprüft wurde an der Oberfläche jeweils nur das Neue. So ging in 0.13.0 „Region untersuchen“ kaputt, ohne dass ein Test es bemerkte. 0.14.0 holt das nach. Neue Bereiche kommen nicht dazu.

| Inhalt | Aufgabe im Plan |
|---|---|
| Testumgebung, die das Programm im echten Browser bedient | 1 |
| Tests laufen bei jedem Push unter Windows und Linux | 1a |
| Absturz bei „Region untersuchen“ beheben, Fehler im Browser sichtbar machen | 1b |
| Beschädigte Dateien, falscher X-Plane-Ordner, Ring-Schleusen, verständliche Meldungen | 1c |
| Fester Port und gleichbleibende Adresse | 2 |
| Knopf „Neu starten“ | 3 |
| Jede Kachel auf der Karte wählbar | 4 |
| Funde einer Region einzeln auswählen | 5 |
| Liste erzeugter Landmarken leeren | 6 |
| Claude um Hilfe bitten: Prompt, Claude Desktop oder API-Schlüssel | 7 |
| Vollständiger Test aller Bereiche | 8 |
| X-Plane-Ordner nach Rücknahme unverändert, Ausfall jedes Dienstes | 8a |
| Sperre vor der Veröffentlichung | 9 |

Der Umsetzungsplan liegt unter `docs/superpowers/plans/` (`2026-12-25-airportbuilder-0.14.0.md`).

### Freigabekriterien

- [x] Vollständiger Lauf über die Oberfläche grün, unter Windows und Linux. Kein Bedienelement ungeprüft, Ausnahmen begründet.
- [x] Jeder Wunsch und jeder gemeldete Fehler hat einen Test.
- [x] Kein bekannter Fehler, der eine Funktion abbricht oder Daten verliert.
- [x] Update von 0.13.0 auf 0.14.0 mit dem fertigen Programm geprüft.
- [x] Screenshots gezeigt, Freigabe erhalten.

Neue Wünsche während der Arbeit kommen in die folgende Version. In 0.14.0 kommen nur noch Fehler dazu, die die Nutzung einschränken.

## Nächste Version

**0.15.0:** Claude in jedem Reiter, Landmarken als Gruppen, Reiter „Tools“, schnellere Orthos, Zwischenstände und Statusanzeige. Umfang (W1 bis W33 ohne W6), Reihenfolge und Freigabekriterien stehen im Plan `docs/superpowers/plans/2026-12-26-airportbuilder-0.15.0.md`. Freigegeben am 26.12.2026.

## Danach

Reihenfolge offen, nichts davon ist zugesagt.

- Funde aus dem Test in X-Plane (siehe unten)
- Himmelsrichtung eines Fotos selbst angeben
- Brücken an Meldepunkten als Landmarken
- Weitere Wahrzeichen: Landschaftspark Duisburg-Nord, Schiffshebewerk Henrichenburg, Externsteine
- Amtliche Gebäudedaten weiterer Bundesländer

## Noch nie geprüft

Was in keiner Testumgebung geht und deshalb in X-Plane oder am eigenen Rechner geprüft werden muss. Die kurze Fassung ist die [Testliste](Testliste-X-Plane.md).

| Seit | Was |
|---|---|
| 0.6.0 | Ausgetauschte Gebäude in X-Plane |
| 0.7.0 | Textur-Editor mit echten X-Plane-Texturen, Ordnerauswahl unter Windows |
| 0.9.0 | Gebäude aus Fotos in X-Plane, Rechenzeit, andere Gebäude als EDLM |
| 0.10.0 | Nähte zwischen Ortho-Kacheln, Landmarken auf Halden |
| 0.11.0 | Vorhandene Kachel in anderer Detailstufe neu erzeugen |
| 0.12.0 | Ordner-Verknüpfungen unter Windows, Luftbilder für NRW, Schleswig-Holstein, Sachsen-Anhalt, Hamburg und Bremen |
| 0.13.0 | Schleusen in X-Plane (Höhen der Tortürme geschätzt), Fotosuche, Claude mit echtem Schlüssel |
| 0.14.0 | Erweiterung in Claude Desktop, Neustart im eigenen Fenster auf einem echten Rechner |
| 0.15.0 | FSX-Texturen (Richtung), Mapillary und Geograph mit echtem Schlüssel, Tempo der Orthos auf einem echten Rechner, ganze Flughäfen mit Claude |

## Bekannte Kleinigkeiten

Keine davon bricht eine Funktion ab oder verliert Daten.

- Gab es vorher keine `scenery_packs.ini`, bleibt nach der Rücknahme eine leere liegen.
- Ein- und Ausschalten von Kacheln, die nicht vom Airportbuilder stammen, steht nicht unter „Änderungen“.
- Stürzt der Rechner beim Einschalten einer verknüpften Kachel ab, fehlt danach die Verknüpfung. Die Kachel selbst bleibt im Backup.
- Beim Beenden fragt das Programm nicht nach, wenn gerade ein MSFS-Import oder ein Werkzeug-Download läuft.
