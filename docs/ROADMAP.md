# Roadmap

Stand: 27.12.2026, veröffentlicht ist 0.15.0.

## Zuletzt veröffentlicht: 0.15.0

**Inhalt:** Claude in jedem Reiter, Landmarken als Gruppen, Reiter „Tools“, schnellere Orthos, Zwischenstände und Statusanzeige. Umfang (W1 bis W33 ohne W6) und Aufgaben stehen im Plan `docs/superpowers/plans/2026-12-26-airportbuilder-0.15.0.md`, frühere Versionen in `releases/`.

### Freigabekriterien

Sie gelten für jede Version.

- [x] Vollständiger Lauf über die Oberfläche grün, unter Windows und Linux. Kein Bedienelement ungeprüft, Ausnahmen begründet.
- [x] Jeder Wunsch und jeder gemeldete Fehler hat einen Test.
- [x] Kein bekannter Fehler, der eine Funktion abbricht oder Daten verliert.
- [x] Update von der vorigen Version mit dem fertigen Programm geprüft.
- [x] Screenshots gezeigt, Freigabe erhalten.
- [ ] Nur 0.15.0: Orthos viermal so schnell wie 0.14.1. Gemessen an echten Diensten: Spanien 3,8-fach, Niederlande 4,0-fach, Österreich 6,9-fach. NRW ist nicht gemessen.

## Nächste Version: 0.15.1

**Ziel:** Gemeldete Fehler in Route, Tools und Protokoll beheben. Die 3D-Vorschau des Flughafens zeigt auch Linien, Lichter, Schilder und Bäume.

Umfang (F1 bis F14) und Aufgaben: `docs/superpowers/plans/2026-12-27-airportbuilder-0.15.1.md`.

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
| 0.15.1 | Eigene Baumflächen, gekürzte Bäume und Ausschluss der X-Plane-Bäume im Simulator, Wälder im neuen Format von X-Plane 12 (`TREE2`), geänderte Linien und Schilder in X-Plane, „Speichern unter“ unter Windows |

## Bekannte Kleinigkeiten

Keine davon bricht eine Funktion ab oder verliert Daten.

- Baumhöhen im Anflug rechnen mit ebenem Gelände auf Höhe der Schwelle.
- Gekürzte Bäume haben keine Jahreszeiten.
- Geänderte Linien, Schilder und Lichter kommen nicht in ein vorhandenes Custom-Scenery-Paket, nur in ein eigenes.
- Der Fehler 403 des Scenery Gateway ließ sich nicht nachstellen.
- Gab es vorher keine `scenery_packs.ini`, bleibt nach der Rücknahme eine leere liegen.
- Ein- und Ausschalten von Kacheln, die nicht vom Airportbuilder stammen, steht nicht unter „Änderungen“.
- Stürzt der Rechner beim Einschalten einer verknüpften Kachel ab, fehlt danach die Verknüpfung. Die Kachel selbst bleibt im Backup.
- Beim Beenden fragt das Programm nicht nach, wenn gerade ein MSFS-Import oder ein Werkzeug-Download läuft.
