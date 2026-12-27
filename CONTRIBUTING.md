# Mitarbeiten an Schwabencode

Diese Regeln gelten für alle, die an Schwabencode arbeiten, Menschen wie KI-Werkzeuge, gleich mit
welchem Werkzeug oder Modell. Was man wissen muss, steht in Dateien im Repo. Die Lesereihenfolge
für Neue steht in [`EINSTIEG.md`](EINSTIEG.md).

## Bauen und Prüfen

Auf dem Rechner braucht es nur Docker mit Compose und `make`.

| Befehl | Wirkung |
|---|---|
| `make abbild` | baut die Abbilder |
| `make pruefen` | Lint (ruff), Typprüfung (mypy), Tests ohne Ende-zu-Ende, Abdeckungsgrenzen |
| `make e2e` | Ende-zu-Ende-Tests gegen die Testumgebung aus `compose.test.yml` |
| `make abnahme STUFE=B7` | alle Abnahmekommandos, dauert gut eine Stunde |
| `make vorfuehrung` | Anwendung mit Schein-KI unter `http://127.0.0.1:8000/` |

Die Ende-zu-Ende-Tests und die Abnahme nie parallel zu anderen Läufen starten: Die Testumgebung
teilt sich die Container. Tests laufen nur gegen die Dienste aus `compose.test.yml` und die
Schein-KI, nie gegen eine echte Forgejo-Instanz, einen echten Rechner oder ein echtes Modell.

## Ablauf einer Änderung

1. **Erst der Plan, dann der Code.** Größere Änderungen beginnen mit einem Plan in einem Issue:
   Ziel, betroffene Dateien, offene Entscheidungen, wie geprüft wird.
2. **Test zuerst.** Zu jeder Tabelle der Spezifikation entsteht erst der Test, dann der Code
   (`docs/spec/12-tests-und-abnahme.md`). Ein Fehler bekommt zuerst einen Test, der ihn zeigt.
3. **Die Spezifikation gilt.** Was sie offen lässt, wird nach der Leitlinie entschieden
   (pflegeleicht, stabil, wenige bewegliche Teile) und als Zeile in
   [`docs/annahmen.md`](docs/annahmen.md) festgehalten. Grundsatzentscheidungen stehen in
   [`docs/konzept.md`](docs/konzept.md) (E1 bis E32) und unter `docs/entscheidungen/` (ab E33). Sie
   werden nur neu bewertet, wenn neue Fakten ihnen widersprechen.
4. **Nie aufgeweicht** werden die unveränderlichen Regeln aus `docs/spec/03-zustandsmaschine.md`,
   die Blind-Regel der Prüfschritte, „Live nur durch einen Menschen“ und „kein Geheimnis im
   Arbeitsplatz, im Eingabepaket, im Protokoll“ (`docs/spec/00-bauauftrag.md` Abschnitt 2).
5. **Kleine Commits** mit deutscher Nachricht, die den Grund nennt. `make pruefen` ist grün.
6. **Doku** nach [`docs/ARBEITSREGELN.md`](docs/ARBEITSREGELN.md). Neue Abhängigkeiten nur mit
   Begründung in `docs/annahmen.md` (`docs/spec/01-architektur.md` Abschnitt 5).

## Regeln für den Code

- Sprache: Oberfläche, Doku, Kommentare, Bezeichner der Fachlogik und Fehlermeldungen auf Deutsch,
  Bezeichner ohne Umlaute.
- Kommentare erklären das Warum, nicht das Offensichtliche.
- Jede Python-Datei unter `src/` beginnt mit `# SPDX-License-Identifier: EUPL-1.2`.
- Kein Host, kein Pfad, kein Konto und kein Name aus der Infrastruktur eines Betreibers im Repo.
  Beispiele benutzen `example.org`. Solche Angaben gehören in die Konfiguration (`.env`).
- Keine echten Geheimnisse, auch nicht in Tests. Testwerte, die wie Geheimnisse aussehen, sind
  erkennbar erfunden und als Testwert kommentiert (bisher mit der Marke `INTENTIONAL-SECRET`).

## Begriffe der Bauzeit

Version 1.0 und 1.1 sind mit KI-Agenten gebaut worden. In Annahmen, Entscheidungen und
Code-Kommentaren stehen deshalb Rollen und Ablagen aus dieser Zeit:

| Begriff | Bedeutung |
|---|---|
| Eigentümer | der Verantwortliche des Projekts, der die Entscheidungen E1 ff. getroffen hat |
| Leitstand, BV, Orchestrator | steuernde Sitzungen, die Aufträge verteilt und offene Fragen entschieden haben |
| Codex, Claude | die KI-Werkzeuge, die Teile gebaut oder geprüft haben |
| Belegordner | nicht öffentliche Ablage mit Abnahmeprotokollen und Plänen der Bauzeit |
| A123 | Annahme Nr. 123 in `docs/annahmen.md` oder `docs/annahmen-archiv.md` |
| E12 | Grundsatzentscheidung Nr. 12 in `docs/konzept.md` oder `docs/entscheidungen/` |
| B0 bis B10 | Baustufen aus `docs/spec/00-bauauftrag.md` Abschnitt 3 |
| Kalt-Review | Prüfung durch eine KI, die den Auftrag und die Absicht des Autors nicht kennt |

## Abnahme und Veröffentlichung

- `make abnahme` vergleicht die Tabelle in `docs/spec/12-tests-und-abnahme.md` Abschnitt 5 mit
  ihrer Ursprungsfassung. Die liegt unverändert unter `werkzeuge/ursprung/`, damit die Abnahme
  auch in einem Klon ohne Git-Geschichte läuft. Ein Test prüft ihre SHA-256; die Datei wird nie
  bearbeitet.
- Das Repo auf GitHub ist das führende. Was dort landet, ist dauerhaft öffentlich. Vor jedem Push
  prüft `werkzeuge/veroeffentlichen.sh <ref> --muster <datei> [--seit <commit> | --neu-gegen
  <remote>]` den ganzen Baum von `<ref>` und jeden neuen Commit: Autor, Committer, Nachricht, jeden
  neuen Dateistand (auch Zwischenstände und Binärdateien) und jeden neuen Pfad. Die Musterdatei mit
  den Wörtern, die nicht hinausgehen dürfen, liegt außerhalb des Repos, weil sie die Wörter selbst
  enthält. Interne Arbeitsdateien sind in `.gitattributes` mit `export-ignore` markiert und dürfen
  nie versioniert werden. Rückgabe 0 heißt sauber, 1 heißt Fund, 2 heißt Aufruf- oder Prüffehler.

## Lizenz

Beiträge stehen unter der EUPL 1.2 wie das ganze Projekt (`LICENSE` englisch, `LIZENZ` deutsch).
