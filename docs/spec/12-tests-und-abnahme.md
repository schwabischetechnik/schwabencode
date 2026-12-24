# 12 Tests und Abnahme

> Leitlinie E6: hohe Testabdeckung des Kerns, Eigenschaftstests für Zustandsmaschine und Gates. Dieses Dokument legt fest, wie getestet wird und woran jede Baustufe als fertig gilt. Die Baustufen selbst stehen in `00-bauauftrag.md`.

## 1. Testarten

| Art | Ort | Braucht | Marke |
|---|---|---|---|
| Einheitentests des Kerns | `tests/kern/` | nichts außer Python | — |
| Eigenschaftstests (Hypothesis) | `tests/kern/`, Dateien `*_eigenschaften.py` | nichts | — |
| Architekturtests | `tests/architektur/` | nichts | — |
| Django-Tests | `tests/web/` | PostgreSQL | `db` |
| Vertragstests Arbeitsplatz | `tests/kern/arbeitsplatz_vertrag.py`, eingebunden aus `tests/e2e/` für SSH und Sandbox | Container `sshziel` | `e2e` |
| Ende-zu-Ende | `tests/e2e/` | alle Dienste aus `compose.test.yml` | `e2e` |

Regeln:
- **Test zuerst:** Zu jeder Tabelle dieser Spezifikation (Übergänge, Rechte, Vorprüfungen, Prüfregeln, Abwägung) entsteht erst der Test mit den Zeilen der Tabelle als Fälle, dann der Code.
- Kein Test spricht mit einem echten LLM oder einem Rechner außerhalb der Compose-Dienste. Der Architekturtest `test_keine_infrastruktur` (01 Abschnitt 6) gilt mit derselben Ausnahmeliste auch für `tests/`.
- Hypothesis läuft mit dem Profil `ci` (200 Beispiele je Test, `deadline=None`, feste Datenbank unter `.hypothesis/`). Gefundene Gegenbeispiele werden als feste Beispieltests (`@example`) in den Test übernommen.
- Zeit kommt in Tests über die Schnittstelle `Uhr` (01). Kein Test wartet mit `sleep` auf Wirkungen. Jobs werden in Tests direkt ausgeführt (Procrastinate im synchronen Testmodus).
- **Wo die Ende-zu-Ende-Tests laufen:** im Container der Stufe `entwicklung`, der dem Netz von `compose.test.yml` beitritt. Anwendung und Jobs laufen im Testprozess selbst (Django-Testclient, synchrone Jobs) gegen die echten Dienste `db`, `forgejo` und `sshziel`. Es gibt in den Tests keine eigenen Container `web` und `worker`. Die bekommt nur `make vorfuehrung` und die Abschlussprüfung der Installation.
- Alle Abnahmekommandos in Abschnitt 5 sind so geschrieben, wie sie **im Container `entwicklung`** laufen. `werkzeuge/abnahme.sh` startet sie von außen mit `docker compose -f compose.test.yml run --rm entwicklung …`. `compose.test.yml` hat dafür den vierten Dienst `entwicklung` (Abbildstufe `entwicklung`, Repo eingehängt). Auf dem Rechner selbst laufen nur: die Kommandos mit `make` und `docker compose` in Zeile B0 und B10 und `werkzeuge/installation_pruefen.sh`. `make vorfuehrung` startet die Dienste im Hintergrund und kehrt zurück.
- Abdeckung: `pytest --cov` über `schwabencode_kern`. Die Module `kette`, `zustand`, `rollen`, `paket`, `schema`, `befund`, `kommentar`, `definition`, `deploy` (Vorprüfungen) und `pruefungen/` erreichen mindestens 95 % Zeilen- und 90 % Zweigabdeckung. Der Rest des Kerns mindestens 85 % Zeilen. `make pruefen` scheitert unterhalb dieser Werte.

## 2. Befehle

`Makefile` (alle Ziele laufen in Containern, damit der Rechner außer Docker nichts braucht):

