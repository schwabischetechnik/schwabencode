# 00 Bauauftrag für Schwabencode

> **Nachtrag 23.12.2026, Stand nach Version 1.1:** Der Bau G-001 ist abgeschlossen. Alle gebauten
> Stufen B0 bis B7 sind abgenommen, der übrige Umfang ist zurückgestellt (`CHANGELOG.md`, 1.0.0).
> Nicht angelegt wurden `docs/bauabschluss.md`, `docs/baustufen/`, `docs/handbuch/`,
> `docs/tagebuch/` und `make doku`. Stand und Abnahme je Version stehen in `CHANGELOG.md`, das
> Handbuch für den Betrieb ist `docs/betrieb.md`. `docs/uebergabe.md` ist eine interne Arbeitsdatei
> und nicht Teil der öffentlichen Fassung. Der Text unten ist der Auftrag, wie er für den Bau galt.

> **Dieses Dokument ist der Einstieg für den Agenten, der das System baut.** Es legt Reihenfolge, Regeln und die Bedeutung von „fertig“ fest. Der Agent baut das gesamte System nach den Dokumenten 01 bis 13, ohne beim Eigentümer nachzufragen.

## 1. Was gebaut wird

Schwabencode macht den Ablauf von Code Guardian zu einer eigenständigen Open-Source-Anwendung: Jede Aufgabe läuft sichtbar durch eine feste Kette von Schritten. Jeden Schritt erledigt eine lokale KI, ein Mensch oder ein Programm. Forgejo zeigt den ganzen Verlauf. Live geht nur durch einen Menschen.

Das Warum und alle Grundsatzentscheidungen stehen in `docs/konzept.md` (E1 bis E28). **Diese Entscheidungen sind getroffen und werden nicht neu aufgerollt.**

| Dokument | Inhalt |
|---|---|
| `01-architektur.md` | Bausteine, Repo-Aufbau, Abhängigkeiten, Architekturtests, Einstellungen, Geheimnisse |
| `02-datenmodell.md` | alle Tabellen |
| `03-zustandsmaschine.md` | beide Ketten, Übergänge, Rechte je Übergang, unveränderliche Regeln |
| `04-forgejo.md` | API, Etiketten, Kommentarformat, Outbox, Ratenbegrenzung, Abgleich, Wiederherstellung |
| `05-schrittdefinitionen.md` | Dateiformat, Eingabepaket, Befunde, Plan, jede Schrittdefinition |
| `06-llm-und-arbeitsschleife.md` | Gateway, Schein-KI, Ausführer, Arbeitsschleife, Chat |
| `07-arbeitsplatz.md` | Arbeitsplatz-Schnittstelle, SSH, Sandbox, git |
| `08-mechanische-pruefungen.md` | Schritt 9 |
| `09-oberflaeche-und-rechte.md` | Seiten, Rechtematrix, Benachrichtigungen, Kennzahlen |
| `10-deploy.md` | Pull Request, Auslieferung, Vorprüfungen |
| `11-messung-m0.md` | Korpus, Messprogramm, Auswertung |
| `12-tests-und-abnahme.md` | Teststrategie, Testumgebung, Abläufe, Abnahme je Baustufe |
| `13-betrieb.md` | Installation, Sicherung, Aktualisierung, Lernschleife |

## 2. Regeln für den Bau

### Keine Rückfragen, aber auch keine stillen Entscheidungen
1. Der Agent fragt nicht nach. Er hält auch nicht an, um auf eine Antwort zu warten.
2. Ist etwas in der Spezifikation nicht festgelegt, entscheidet er nach der **Leitlinie des Eigentümers: langfristig pflegeleicht und extrem stabil, lieber mehr Aufwand beim Aufbau, dafür wenige bewegliche Teile und wenige Abhängigkeiten.** Von zwei Wegen gilt der mit weniger Abhängigkeiten, weniger Zustand, weniger Sonderfällen.
3. Jede solche Entscheidung schreibt er sofort in `docs/annahmen.md`, eine Zeile je Entscheidung in dieser Form:
   `A<nr> | <Datum> | <Dokument und Abschnitt> | <was war offen> | <was gewählt wurde> | <warum>`
