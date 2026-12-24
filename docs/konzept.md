# Grobplan: „Code-Wächter“ – der Code-Guardian-Ablauf als eigene Anwendung mit lokaler KI

## Kontext

Vorbild ist Code Guardian, ein Paket aus Hooks, Skills und Subagenten für Claude Code, das Codeänderungen in festen Schritten absichert (rund 56 Hook-Dateien, 15 Agenten). Die Arbeit läuft dabei verdeckt im Hintergrund einer Sitzung: Intake, Plan, kalter Plan-Review, Freigabe, Umsetzung, Audit-Ebenen, kalter Diff-Review, Deploy-Gate. Dafür braucht es ein großes Modell mit großem Kontext.

Ziel ist eine eigenständige Anwendung, die
- jeden dieser Schritte **einzeln, sichtbar und als Forgejo-Issue dokumentiert** ausführt,
- jeden Schritt wahlweise **von einer KI, von einem Menschen oder gar nicht (mit Grund)** erledigen lässt,
- mit **lokalen Modellen** auskommt: kleiner Kontext und schwächere Modelle werden durch kleine Schritte, gezielt zusammengestellte Eingaben und deterministische Werkzeuge ausgeglichen,
- Forgejo als Datenzentrale nutzt und per SSH die Umgebungen Entwicklung, Integration und Live anspricht, mit **getrennten Rechten je Projekt**,
- eine Projektübersicht und eine kleine Benutzerverwaltung bietet.

Die Anwendung entsteht von Grund auf neu, in einem eigenen Repository.

## Leitprinzipien

1. **Was ein Programm prüfen kann, prüft ein Programm.** Die Hooks von heute (`_cg_regeln_deploy_gate.py`, `_cg_regeln_destructive_command.py`, `_cg_regeln_commit_secret.py`, `_cg_regeln_migration_gate.py`, Symbolverlust, Tests, Linter) werden zu festen Prüfschritten. Die KI bekommt nur die Urteile, die wirklich ein Urteil brauchen.
2. **Ein Schritt bekommt ein Ziel und ein begrenztes Eingabepaket.** Das Paket stellt die Anwendung vorher zusammen (Dateiauswahl über grep, Symbolgraph, Konsumentenliste) und hält dabei ein festes Token-Budget pro Modell ein. Die Ausgabe folgt einem festen JSON-Schema, das bei der Erzeugung per Grammatik erzwungen wird.
3. **Unabhängigkeit entsteht durch die Eingabe.** Der Prüf-Agent bekommt den Plan oder den Diff, aber nicht die Absicht und nicht das Urteil des Autors. Das ist die „Blind-Regel“ aus `cg-plan-reviewer` und `cg-diff-reviewer`.
4. **Forgejo ist das Gedächtnis.** Jeder Schritt hinterlässt einen Kommentar mit Ergebnis, Eingabe-Hash, Modell, Dauer und Ausführendem. Der Status steht als Label am Issue. Wer nur Forgejo sieht, sieht trotzdem den ganzen Verlauf.
5. **Live wird nur durch einen Menschen ausgelöst.** Eine KI kann einen Live-Deploy vorbereiten, ihn aber nie auslösen.

## Architektur (grob)

```
 Browser ──► Web-Oberfläche ──► Orchestrator (Zustandsmaschine je Issue)
                                   │
           ┌───────────────┬───────┼──────────────┬──────────────────┐
           ▼               ▼       ▼              ▼                  ▼
      Forgejo-API     LLM-Gateway  Werkzeug-     SSH-Ausführer      eigene DB
      (Issues, PRs,   (OpenAI-kompat.: Runner    (je Projekt+Umgebung (Nutzer, Rollen,
      Webhooks,       Ollama/vLLM/  (Tests, Lint, eigener Schlüssel,  Projekte, Verbindungen,
      Repo)           llama.cpp)    Gates, Diff)  Befehls-Allowlist)  Lauf-Protokoll)
```

- **Orchestrator:** Pro Aufgabe läuft eine Zustandsmaschine mit den Schritten unten. Jeder Schritt hat die Zustände `offen → läuft → Ergebnis → (freigegeben | zurückgewiesen | übersprungen)`. Jeder Schritt lässt sich neu starten, und zwar mit KI, manuell oder mit einem anderen Modell.
- **Arbeitskopie:** Code-Änderungen entstehen in einem eigenen Zweig in einer isolierten Arbeitskopie. Die Entwicklungsumgebung führt die Änderungen aus und testet sie.
- **Forgejo-Zugang:** Die Verbindung muss ein **Client-Zertifikat (mTLS)** oder einen internen Weg unterstützen. Steht die Forgejo-Instanz hinter einem Schutzsystem wie CrowdSec oder fail2ban, sperrt es sonst die IP der Anwendung. Das ist eine Pflichtanforderung an das Verbindungsmodell.
- **Geheimnisse** wie SSH-Schlüssel und Tokens liegen verschlüsselt in der Anwendung. Ein Agent sieht sie nie, er beantragt nur Aktionen.

## Der Schrittkatalog (aus Code Guardian abgeleitet)