| Ziel | Wirkung |
|---|---|
| `make abbild` | baut die Stufen `betrieb` und `entwicklung` des Dockerfiles. `entwicklung` enthält zusätzlich die Pakete aus `requirements/dev.txt`, `php-cli` mit SQLite (für das Korpus) und `postgresql-client`. |
| `make pruefen` | `ruff check`, `ruff format --check`, `mypy --strict src/schwabencode_kern`, `mypy src/schwabencode_web`, `pytest -m "not e2e"` mit Abdeckungsgrenzen. Startet dafür den Dienst `db` aus `compose.test.yml`. |
| `make e2e` | startet alle Dienste aus `compose.test.yml`, richtet Forgejo ein (Abschnitt 3), führt `pytest -m e2e` aus, fährt die Dienste herunter. |
| `make abnahme STUFE=B<n>` | führt die Abnahmekommandos der Stufe und aller früheren Stufen aus (Abschnitt 5). |
| `make sperren` | erzeugt `requirements/*.txt` neu mit `pip-compile --generate-hashes`. |
| `make vorfuehrung` | startet `compose.yml` mit `SC_SCHEIN_KI=1` zusammen mit den Testdiensten und gibt die Adresse und die Testnutzer aus. |

## 3. Testumgebung `compose.test.yml`

| Dienst | Abbild | Zweck |
|---|---|---|
| `db` | PostgreSQL, gleiche Hauptversion wie im Betrieb | Datenbank für Django-Tests und Ende-zu-Ende |
| `forgejo` | offizielles Forgejo-Abbild, die zum Bauzeitpunkt aktuelle LTS-Version, fest gepinnt | Test-Forgejo mit SQLite, Daten in einem flüchtigen Volumen |
| `entwicklung` | Stufe `entwicklung` des eigenen Abbilds, Repo eingehängt, kein Docker-Steuerkanal | hier laufen alle Tests und Abnahmekommandos |
| `sshziel` | gebaut aus `werkzeuge/sshziel/Dockerfile`: OpenSSH-Server, `bash`, `git`, `coreutils`, Python, Docker-Kommandozeile | Ziel für Dev-SSH, Sandbox, Integration und Live in den Tests |

- `sshziel` bekommt in der Testumgebung den Docker-Steuerkanal des Rechners eingehängt, damit die Sandbox-Tests Container starten können (`sandbox_laufzeit = docker`). **Das gilt nur für die Testumgebung** und steht als Kommentar in der Datei. Im Betrieb bekommt kein Dienst der Anwendung einen Steuerkanal (E15).
- **Testabbild für die Sandbox:** `werkzeuge/testabbild/Dockerfile` (Python, pytest, ruff, git, GNU-Werkzeuge). `make e2e` baut es vor dem Start als `sc-test-python:lokal` im Docker des Rechners, ohne Register. Das Testprojekt nennt diesen Namen in `sandbox.abbild`.
- **Forgejo-Ausfall und Zählen von Anfragen:** Die Tests können keinen Dienst anhalten. `tests/hilfen/weiterleitung.py` ist eine TCP-Weiterleitung im Testprozess (ein Thread), über die die Forgejo-Verbindung der Tests läuft. Sie lässt sich sperren und wieder öffnen und zählt Verbindungen.
- Der SSH-Schlüssel für `sshziel` wird beim Start der Testumgebung frisch erzeugt (`werkzeuge/testschluessel.sh`) und liegt nur in einem flüchtigen Volumen. Im Repo liegt kein Schlüssel.
- Kein Dienst der Testumgebung veröffentlicht einen Port nach außen, außer `forgejo` und `web` bei `make vorfuehrung` auf `127.0.0.1`.

### Einrichtung des Test-Forgejo (`werkzeuge/forgejo_einrichten.py`)

Das Skript ist wiederholbar (zweiter Lauf ändert nichts) und legt an:

| Was | Wert |
|---|---|
| Nutzer | `anna` (wird Leitung), `bert` (Entwickler), `lea` (Leser), `fremd` (keine Rolle, kein Recht im Repo), `sc-bot` (Bot) |
| Organisation und Repo | `werkstatt/testprojekt`, Inhalt aus `tests/hilfen/testprojekt/`, Hauptzweig `main`. `anna`, `bert`, `lea` haben Zugriff, `sc-bot` Schreibrecht. |
| Zweites Repo | `werkstatt/leer` ohne `.schwabencode/` (für den Fehlerfall der Einrichtung) |
| Tokens für `sc-bot` | ein Kommentar-Schlüssel und ein Code-Schlüssel mit den Bereichen aus 13 Abschnitt 2 |
| OAuth-Anwendung | für die Anmeldung der Tests |

Die erzeugten Werte schreibt das Skript in eine Datei im flüchtigen Volumen, die die Tests lesen.

### Testprojekt (`tests/hilfen/testprojekt/`)