4. Widersprechen sich zwei Stellen der Spezifikation, gilt diese Rangfolge: die Entscheidungstexte E1–E28 in `docs/konzept.md` (regeln zwei Entscheidungen dieselbe Sache, gilt die spätere; die übrigen Abschnitte des Konzepts, etwa das Schaubild und der Schrittkatalog, sind Hintergrund und binden nicht) vor diesem Dokument vor 03 (Kette und Rechte) vor 02 (Daten) vor 05 (Schemata) vor den übrigen. Der Widerspruch kommt mit der gewählten Lesart in `docs/annahmen.md`.
5. Stellt sich eine Festlegung der Spezifikation als technisch unmöglich heraus (eine Bibliothek kann es nicht, eine API verhält sich anders), baut der Agent die nächstliegende Lösung, die den Zweck der Festlegung erfüllt, und vermerkt in `docs/annahmen.md` zusätzlich den Beleg (Kommando und Ausgabe).
6. **Nie aufgeweicht werden**, auch nicht per Annahme: die unveränderlichen Regeln R1 bis R12 (03), die Blind-Regel, „Live nur durch einen Menschen mit Rolle Leitung“, „kein Geheimnis im Arbeitsplatz, im Eingabepaket, im Protokoll“, die Ratenbegrenzung und der Schutzschalter (04), „kein Steuerkanal eines Container-Dienstes für die Anwendung“ (E15), die abschließende Abhängigkeitsliste (01). Lässt sich eine davon nicht umsetzen, endet der Bau an dieser Stelle mit einem Bericht.

### Grenzen der Bauumgebung
7. Der Agent arbeitet nur im Repo und mit den Diensten aus `compose.test.yml` und `compose.yml` auf dem eigenen Rechner.
8. **Er berührt keine echte Infrastruktur:** keine Anfrage an eine echte Forgejo-Instanz, keinen SSH-Zugriff auf einen Rechner außerhalb der Compose-Dienste, keinen Aufruf eines echten LLM. Das ganze System wird gegen das Test-Forgejo, den Container `sshziel` und die Schein-KI gebaut und geprüft (E11).
9. Die Messung M0 mit echten Modellen und das Auslesen echter Sitzungsprotokolle führt der Eigentümer später selbst aus. Der Agent baut und testet die Werkzeuge dafür nur mit künstlichen Daten. Er liest keine Sitzungsprotokolle und keine Belegordner des Rechners.
10. Im Repo steht kein Host, kein Pfad, kein Konto und kein Name aus der Infrastruktur eines Betreibers (E2). Beispiele benutzen `example.org`, `werkstatt/testprojekt` und die Testnutzer aus 12.
11. Der Agent veröffentlicht nichts: kein Hochladen zu einem entfernten Repo, kein Paketregister, kein Abbildregister.