| # | Schritt | Heute in CG | Ausführung |
|---|---|---|---|
| 0 | **Planungs-Chat** → Epic oder Issue in Forgejo | Intake, senior-dev, grill-me | Chat-Agent und Mensch |
| 1 | Triage (Klasse, Sperrliste berührt?) | senior-dev Stage 0, Trivial-Schranke | Regeln plus KI-Vorschlag |
| 2 | Erkundung: Was gibt es schon? | `cg-scout` | Werkzeuge plus kleine KI |
| 3 | Planentwurf mit Akzeptanzkriterien | PLAN MODE, P1–P7 | KI oder Mensch |
| 4 | **Kalter Plan-Review** (unabhängig) | `cg-plan-reviewer` | eigene KI-Instanz, blind |
| 5 | Offene Entscheidungen als Checkliste im Issue | grill-me, DECISION GATE | Mensch |
| 6 | Plankorrektur | – | Mensch oder KI, danach zurück zu 4 |
| 7 | **Freigabe des Plans** | ExitPlanMode | nur Mensch |
| 8 | Umsetzung, Schritt für Schritt, je Schritt ein Beweis-Kommando | BUILD MODE, Schritt-Takt | KI oder Mensch auf Zweig |
| 9 | Mechanische Prüfungen (Tests, Lint, Symbolverlust, Secrets, Migration) | Hooks, Tools | nur Programm |
| 10 | Audit-Ebenen: DB, Logik, Effizienz, Redundanz, Security, Self-Slop | `cg-audit-layer` ×6 | je Ebene ein kleiner Agent |
| 11 | **Kalter Diff-Review** | `cg-diff-reviewer` | eigene KI-Instanz, blind |
| 12 | Befunde zusammenführen, gegen Befunde prüfen | `cg-befund-*` | KI; bestätigt → zurück zu 8 |
| 13 | Pull Request und menschliches Review/Merge | – | Mensch |
| 14 | Deploy auf die Integration plus Smoke-Tests | DEPLOY GATE | Programm, ausgelöst vom Menschen oder automatisch |
| 15 | **Deploy auf Live** | DEPLOY GATE | nur Mensch |
| 16 | Rückblick (Was hat gehakt?) | session-retro | KI, optional |

Ein Fehlerbericht bekommt eine eigene Kette nach dem DEBUG MODE (Sammeln → Ursache → zwei Wege → Validieren → Fix) und mündet ab Schritt 8 in dieselbe Kette.

## Benutzer, Rechte, Übersicht

- **Rollen je Projekt:** Admin, Projektleitung (gibt frei, darf Live), Entwickler (startet Schritte, darf Integration), Leser.
- **Rechte je Umgebung:** Wer darf welche Umgebung ansprechen, und welche Befehle sind erlaubt (Allowlist)?
- **Projektübersicht:** Aufgaben je Phase (Kanban nach Schritt), welcher Stand auf welcher Umgebung läuft, laufende KI-Schritte, offene Freigaben, Prüfquote.

## Ausbaustufen

- **M0 Spike (zuerst!):** Wir messen das gewählte lokale Modell an drei echten Schritten: Plan-Review, eine Audit-Ebene, Diff-Review. Dafür nehmen wir alte Fälle mit bekanntem Ergebnis aus `.code-guardian-evidence`. Das Ergebnis bestimmt, wie fein die Schritte geschnitten werden müssen.
- **M1 Gerüst ohne KI:** Benutzer, Projekte, Forgejo-Anbindung, Issue-Vorlagen, Zustandsmaschine, alle Schritte manuell. Schon damit ist der Prozess transparent.
- **M2 Planungskette mit KI:** Schritte 0 bis 7.
- **M3 Umsetzung:** Arbeitskopie, Entwicklungsumgebung per SSH, mechanische Prüfungen (8 und 9).
- **M4 Prüfkette:** Schritte 10 bis 12.
- **M5 Deploy-Kette:** Integration und Live mit Gates (13 bis 15).
- **M6 Übersicht, Rückblick, Kennzahlen.**

## Entscheidungsprotokoll

- **E1 Hardware:** Ein Dell Pro Max mit 128 GB. Annahme: die GB10-Variante (Grace Blackwell) mit gemeinsamem Speicher, Klasse DGX Spark. Darauf passen Modelle bis etwa 120B, bevorzugt MoE (gpt-oss-120b, Qwen3-MoE), und es sind 64k–128k Kontext möglich. Die Speicherbandbreite (~273 GB/s) begrenzt aber die Geschwindigkeit. Folge: Die Länge des Kontexts ist weniger das Problem als der **Durchsatz**. Die Schritte laufen nacheinander in einer Warteschlange, und lange Eingaben werden vorab gekürzt. Pro Schritt ist das Modell wählbar. Ob die Annahme stimmt, zeigt M0.
- **E2 Produktcharakter:** Ein **allgemeines Produkt**, unabhängig von unserer Infrastruktur und auch für andere nutzbar. Folgen:
  - Forgejo-Verbindungen sind frei konfigurierbar: URL, Bot-Token, optional ein Client-Zertifikat (mTLS), optional ein Proxy. Gitea-kompatibel, soweit die API das hergibt.
  - LLM-Anbieter sind frei eintragbar (alles, was OpenAI-kompatibel ist).
  - Installation per Docker Compose, keine fest eingebauten Pfade oder Hosts.
  - Ratenbegrenzung und Backoff zu Forgejo sind eingebaut, damit Sicherungen wie fail2ban oder CrowdSec beim Betreiber nicht anschlagen. Das ist eine Lehre aus Sperren im eigenen Betrieb.
  - Unsere Instanz wird der erste Betreiber, aber nur über die Konfiguration.
- **E3 Arbeitsort:** Pro Projekt wählbar.
  - Standard ist eine **Sandbox der Plattform**: ein Wegwerf-Container mit Klon, Zweig und Push.
  - Alternativ arbeitet die KI **auf der Dev-Umgebung per SSH**. Dann gelten eine Befehls-Allowlist, ein eigenes Arbeitsverzeichnis je Aufgabe (wie ein git worktree) und ein Verbot, Dateien außerhalb dieses Verzeichnisses zu ändern.
  - Beide Varianten setzen dieselbe Schnittstelle `Arbeitsplatz` um (Datei lesen/schreiben, Befehl ausführen, Diff, Push). Der Orchestrator kennt nur diese Schnittstelle.