Ein kleines Python-Projekt (ein Paket `rechner` mit drei Funktionen und Tests), dazu:

- `.schwabencode/projekt.toml` mit `test`, `lint`, `einrichten` (leer) und einem Abbild, das Python, pytest und git enthält (05 Abschnitt 9).
- `.schwabencode/deploy.sh`: schreibt `<umgebung> <commit>` in die Datei `eingespielt` im Arbeitsverzeichnis und endet mit dem Exit-Code aus der Datei `deploy_exit` im Arbeitsverzeichnis, wenn sie existiert, sonst 0.
- `.schwabencode/smoke.sh`: prüft, dass `eingespielt` existiert, und endet mit dem Exit-Code aus `smoke_exit`, wenn die Datei existiert.

So lassen sich Erfolg und Fehlschlag der Auslieferung im Test steuern.

## 4. Ende-zu-Ende-Abläufe

Alle laufen mit der Schein-KI. Sie beweisen die Mechanik: Zustände, Rechte, Forgejo-Spiegel, Arbeitsplatz, Auslieferung. **Sie beweisen nicht, dass ein Modell Fehler findet. Das misst allein M0 (11).**

| Nr | Ablauf | Prüft unter anderem |
|---|---|---|
| S1 | Projekt einrichten: Verbindungen anlegen und testen, Projekt einrichten | Etiketten in Forgejo vorhanden, `eingerichtet_am` gesetzt. Repo `leer`: Abbruch mit Hinweis auf fehlende `projekt.toml`. |
| S2 | Hauptkette von Hand: jede Station, die die Art `mensch` erlaubt, über das Handformular, die Programmschritte 9 und 13 bis 15 über das Programm, bis zum Abschluss. Der Teil S2a endet beim Erreichen von `pruefungen` (Schritte 0 bis 8). | je Lauf außer `chat:nachricht` genau ein Kommentar mit lesbarem Teil und Maschinenblock, Etikett `schritt/…` folgt, Plan steht in der Beschreibung, Issue am Ende geschlossen |
| S3 | Hauptkette mit Schein-KI ohne Befunde, Sandbox | Zweig und Commits in Forgejo, PR angelegt, Merge durch `anna` über die Forgejo-API, Deploy auf `int` und `live`, Markerdatei auf `sshziel` trägt den Merge-Commit |
| S4 | **Bekannter Fehler** (Verifikation aus dem Konzept): Die Schein-Folge der Umsetzung baut einen Zählfehler ein, die Schein-Antwort des Diff-Reviews (Fall `bekannter-fehler`) meldet ihn mit einer Programmprüfung | Befund wird `belegt`, Rücksprung nach `umsetzung:n1`, der zweite Durchgang behebt, der Befund wird `behoben`, die Aufgabe erreicht `pull-request`. Kommentare beider Durchgänge im Issue. |
| S5 | Plan-Review mit belegtem Befund und offener Entscheidung | Wege 4 → 5 → 6 → 4 → 5 → 7, Rundenzähler, Zurückweisung der Freigabe führt zu 6 |
| S6 | Rechte, in zwei Tests: `test_S06a_rechte` (`bert` versucht Plan-Freigabe, `lea` versucht einen Lauf zu starten, `fremd` ruft das Projekt auf) und `test_S06_live_rechte` (`bert` versucht Live-Deploy) | 403, 403, 404 und 403. Kein Zustandswechsel, kein SSH-Aufruf, kein Kommentar. |
| S7 | Handeingriffe in Forgejo: Etikett ändern, Bot-Kommentar ändern, Issue schließen, freien Kommentar schreiben, Plan-Bereich ändern | Rücksetzung mit Hinweis-Kommentar, Kommentar wiederhergestellt, Aufgabe pausiert, Notiz angelegt, Plan-Bereich wiederhergestellt |
| S8 | Forgejo-Ausfall: die Weiterleitung während eines Schrittwechsels sperren, später öffnen | Kette läuft in der Anwendung weiter, Outbox-Zeilen bleiben `offen`, nach dem Start erscheinen alle Kommentare in der richtigen Reihenfolge, keiner doppelt |
| S9 | Schutzschalter: Kommentar-Schlüssel in Forgejo widerrufen | nach drei Ablehnungen keine weitere Anfrage (Zähler der Weiterleitung), Verbindung gesperrt, Benachrichtigung an den Instanz-Admin |
| S10 | Worker-Abbruch, nachgestellt: einen Lauf auf `laeuft` setzen mit `begonnen_am` vor Ablauf von Zeitlimit plus 120 Sekunden, dann den Wiederanlauf-Job ausführen | Lauf wird `fehlgeschlagen` („Worker-Abbruch“), Wiederholung läuft durch, kein doppelter Kommentar |
| S11 | PR-Sonderfälle: PR-Kopf von Hand ändern, PR ohne Merge schließen, Merge an der Anwendung vorbei | Rückkehr zu `pruefungen`, Aufgabe pausiert, Aufgabe pausiert mit Hinweis |
| S12 | Auslieferung scheitert: `deploy_exit` = 1, dann `smoke_exit` = 1 | Lauf `fehlgeschlagen`, `stand_commit` und `smoke_gescheitert` nach Regel in 10 Abschnitt 4 |
| S13 | Fehlerkette mit Schein-KI: Fehler melden bis Abschluss, Weg `minimal` | Nachstelltest zuerst rot, am Ende grün, Fixplan in der Beschreibung. Zweiter Durchlauf mit Urteil `gewollt`: Abschluss ohne Umsetzung. Dritter Teil: „Folgeaufgabe anlegen“ aus einem gescheiterten Deploy erzeugt eine Aufgabe der Fehlerkette, vorbelegt mit dem Protokoll. |
| S14 | Dev-SSH statt Sandbox: Umsetzung mit Schein-KI und Prüfungen (Schritte 8 und 9) mit `arbeitsort = dev_ssh`, danach Aufgabe abbrechen | eigenes Verzeichnis je Aufgabe, nach dem Abbruch entfernt, nicht erlaubter Befehl wird abgelehnt |
| S20 | Umsetzung in der Sandbox: Schritte 8 und 9 mit Schein-KI, vorbereitetes Abbild | Abbild wird einmal gebaut und beim zweiten Lauf wiederverwendet, Commits je Planschritt im Spiegel und in Forgejo, Prüfungen laufen, Fall `ungueltig` wird repariert, Grenze `max_runden` führt zu `fehlgeschlagen` und zurückgesetztem Arbeitsplatz |
| S15 | Chat mit Lesen: Nachricht, die Schein-KI liest eine Datei und antwortet. Entwurf als Epic mit zwei Unteraufgaben. | Werkzeugaufrufe protokolliert, SSE liefert Stücke, Epic-Issue mit Checkliste, zwei Aufgaben im Schritt `triage` |
| S16 | Wiederherstellung: nach S3 und S5 Datenbank leeren, Projekt neu anlegen, `aus_forgejo_wiederherstellen` | Aufgaben, Läufe, Befunde, Zustände stimmen mit dem Stand vor dem Leeren überein (Vergleich der Felder, die laut 04 Abschnitt 10 wiederherstellbar sind) |
| S17 | Benachrichtigungen: Freigabe offen | Eintrag in der Eingangsliste von `anna`, Erwähnung im Kommentar, E-Mail beim SMTP-Testempfänger, Webhook-Aufruf am Schein-Empfänger. Nach der Freigabe ist der Eintrag erledigt. |
| S18 | mTLS und Proxy: Client gegen einen Test-Server im selben Testlauf, der ein Client-Zertifikat verlangt | Anfrage ohne Zertifikat scheitert, mit Zertifikat gelingt. (Läuft als Django-Test mit lokalem TLS-Server, braucht kein Forgejo.) |
| S19 | Klasse `trivial` und Sperrliste: eine triviale Aufgabe überspringt 2, 4, 11 von selbst. Eine Aufgabe, deren Diff `migrations/` berührt | zweiter Arm im Diff-Review, Überspringen durch `anna` wird abgelehnt, Klasse steigt auf `gross` |

