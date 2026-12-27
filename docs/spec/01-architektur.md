# 01 Architektur

> Teil der Feinspezifikation von Schwabencode. Einstieg: `00-bauauftrag.md`. Entscheidungen: `../konzept.md` (E1–E28).

## 1. Bausteine

```
 Browser ──► web (Django, ASGI) ──────────────┐
                                              ▼
                                      PostgreSQL (Daten + Job-Warteschlange)
                                              ▲
 worker (Procrastinate) ──────────────────────┘
   │  führt Schrittläufe, Outbox, Abgleich, Deploys aus
   ├──► Forgejo-API und git über HTTPS   (httpx, git)
   ├──► LLM-Anbieter, OpenAI-kompatibel   (httpx)
   └──► SSH: Sandbox-Rechner, Dev-, Integrations-, Live-Umgebung   (OpenSSH-Client)
```

Es gibt genau drei Dienste im Betrieb: `web`, `worker`, `db`. Kein Redis, kein Broker, kein npm, keine Webhooks.

| Dienst | Aufgabe | Abbild |
|---|---|---|
| `web` | Oberfläche, Anmeldung, Formulare, SSE-Chat. Führt selbst keine Schrittläufe aus. | eigenes Abbild `schwabencode` |
| `worker` | Arbeitet die Warteschlangen ab. Nur der Worker spricht mit LLM, SSH und git. Schreibt in Forgejo. | dasselbe Abbild, anderer Startbefehl |
| `db` | PostgreSQL | offizielles Abbild |

`web` ruft Forgejo nur an zwei Stellen direkt auf: bei der OAuth-Anmeldung und bei der Sichtbarkeitsprüfung mit dem Token des Nutzers (E4). Alles andere läuft über Jobs. Auch diese beiden Stellen gehen über den Client aus `forgejo.py` mit Zertifikat, Ratenbegrenzung und Schutzschalter (04 Abschnitt 1, „Anmeldung“).

## 2. Repo-Aufbau

Name nach E20: Anzeigename „Schwabencode“, technischer Kurzname `schwabencode` (Pakete `schwabencode_kern` und `schwabencode_web`, Kommandozeile `schwabencode`, Ordner `.schwabencode/` in Projekt-Repos, Kommentarmarke `schwabencode`, Umgebungsvariablen mit Vorsatz `SC_`). Der Anzeigename steht nur in `SC_ANZEIGENAME` und in der Dokumentation.

```
/
├── LICENSE                      EUPL-1.2, englischer Wortlaut (E19; deutscher in LIZENZ, A1697)
├── README.md
├── Makefile
├── pyproject.toml
├── requirements/
│   ├── basis.in  basis.txt      Laufzeit, basis.txt mit Hashes (pip-compile --generate-hashes)
│   └── dev.in    dev.txt        Test und Prüfung
├── Dockerfile
├── compose.yml                  Betrieb: web, worker, db
├── compose.test.yml             Test: db, forgejo, sshziel, entwicklung
├── .env.beispiel
├── src/
│   ├── schwabencode_kern/       reines Python, kein Django (Abschnitt 3)
│   └── schwabencode_web/        Django-Projekt (Abschnitt 4)
├── schritte/                    mitgelieferte Schrittdefinitionen (05)
├── korpus/                      öffentliches Messkorpus (11)
├── tests/
│   ├── kern/                    Einheiten- und Eigenschaftstests des Kerns
│   ├── web/                     Django-Tests
│   ├── e2e/                     Ende-zu-Ende gegen compose.test.yml
│   ├── architektur/             Architekturtests (Abschnitt 6)
│   └── hilfen/                  Testprojekt, Schein-Antworten, Forgejo-Einrichtung
├── werkzeuge/                   Skripte für Entwicklung (Forgejo einrichten, sshziel-Abbild)
└── docs/
```

## 3. Kernpaket `schwabencode_kern`

