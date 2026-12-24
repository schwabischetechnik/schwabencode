# 13 Betrieb

> Dieses Dokument ist die Vorlage für `docs/betrieb.md`, das der Bau-Agent in Baustufe B10 als Handbuch für Betreiber schreibt. Grundlage: E2 (allgemeines Produkt, Installation per Docker Compose, keine eingebauten Hosts), E8 (eine Instanz je Organisation).

## 1. Installation

1. Repo holen, `.env.beispiel` nach `.env` kopieren.
2. Schlüssel erzeugen und eintragen: `SC_GEHEIMSCHLUESSEL` (50 zufällige Zeichen) und `SC_DATENSCHLUESSEL` (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` im Abbild). Das Handbuch nennt für beides einen Einzeiler mit `docker compose run`.
3. In Forgejo eine OAuth2-Anwendung anlegen (Abschnitt 2), Kennung und Geheimnis in `.env` eintragen, ebenso `SC_BASIS_URL` und `SC_OAUTH_FORGEJO_URL`. Verlangt die Forgejo-Instanz ein Client-Zertifikat oder eine eigene Zertifizierungsstelle, **jetzt** auch `SC_OAUTH_CLIENT_ZERT_DATEI`, `SC_OAUTH_CLIENT_SCHLUESSEL_DATEI` und `SC_OAUTH_CA_DATEI` eintragen und die Dateien in den Container einhängen. Sonst scheitert schon die erste Anmeldung.
4. `docker compose up -d`. Der Dienst `web` führt beim Start `manage.py migrate`, `manage.py createcachetable` und `manage.py collectstatic` aus. Der Dienst `worker` wartet, bis die Migrationen durch sind.
5. Im Browser `SC_BASIS_URL` öffnen und mit Forgejo anmelden. Der erste Nutzer wird Instanz-Admin.
6. Unter „Verbindungen“ Forgejo, Sandbox-Rechner und LLM anlegen und testen. Unter „Modellprofile“ die vier Profile zuweisen (ohne Verbindung läuft die Schein-KI).
7. Projekt anlegen, Umgebungen und Rollen eintragen, „Projekt einrichten“.

`compose.yml`:
- `web` hört im Container auf Port 8000 und wird nur auf `127.0.0.1:8000` veröffentlicht. TLS und der öffentliche Zugang sind Sache eines vorgeschalteten Webservers des Betreibers. Das Handbuch enthält je ein kurzes Beispiel für Caddy und nginx mit `example.org`, einschließlich der Einstellung, die SSE nicht puffert.
- `worker` läuft als genau **ein** Prozess mit 8 gleichzeitigen Jobs und den Warteschlangen `ki`, `deploy`, `forgejo`, `standard`. In B0 prüft der Bau-Agent gegen die gepinnte Procrastinate-Version, dass Sperren und Nebenläufigkeit so arbeiten, wie 06 Abschnitt 1 und 10 Abschnitt 4 sie benutzen, und hält das Ergebnis in `docs/annahmen.md` fest.
- Volumen: `db_daten` (PostgreSQL), `sc_daten` (`SC_DATENVERZEICHNIS`: git-Spiegel, Laufdateien).
- Alle Dienste mit `restart: unless-stopped`, Gesundheitsprüfungen für `db` und `web`.
- Die Container laufen als Nutzer ohne Root.

## 2. Vorbereitung in Forgejo

| Was | Wie |
|---|---|
| OAuth2-Anwendung | in den Einstellungen der Instanz oder einer Organisation. Weiterleitungsadresse: `<SC_BASIS_URL>/anmelden/rueckkehr/` (04 Abschnitt 1). |
| Bot-Konto | ein gewöhnliches Konto, z. B. `schwabencode-bot`, mit Schreibrecht auf die Repos der Projekte |
| Kommentar-Schlüssel | Zugriffstoken des Bot-Kontos mit den Bereichen: Issues schreiben, Repository lesen, Nutzer lesen |
| Code-Schlüssel | Zugriffstoken des Bot-Kontos mit den Bereichen: Repository schreiben, Nutzer lesen |
| Schutz des Hauptzweigs | Empfehlung: Der Hauptzweig ist in Forgejo geschützt, das Bot-Konto darf nicht direkt darauf schreiben, Merges nur über Pull Requests durch Menschen. Die Anwendung schreibt nie auf den Hauptzweig. |

Die genauen Namen der Bereiche (`write:issue`, `read:repository`, `write:repository`, `read:user`) prüft der Bau-Agent gegen die Forgejo-Version der Testumgebung und trägt sie ins Handbuch ein. Stellt sich heraus, dass das Anlegen eines Pull Requests einen Bereich braucht, den der Kommentar-Schlüssel schon hat, bleibt die Aufteilung trotzdem wie in E21: Der PR wird mit dem Code-Schlüssel angelegt.

**Hinweis für Betreiber mit Schutz vor der Forgejo-Instanz** (fail2ban, CrowdSec, Zugang nur mit Client-Zertifikat): Client-Zertifikat und Schlüssel **vor** der ersten Anmeldung in `.env` (Schritt 3 der Installation) und **vor** dem ersten „Verbindung testen“ in der Verbindung eintragen. Die Anwendung begrenzt ihre Anfragen und sperrt sich nach drei Ablehnungen selbst (04 Abschnitt 7), aber schon wenige Anfragen ohne Zertifikat können bei scharfen Regeln zählen.

## 3. Vorbereitung der Rechner

### Sandbox-Rechner (E15)
- Ein eigenes Konto ohne sudo. Öffentlicher Schlüssel der SSH-Verbindung in `authorized_keys`.
- Podman ohne Root (empfohlen) oder Docker. Bei Docker gehört das Konto zur Docker-Gruppe. Das Handbuch sagt deutlich: Diese Gruppe hat faktisch Verwaltungsrechte auf dem Rechner. Der Sandbox-Rechner soll deshalb nichts anderes Schützenswertes tragen.
- Vorhanden: `sh`, `timeout`. `git` ist auf dem Rechner selbst nicht nötig, es läuft im Container. Das Abbild des Projekts muss es deshalb enthalten (05 Abschnitt 9).
- Zugriff auf das Register der Abbilder, die die Projekte in `sandbox.abbild` nennen.
- Der Sandbox-Rechner darf derselbe Rechner sein, auf dem die Anwendung läuft. Auch dann geht der Weg über SSH und das eigene Konto.

### Dev-, Integrations- und Live-Umgebung
- Je Umgebung ein Konto mit genau den Rechten, die das Deploy-Skript braucht. Empfehlung: für Live ein eigener Schlüssel, der nur für diese Verbindung benutzt wird.
- Vorhanden: `bash`, `timeout`. Auf Dev zusätzlich `git` und was die Projektbefehle brauchen.
- `arbeitsverzeichnis` existiert und gehört dem Konto.

## 4. Sicherung und Wiederherstellung

**Zu sichern:**
1. Die Datenbank: `docker compose exec -T db pg_dump -U schwabencode -Fc schwabencode > sicherung.dump`, täglich. `-T` ist Pflicht: Ohne es läuft die Ausgabe über ein Terminal und kann das Binärformat beschädigen. Probe nach jeder Sicherung: `docker compose exec -T db pg_restore --list < sicherung.dump` endet mit 0. Datenbank und Datenbanknutzer heißen in `compose.yml` fest `schwabencode`.
2. `SC_DATENSCHLUESSEL` und `SC_GEHEIMSCHLUESSEL` aus `.env`, getrennt von der Datenbanksicherung aufbewahrt. Ohne `SC_DATENSCHLUESSEL` sind alle gespeicherten Zugangsdaten unlesbar.

Nicht zu sichern ist `sc_daten`: Die git-Spiegel entstehen beim nächsten Lauf neu, die Arbeitszweige laufender Aufgaben aus dem Stand in Forgejo (07 Abschnitt 2). Verloren geht dabei nur Arbeit, die noch nicht hochgeladen war.

**Wiederherstellung:** neue Instanz mit denselben Schlüsseln aufsetzen, `pg_restore` in die leere Datenbank, starten.

**Ohne Datenbanksicherung:** Projekte und Verbindungen neu anlegen, dann je Projekt `manage.py aus_forgejo_wiederherstellen --projekt <kurz>` (04 Abschnitt 10). Der Verlauf kommt aus Forgejo zurück, Zugangsdaten, Eingabepakete und Protokolle nicht.

## 5. Aktualisierung

### Der Anwendung
1. Sicherung ziehen.
2. Neue Version holen, `docker compose build`, `docker compose up -d`. Migrationen laufen beim Start.
3. `/gesund` prüfen.

Migrationen sind immer vorwärts verträglich mit laufenden Aufgaben: Keine Migration ändert die Bedeutung von Zuständen oder Schrittkennungen. Neue Pflichtfelder bekommen eine Vorgabe.

### Der Abhängigkeiten (E6: nur über einen eigenen, getesteten Durchlauf)
1. `make sperren` erzeugt neue Lockdateien.
2. `make pruefen` und `make e2e` müssen grün sein.
3. Ein eigener Commit nur mit den Lockdateien, Betreff `Abhängigkeiten aktualisiert <Datum>`, in der Nachricht die Liste der geänderten Versionen.
4. Wechsel der Django-LTS-Linie oder der PostgreSQL-Hauptversion sind eigene Vorhaben mit eigenem Plan.

Das Handbuch empfiehlt einen Durchlauf im Vierteljahr und sofort bei Sicherheitsmeldungen zu einer der Abhängigkeiten aus 01 Abschnitt 5.

### Schlüsselwechsel
`manage.py datenschluessel_wechseln --neu <schluessel>` entschlüsselt alle geheimen Felder mit dem alten Schlüssel (`SC_DATENSCHLUESSEL`) und verschlüsselt sie mit dem neuen, in einer Transaktion. Danach den neuen Schlüssel in `.env` eintragen und neu starten.
Der Befehl läuft im Worker-Container, nicht im Prozess `web` (01 Abschnitt 8, E30).

## 6. Lernschleife: neue Version einer Schrittdefinition

Grundlage: Anregung 5 aus der Übergabe im Stand von Commit `e3c45e4` (der Rückblick schlägt vor, ein Mensch gibt frei, der Hash steht im Issue).

1. Schritt `rueckblick` erzeugt Zeilen in `Definitionsvorschlag` (05 Abschnitt 10.16).
2. Die Seite „Definitionsvorschläge“ des Projekts (`/p/<kurz>/vorschlaege/`) zeigt je Vorschlag: betroffene Definition, Begründung, vorgeschlagene Änderung, die Aufgabe, aus der er stammt, und wie oft ein Vorschlag zu derselben Definition schon gemacht wurde.
3. **Verwerfen** (P+ des Projekts oder Instanz-Admin): Status `verworfen`.
4. **Übernehmen** (P+ des Projekts): Die Anwendung legt im selben Projekt eine neue Aufgabe der Hauptkette an, Titel „Schrittdefinition <kennung> anpassen“, Beschreibung = Begründung und vorgeschlagene Änderung, Ziel = die Datei `.schwabencode/schritte/<kennung>/prompt.md` (oder `schritt.toml`) im Projekt-Repo. Status `uebernommen`.
5. Diese Aufgabe läuft durch die normale Kette. Weil sie `.schwabencode/` berührt, gilt die Sperrliste (zwei Arme im Diff-Review, kein Überspringen), und ein Mensch gibt den Plan frei und mergt.
6. Nach dem Merge gilt die neue Definition für alle folgenden Läufe des Projekts. Ihr Hash steht in jedem Lauf und jedem Kommentar (05 Abschnitt 1).

Es gibt damit keinen eigenen Mechanismus zum Ändern von Definitionen: Die Anwendung ändert ihre Prompts mit denselben Schritten und Prüfungen wie jeden anderen Code.

Die mitgelieferten Definitionen in `schritte/` ändert nur eine neue Version der Anwendung. Bewährt sich eine Projekt-Überschreibung, trägt der Hersteller sie von Hand in `schritte/` ein.

## 7. Störungen

Das Handbuch enthält eine Tabelle „Anzeichen → Ursache → Abhilfe“ mindestens für:

| Anzeichen | Ursache | Abhilfe |
|---|---|---|
| `/gesund` liefert 503 | Worker läuft nicht oder Datenbank nicht erreichbar | `docker compose ps`, Protokoll des Workers |
| „Forgejo-Verbindung gesperrt“ | drei Ablehnungen in Folge (Schlüssel widerrufen, Zertifikat fehlt oder abgelaufen, Schutzsystem) | Ursache beheben, dann „Sperre aufheben“. Nicht vorher. |
| „Forgejo-Spiegel unvollständig“ an einer Aufgabe | eine Outbox-Zeile endgültig gescheitert (Issue gelöscht, Etikett entfernt) | Fehlertext lesen, Zustand in Forgejo richten, „erneut senden“ |
| Läufe bleiben `wartend` | LLM-Anbieter nicht erreichbar oder ein langer Lauf belegt das Gerät | Seite „Betrieb“, Testanfrage unter „Modellprofile“ |
| Lauf scheitert mit „Ausgabe ungültig“ | Modell hält das Schema nicht | anderen `schema_modus` oder anderes Modell wählen, sonst Schritt von Hand |
| Einrichten der Sandbox scheitert | Abbild nicht ladbar, `einrichten` scheitert, kein Netz | Ausgabe im Lauf lesen, Befehl auf dem Sandbox-Rechner von Hand nachstellen |
| SSH scheitert mit Hostschlüssel-Fehler | Rechner neu aufgesetzt | Hostschlüssel auf sicherem Weg prüfen, in der Verbindung neu abrufen und bestätigen |

## 8. Was der Betreiber wissen muss

Ein eigener Abschnitt im Handbuch, in klaren Sätzen:

- Die Anwendung führt KI-erzeugten Code aus. In der Sandbox geschieht das ohne Netz und mit begrenzten Mitteln. Auf einer Dev-Umgebung per SSH gibt es diese Abschottung nicht.
- Die Projektbefehle aus `.schwabencode/projekt.toml` und die Deploy-Skripte stammen aus dem Repo des Projekts. Wer dort auf den Hauptzweig schreiben darf, bestimmt, was auf den Umgebungen ausgeführt wird. Der Schutz des Hauptzweigs in Forgejo gehört deshalb zur Sicherheit der Anwendung.
- Live wird nur durch einen Menschen mit der Rolle Leitung ausgelöst. Wer diese Rolle bekommt, entscheidet der Admin des Projekts.
- Texte aus Aufgaben, Code und Protokollen gehen an den eingetragenen LLM-Anbieter. Bei einem lokalen Gerät bleiben sie im Haus. Bei einem fremden Anbieter nicht.
- Geheimnisse werden vor dem Speichern von Ausgaben geschwärzt, soweit die Muster sie erkennen. Das ist ein Netz, keine Garantie.
