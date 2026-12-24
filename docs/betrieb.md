# Betrieb von Schwabencode

Handbuch für den Betreiber einer Instanz, nach `docs/spec/13-betrieb.md`. Stand: Version vor 1.0,
gebaut bis B10 schlank. Was noch fehlt, steht jeweils als „noch nicht verfügbar“ dabei.

## 1. Installation

1. Repo holen, `.env.beispiel` nach `.env` kopieren.
2. Schlüssel erzeugen und eintragen. Beide Einzeiler laufen im Abbild, der Rechner braucht kein
   Python:
   ```sh
   docker compose build web
   docker run --rm schwabencode:lokal python -c 'import secrets; print(secrets.token_urlsafe(50))'   # SC_GEHEIMSCHLUESSEL
   docker run --rm schwabencode:lokal python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'   # SC_DATENSCHLUESSEL
   ```
   `bash werkzeuge/env_erzeugen.sh .env` erledigt Schritt 1 und 2 auf einmal, mit Platzhaltern
   für die Anmeldung. Eine vorhandene `.env` überschreibt es nicht.
3. In Forgejo eine OAuth2-Anwendung anlegen (Abschnitt 2). Kennung und Geheimnis in
   `SC_OAUTH_CLIENT_ID` und `SC_OAUTH_CLIENT_SECRET`, dazu `SC_BASIS_URL` und
   `SC_OAUTH_FORGEJO_URL`. Verlangt die Forgejo-Instanz ein Client-Zertifikat oder eine eigene
   Zertifizierungsstelle, **jetzt** auch `SC_OAUTH_CLIENT_ZERT_DATEI`,
   `SC_OAUTH_CLIENT_SCHLUESSEL_DATEI` und `SC_OAUTH_CA_DATEI` eintragen und die Dateien in den
   Container einhängen. Sonst scheitert schon die erste Anmeldung.
4. `docker compose up -d`. Der Dienst `web` führt beim Start die Migrationen, die Cache-Tabelle
   und die statischen Dateien aus. Der Dienst `worker` wartet, bis die Migrationen durch sind.
5. `/gesund` prüfen: 200, wenn die Datenbank antwortet und der Worker in den letzten 120 Sekunden
   einen Herzschlag geschrieben hat, sonst 503.
6. Im Browser `SC_BASIS_URL` öffnen und mit Forgejo anmelden. Der erste Nutzer wird Instanz-Admin.
7. Unter „Verbindungen“ Forgejo, Sandbox-Rechner und LLM anlegen und testen. Unter „Modellprofile“
   die vier Profile zuweisen. Ohne Verbindung läuft die Schein-KI.
8. Projekt anlegen, Umgebungen und Rollen eintragen, „Projekt einrichten“.

`werkzeuge/installation_pruefen.sh` spielt die Schritte 1, 2, 4 und 5 in einem frischen
Compose-Projekt nach und räumt danach wieder ab. Die Schritte 6 und 7 spielt es noch nicht nach.

**Zum Aufbau von `compose.yml`:**
- `web` hört im Container auf Port 8000 und ist nur auf `127.0.0.1:8000` veröffentlicht. TLS und
  der öffentliche Zugang sind Sache eines vorgeschalteten Webservers.
- `worker` ist genau ein Prozess mit 8 gleichzeitigen Jobs und den Warteschlangen `ki`, `deploy`,
  `forgejo` und `standard`.
- Volumen: `db_daten` (PostgreSQL) und `sc_daten` (`SC_DATENVERZEICHNIS`: git-Spiegel und
  Laufdateien).

Beispiel Caddy:
```
schwabencode.example.org {
    reverse_proxy 127.0.0.1:8000 {
        flush_interval -1
    }
}
```

Beispiel nginx. `proxy_buffering off` ist nötig, sonst kommt der Chat-Strom (SSE) erst am Ende an:
```
server {
    server_name schwabencode.example.org;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
}
```

## 2. Vorbereitung in Forgejo

