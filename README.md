# Schwabencode

Schwabencode begleitet eine Codeänderung von der Aufgabe bis zur Auslieferung in festen, einzeln
sichtbaren Schritten. Jeden Schritt kann eine lokale KI erledigen, ein Mensch, oder er wird mit
Grund übersprungen. Forgejo ist die Datenzentrale: Jede Aufgabe ist ein Issue, jeder Schritt
hinterlässt dort einen Kommentar mit Ergebnis, Modell und Ausführendem. Wer nur Forgejo sieht,
sieht trotzdem den ganzen Verlauf.

Für wen: Teams und Einzelne mit einer eigenen Forgejo-Instanz, die KI beim Programmieren nutzen
wollen, ohne Code an einen fremden Dienst zu geben und ohne die Kontrolle abzugeben.

Vorbild ist Code Guardian, ein Paket aus Hooks, Skills und Subagenten für Claude Code, das eine
Änderung in festen Schritten absichert. Dort läuft alles verdeckt in einer Sitzung mit einem großen
Modell. Schwabencode macht daraus eine eigene Anwendung, die mit kleineren lokalen Modellen
auskommt: kleine Schritte, gezielt zusammengestellte Eingaben, festes Ausgabeschema, und was ein
Programm prüfen kann, prüft ein Programm.

Leitlinie: langfristig pflegeleicht und extrem stabil, wenige bewegliche Teile, wenige Abhängigkeiten.

## So arbeitet es

Die Hauptkette (`docs/spec/03-zustandsmaschine.md` Abschnitt 3):

1. Planungs-Chat, Triage, Erkundung der Codebasis, Planentwurf
2. kalter Plan-Review (die prüfende KI sieht den Plan, aber nicht die Absicht des Autors), offene
   Entscheidungen, Plankorrektur
3. **Freigabe des Plans durch einen Menschen**
4. Umsetzung in einer Sandbox, mechanische Prüfungen (Tests, Linter, Geheimnisse, Sperrliste),
   Audit-Ebenen, kalter Diff-Review, Befunde zusammenführen
5. Pull Request. **Den Merge führt immer ein Mensch in Forgejo aus.**
6. Deploy auf die Integration, **Deploy auf Live nur durch einen Menschen** mit Rolle Leitung oder
   Admin, Rückblick

![Aufgabenseite: Planentwurf und kalter Plan-Review sind angenommen, Schritt 5 wartet auf die
Antworten eines Menschen; darunter die ganze Kette bis zum Rückblick](docs/bilder/aufgabenseite.png)

*Die Aufgabenseite mit Beispieldaten aus den Tests.*

## Stand

Version 1.1, erster Probebetrieb. Gebaut ist die Hauptkette mit Forgejo, Arbeitsplatz Sandbox,
Freigabe durch Menschen, KI-Schritten bis zum Pull Request, Deploy auf Integration und Live und
einer schlichten Oberfläche. Noch nicht gebaut: die Fehlerkette, Benachrichtigungskanäle,
Kennzahlen, Archiv, Wiederherstellung aus Forgejo und der Arbeitsplatz auf einem eigenen
Dev-Rechner per SSH. Änderungen je Version stehen in [`CHANGELOG.md`](CHANGELOG.md).

## Voraussetzungen

- Docker mit Compose und `make`. Alles andere läuft in Containern.
- Eine Forgejo-Instanz mit einer OAuth2-Anwendung für die Anmeldung.
- Ein LLM-Anbieter mit OpenAI-kompatibler Schnittstelle, zum Beispiel Ollama, vLLM oder llama.cpp.
  Welches Modell und welche Hardware genügen, ist noch nicht gemessen; das klärt die Messung M0
  (`docs/spec/11-messung-m0.md`). Bis dahin gibt es keine Empfehlung.
- Für die Sandbox ein Rechner, den die Anwendung per SSH erreicht.

## Einstieg

- **Ausprobieren:** `make vorfuehrung` startet die Anwendung mit Schein-KI und den Testdiensten
  unter `http://127.0.0.1:8000/`.
- **Betreiben:** Installation, Vorbereitung von Forgejo und Rechnern, Sicherung, Aktualisierung und
  Störungen stehen im Handbuch [`docs/betrieb.md`](docs/betrieb.md).
- **Mitbauen:** [`CONTRIBUTING.md`](CONTRIBUTING.md) und [`EINSTIEG.md`](EINSTIEG.md).
- **Sicherheitslücke gefunden?** Bitte vertraulich melden, siehe [`SECURITY.md`](SECURITY.md).

## Aufbau

| Ort | Inhalt |
|---|---|
| `src/schwabencode_kern/` | Kern in reinem Python, ohne Django |
| `src/schwabencode_web/` | Django-Projekt mit htmx-Oberfläche und Worker (Procrastinate) |
| `schritte/`, `korpus/` | mitgelieferte Schrittdefinitionen und das öffentliche Messkorpus |
| `tests/` | `kern`, `web`, `e2e`, `architektur`, `hilfen` |
| `docs/` | Konzept (`konzept.md`), Spezifikation (`spec/`), Annahmen (`annahmen.md`), Betriebshandbuch (`betrieb.md`) |

Betrieb: drei Dienste, `web`, `worker`, `db` (`compose.yml`). Kein Redis, kein npm.

## Befehle

| Befehl | Wirkung |
|---|---|
| `make abbild` | baut die Abbildstufen `betrieb` und `entwicklung` |
| `make pruefen` | Lint, Typprüfung, Tests ohne Ende-zu-Ende, Abdeckungsgrenzen |
| `make e2e` | Ende-zu-Ende-Tests gegen die Testumgebung (`compose.test.yml`) |
| `make abnahme STUFE=B0` | die Abnahmekommandos der Stufe und aller früheren |
| `make sperren` | erzeugt die Lockdateien in `requirements/` neu (mit Hashes) |
| `make vorfuehrung` | startet die Anwendung mit Schein-KI zusammen mit den Testdiensten |

Einstellungen kommen aus Umgebungsvariablen. Vorlage: `.env.beispiel`.

## Was die Tests nicht beweisen

- Die Güte der Prompts und die Eignung eines Modells sind ungemessen, bis die Messung M0 auf dem Gerät gelaufen ist.
- Die Schein-KI antwortet immer schemagültig, außer in den Tests, die ungültige Antworten gezielt einspielen. Wie oft ein echtes Modell ungültig antwortet, zeigt M0.
- Podman ohne Root ist in der Testumgebung nicht abgedeckt (dort läuft Docker).
- Lastverhalten ist nicht getestet. Vorgesehen ist eine Instanz je Organisation mit einem Gerät.

## Lizenz

EUPL 1.2. Der englische Wortlaut steht in `LICENSE`, der deutsche in `LIZENZ`.

## In English

Schwabencode takes a code change from issue to deployment in fixed, individually visible steps.
Each step can be done by a local LLM (any OpenAI-compatible endpoint such as Ollama, vLLM or
llama.cpp), by a person, or skipped with a reason. Forgejo is the single source of truth: every
task is an issue and every step leaves a comment there. A person approves every plan, performs
every merge and triggers every live deployment. Built with Django, PostgreSQL and Procrastinate;
three services, no Redis, no npm. Version 1.1 is in its first trial run. Documentation and user
interface are in German. Licence: EUPL 1.2. Security issues: see `SECURITY.md`.