Der Kern kennt kein Django, keine Datenbank und kein HTTP-Framework. Er bekommt alles, was er braucht, als Argumente oder über die Schnittstellen in `schnittstellen.py`. So ist er ohne Dienste testbar.

| Modul | Inhalt | Spezifikation |
|---|---|---|
| `kette.py` | Schrittkatalog beider Ketten als Daten, Übergangsfunktion, Regeln fürs Überspringen | 03 |
| `zustand.py` | Zustände von Aufgabe und Schrittlauf, erlaubte Wechsel | 03 |
| `dienst.py` | Dienstschicht: nimmt die Ereignisse aus 03 Abschnitt 8 an, prüft Recht und Zustand, wendet die Wirkung an. Arbeitet gegen das Protokoll `Speicher` (Aufgabe laden und sperren, Lauf anlegen und ändern, Outbox-Zeile und Benachrichtigung anlegen). Tests benutzen einen Speicher im Arbeitsspeicher, Django setzt ihn in `aufgaben/dienste.py` mit dem ORM um. | 03 |
| `rollen.py` | Rollen und die Rechtematrix als reine Funktion `darf(rolle, aktion, kontext)` | 09 |
| `definition.py` | Schrittdefinition laden, prüfen, Hash bilden, Projekt-Überschreibung einmischen | 05 |
| `paket.py` | Eingabepaket aus Quellen zusammenstellen, Budget einhalten, kürzen, Blind-Regel durchsetzen | 05 |
| `schema.py` | Ausgabe gegen JSON-Schema prüfen, Reparaturanforderung formulieren | 05, 06 |
| `befund.py` | Befund-Datentyp, Fingerabdruck, Zusammenführen, Belegprüfung | 05, 08 |
| `kommentar.py` | Forgejo-Kommentar erzeugen und zurücklesen (lesbarer Teil und Maschinenblock) | 04 |
| `llm.py` | LLM-Gateway: OpenAI-kompatibler Aufruf, Schein-KI | 06 |
| `ausfuehrer.py` | Schritt-Ausführer: führt eine Schrittdefinition gegen das Gateway aus. **Einziger Aufrufer von `llm.py`.** | 06 |
| `arbeitsschleife.py` | Werkzeugschleife für Schritt 8 und den Chat. Ruft das Gateway nur über `ausfuehrer.py`. | 06 |
| `arbeitsplatz.py` | Schnittstelle `Arbeitsplatz` und die drei Umsetzungen | 07 |
| `ssh.py` | Aufruf des OpenSSH-Clients, Schlüsselhandhabung | 07 |
| `pruefungen/` | Mechanische Prüfungen als reine Funktionen | 08 |
| `forgejo.py` | Forgejo-Client (httpx), Ratenbegrenzung, Backoff | 04 |
| `git.py` | git-Aufrufe im Worker: Spiegel, Zweig, Bündel, Push | 07 |
| `deploy.py` | Deploy- und Smoke-Aufruf, Vorprüfungen | 10 |
| `kanaele.py` | Benachrichtigungskanäle. E-Mail über `smtplib` der Standardbibliothek, nicht über Django. | 09 |
| `messung/` | Korpus laden, messen, auswerten, auslesen | 11 |
| `schnittstellen.py` | Protokolle (`typing.Protocol`) für `Uhr`, `Speicher`, `Melder`, `Ratenspeicher` (Zeile des Ratenstands sperren, lesen, schreiben; von `forgejo.marke_nehmen` und dem Schutzschalter benutzt, in Django mit dem ORM umgesetzt, in Tests im Arbeitsspeicher) | — |
| `cli.py` | Kommandozeile `schwabencode` für Messung und Korpus | 11 |

Regeln für den Kern:

- Alle Funktionen, die entscheiden (Übergänge, Rechte, Paketkürzung, Befund-Zusammenführung, mechanische Prüfungen), sind **rein**: gleiche Eingabe, gleiche Ausgabe, keine Ein- und Ausgabe. Zeit kommt über die Schnittstelle `Uhr`.
- Ein- und Ausgabe (HTTP, SSH, git, Dateisystem) steckt nur in `llm.py`, `forgejo.py`, `ssh.py`, `git.py`, `arbeitsplatz.py`, `kanaele.py` und `messung/`.
- Datentypen sind `dataclasses` mit `frozen=True`. Kein Pydantic.
- Typen sind vollständig annotiert. `mypy --strict` läuft über den Kern.

## 4. Django-Projekt `schwabencode_web`

| App | Inhalt |
|---|---|
| `konten` | Nutzer (eigenes Nutzermodell), Anmeldung über Forgejo-OAuth2, Kanal-Einstellungen je Nutzer |
| `projekte` | Projekt, Umgebung, Verbindung, Rolle, Modellprofil, Einrichtungsseiten |
| `aufgaben` | Aufgabe, Epic, Schrittlauf, Befund, Werkzeugaufruf, Notiz, Chat. Seiten für Kanban, Aufgabe, Handformular, Freigabe |
| `forgejo` | Outbox, Abgleichstand, Jobs für Schreiben und Abgleich, Wiederherstellung |
| `laeufe` | Jobs, die Schrittläufe ausführen. Brücke zwischen Datenbank und Kern |
| `uebersicht` | Eingangsliste, Projektübersicht, Kennzahlen, Benachrichtigungen |

Die Apps enthalten Modelle, Ansichten, Vorlagen und Jobs. **Fachregeln stehen im Kern.** Eine Ansicht fragt `schwabencode_kern.rollen.darf(...)` und `schwabencode_kern.kette.naechster(...)`, sie entscheidet nichts selbst.

Oberfläche: Django-Vorlagen und htmx. Die Datei `htmx.min.js` liegt als feste Kopie in `src/schwabencode_web/static/` und wird nicht per npm verwaltet. Ein eigenes, kleines CSS ohne Framework. Kein weiterer JavaScript-Code außer einer Datei für den SSE-Chat mit höchstens 150 Zeilen.

## 5. Abhängigkeiten

Leitlinie E6: wenige, stabile Abhängigkeiten. Die folgende Liste ist abschließend. Eine weitere Laufzeit-Abhängigkeit braucht einen Eintrag in `docs/annahmen.md` mit Begründung, warum es ohne sie nicht geht.

**Laufzeit (`requirements/basis.in`):**

| Paket | Zweck |
|---|---|
| Django | Web, ORM, Migrationen, Rechte. Die zum Bauzeitpunkt aktuelle LTS-Linie (Stand 12/2026: 5.2). |
| psycopg (mit `binary`) | PostgreSQL-Treiber |
| procrastinate | Job-Warteschlange in PostgreSQL, mit `procrastinate.contrib.django` |
| httpx | HTTP-Client für Forgejo, LLM, Telegram, Webhook (mTLS, Proxy, Zeitlimits) |
| jsonschema | Prüfung der KI-Ausgaben und der Schrittdefinitionen |
| cryptography | Verschlüsselung der Geheimnisse (Fernet) |
| gunicorn, uvicorn | ASGI-Server für `web` |
| whitenoise | Auslieferung der statischen Dateien ohne eigenen Webserver |

**Entwicklung (`requirements/dev.in`):** pytest, pytest-django, pytest-cov, hypothesis, ruff, mypy, django-stubs, pip-tools.

**Systemprogramme im Abbild:** `git`, `openssh-client`. Sonst nichts.

**Bewusst nicht verwendet:** Celery, Redis, Pydantic, paramiko/asyncssh, PyYAML (Dateiformat ist TOML über `tomllib`), Docker-SDK, LangChain oder andere LLM-Rahmenwerke, Node/npm.

Festlegung der Versionen: Der Bau-Agent trägt in `basis.in` und `dev.in` nur Paketnamen mit Untergrenze der gewählten Hauptlinie ein, erzeugt die `.txt`-Dateien mit `pip-compile --generate-hashes` und protokolliert die gewählten Versionen in `docs/annahmen.md`. Installiert wird nur mit `pip install --require-hashes -r`.