| Was | Wie |
|---|---|
| OAuth2-Anwendung | in den Einstellungen der Instanz oder einer Organisation. Weiterleitungsadresse: `<SC_BASIS_URL>/anmelden/rueckkehr/` |
| Bot-Konto | ein gewöhnliches Konto, z. B. `schwabencode-bot`, mit Schreibrecht auf die Repos der Projekte |
| Kommentar-Schlüssel | Zugriffstoken des Bot-Kontos mit `write:issue`, `read:repository`, `read:user` |
| Code-Schlüssel | Zugriffstoken des Bot-Kontos mit `write:repository`, `read:user`. Mit ihm legt die Anwendung auch die Pull Requests an. |
| Schutz des Hauptzweigs | Empfehlung: Der Hauptzweig ist geschützt, das Bot-Konto schreibt nicht direkt darauf, gemergt wird nur über Pull Requests durch Menschen. Die Anwendung schreibt nie auf den Hauptzweig. |

Die Bereiche sind gegen die Forgejo-Version der Testumgebung geprüft
(`werkzeuge/forgejo_einrichten.py`).

**Steht ein Schutzsystem vor Forgejo** (fail2ban, CrowdSec, Zugang nur mit Client-Zertifikat):
Client-Zertifikat und Schlüssel **vor** der ersten Anmeldung in `.env` eintragen, und **vor** dem
ersten „Verbindung testen“ in der Verbindung. Die Anwendung begrenzt ihre Anfragen und sperrt sich
nach drei Ablehnungen selbst. Bei scharfen Regeln können aber schon wenige Anfragen ohne Zertifikat
zählen.

## 3. Vorbereitung der Rechner

### Sandbox-Rechner
- Ein eigenes Konto ohne sudo, der öffentliche Schlüssel der SSH-Verbindung in `authorized_keys`.
- Podman ohne Root (empfohlen) oder Docker. Bei Docker gehört das Konto zur Docker-Gruppe. **Diese
  Gruppe hat faktisch Verwaltungsrechte auf dem Rechner.** Der Sandbox-Rechner soll deshalb nichts
  anderes Schützenswertes tragen.
- Vorhanden sein müssen `sh` und `timeout`. `git` läuft im Container, das Abbild des Projekts muss
  es enthalten.
- Zugriff auf das Register der Abbilder, die die Projekte in `sandbox.abbild` nennen.
- Der Sandbox-Rechner darf der Rechner der Anwendung sein. Auch dann geht der Weg über SSH und das
  eigene Konto.

### Dev-, Integrations- und Live-Umgebung
- Je Umgebung ein Konto mit genau den Rechten, die das Deploy-Skript braucht. Für Live empfiehlt
  sich ein eigener Schlüssel, der nur für diese Verbindung benutzt wird.
- Vorhanden sein müssen `bash` und `timeout`, auf Dev zusätzlich `git` und was die Projektbefehle
  brauchen.
- Das `arbeitsverzeichnis` existiert und gehört dem Konto.
- Deploy: `.schwabencode/deploy.sh <umgebung> <commit>` läuft dort mit `[deploy].zeitlimit_s`
  (Vorgabe und Höchstwert 1800 Sekunden), danach `.schwabencode/smoke.sh` mit 300 Sekunden. Beide
  Ausgaben stehen geschwärzt im Deployprotokoll. Ein gescheiterter Deploy wird nie von selbst
  wiederholt.

## 4. Sicherung und Wiederherstellung

**Zu sichern:**
1. Die Datenbank, täglich:
   `docker compose exec -T db pg_dump -U schwabencode -Fc schwabencode > sicherung.dump`.
   `-T` ist Pflicht, sonst läuft die Ausgabe über ein Terminal und das Binärformat kann Schaden
   nehmen. Probe nach jeder Sicherung:
   `docker compose exec -T db pg_restore --list < sicherung.dump` endet mit 0.
