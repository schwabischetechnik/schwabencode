# 07 Arbeitsplatz, SSH, Sandbox und git

> Umsetzung: `schwabencode_kern/arbeitsplatz.py`, `ssh.py`, `git.py`. Grundlage: E3 (Arbeitsort wählbar, eine Schnittstelle), E15 (Sandbox-Rechner per SSH, SSH als einziger Ausführungsweg), 01 Abschnitt 8 (kein Geheimnis im Arbeitsplatz).

## 1. Schnittstelle `Arbeitsplatz`

```python
class Arbeitsplatz(Protocol):
    def aufbauen(self, buendel: bytes, zweig: str, commit: str) -> None: ...
    def lesen(self, pfad: str) -> bytes: ...
    def schreiben(self, pfad: str, inhalt: bytes) -> None: ...
    def loeschen(self, pfad: str) -> None: ...
    def suchen(self, muster: str, pfad: str) -> list[Treffer]: ...
    def ausfuehren(self, befehl: str, argumente: list[str], zeitlimit_s: int) -> Befehlsergebnis: ...
    def git(self, *argumente: str) -> Befehlsergebnis: ...   # nur die festen Aufrufe aus Abschnitt 6
    def buendel_holen(self, zweig: str, basis: str) -> bytes: ...
    def abbauen(self) -> None: ...
```

- `befehl` ist immer ein **Name** aus `[befehle]` der `projekt.toml` des Hauptzweigs. Der Arbeitsplatz bekommt beim Erzeugen die Zuordnung Name → Befehlszeile und die Liste der erlaubten Namen. Ein unbekannter oder nicht erlaubter Name ergibt `BefehlNichtErlaubt`, ohne dass etwas ausgeführt wird.
- `argumente` werden einzeln mit `shlex.quote` maskiert und an die Befehlszeile angehängt.
- `Befehlsergebnis`: `exit_code`, `ausgabe` (stdout und stderr zusammen, höchstens 1 MB, danach abgeschnitten mit Hinweis), `dauer_ms`, `zeitlimit_erreicht`.
- Pfadregel für `lesen`, `schreiben`, `loeschen`, `suchen`: relativ, kein `..`-Bestandteil, kein `.git`-Bestandteil im Text, kein führender `/`, kein Nullbyte. Zusätzlich prüft jede Umsetzung auf dem Zielsystem, dass der aufgelöste Pfad (`realpath`) innerhalb des Arbeitsverzeichnisses liegt und keine Komponente `.git` hat (Schutz gegen symbolische Verweise, auch auf `.git`).
- Der Orchestrator kennt nur diese Schnittstelle. Welche Umsetzung benutzt wird, entscheidet `Projekt.arbeitsort`.

## 2. git im Worker (`git.py`)

Der Worker hält je Projekt einen **Spiegel**: ein nacktes Repository unter `<SC_DATENVERZEICHNIS>/spiegel/<projekt_id>.git`.