Python: die im Abbild `python:3.13-slim` enthaltene Version. `pyproject.toml` setzt `requires-python = ">=3.13"`.

## 6. Architekturtests (`tests/architektur/`)

Diese Tests schützen die Grundsätze dauerhaft. Sie lesen den Quelltext mit dem Modul `ast`, ohne Fremdwerkzeug.

| Test | Regel |
|---|---|
| `test_kern_ohne_django` | Keine Datei unter `src/schwabencode_kern/` importiert `django`, `procrastinate` oder `schwabencode_web`. |
| `test_keine_versteckte_ki` | Das Modul `schwabencode_kern.llm` wird nur von `schwabencode_kern.ausfuehrer` und von Tests importiert. Einziger Erzeuger eines Gateways ist `ausfuehrer.gateway_fuer(profil, schein=None)`: Brücke und Messung rufen diese Funktion und reichen das Ergebnis an `ausfuehren` weiter. Nirgends sonst im Repo steht ein Import von `llm` oder ein Aufruf eines Pfads, der auf `/chat/completions` endet. |
| `test_ein_ausfuehrungsweg` | `subprocess` wird im Kern nur in `ssh.py`, `git.py` und `arbeitsplatz.py` (Umsetzung `LokalArbeitsplatz`) importiert. |
| `test_keine_infrastruktur` | In `src/`, `schritte/`, `korpus/`, `compose*.yml` steht keine IP-Adresse außer `127.0.0.1` und kein Hostname außer `localhost`, den Dienstnamen der Compose-Dateien und `example.org`. Feste Ausnahmeliste im Test: `api.telegram.org` (nur in `kanaele.py`), die Hostnamen in den Secret-Mustern (nur in `pruefungen/geheimnisse.py`), die Register-Hostnamen in `image:`- und `FROM`-Zeilen sowie in `sandbox.abbild` der Beispiel- und Testprojekte. |
| `test_abhaengigkeiten_abschliessend` | `requirements/basis.in` enthält genau die Pakete aus Abschnitt 5 plus die in `docs/annahmen.md` begründeten. |
| `test_forgejo_nur_ueber_client` | Das Attribut `basis_url` wird im Quelltext unter `src/` nur in `forgejo.py`, `git.py` und `llm.py` gelesen, und `SC_OAUTH_FORGEJO_URL` nur in `forgejo.py` und in den Einstellungen. |
| `test_lizenzkopf` | Jede Python-Datei unter `src/` beginnt mit der Zeile `# SPDX-License-Identifier: EUPL-1.2`. |

## 7. Einstellungen

Alle Einstellungen der Instanz kommen aus Umgebungsvariablen (Vorlage `.env.beispiel`). Es gibt keine eingebauten Hosts oder Pfade (E2). Verbindungen zu Forgejo, SSH-Zielen und LLM-Anbietern stehen **nicht** in der Umgebung, sondern verschlüsselt in der Datenbank und werden in der Oberfläche gepflegt.