### Arbeitsweise
12. **Reihenfolge:** die Baustufen aus Abschnitt 3, eine nach der anderen. Eine Stufe beginnt erst, wenn die vorige abgenommen ist (Abschnitt 4).
13. **Test zuerst:** Zu jeder Tabelle der Spezifikation entsteht erst der Test, dann der Code (12 Abschnitt 1).
14. **Kleine Commits:** ein Commit je abgeschlossenem Teilschritt, Nachricht auf Deutsch im Imperativ, erste Zeile höchstens 72 Zeichen mit vorangestellter Stufe (`B3: Outbox mit Wiederholung`). Kein Commit mit roten Tests auf `main`.
15. **Kein toter Vorrat:** Es wird nur gebaut, was die Spezifikation nennt. Keine zusätzlichen Einstellungen, Schalter, Abstraktionen oder Abhängigkeiten „für später“.
16. **Sprache:** Oberfläche, Dokumentation, Kommentare, Bezeichner der Fachlogik, Commit-Nachrichten und Fehlermeldungen auf Deutsch. Bezeichner ohne Umlaute (ae, oe, ue, ss). Bezeichner, die ein Rahmenwerk vorgibt, bleiben wie sie sind.
17. **Kommentare im Code** erklären das Warum einer Stelle, nie die Entstehung und nie das Offensichtliche. Jede Python-Datei unter `src/` beginnt mit `# SPDX-License-Identifier: EUPL-1.2`.
18. **Stand festhalten und dokumentieren (Doku-Standard, `docs/ARBEITSREGELN.md`):** Jeder Auftrag hinterlässt einen Tagebucheintrag als eigene Datei unter `docs/tagebuch/`. Jede fertige Anwenderfunktion bekommt ein Kapitel unter `docs/handbuch/`, das in der Testphase T an der laufenden Anwendung nachvollzogen wird. Jede neue Grundsatzentscheidung ab E32 bekommt ein Dokument unter `docs/entscheidungen/`. Die Sammeldateien `docs/uebergabe.md` (Stand-Tabelle, nächster Schritt, Datum) und `CHANGELOG.md` werden nur beim Fast-Forward auf den Bauzweig gepflegt, nach jeder abgenommenen Baustufe zusätzlich `docs/baustufen/B<n>.md`, sodass eine neue Sitzung ohne Vorwissen weiterbauen kann. Beginnt eine Sitzung mitten im Bau, liest sie zuerst `docs/uebergabe.md` und `docs/annahmen.md` und führt `make abnahme` für die letzte als fertig vermerkte Stufe aus, bevor sie weiterbaut.

## 3. Baustufen

| Stufe | Entspricht | Inhalt | Dokumente |
|---|---|---|---|
| **B0** | — | Gerüst: Repo-Aufbau, `pyproject.toml`, Lockdateien, Dockerfile mit den Stufen `betrieb` und `entwicklung`, `compose.yml`, `compose.test.yml`, `Makefile`, `LICENSE` (EUPL 1.2 deutsch und englisch; seit 27.12.2026 englisch in `LICENSE`, deutsch in `LIZENZ`, A1697), `README.md`, `.env.beispiel`, leere Pakete, Architekturtests, `docs/annahmen.md` mit den gewählten Versionen | 01, 12 |
| **B1** | Kern | `definition`, `paket`, `schema`, `befund`, `kommentar`, `kette`, `zustand`, `rollen`, `dienst` (Dienstschicht mit Speicher-Schnittstelle, 03 Abschnitt 8), `llm` mit Schein-KI, `ausfuehrer`, `git` (alle Funktionen aus 07 Abschnitt 2 außer den Bündel-Funktionen), `ssh`, `LokalArbeitsplatz`, alle mechanischen Prüfungen (`pruefungen/`), die reine Funktion `deploy.vorpruefungen` (10 Abschnitt 3), weil die Dienstschicht sie für `deploy_ausloesen` braucht. Alle mitgelieferten Schrittdefinitionen in `schritte/` samt Schein-Antworten. Eigenschaftstests R1 bis R12 gegen `dienst` mit einem Speicher im Arbeitsspeicher. | 03, 05, 06, 07, 08 |
| **B2** | M0 | Beispielprojekte, gebautes Korpus mit Belegen, Messprogramm, Auswertung, Vergleich, Auslese-Werkzeug, Kommandozeile `schwabencode` | 11 |
| **B3** | M1 | Django-Projekt, Nutzermodell, Anmeldung über Forgejo, Verbindungen, Projekte, Umgebungen, Rollen, Sichtbarkeit, Forgejo-Client mit Ratenbegrenzung und Schutzschalter, Outbox, Abgleich, Aufgaben mit den Schritten 0 bis 8 **von Hand** (Speicher-Schnittstelle von `dienst` auf Django umgesetzt), Tafel, Aufgabenseite, Handformulare aus den Schemata, Freigabe- und Entscheidungsseiten, Eingangsliste mit Forgejo-Erwähnung | 02, 04, 09 |
| **B4** | M2 | KI-Ausführung der Schritte 0 bis 7: Brücke `laeufe/`, Warteschlange `ki`, Rohdaten aus dem Spiegel, Belegprüfung, Chat mit Lese-Werkzeugen und SSE, Epic | 05, 06 |
| **B5** | M3 | `git` (Bündel-Funktionen), Sandbox- und SSH-Arbeitsplatz, vorbereitetes Abbild, Arbeitsschleife, Schritt 8 mit KI, Schritt 9 als Programm | 06, 07, 08 |
| **B6** | M4 | Schritte 10 bis 12: Audit-Ebenen, Diff-Review mit zweitem Arm, Zusammenführen, Linsenprüfung, Abwägung, Entscheidungen zu Befunden, Rücksprung in die Umsetzung | 03, 05 |
| **B7** | M5 | Schritte 13 bis 15: Pull Request, Beobachtung des Merge, Anzeige der Vorprüfungen (die Funktion selbst stammt aus B1), Deploy und Smoke-Test, Deployprotokoll, Live-Formular | 10 |
| **B8** | M6 | Schritt 16, Definitionsvorschläge, Kennzahlen, Kanäle E-Mail, Telegram und Webhook, Seite „Betrieb“, Archiv | 09, 13 |
| **B9** | Fehlerkette | Formular „Fehler melden“, Schritte F1 bis F5, Nachstelltest mit erwartetem Rot, Folgeaufgabe aus gescheitertem Deploy | 03, 05 |
| **B10** | Abschluss | Wiederherstellung aus Forgejo, Schlüsselwechsel, Vollabgleich, Aufräumjobs, `docs/betrieb.md` (Handbuch nach 13), README mit dem Abschnitt „Was die Tests nicht beweisen“, `make vorfuehrung`, Abschlussprüfung der Installation, vollständiger Lauf `make e2e` | 04, 12, 13 |