| Funktion | git-Aufruf (sinngemäß) |
|---|---|
| `spiegel_aktualisieren` | beim ersten Mal `git init --bare` und `git remote add origin <url>`, danach immer `git fetch --prune origin '+refs/heads/*:refs/remotes/origin/*'`. Die Zweige aus Forgejo liegen damit unter `refs/remotes/origin/`, der Hauptzweig ist `refs/remotes/origin/<hauptzweig>`. Die Arbeitszweige der Aufgaben liegen unter `refs/heads/` und werden vom Abruf **nie** berührt oder entfernt, auch wenn sie in Forgejo noch fehlen. Fehlt umgekehrt `refs/heads/<zweig>` einer laufenden Aufgabe (neuer Spiegel nach Verlust des Datenverzeichnisses oder nach einer Wiederherstellung) und gibt es `refs/remotes/origin/<zweig>`, wird der Zweig daraus angelegt. |
| `hauptzweig_buendel()` | `git bundle create - refs/remotes/origin/<hauptzweig>`, nur für den Bau des vorbereiteten Abbilds |
| `letzte_commits(pfad, anzahl)` | `git log -n <anzahl> --format=%H%x09%s refs/remotes/origin/<hauptzweig> -- <pfad>` für die Quellen `letzte_commits` und `absichtsbelege` (05 Abschnitt 3) |
| `fern_pruefen()` | `git ls-remote --heads origin`, nur bei „Projekt einrichten“. Nimmt Marken wie jeder Netzaufruf. |
| `zweig_abholen(zweig)` | Nur für Handarbeit und geänderten PR-Kopf: `git branch -f <zweig> refs/remotes/origin/<zweig>`, nachdem geprüft ist, dass dieser Stand vom bisherigen Kopf oder von `basis_commit` abstammt. |
| `datei_lesen(commit, pfad)` | `git show <commit>:<pfad>` |
| `suchen(commit, muster, pfad)` | `git grep -n -I -F -i -e <muster> <commit> -- <pfad>` |
| `diff(basis, kopf)` | `git diff --no-color -U3 <basis>..<kopf>` |
| `geaenderte_dateien(basis, kopf)` | `git diff --name-status <basis>..<kopf>` |
| `zweig_anlegen(zweig, commit)` | `git branch <zweig> <commit>`, wenn der Zweig im Spiegel noch nicht existiert. Vor `umsetzung:1` mit `basis_commit`. |
| `buendel_erzeugen(zweig)` | `git bundle create - <zweig>` für den Aufbau eines Arbeitsplatzes. Der Zweig existiert im Spiegel immer, siehe Zeile davor. |
| `buendel_einspielen(daten, zweig)` | `git fetch <buendeldatei> <zweig>:<zweig>` |
| `hochladen(zweig)` | `git push origin <zweig>` (nie mit `--force`) |
| `ist_vorfahre(a, b)` | `git merge-base --is-ancestor a b` |

Zugang zu Forgejo:
- Adresse: `<basis_url>/<besitzer>/<repo>.git` über HTTPS.
- Der Code-Schlüssel wird über ein `GIT_ASKPASS`-Hilfsskript gereicht, das Nutzername (`bot_name`) und Schlüssel aus Umgebungsvariablen des einen Aufrufs liest. Der Schlüssel steht nie in der Adresse, nie in `.git/config`, nie in einer Protokollzeile.
- mTLS: `-c http.sslCert=<datei> -c http.sslKey=<datei>`, bei eigener Zertifizierungsstelle `-c http.sslCAInfo=<datei>`. Die Dateien liegen für die Dauer des Aufrufs in einem Verzeichnis mit Rechten 0700 unter `<SC_DATENVERZEICHNIS>/tmp/` und werden danach gelöscht. Proxy: `-c http.proxy=<proxy_url>`.
- Vor jedem Netzaufruf von git nimmt der Aufrufer drei Marken der Ratenbegrenzung und beachtet den Schutzschalter (04 Abschnitt 7). Ein gescheiterter Aufruf mit HTTP 400, 401 oder 403 in der Fehlerausgabe zählt als Ablehnung.
- Alle git-Aufrufe laufen mit `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, eigenem `HOME` unter `<SC_DATENVERZEICHNIS>/githeim/` und Zeitlimit 300 Sekunden.

**Der Code-Schlüssel verlässt den Worker nie.** Ein Arbeitsplatz bekommt den Code als git-Bündel und liefert seine Commits als Bündel zurück. Hochgeladen wird nur aus dem Spiegel.

## 3. SSH (`ssh.py`)

Aufruf des OpenSSH-Clients des Systems über `subprocess`, keine SSH-Bibliothek.

```
ssh -F /dev/null -i <schluesseldatei> -p <port>
    -o BatchMode=yes -o IdentitiesOnly=yes
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile=<known_hosts_datei>
    -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=4
    -o ControlMaster=auto -o ControlPath=<verzeichnis>/%C -o ControlPersist=60
    <benutzer>@<host> -- <befehl>