## 5. Abnahme je Baustufe

Eine Baustufe ist fertig, wenn **alle** ihre Abnahmekommandos mit Exit-Code 0 enden, `make pruefen` grün ist und die genannten Dateien existieren. `make abnahme STUFE=B<n>` führt genau das aus (Skript `werkzeuge/abnahme.sh`, das je Stufe eine Funktion mit den Kommandos dieser Tabelle hat und die früheren Stufen mit ausführt). Vor den Ende-zu-Ende-Kommandos einer Stufe führt das Skript dieselbe Vorbereitung aus wie `make e2e`: Dienste starten, Testschlüssel erzeugen, Forgejo einrichten, Testabbild bauen. Danach fährt es die Dienste herunter.

| Stufe | Inhalt | Abnahmekommandos (zusätzlich zu `make pruefen`) |
|---|---|---|
| B0 | Gerüst | `make abbild` · `pytest tests/architektur` · `test -f LICENSE` · `docker compose -f compose.yml config -q` · `docker compose -f compose.test.yml config -q` |
| B1 | Kern-Grundlagen | `pytest tests/kern/pruefungen tests/kern/test_git.py tests/kern/test_dienst.py tests/kern/test_definitionen_laden.py tests/kern/test_kette.py tests/kern/test_kette_eigenschaften.py tests/kern/test_rollen.py tests/kern/test_paket_eigenschaften.py tests/kern/test_befund.py tests/kern/test_kommentar_eigenschaften.py tests/kern/test_ausfuehrer.py tests/kern/test_deploy_vorpruefungen.py` |
| B2 | Messung M0 | `pytest tests/kern/test_korpus.py tests/kern/test_auswertung.py tests/kern/test_auslesen.py` · `schwabencode messen --schein --pruefart diff-review --laeufe 2 --ausgabe /tmp/m0 && schwabencode auswerten --ausgabe /tmp/m0 --bericht /tmp/m0/bericht.md && test -s /tmp/m0/bericht.md` |
| B3 | M1 Gerüst ohne KI | `pytest tests/web -m db` · `pytest tests/e2e -k "S01 or S02a or S06a or S07 or S08 or S09 or S18"` |
| B4 | M2 Planungskette mit KI | `pytest tests/e2e -k "S05 or S15"` |
| B5 | M3 Umsetzung | `pytest tests/e2e -k "arbeitsplatz_vertrag or S10 or S14 or S20"` |
| B6 | M4 Prüfkette | `pytest tests/e2e -k "S04 or S19"` |
| B7 | M5 Auslieferung | `pytest tests/e2e -k "S02_ganz or S03 or S06_live or S11 or S12"` |
| B8 | M6 Übersicht, Kennzahlen, Rückblick, Kanäle | `pytest tests/web/test_kennzahlen.py tests/web/test_eingangsliste.py` · `pytest tests/e2e -k "S17"` |
| B9 | Fehlerkette | `pytest tests/e2e -k "S13"` |
| B10 | Betrieb und Abschluss | `pytest tests/e2e -k "S16"` · `make e2e` (alle Abläufe) · `make vorfuehrung` startet, `/gesund` antwortet 200 · `werkzeuge/installation_pruefen.sh` (Abschnitt 6) |