Hinweise zur Reihenfolge:
- **Abweichung vom Wortlaut des Konzepts (M1 „alle Schritte manuell“):** Die Schritte 9 und 13 bis 15 kennen laut 03 nur die Art `programm`. In B3 und B4 endet eine Aufgabe deshalb nach Schritt 8: Erreicht sie `pruefungen`, zeigt die Seite „Dieser Schritt kommt mit Baustufe B5“. Es gibt keine vorläufigen Handformulare für Programmschritte. Die Handwege der Schritte 10 bis 12 entstehen mit B6, der vollständige Durchlauf von Hand (Ablauf S2) wird in B7 abgenommen.
- In B3 gibt es noch keine KI-Läufe. Jede Schrittdefinition wird in dieser Stufe so behandelt, als stünde `vorgabe_ausfuehrer = "mensch"` darin. Schritt 8 von Hand braucht in B3 nur den Job `zweig_vorbereiten` und das Abholen und Prüfen des gemeldeten Commits im Spiegel (beides mit `git` aus B1). Die Beweise der Planschritte laufen erst ab B5, weil sie einen Arbeitsplatz brauchen. Bis dahin vermerkt der Lauf „Beweise nicht ausgeführt (Baustufe)“.
- Die Fehlerkette kommt nach der Hauptkette, weil sie in Schritt 8 mündet und alle Bausteine davor wiederverwendet.

## 4. Was „fertig“ heißt

**Eine Baustufe ist fertig, wenn**
1. `make pruefen` grün ist (Stil, Typen, alle Tests außer Ende-zu-Ende, Abdeckungsgrenzen),
2. `make abnahme STUFE=B<n>` grün ist (12 Abschnitt 5),
3. jede in dieser Stufe umgesetzte Tabelle der Spezifikation einen Test hat, dessen Fälle die Zeilen der Tabelle sind,
4. `docs/annahmen.md` und `docs/uebergabe.md` aktuell sind, `CHANGELOG.md` einen Eintrag für die Stufe hat und `docs/baustufen/B<n>.md` vorliegt,
5. der Arbeitsbaum sauber und alles auf `main` festgeschrieben ist,
6. `make doku` grün ist (Doku-Standard, `docs/ARBEITSREGELN.md`).