- **E4 Anmeldung:** Login über Forgejo per OAuth2. Die Anwendung führt nur ihre eigenen Rollen je Projekt. Sichtbar ist ein Projekt nur, wenn der Nutzer im Forgejo-Repo mindestens Leserechte hat. Schreibende Aktionen in Forgejo laufen über das Bot-Konto des Projekts und werden mit dem auslösenden Menschen im Kommentar vermerkt.
- **E5 Form in Forgejo:** Pro Aufgabe ein Issue. Jeder Schritt schreibt einen strukturierten Kommentar, der lesbar ist und zusätzlich einen maschinenlesbaren Block enthält. Der aktuelle Schritt steht als Label `schritt/<name>`, der freigegebene Plan in der Issue-Beschreibung. Ein Epic führt seine Unter-Issues als Checkliste.
- **E6 Stack: Django (Kern separat).** Die Vorgaben des Eigentümers: langfristig pflegeleicht, extrem stabil, mehr Aufwand beim Aufbau ist in Ordnung. Daraus folgt:
  - **Django-LTS-Linie** mit planbarer Deprecation-Policy. FastAPI ist noch 0.x und hängt an Pydantic-Brüchen. Weniger Eigenbau heißt weniger Pflege.
  - **Wenige bewegliche Teile:** PostgreSQL ist zugleich Datenbank und Job-Warteschlange (Procrastinate). Es gibt kein Redis und keinen Broker. Die Oberfläche läuft mit htmx ohne npm-Build-Kette.
  - **Ausfallfester Kern:** Jeder Schrittwechsel ist eine DB-Transaktion. Schritte sind idempotent und laufen nach einem Absturz oder Neustart an der richtigen Stelle weiter. Forgejo-Schreibvorgänge laufen über eine Ausgangs-Warteschlange (Outbox) mit Wiederholung, sodass ein Forgejo-Ausfall keinen Schritt verliert.
  - **Abhängigkeiten** sind fest gepinnt mit Lockfile. Updates kommen nur über einen eigenen, getesteten Durchlauf.
  - **Hohe Testabdeckung des Kerns** (Zustandsmaschine, Gates) mit eigenschaftsbasierten Tests (Hypothesis, wie im pyqa-Ritual).

  Abwägungstabelle zur Begründung:

  | | Django | FastAPI | Wagtail |
  |---|---|---|---|
  | Benutzer, Rollen, Admin-Oberfläche | eingebaut (Auth, Admin, Rechte) | alles selbst bauen | wie Django, dazu Redaktions-Rollen |
  | Forgejo-OAuth | django-allauth hat einen Gitea-Provider, der mit Forgejo kompatibel ist (seit E24 vom 07.12.2026 nicht mehr benutzt: Die Anwendung setzt die Anmeldung selbst um) | authlib, Verdrahtung von Hand | wie Django |
  | Datenmodell, Migrationen | ORM plus Migrationen eingebaut | SQLAlchemy plus Alembic | wie Django |
  | Streaming-Chat, viele parallele LLM- und SSH-Aufrufe | ASGI/async geht, ist aber nicht Djangos Stärke; die schwere Arbeit liegt ohnehin im Worker | async von Grund auf, die Stärke von FastAPI | wie Django |
  | Hintergrund-Jobs | Celery, Procrastinate (Postgres) oder django-tasks | dieselben ohne Django-Bindung | wie Django |
  | Passt zum Fachgebiet? | ja: Verwaltungs- und Workflow-Anwendung | ja, aber mehr Eigenbau | nein: Wagtail ist ein Seiten-CMS, und sein Workflow-System dient der Freigabe von Seiten, nicht von Code-Schritten |

  **Entschieden: Django mit htmx, PostgreSQL und Procrastinate als Worker.** Die „kleine Benutzerverwaltung“, die Projekt- und Verbindungsverwaltung und die Rechte gibt es damit fast geschenkt.
  - Der Kern (Zustandsmaschine, Schritt-Definitionen, Eingabepakete, LLM-Gateway, Arbeitsplatz-Schnittstelle) wird als **reines Python-Paket ohne Django-Abhängigkeit** gebaut. Django ist nur die Hülle für Oberfläche, Datenbank und Rechte. So bleibt der Kern testbar, und die Code-Guardian-Werkzeuge lassen sich einbinden.
  - Der Streaming-Chat (Schritt 0) läuft über SSE an einer async-View.
  - Wagtail lohnt sich nicht. Das wäre erst anders, wenn Doku-Seiten ein Kernprodukt würden.
- **E7 Deploy:** Jedes Projekt legt Skripte ins Repo, z. B. `.waechter/deploy.sh <umgebung> <commit>` und `.waechter/smoke.sh <umgebung>` (Ordnername seit E20: `.schwabencode/`). Die Anwendung ruft sie per SSH auf der Zielumgebung auf und protokolliert Ausgabe, Exit-Code und den eingespielten Commit. Den Live-Aufruf löst nur ein Mensch mit der Rolle Projektleitung aus. Eine Änderung an `.waechter/deploy.sh` zählt als Sperrlisten-Änderung (zweiter Prüfarm, wie bei CG).
- **E8 Verbreitung:** Open Source, selbst installiert, eine Instanz pro Organisation, also ohne Mandanten-Trennung. Die Lizenzwahl (AGPL oder EUPL) treffen wir vor der ersten Veröffentlichung.
- **E9 Schrittdefinitionen:** Eine Schrittdefinition besteht aus Prompt, Ausgabeschema, Modell, Token-Budget und den Regeln, nach denen das Eingabepaket zusammengestellt wird. Die Standardsätze liegen als versionierte Dateien in der Anwendung. Ein Projekt kann einzelne Schritte in `.waechter/schritte/` (seit E20: `.schwabencode/schritte/`) überschreiben, und jeder Lauf vermerkt die benutzte Version (Hash) im Issue-Kommentar. Als Ausgangsmaterial dienen die Agenten-Beschreibungen von Code Guardian (`cg-*.md`) und seine Modus-Dateien. Sie werden für kleinere Modelle **gekürzt und in Einzelfragen zerlegt**, nicht 1:1 übernommen.
- **E10 Manuelle Ausführung:** Über ein Formular in der Anwendung. Der Mensch sieht dasselbe Eingabepaket wie die KI und füllt dieselben Felder aus, die das Ausgabeschema vorgibt. Das Ergebnis landet im gleichen Kommentarformat in Forgejo. Bei Code-Schritten meldet der Mensch „Zweig/Commit X fertig“, und die mechanischen Prüfungen laufen genauso wie bei der KI. Die Folge: KI und Mensch sind im Verlauf gleichwertig und vergleichbar.