2. `SC_DATENSCHLUESSEL` und `SC_GEHEIMSCHLUESSEL` aus `.env`, getrennt von der Datenbanksicherung.
   Ohne `SC_DATENSCHLUESSEL` sind alle gespeicherten Zugangsdaten unlesbar.

Nicht zu sichern ist `sc_daten`. Die git-Spiegel entstehen beim nächsten Lauf neu, die
Arbeitszweige laufender Aufgaben aus dem Stand in Forgejo. Verloren geht nur Arbeit, die noch nicht
hochgeladen war.

**Wiederherstellung:** neue Instanz mit denselben Schlüsseln aufsetzen, `pg_restore` in die leere
Datenbank, starten.

**Ohne Datenbanksicherung:** Projekte und Verbindungen neu anlegen. Den Verlauf aus Forgejo
zurückzuholen (`aus_forgejo_wiederherstellen`) ist **noch nicht verfügbar**.

## 5. Aktualisierung

### Der Anwendung
1. Sicherung ziehen.
2. Neue Version holen, `docker compose build`, `docker compose up -d`. Die Migrationen laufen beim
   Start.
3. `/gesund` prüfen.

Keine Migration ändert die Bedeutung von Zuständen oder Schrittkennungen. Neue Pflichtfelder
bekommen eine Vorgabe.

### Der Abhängigkeiten
1. `make sperren` erzeugt neue Lockdateien.
2. `make pruefen` und `make e2e` müssen grün sein.
3. Ein eigener Commit nur mit den Lockdateien, Betreff `Abhängigkeiten aktualisiert <Datum>`, in der
   Nachricht die Liste der geänderten Versionen.
4. Ein Wechsel der Django-LTS-Linie oder der PostgreSQL-Hauptversion ist ein eigenes Vorhaben mit
   eigenem Plan.

Empfohlen ist ein Durchlauf im Vierteljahr und sofort bei einer Sicherheitsmeldung zu einer der
Abhängigkeiten.

### Schlüsselwechsel
`datenschluessel_wechseln` ist **noch nicht verfügbar**. Bis dahin bleibt `SC_DATENSCHLUESSEL`
unverändert.

## 6. Lernschleife

Der Schritt `rueckblick` schlägt am Ende jeder Aufgabe bis zu drei Änderungen an
Schrittdefinitionen vor. Die Vorschläge stehen in seinem Lauf und in seinem Kommentar im Issue. Die
Seite „Definitionsvorschläge“ mit „Übernehmen“ und „Verwerfen“ ist **noch nicht verfügbar**.
Übernehmen heißt dann: Die Anwendung legt eine Aufgabe an, die
`.schwabencode/schritte/<kennung>/` im Projekt ändert. Die läuft durch die normale Kette mit
Sperrliste, Planfreigabe und Merge durch einen Menschen.

Die mitgelieferten Definitionen in `schritte/` ändert nur eine neue Version der Anwendung.

## 7. Störungen

Erste Anlaufstelle ist die Seite „Betrieb“ (`/instanz/betrieb/`, nur Instanz-Admin). Sie zeigt den
Herzschlag des Workers, die Warteschlangen, offene und gescheiterte Outbox-Zeilen und den
Abgleichstand je Projekt.