```

- **Schlüssel und Hostschlüssel:** Für die Dauer eines Laufs legt `ssh.sitzung(verbindung)` ein Verzeichnis (Rechte 0700) unter `<SC_DATENVERZEICHNIS>/tmp/` an mit der Schlüsseldatei (0600) und einer `known_hosts`-Datei, die genau die eine Zeile `hostschluessel` der Verbindung enthält. Beim Verlassen wird die Steuerverbindung beendet (`ssh -O exit`) und das Verzeichnis gelöscht.
- **Kein blindes Vertrauen:** Ein unbekannter oder geänderter Hostschlüssel lässt den Aufruf scheitern. Die Einrichtungsseite einer SSH-Verbindung bietet „Hostschlüssel abrufen“ (`ssh-keyscan -p <port> <host>`), zeigt den Fingerabdruck an und speichert ihn erst nach Bestätigung durch den Admin.
- **Befehl:** `ssh.ausfuehren(sitzung, argv, eingabe=None, zeitlimit_s=…)` baut aus `argv` eine Befehlszeile, in der jedes Element mit `shlex.quote` maskiert ist. Es gibt keine Funktion, die eine fertige Shell-Zeile annimmt, mit Ausnahme der festen Vorlagen in diesem Dokument und in 10.
- **Eingabe:** `eingabe` wird über stdin gereicht (Dateiinhalte, Bündel, Skripte).
- **Zeitlimit:** Nach Ablauf wird der lokale Prozess beendet. Der ferne Befehl läuft unter `timeout --signal=TERM --kill-after=10 <sekunden>`. `timeout` steht immer unmittelbar vor einem Programm, nie vor einem Shell-Befehl wie `cd`. Braucht ein Aufruf ein Verzeichnis oder Umgebungsvariablen, hat er die Form `timeout … sh -c 'cd "$1" && shift && exec "$@"' sh <verzeichnis> <programm> <argumente…>`, Variablen über `exec env NAME=wert <programm> …`.
- **„Verbindung testen“:** führt `true` aus und zeigt Erfolg oder die Fehlerausgabe.

## 4. Umsetzung `SandboxArbeitsplatz` (Arbeitsort `sandbox`)

Container auf dem Sandbox-Rechner, gesteuert über SSH. `<lz>` ist `podman` oder `docker` nach `Projekt.sandbox_laufzeit`. Namen: `sc-<projekt_id>-<aufgabe_id>-<lauf_nummer>`.

### Vorbereitetes Abbild
Der Befehl `einrichten` braucht meist Netz (Pakete laden), die Arbeit selbst soll ohne Netz laufen. Deshalb zwei Stufen:

1. **Schlüssel des Abbilds:** SHA-256 über `sandbox.abbild`, die Befehlszeile `einrichten` und den Inhalt der Dateien, die es am Hauptzweig gibt aus der festen Liste: `pyproject.toml`, `requirements*.txt`, `uv.lock`, `poetry.lock`, `package.json`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `composer.json`, `composer.lock`, `go.mod`, `go.sum`, `Cargo.toml`, `Cargo.lock`, `Gemfile`, `Gemfile.lock`. Abbildname: `sc-vorbereitet-<projekt_id>:<erste 16 Zeichen>`.
2. Existiert das Abbild auf dem Sandbox-Rechner (`<lz> image exists` beziehungsweise `<lz> image inspect`), wird es benutzt.
3. Sonst: Container aus `sandbox.abbild` starten (mit Netz, wenn `netz_beim_einrichten`), Code des Hauptzweigs einspielen (`hauptzweig_buendel()` über stdin nach `/tmp/b.bundle`, dann `git init /arbeit`, `git -C /arbeit fetch /tmp/b.bundle refs/remotes/origin/<hauptzweig>`, `git -C /arbeit checkout -B <hauptzweig> FETCH_HEAD`), `einrichten` in `/arbeit` ausführen (Zeitlimit `zeitlimit_befehl_s`), `<lz> commit` auf den Abbildnamen, Container entfernen. Scheitert `einrichten`, scheitert der Lauf mit der Ausgabe.
4. Ältere Abbilder `sc-vorbereitet-<projekt_id>:*` werden nach erfolgreichem Bau entfernt.

### Arbeitscontainer

```
<lz> run -d --name <name> --network none
     --memory <speicher_mb>m --cpus <cpus> --pids-limit 512
     --cap-drop ALL --security-opt no-new-privileges
     --workdir /arbeit <vorbereitetes abbild> sleep infinity