### Entscheidungen vom 07.12.2026 (E11–E22)

Diese Entscheidungen hat der Eigentümer in der Planungssitzung vom 07.12.2026 getroffen. Sie machen den Plan so vollständig, dass ein Agent das Gesamtsystem ohne Rückfragen bauen kann. Die Feinspezifikation dazu liegt in `docs/spec/`.

- **E11 Umgang mit der Messung M0: entkoppeln.** Der Bau-Agent baut das Messwerkzeug und danach das ganze System gegen eine eingebaute Schein-KI mit festen Antworten. Modell und Schrittgröße sind reine Einstellungen (Modellprofile, Token-Budgets). Die Messung fährt der Eigentümer, sobald das Gerät bereitsteht, und trägt das Ergebnis ein, ohne dass Code geändert wird. Begründung: Der Bau darf nicht an der Erreichbarkeit eines Geräts hängen. Preis: Die mitgelieferten Prompts sind bis zur Messung ungeprüfte Erstfassungen.
- **E12 Schrittkette: fest im Programm.** Reihenfolge, Rücksprünge und Freigaberechte stehen als eine geprüfte Tabelle im Kern. Projekte überschreiben je Schritt nur den Inhalt (Prompt, Modellprofil, Budget, Wiederholungen, Zeitlimit) und dürfen Schritte nach festen Regeln mit Grund überspringen. Kein Projekt kann die Plan-Freigabe, die mechanischen Prüfungen oder die Live-Freigabe herausverdrahten. Begründung: Die Sicherheitsregeln lassen sich nur an einer festen Tabelle beweisen. Aus Archon übernommen sind nur die Felder Wiederholung, Zeitlimit, Budget und der Rücksprung bei Ablehnung.
- **E13 Testkorpus: gebaute Fälle öffentlich, echte Fälle privat.** Neuer Fakt vom 07.12.2026: In den Belegordnern `.code-guardian-evidence/` liegen nur 3 Diff-Review-Fälle aus einem Projekt, kein Plan-Review und kein Audit-Bericht, und sie enthalten interne Servernamen. Deshalb entsteht ein öffentliches Korpus aus kleinen Beispielprojekten mit gezielt eingebauten Fehlern, sauberen Gegenproben und einem zurückgehaltenen Teil. Zusätzlich liest ein Werkzeug echte Fälle aus Claude-Code-Sitzungsprotokollen aus. Diese bleiben in einem privaten Ordner außerhalb des Repos.
- **E14 KI-Umsetzung in Schritt 8: eigene kleine Arbeitsschleife.** Die Anwendung bringt fünf feste Werkzeuge mit (lesen, suchen, ändern, benannten Befehl ausführen, fertig melden) und führt die KI Planschritt für Planschritt, mit Obergrenzen für Runden und Zeit. Kein fremdes Programmierwerkzeug. Begründung: E6, wenige Abhängigkeiten.
- **E15 Sandbox: Sandbox-Rechner per SSH.** Die Anwendung startet Container über SSH auf einem eingetragenen Sandbox-Rechner unter einem Konto ohne Verwaltungsrechte (Podman ohne Root oder Docker). SSH ist der einzige Ausführungsweg für Sandbox, Dev-Umgebung und Deploy. Die Anwendung bekommt nie den Steuerkanal eines Container-Dienstes.
- **E16 Wer führt: die Anwendung führt, Forgejo spiegelt.** Der gültige Stand steht in der Datenbank der Anwendung. Von Hand geänderte Schritt-Etiketten setzt die Anwendung zurück und schreibt einen Hinweis-Kommentar. Ein geschlossenes Issue pausiert die Aufgabe. Freie Kommentare von Menschen erscheinen als Notizen. Ein Befehl stellt eine verlorene Datenbank aus den Forgejo-Kommentaren wieder her. Einzige beobachtete Forgejo-Tatsache mit Wirkung auf die Kette ist der Merge des Pull Requests (Schritt 13).
- **E17 Planungs-Chat: darf im Repo lesen und suchen**, auf einer frischen Kopie des Hauptzweigs. Ändern und Ausführen sind ausgeschlossen. Je Projekt abschaltbar.
- **E18 Benachrichtigung: Forgejo-Erwähnung und Eingangsliste, dazu anschließbare Kanäle.** Der Schritt-Kommentar nennt die Zuständigen mit `@name`, und die Anwendung führt eine Liste „wartet auf mich“. Zusätzlich gibt es eine Kanal-Schnittstelle für externe Dienste. Mitgeliefert und jeweils optional: E-Mail (SMTP), Telegram, allgemeiner Webhook.
- **E19 Lizenz: EUPL 1.2.** Das schließt die offene Lizenzfrage aus E8.
- **E20 Name: Schwabencode.** Anzeigename „Schwabencode“, technischer Kurzname `schwabencode`. Der Ordner im Projekt-Repo heißt `.schwabencode/`, die Kommentarmarke `schwabencode`. Das ersetzt `.waechter/` in E7 und E9. Das Arbeitsverzeichnis `code-waechter` wird vorerst nicht umbenannt.
- **E21 Bot-Zugang: zwei Schlüssel je Projekt.** Der Kommentar-Schlüssel darf nur Issues, Kommentare und Etiketten schreiben. Der Code-Schlüssel darf Zweige hochladen und Pull Requests anlegen. KI-Prüfschritte laufen nur mit dem Kommentar-Schlüssel. Das verfeinert E4.
- **E22 Umfang des Baus: Hauptkette und Fehlerkette.** Die Fehlerkette (Sammeln, Ursache, zwei Wege, Validieren, Freigabe des Fixplans) mündet in Schritt 8 der Hauptkette. Aufräumen und Datenauswertung sind nicht Teil dieses Bauplans.