| Anzeichen | Ursache | Abhilfe |
|---|---|---|
| `/gesund` liefert 503 | Worker läuft nicht oder Datenbank nicht erreichbar | `docker compose ps`, Protokoll des Workers |
| „Forgejo-Verbindung gesperrt“ | drei Ablehnungen in Folge (Schlüssel widerrufen, Zertifikat fehlt oder abgelaufen, Schutzsystem) | Ursache beheben, dann „Sperre aufheben“. Nicht vorher. |
| „Forgejo-Spiegel unvollständig“ an einer Aufgabe | eine Outbox-Zeile endgültig gescheitert (Issue gelöscht, Etikett entfernt) | Fehlertext lesen, Zustand in Forgejo richten, „erneut senden“ |
| Ein Bot-Kommentar wurde in Forgejo gelöscht | Handarbeit in Forgejo | nichts: Der Vollabgleich legt den Kommentar eines Laufs einmal am Tag neu an |
| Läufe bleiben `wartend` | LLM-Anbieter nicht erreichbar oder ein langer Lauf belegt das Gerät | Seite „Betrieb“, Testanfrage unter „Modellprofile“ |
| Ein Deploy bleibt `wartend` | ein anderer Deploy auf derselben Umgebung läuft oder hängt | Seite „Betrieb“, Warteschlange `deploy`. Ist der Worker während eines Deploys gestorben, beendet der Wiederanlauf dessen Job nach 60 s ohne Herzschlag als gescheitert und gibt die Sperre frei. Wiederholt wird der Deploy nicht (R2): neu auslösen. |
| Lauf scheitert mit „Ausgabe ungültig“ | Modell hält das Schema nicht | anderen `schema_modus` oder anderes Modell wählen, sonst Schritt von Hand |
| Einrichten der Sandbox scheitert | Abbild nicht ladbar, `einrichten` scheitert, kein Netz | Ausgabe im Lauf lesen, Befehl auf dem Sandbox-Rechner von Hand nachstellen |
| SSH scheitert mit Hostschlüssel-Fehler | Rechner neu aufgesetzt | Hostschlüssel auf sicherem Weg prüfen, in der Verbindung neu abrufen und bestätigen |

## 8. Was der Betreiber wissen muss

- Die Anwendung führt KI-erzeugten Code aus. In der Sandbox geschieht das ohne Netz und mit
  begrenzten Mitteln. Auf einer Dev-Umgebung per SSH gibt es diese Abschottung nicht.
- Die Projektbefehle aus `.schwabencode/projekt.toml` und die Deploy-Skripte stammen aus dem Repo
  des Projekts. Wer dort auf den Hauptzweig schreiben darf, bestimmt, was auf den Umgebungen
  ausgeführt wird. Der Schutz des Hauptzweigs in Forgejo gehört deshalb zur Sicherheit der
  Anwendung.
- Live löst nur ein Mensch mit der Rolle Leitung aus, nach Eingabe der Kurzbezeichnung des
  Projekts. Wer diese Rolle bekommt, entscheidet der Admin des Projekts.
- Texte aus Aufgaben, Code und Protokollen gehen an den eingetragenen LLM-Anbieter. Bei einem
  lokalen Gerät bleiben sie im Haus, bei einem fremden Anbieter nicht.
- Geheimnisse werden vor dem Speichern von Ausgaben geschwärzt, soweit die Muster sie erkennen. Das
  ist ein Netz, keine Garantie.

## 9. Erster Probebetrieb

Vor dem ersten echten Projekt ein Durchgang mit einem unkritischen Projekt, ohne Live-Umgebung:

1. Installation nach Abschnitt 1, Verbindungen anlegen, jede mit „Verbindung testen“ grün.
2. Ein Projekt einrichten, nur `dev` und `int`. „Projekt einrichten“ muss jede Zeile bestehen.
3. Eine kleine Aufgabe von der Tafel bis zum Pull Request führen. Dabei je einmal pausieren und
   fortsetzen, einen Lauf zurückweisen, eine Annahme ändern.
4. Den Deploy auf `int` auslösen und das Deploy-Protokoll lesen.
5. Eine Sicherung nach Abschnitt 4 ziehen und in eine zweite, leere Instanz mit denselben
   Schlüsseln zurückspielen: Projekte, Verbindungen und Aufgaben müssen da sein, „Verbindung
   testen“ muss grün bleiben. Diese Probe ist in den Tests nicht enthalten.
6. Die Protokolle von `web` und `worker` durchsehen: kein Token, kein Schlüssel im Klartext.
7. Mit einer Rolle unter Leitung prüfen, dass die Live-Seite nicht erreichbar ist.

Erst danach eine Live-Umgebung eintragen. Ihre SSH-Verbindung dient nur dieser einen Umgebung.