Jeder Ende-zu-Ende-Test trägt seine zweistellige Nummer im Namen (`test_S04_bekannter_fehler`, `test_S02a_hand_bis_umsetzung`, `test_S02_ganz_von_hand`), damit die Auswahl mit `-k` eindeutig ist. Ein Ablauf, der Teile späterer Stufen enthält, ist in Tests je Stufe geteilt. Die Tabelle nennt je Stufe nur Tests, die mit dem Stand dieser Stufe bestehen können.

## 6. Abschlussprüfung der Installation

`werkzeuge/installation_pruefen.sh` spielt die Schritte aus `13-betrieb.md` Abschnitt 1 in einem frischen Compose-Projekt nach: `.env` aus `.env.beispiel` mit erzeugten Schlüsseln, `docker compose up`, Migrationen, Anmeldung des ersten Nutzers über das Test-Forgejo, `/gesund` gleich 200, Verbindung anlegen und testen. Es beweist, dass die Installationsanleitung stimmt.

## 7. Was die Tests nicht beweisen

Damit niemand „alle Tests grün“ für mehr hält, als es ist, steht dieser Abschnitt auch im README:

- Die Güte der Prompts und die Eignung eines Modells sind ungemessen, bis M0 auf dem Gerät gelaufen ist (E11).
- Die Schein-KI antwortet immer schemagültig, außer in den Tests, die ungültige Antworten gezielt einspielen. Wie oft ein echtes Modell ungültig antwortet, zeigt M0.
- Podman ohne Root ist in der Testumgebung nicht abgedeckt (dort läuft Docker). Die Aufrufe sind für beide Laufzeiten gleich bis auf den Befehlsnamen und die Abfrage, ob ein Abbild existiert. Der erste Betreiber prüft Podman bei der Installation mit „Projekt einrichten“.
- Lastverhalten ist nicht getestet. Vorgesehen ist eine Instanz je Organisation mit einem Gerät (E1, E8).