Ohne eigene Nummer nach Leitlinie und Konvention festgelegt, jeweils begründet in `docs/spec/`: Forgejo-Abgleich nur per Abfrage im festen Takt (keine Webhooks), SSH über den OpenSSH-Client des Systems, HTTP über httpx, strukturierte Ausgabe über das JSON-Schema-Feld mit Nachprüfung im Programm, Oberfläche Deutsch über Djangos Übersetzungsmechanik, Deploy auf die Integration je Projekt einstellbar (Standard von Hand), Projektbefehle in `.schwabencode/projekt.toml`.

### Entscheidungen vom 07.12.2026, zweite Sitzung (E23–E28)

Drei Auslegungen aus der Feinspezifikation (E23–E25) und drei Fragen aus der fünften und sechsten Prüfrunde (E26–E28), die der Eigentümer am 07.12.2026 einzeln entschieden hat.

- **E23 Umfang von E12: bestätigt in der weiten Fassung.** Ein Projekt darf je Schritt außer Prompt, Modellprofil, Budget, Wiederholungen und Zeitlimit auch den voreingestellten Ausführer (`vorgabe_ausfuehrer`), die Temperatur (`modell.temperatur`) und die Grenzen der Arbeitsschleife (`schleife.*`) überschreiben (`docs/spec/05-schrittdefinitionen.md` Abschnitt 9). Begründung: Keines dieser Felder ändert die Kette, die Pflichtschritte oder wer annehmen darf, und `vorgabe_ausfuehrer` kann nur eine Art wählen, die die Kette für den Schritt erlaubt. Das präzisiert E12.
- **E24 Anmeldung: eigener OAuth2-Ablauf, django-allauth entfällt.** Die App `konten` setzt die Anmeldung über Forgejo mit zwei Ansichten selbst um (Weiterleitung mit `state` und PKCE, Rückkehr mit Code-Tausch). Beide Anfragen an Forgejo laufen über den eigenen Client mit Client-Zertifikat, Ratenbegrenzung und Schutzschalter (`docs/spec/04-forgejo.md` Abschnitt 1). Begründung: Leitlinie wenige Abhängigkeiten. Es war ungeprüft, ob django-allauth seine Anfragen über diesen Client leiten kann, und ohne das riskiert eine Instanz hinter Zertifikatszwang bei jeder Anmeldung eine Sperre. Der Ersatzweg mit Prüfung in B0 hätte die Entscheidung dem Bau-Agenten überlassen und zwei Wege in den Dokumenten gehalten. Das ändert die Zeile „Forgejo-OAuth“ in der Abwägung zu E6 und verfeinert E4.
- **E25 Keine Wiederholung verlassener Schritte: bestätigt.** Es gibt kein Ereignis, das einen schon verlassenen, automatisch angenommenen Schritt noch einmal laufen lässt. Eingegriffen wird an der nächsten Station, die ein Mensch entscheidet: Plan-Freigabe mit Grund zurückweisen, Befunde entscheiden, Pull Request schließen oder Aufgabe abbrechen. Ein noch aktueller Schritt lässt sich neu starten (`docs/spec/03-zustandsmaschine.md` Abschnitt 5). Begründung: Jeder Rücksprung müsste Zähler, Befunde und Unterläufe mitführen und wäre eine zweite, selten geübte Kette. Genau diese Stelle hat in den Prüfrunden die meisten Folgefehler erzeugt. Später erweiterbar, falls es im Betrieb fehlt.
- **E26 Wiederherstellung aus Forgejo: zwei Lücken werden zugegeben, nicht geschlossen** (07.12.2026, nach der fünften Prüfrunde). Entscheidungen von Menschen zu einzelnen Befunden stehen in keinem Maschinenblock und sind nach einer Wiederherstellung neu zu treffen. Ein Issue, dessen freigegebener Plan wegen der Größengrenze des Blocks ausgelassen wurde, wird nicht wiederhergestellt, der Bericht nennt es, und es wird über „Aufgabe aus Issue“ neu übernommen (`docs/spec/04-forgejo.md` Abschnitt 10). Begründung: Beides betrifft nur den Notfall. Neue Blockfelder hätten neue Folgefehler gebracht. Das schränkt E16 ein. Später erweiterbar.
- **E27 Sichtbarkeit bei Projekten auf einer anderen Forgejo-Instanz: nur über Rollen** (07.12.2026, nach der sechsten Prüfrunde). Liegt ein Projekt nicht auf der Instanz, über die man sich anmeldet, entfällt die Prüfung der Leserechte im Repo, und sichtbar ist das Projekt für jeden mit einer Rolle darin (`docs/spec/09-oberflaeche-und-rechte.md` Abschnitt 2). Begründung: Das Token der Anmeldung gilt auf der fremden Instanz nicht. Bekanntes Risiko: Wer dort die Leserechte verliert, sieht das Projekt weiter, bis ein Admin die Rolle entzieht. Das ist eine Ausnahme zu E4.
- **E28 Drei Präzisierungen älterer Entscheidungstexte** (07.12.2026, nach der sechsten Prüfrunde). Es gilt jeweils die Lesart der Spezifikation. Zu E16: Außer dem Merge wirken auch ein von Hand geänderter Kopf und das Schließen des Pull Requests auf die Kette (`docs/spec/03-zustandsmaschine.md` Abschnitt 5). Zu E21: „Nur mit dem Kommentar-Schlüssel“ heißt, dass ein KI-Prüfschritt nichts hochladen und keinen Pull Request anlegen kann. Den Code holt der Worker für jeden Lauf mit dem Code-Schlüssel in den Spiegel, die KI sieht keinen Schlüssel. Zu E3: Der Arbeitsplatz lädt nicht selbst hoch. Er liefert seine Commits als Bündel, hochgeladen wird nur aus dem Spiegel im Worker, damit der Code-Schlüssel den Worker nie verlässt (`docs/spec/07-arbeitsplatz.md`). Begründung: Die Spezifikation ist an allen drei Stellen die sicherere Fassung.