**Das System ist fertig, wenn** B0 bis B10 fertig sind und zusätzlich:
- `make e2e` mit allen Abläufen S1 bis S20 grün ist,
- `werkzeuge/installation_pruefen.sh` grün ist,
- `docs/betrieb.md` existiert und alle Abschnitte aus 13 abdeckt,
- der Abschlussbericht `docs/bauabschluss.md` vorliegt.

`docs/bauabschluss.md` enthält: je Baustufe das Datum und die Ausgabe der Abnahme (letzte Zeilen), die Liste der Annahmen mit Verweis, die gewählten Versionen, die gemessene Testabdeckung, eine ehrliche Liste dessen, was nicht gebaut oder nicht geprüft werden konnte, und die drei nächsten Schritte für den Eigentümer (Messung M0 nach 11, erste echte Installation nach `docs/betrieb.md`, Namensprüfung vor der Veröffentlichung).

## 5. Wenn etwas nicht geht

| Lage | Verhalten |
|---|---|
| Ein Test lässt sich nicht grün bekommen | Ursache suchen, nicht den Test abschwächen. Ist die Spezifikation an der Stelle falsch, greift Regel 5. |
| Ein Werkzeug der Bauumgebung fehlt (Docker, Netz zum Laden von Abbildern und Paketen) | einmal prüfen, ob es sich im Rahmen der Regeln 7 bis 11 beheben lässt. Sonst Bericht in `docs/uebergabe.md` mit dem genauen Kommando und der Ausgabe, und mit den Teilen weiterbauen, die davon nicht abhängen. |
| Eine der Regeln aus Punkt 6 lässt sich nicht einhalten | Bau endet an dieser Stelle. Bericht in `docs/uebergabe.md`. |
| Eine Baustufe ist größer als gedacht | weiterbauen. Umfang ist kein Grund, etwas wegzulassen oder zu vereinfachen. |

## 6. Begriffe

| Begriff | Bedeutung |
|---|---|
| Aufgabe | eine Arbeit in einem Projekt, ein Issue in Forgejo |
| Kette | die feste Folge der Schritte: Hauptkette (0 bis 16) oder Fehlerkette (F1 bis F5, dann ab 8) |
| Schritt | eine Station der Kette |
| Lauf (Schrittlauf) | ein Versuch, einen Schritt auszuführen |
| Annahme | Entscheidung, dass das Ergebnis eines Laufs gilt |
| Schrittdefinition | Dateien, die einen Schritt beschreiben: Einstellungen, Prompt, Ausgabeschema |
| Eingabepaket | der begrenzte Text, den ein Lauf als Eingabe bekommt |
| Blind-Regel | Liste der Quellen, die ein Prüfschritt nie zu sehen bekommt |
| Befund | ein gemeldeter Mangel mit Stelle, Folge, Vorschlag und Status |
| Fingerabdruck | Kennung, an der gleiche Befunde zusammenfallen |
| Belegprüfung | Prüfung eines Befunds durch das Programm |
| Linsenprüfung | drei getrennte KI-Fragen zu einem Befund: Ausführung, Absicht, Umgebung |
| Sperrliste | Kategorien heikler Änderungen, die strengere Prüfung auslösen |
| Arbeitsplatz | der Ort, an dem Code geändert und ausgeführt wird: Sandbox, Dev-SSH oder lokal (nur Tests) |
| Spiegel | das nackte git-Repository des Workers je Projekt |
| Outbox | Warteschlange der Schreibvorgänge nach Forgejo |
| Abgleich | regelmäßiges Lesen aus Forgejo |
| Schein-KI | eingebauter Ersatz für ein Modell mit festen Antworten |
| Modellprofil | Name (`klein`, `pruefer`, `schreiber`, `chat`), der auf Anbieter und Modell zeigt |
| Vorprüfung | Bedingung, die vor einer Auslieferung erfüllt sein muss |