| Variable | Bedeutung | Vorgabe |
|---|---|---|
| `SC_GEHEIMSCHLUESSEL` | Django `SECRET_KEY` | keine, Pflicht |
| `SC_DATENSCHLUESSEL` | Fernet-Schlüssel für Geheimnisse in der Datenbank | keine, Pflicht |
| `SC_DB_URL` | PostgreSQL-Verbindung | `postgres://schwabencode@db/schwabencode` |
| `SC_BASIS_URL` | Öffentliche Adresse der Anwendung, für Links in Kommentaren | keine, Pflicht |
| `SC_ERLAUBTE_HOSTS` | Django `ALLOWED_HOSTS`, kommagetrennt | aus `SC_BASIS_URL` |
| `SC_ANZEIGENAME` | Produktname in der Oberfläche | `Schwabencode` |
| `SC_OAUTH_FORGEJO_URL` | Basis-URL der Forgejo-Instanz für die Anmeldung | keine, Pflicht |
| `SC_OAUTH_CLIENT_ID`, `SC_OAUTH_CLIENT_SECRET` | OAuth2-Anwendung in Forgejo | keine, Pflicht |
| `SC_OAUTH_CLIENT_ZERT_DATEI`, `SC_OAUTH_CLIENT_SCHLUESSEL_DATEI`, `SC_OAUTH_CA_DATEI`, `SC_OAUTH_PROXY_URL` | Client-Zertifikat, eigene Zertifizierungsstelle und Proxy für die Anfragen der Anmeldung an Forgejo (Pfade im Container) | leer |
| `SC_DATENVERZEICHNIS` | Verzeichnis für git-Spiegel und Laufdateien des Workers | `/var/lib/schwabencode` |
| `SC_ABGLEICH_TAKT_S` | Abstand des Forgejo-Abgleichs je Projekt | `60` |
| `SC_SCHEIN_KI` | `1` schaltet für alle Modellprofile die Schein-KI ein (Test, Vorführung) | `0` |
| `SC_SMTP_URL` | Mailserver für den Kanal E-Mail, leer = Kanal aus | leer |
| `SC_TELEGRAM_TOKEN` | Bot-Token für den Kanal Telegram, leer = Kanal aus | leer |
| `SC_PROTOKOLLSTUFE` | `INFO` oder `DEBUG` | `INFO` |

Die OAuth-Anmeldung gilt für genau eine Forgejo-Instanz je Schwabencode-Instanz (E8: eine Instanz je Organisation). Projekte dürfen trotzdem auf anderen Forgejo-Instanzen liegen. Dann greift für die Sichtbarkeit die Ersatzregel aus `09-oberflaeche-und-rechte.md`, Abschnitt 2.

## 8. Geheimnisse

- Tokens, SSH-Schlüssel, Client-Zertifikate und Kanal-Zugangsdaten stehen in der Datenbank nur verschlüsselt (Fernet mit `SC_DATENSCHLUESSEL`).
- Entschlüsselt wird nur im Worker und nur für die Dauer eines Aufrufs. Zwei Ausnahmen in `web`: `Nutzer.oauth_token` für die Sichtbarkeitsprüfung und `Kanaleinstellung.ziel` für die Anzeige auf der eigenen Kontoseite.
- Die Regel schützt gespeicherte Geheimnisse vor den Code-Wegen von `web` und vor dem KI-Agenten (`docs/konzept.md`, E30). Schutz gegen ein kompromittiertes `web` ist nicht zugesagt, `web` hält den Datenschlüssel wegen der zwei Ausnahmen.
- Kein Geheimnis gelangt in ein Eingabepaket, in ein Protokoll, in einen Forgejo-Kommentar oder in einen Arbeitsplatz. Die Funktion `schwabencode_kern.paket.zusammenstellen` bekommt keine Verbindung übergeben, nur Texte.
- Ausgaben von Befehlen und Deploy-Skripten laufen vor dem Speichern durch `schwabencode_kern.pruefungen.geheimnisse.schwaerzen`, das Treffer der Secret-Muster (08) durch `[geschwärzt]` ersetzt.
- Schlüsselwechsel: Der Verwaltungsbefehl `manage.py datenschluessel_wechseln` verschlüsselt alle Geheimnisse mit einem neuen Schlüssel neu (13).

## 9. Protokollierung

- Python-`logging`, Ausgabe auf stdout im Format `Zeit Stufe Modul Nachricht schluessel=wert …`.
- Jeder Schrittlauf schreibt seine Ereignisse zusätzlich in die Datenbank (`Schrittlauf.protokoll`, `Werkzeugaufruf`), damit die Oberfläche sie zeigen kann.
- Keine externe Überwachung eingebaut. Der Endpunkt `/gesund` antwortet mit 200, wenn die Datenbank erreichbar ist und der Worker in den letzten 120 Sekunden einen Herzschlag geschrieben hat, sonst mit 503.