### Entscheidung vom 12.12.2026 (E29)

- **E29 Bauverfahren: erst fertig bauen, dann umfangreich testen** (12.12.2026, Eigentümer: „Da wir ein komplett neues Produkt bauen, halte ich die aktuelle Vorgehensweise nicht für sinnvoll. Lass es uns fertig bauen und dann umfangreiche Tests machen, anstatt die ganze Zeit zu testen.“).
  - Die Baustufen werden nach ihren Abhängigkeiten gebaut, unabhängige parallel. Die Abnahme aller Stufen nach `docs/spec/00-bauauftrag.md` Abschnitt 4 kommt gesammelt in einer Testphase am Ende. Das ersetzt Regel 12 dort („eine Stufe beginnt erst, wenn die vorige abgenommen ist“).
  - Tests entstehen weiter mit dem Code (Regel 13). Es entfällt nur das Prüfritual um jeden einzelnen Schritt.
  - `main` bekommt erst nach der Testphase den grünen Stand (Regel 14 bleibt).
  - Unverändert gelten Regel 6 (nie aufgeweicht), die Grenzen der Bauumgebung (Regeln 7–11), E1–E28 und die Spezifikation.
  - Die Masken entwirft eine eigene Sitzung als Bilder. Eingebaut werden sie nach dem Bau der Funktionen, vor der Testphase.

### Entscheidung vom 15.12.2026 (E30)

- **E30 Schutzgegenstand der Geheimnisse** (15.12.2026, Eigentümer, Auswahl im Leitstand: „Satz aufnehmen, E30“).
  - `docs/spec/01-architektur.md` Abschnitt 8 bekommt nach der Regel „Entschlüsselt wird nur im Worker …“ den Satz: Die Regel schützt gespeicherte Geheimnisse vor den Code-Wegen von `web` und vor dem KI-Agenten. Schutz gegen ein kompromittiertes `web` ist nicht zugesagt, `web` hält den Datenschlüssel wegen der zwei Ausnahmen. `docs/spec/13-betrieb.md` ergänzt: `datenschluessel_wechseln` läuft im Worker-Container. Keine bestehende Zeile ändert sich.
  - Begründung (Kernanalyse der Grenze web/Worker vom 15.12.2026): Die Spezifikation legte fest, *wo* entschlüsselt wird, aber nicht, *gegen wen* das schützt. Die Prüfrunden zum Feldtyp und zur web-Entschlüsselung setzten deshalb immer stärkere Gegner an, bis zu einem Einbruch in `web`. Dagegen hilft in dieser Architektur auch eine Schlüsseltrennung nicht, weil `web` das Ziel eines Tokens (Adresse, Proxy) einstellt. Für ein solches Bedrohungsmodell gab es in Spezifikation und Konzept keine Grundlage. Akteur der Regel ist der KI-Agent („Ein Agent sieht sie nie“, oben) und jeder Code-Weg von `web`.
  - Folge: Die Schlüsseltrennung (zwei Schlüssel, öffentlicher Schlüssel für `web`) ist zurückgezogen. Schutz gegen einen Einbruch in `web` wäre eine eigene Grundsatzentscheidung mit eigenem Boden (vom `web` unabhängige Freigabe der Ziele im Worker).
  - Begründung: Bei einem neuen Produkt ohne Bestand und Nutzer kostet die Prüfung jedes kleinen Schritts mehr, als sie schützt. Gemessen waren rund 55 Minuten je Schnitt von etwa 150 Zeilen. Die Sicherheit kommt aus der vollständigen Abnahme am Ende.
  - Umsetzung im Bauplan des Leitstands (außerhalb des Repos).

### Entscheidung vom 15.12.2026 (E31)