```

| Methode | Umsetzung |
|---|---|
| `aufbauen` | Container starten. Bündel über stdin: `<lz> exec -i <name> sh -c 'cat > /tmp/b.bundle'`, dann im Container (in `/arbeit` liegt aus dem vorbereiteten Abbild schon ein Klon samt dem, was `einrichten` angelegt hat): `git -C /arbeit fetch /tmp/b.bundle <zweig>`, `git -C /arbeit checkout -B <zweig> FETCH_HEAD`, `git -C /arbeit reset --hard <commit>`. Kein `git clean`, damit das Ergebnis von `einrichten` bleibt. Für Prüfläufe ist `<commit>` der `kopf_commit`, für den ersten Lauf der Umsetzung der `basis_commit`. `git config user.name` und `user.email` setzen. |
| `lesen` | `<lz> exec <name> cat -- <pfad>` nach der Pfadprüfung |
| `schreiben` | `<lz> exec -i <name> sh -c 'mkdir -p "$(dirname "$1")" && cat > "$1"' sh <pfad>` |
| `loeschen` | `<lz> exec <name> rm -f -- <pfad>` |
| `suchen` | `<lz> exec <name> grep -rnIF --exclude-dir=.git -e <muster> -- <pfad>` im Verzeichnis `/arbeit`, höchstens 50 Zeilen. `<pfad>` ist ein Verzeichnis oder eine Datei, die Wurzel ist `.`. Platzhalter werden nicht aufgelöst. |
| `ausfuehren` | `<lz> exec <name> timeout … sh -c '<befehlszeile> <maskierte argumente>'` im Verzeichnis `/arbeit` |
| `git` | `<lz> exec <name> git -C /arbeit …` |
| `buendel_holen` | `<lz> exec <name> git -C /arbeit bundle create - <basis>..<zweig>` über stdout. Nur aufrufen, wenn der Kopf von `<basis>` abweicht (ein leeres Bündel lehnt git ab). |
| `abbauen` | `<lz> rm -f <name>` |

Die Pfadprüfung im Container: `<lz> exec <name> sh -c 'p=$(realpath -m -- "$1") || exit 9; case "$p" in /arbeit|/arbeit/*) ;; *) exit 9;; esac; case "${p#/arbeit}" in */.git|*/.git/*) exit 9;; esac' sh /arbeit/<pfad>`. Exit-Code 9 ergibt `PfadAusserhalb`, auch wenn `realpath` fehlt oder scheitert (die Prüfung scheitert geschlossen).

**Aufräumen:** Ein Job läuft stündlich je Sandbox-Verbindung, listet Container mit Namensanfang `sc-` und entfernt jene, deren Lauf nicht mehr im Zustand `laeuft` ist.

**Anforderungen an den Sandbox-Rechner** (stehen in 13): ein eigenes Konto ohne sudo, Podman ohne Root oder Mitgliedschaft in einer Docker-Gruppe auf einem Rechner, der nichts anderes Schützenswertes trägt, `timeout` und `sh` vorhanden. Anforderungen an das Abbild des Projekts: 05 Abschnitt 9.

## 5. Umsetzung `SshArbeitsplatz` (Arbeitsort `dev_ssh`)

Die KI arbeitet auf der Dev-Umgebung des Projekts in einem eigenen Verzeichnis je Aufgabe: `<Umgebung.arbeitsverzeichnis>/sc-<aufgabe_id>/`. Das Verzeichnis bleibt zwischen den Läufen einer Aufgabe bestehen und wird beim Abschluss oder Abbruch der Aufgabe entfernt.

| Methode | Umsetzung |
|---|---|
| `aufbauen` | Existiert das Verzeichnis nicht: Bündel nach `<basis>/sc-<aufgabe_id>.bundle` schreiben, `git clone -b <zweig>` daraus, Bündel löschen. Existiert es: Bündel einspielen (`git fetch`), `git checkout <zweig>`, `git reset --hard <commit>`, `git clean -fd`. |
| `lesen`, `schreiben`, `loeschen`, `suchen` | wie in der Sandbox, ohne `<lz> exec`, mit `cd <verzeichnis>` und derselben `realpath`-Prüfung gegen das Verzeichnis; sie scheitert geschlossen (Exit 9), wenn `realpath` fehlt, scheitert oder kein absolutes Verzeichnis liefert |
| `ausfuehren` | `timeout … sh -c 'cd "$1" && shift && exec sh -c "$1"' sh <verzeichnis> '<befehlszeile> <maskierte argumente>'`. Erlaubt sind nur Befehle nach `Umgebung.erlaubte_befehle` (02). |
| `abbauen` | nichts. Das Verzeichnis entfernt der Job `arbeitsverzeichnis_entfernen` beim Ende der Aufgabe: `rm -rf -- <basis>/sc-<aufgabe_id>` nach Prüfung, dass der Pfad genau diese Form hat. |

Unterschied zur Sandbox, der in der Oberfläche beim Einrichten als Warnung steht: Auf der Dev-Umgebung gibt es keine technische Abschottung. Die Befehle des Projekts laufen mit den Rechten des SSH-Kontos und mit Netz. Schutz bieten nur die Befehlsliste, die Pfadprüfung und das eigene Verzeichnis.

## 6. Feste git-Aufrufe im Arbeitsplatz

`Arbeitsplatz.git` nimmt nur diese Formen an, alles andere ergibt `BefehlNichtErlaubt`:

| Aufruf | Zweck |
|---|---|
| `status --porcelain` | geänderte Dateien ermitteln |
| `add -A` | alles vormerken |
| `commit -m <nachricht>` | Commit des Programms. Nur aufrufen, wenn `status --porcelain` Änderungen zeigt. |
| `rev-parse HEAD` | Commit-Kennung |
| `reset --hard <commit>` und `clean -fd` | Zurücksetzen nach gescheitertem Lauf |
| `diff --stat <commit>` | Übersicht für den Kommentar |

Die KI hat kein Werkzeug für git. Commits macht nur das Programm.

## 7. Umsetzung `LokalArbeitsplatz` (nur Tests und Messung)

Arbeitet in einem temporären Verzeichnis des Rechners, auf dem die Tests laufen, mit `subprocess`. Gleiche Pfadprüfung, gleiche Befehlsliste. Er wird nie über die Oberfläche wählbar und steht nicht in der Auswahl `Projekt.arbeitsort`. Ein Test stellt sicher, dass das Django-Projekt ihn nicht importiert.

## 8. Vertragstests

Eine gemeinsame Testreihe `tests/kern/arbeitsplatz_vertrag.py` läuft gegen alle drei Umsetzungen (lokal direkt, Sandbox und Dev-SSH gegen den Container `sshziel` aus `compose.test.yml`, in dem ein SSH-Server und Docker-in-Docker oder Podman bereitstehen, siehe 12):

- Aufbau aus einem Bündel, Lesen, Schreiben, Löschen, Suchen, Ausführen, Bündel zurückholen und im Spiegel einspielen.
- Pfade mit `..`, absolute Pfade, symbolische Verweise nach außen werden abgelehnt.
- Nicht erlaubte Befehle werden nicht ausgeführt (Zeuge: eine Markerdatei entsteht nicht).
- Argumente mit Leerzeichen, Anführungszeichen, `;`, `$()` und Zeilenumbruch kommen als ein Argument an oder werden von der Argumentregel abgelehnt. Nichts davon wird als Shell-Text ausgeführt.
- Zeitlimit beendet den fernen Prozess (Zeuge: Prozessliste).
- In der Sandbox: kein Netz im Arbeitscontainer (Zeuge: ein Verbindungsversuch scheitert), Speichergrenze gesetzt.
- Der Code-Schlüssel kommt in keinem Aufruf, keiner Datei und keiner Umgebungsvariable des Arbeitsplatzes vor (Zeuge: Suche nach dem Testschlüssel im Container und in den aufgezeichneten Aufrufen).