- **E31 Urteil des Ausgangsnetzes ohne Lesart** (15.12.2026, Eigentümer, Auswahl im Leitstand: „Skelett: A“).
  - Grundsatz neben E30: Das Ausgangsnetz schützt die Ausgänge nach außen gegen Text, der an der Senke vorbeigelaufen ist, und sein Urteil hängt von keiner Lesart des Texts ab.
  - Konvergenzkriterium für Änderungen an Senke und Netz: Funde kommen nur hinzu, gegenüber jeder Lesart. Ein Stand, der einen Wert in irgendeiner Lesart des Texts freigibt, den ein früherer Stand in dieser Lesart gesperrt hat, ist ein Rückschritt.
  - Begründung (Kernanalyse der Normalform vom 15.12.2026): Nach einer Zeilenfalte ist ein `+` oder `-` Diff-Präfix oder Datenzeichen. Das lässt sich aus dem Text allein nicht entscheiden. Jede Normalform, die je Falte entscheidet, deckt nur einen Teil der Lesarten ab. Deshalb fand jede Prüfrunde einen Text, dessen Wert nur in den übrigen Lesarten stand. Am Boden widersprachen sich zwei Annahmen: keine Wahl je Falte bauen (A1043) und jeder Fund des Vorstands bleibt (A1048). Ein früherer Stand hatte einen solchen Fall nur zufällig gesperrt, über die Schwärzung anderer Werte.
  - Folge: Senke und Netz prüfen zusätzlich eine Sicht ohne Entscheid, das Skelett. Darin fallen die Falten und danach jedes `+` und `-` weg, im Text und in den Formen. Alle Lesarten haben dasselbe Skelett. Die Lesarten und der Entscheid je Falte entfallen. Gemessen über 28 872 Texte: keine neuen Fehlalarme, Laufzeit etwa 240–440 ms mehr je MB. Die Laufzeit bei einem gerahmten Wert wird vor dem Bau gemessen.
  - Umsetzung im Bauplan des Leitstands (außerhalb des Repos). Die Spezifikation ändert sich nicht.

### Entscheidung vom 15.12.2026 (E32)

- **E32 Doku-Standard** (15.12.2026, Eigentümer, Auswahl im Leitstand: „v002/S1 Freigeben wie empfohlen“). Volldokument: `docs/entscheidungen/E32-doku-standard.md`, Regelwerk: `docs/ARBEITSREGELN.md`.
  - D1: Ein Standard gilt für beides, für das Werkzeug selbst und für die Werkzeuge, die damit gebaut werden. Eigentümer: „Im Grunde beides. Wir müssen das Tool selbst sauber dokumentieren, aber dann auch die Tools die wir mit dem Tool bauen. Wir brauchen maschinenlesbare, menschenlesbare Doku, Anleitungen für Anwender, es müssen alle getroffenen Entscheidungen und wichtige Gespräche dokumentiert werden. In beiden Fällen.“ Die Produktseite ist ein eigenes Thema.
  - D2: Umfangreiche Doku für Menschen ist ausdrücklich gewollt. Eigentümer: „Mir ist umfangreiche menschenlesbare Doku wichtig.“
  - D3: Der Standard gilt ab sofort im laufenden Bau und wird in der Vertragsfassung G-001 v002 verankert (Auswahl „Jetzt, im Vertrag“).
  - D4: Keine Chatverläufe. Gespräche werden als eigens angefertigte Protokolle festgehalten, im Projekt selbst knapper als später im Werkzeug. Eigentümer: „Nein, keine Chatverläufe, nicht so detailliert. Es müssen immer separate, extra dafür angefertigte Protokolle sein. Im Projekt Schwabencode selbst noch weniger genau, als dann innerhalb des Tools.“
  - D5: Ab E32 bekommt jede Grundsatzentscheidung ein Volldokument. E1–E31 bleiben unverändert und bekommen je einen datierten Nachtrag „Neu zu bewerten, falls …“, ohne nachträglich erfundene Alternativen. Die Bauentscheidungen (A-Nummern) bleiben eine Tabelle, dazu kommt je Baustufe eine lesbare Zusammenfassung. Entscheidungen des Leitstands, die das Projekt betreffen, werden als Protokoll erwähnt (Auswahl „Ab E32 voll, Rest lesbar“).
  - D6: Das Benutzerhandbuch wächst je Baustufe mit. Jedes Kapitel wird in der Testphase T (E29) an der laufenden Anwendung nachvollzogen (Auswahl „Wachsend je Baustufe“).
  - D7: Ein einziges Rückblick-Dokument „Baugeschichte 03.12. bis 15.12.2026“, als nachträglich gekennzeichnet, jede Aussage mit Quelle, ohne Infrastrukturdetails. Ab dann läuft das Tagebuch (Auswahl „Ein Rückblick-Dokument“).
  - D8: Ablage der Planung im Belegordner und in der Aufgabenliste des Orchestrators, kein neues Forgejo-Repo (Auswahl „Belegordner + Aufgabenliste“).
  - Begründung: Gemessen am 15.12.2026 war die Übergabe drei Tage und 144 Commits alt und nannte E30 und E31 nicht, das README nannte noch B0 als Stand, die Baugeschichte stand nur außerhalb des Repos, und keine Entscheidung E1–E31 sagte, wann sie neu zu bewerten ist. Die Spezifikation ist ein Bauvertrag für Agenten, keine Doku für Menschen. Vorbild ist ein werkzeugneutrales Doku-Regelwerk mit Dokumentarten, je einem Auslöser, Grundregeln, Prüfskript und Probe. Nicht übernommen: Gesprächsverläufe (D4), Umfangsstufen, Zeigerdateien für andere Werkzeuge, persönliche Übergaben.
  - Umsetzung in den Schritten S1 bis S8 des Plans im Belegordner, Prüfung mit `make doku`. Die Sammeldateien `docs/uebergabe.md` und `CHANGELOG.md` pflegt nur der Orchestrator beim Fast-Forward auf den Bauzweig.

### Entscheidung vom 15.12.2026 (E33)

- **E33 Doku-Bausteine im Produkt** (15.12.2026, Eigentümer, jede Frage einzeln gestellt). Volldokument: `docs/entscheidungen/E33-doku-bausteine.md`. Baut auf E32 auf.
  - P1: Die Doku liegt als Dateien im Repo des betreuten Projekts und kommt nur über den Zweig der Aufgabe hinein, also durch Merge durch einen Menschen. Die Schrittkommentare im Issue bleiben der Spiegel. Kein Wiki. Auswahl: „Repo, über den Zweig“
  - P2: Was ins Repo soll, entsteht vor dem Pull Request. Der Changelog-Eintrag ist eine Datei je Aufgabe. Das Deploy schreibt keine Datei, sein Kommentar nennt die live gegangenen Einträge. Lehren aus dem Rückblick werden Vorschläge. Wer übernimmt, startet eine Doku-Aufgabe durch die normale Kette. Auswahl: „Vor dem PR, Lehren als Vorschlag“
  - P3: Kein neuer Schritt in der Kette. Protokoll und Entscheidung füllt das Programm aus Formulardaten in Vorlagen. Prosa (Tagebuch, Changelog, Handbuch) ist ein Pflicht-Planschritt. Auswahl: „Kein neuer Schritt“
  - P4: Sechs Arten: Protokoll, Entscheidung, Tagebuch, Changelog-Eintrag, Handbuchkapitel, Lehre. Auswahl: „Die sechs Kernarten“
  - P5: Das Chat-Protokoll ist ausführlich und fest: Rückfragen mit den Antworten zusammengefasst, Aussagen mit Gewicht im Wortlaut, verworfene Richtungen mit Grund, gesichtete Code-Stellen. Kein Schalter, kürzer nur über die Vorlage. Kein Chatverlauf. Auswahl: „Ausführlich, fest“
  - P6: Die neue Prüfung `doku` in Schritt 9 ist sperrend. Ein Projekt schaltet einzelne Arten in `projekt.toml` mit Grund ab, sichtbar im Kommentar. Auswahl: „Sperrend, mit Ausweg“
  - P7: Vorlagen werden mitgeliefert und lassen sich unter `.schwabencode/vorlagen/` mit freiem Text überschreiben. Die Pflichtüberschriften stehen fest im Programm. Auswahl: „Text frei, Pflicht fest“
  - P8: Die Ablageorte sind in `projekt.toml` einstellbar und haben Vorgaben. Auswahl: „Einstellbar, mit Vorgabe“
  - P9: Eigenes Ziel G-002 nach Abnahme von G-001. Jetzt nur E33 und der abgelegte Plan. Auswahl: „Eigenes Ziel nach B10“
  - P10: Ablage wie beim Doku-Standard (E32): Belegordner und Aufgabenliste des Orchestrators. Auswahl: „Wie beim Doku-Standard (E32): Belege + Liste“
  - P11: (Nach dem kalten Review gestellt.) Die Doku-Pfade fehlen im Diff von Audit und Diff-Review, in der 300-Zeilen-Zählung und in der Planabdeckung. Protokoll und Entscheidung legt das Programm im Doku-Planschritt in die Arbeitskopie, ohne eigenen Commit. Den Inhalt prüft der Mensch beim Merge, Vollständigkeit und Form prüft Prüfung `doku`. Auswahl: „Doku-Pfade für Prüfer ausblenden“
  - Dazu sieben Annahmen des Planers, mit der Freigabe des Plans bestätigt und einzeln widersprechbar. Sie stehen im Volldokument.
  - Begründung: Nach D1 aus E32 soll derselbe Standard auch für die Projekte gelten, die Schwabencode betreut. E33 legt fest, welche Doku das Produkt in einem betreuten Projekt anlegt, wo sie liegt, wer sie schreibt und wie sie geprüft wird. Gemessen am 15.12.2026 auf dem Bauzweig `88c17b0`, vom kalten Review bestätigt: Ins Repo eines betreuten Projekts schreibt Schwabencode nur über den Zweig der Aufgabe und den Pull Request, den ein Mensch mergt, und Schwabencode benutzt keinen Endpunkt für ein Wiki oder für Dateien, siehe Spezifikation 04 §2 (P1). Die Kette ist eine feste Tabelle (E12) mit den Eigenschaftstests R1–R12 (P3). Audit und Diff-Review sind blind für `issue_text, chat, plan, erkundung, autor_urteil`, sehen aber alles, was im Diff steht, und Klasse trivial ohne Diff-Review gilt nur bis 300 geänderte Zeilen, gezählt über alle Dateien (P11). E22 begrenzt G-001 auf Haupt- und Fehlerkette (P9).
  - Folge: E33 erweitert E22 um ein eigenes Ziel G-002 nach G-001, die Tabelle der Kette (E12) bleibt unverändert.
  - Umsetzung: Phase 0 jetzt, nur Doku: dieser Eintrag, das Volldokument, eine Zeile in der Übergabe, die der Orchestrator beim Fast-Forward schreibt, und ein Vorschlag für den Zielvertrag G-002 im Belegordner. Spezifikation und Bau folgen als Ziel G-002 nach Abnahme von G-001.

## Noch offen (blockiert den Bau nicht)

- **E1 ist weiter unbestätigt:** Ist das Gerät die GB10-Variante, und welche LLM-Laufzeit und welche Modelle laufen darauf? Wegen E11 blockiert das nichts mehr. Die Antwort liefert die Messung nach `docs/spec/11-messung-m0.md`.
- Die mitgelieferten Prompts sind ungeprüfte Erstfassungen, bis die Messung gelaufen ist (E11).
- Der Name „Schwabencode“ ist nicht auf Verwechslung mit bestehenden Produkten oder Marken geprüft. Das ist vor der ersten Veröffentlichung nachzuholen.
- Weitere Ketten (Aufräumen, Datenauswertung) kommen frühestens nach diesem Bau (E22).

## Nächster Schritt

Die Feinspezifikation für das Gesamtsystem liegt in `docs/spec/`. Der Bau beginnt mit `docs/spec/00-bauauftrag.md`.

## Verifikation (für später)

Pro Ausbaustufe gibt es einen Durchlauf durch ein Testprojekt in Forgejo mit bekanntem Fehler: Erkennt der kalte Review ihn? Steht jeder Schritt als Kommentar im Issue? Verweigert der Live-Schritt eine Auslösung ohne die passende Rolle?
