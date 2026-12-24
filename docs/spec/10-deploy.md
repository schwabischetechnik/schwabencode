# 10 Pull Request und Auslieferung (Schritte 13 bis 15)

> Umsetzung: `schwabencode_kern/deploy.py`, Brücke in `laeufe/`. Grundlage: E7 (Skripte im Projekt-Repo, Aufruf per SSH, Live nur durch die Projektleitung), Leitprinzip 5 des Konzepts (Live wird nur durch einen Menschen ausgelöst).

## 1. Schritt 13: Pull Request

Ablauf des Laufs (Art `programm`):

1. Prüfen: Es gibt einen angenommenen Lauf `pruefungen`, dessen Ausgabefeld `commit` gleich `kopf_commit` ist (Regel R3). Sonst scheitert der Lauf.
2. Zweig aus dem Spiegel hochladen (`git.hochladen`). Er ist nach Schritt 8 schon oben, der Aufruf stellt nur sicher, dass Forgejo `kopf_commit` hat.
3. Gibt es schon einen offenen PR der Aufgabe (`pr_nr` gesetzt, oder `GET /repos/{o}/{r}/pulls?state=open` zeigt einen mit dem Arbeitszweig als Kopf), wird er weiterverwendet. Sonst `POST /repos/{o}/{r}/pulls` mit dem Code-Schlüssel, direkt aus dem Lauf und nicht über die Outbox (Ausnahme nach 04 Abschnitt 6, der Lauf braucht die Nummer):
   - `head` = Arbeitszweig, `base` = Hauptzweig.
   - `title` = Titel der Aufgabe.
   - `body` nach der Vorlage unten.
4. Ausgabe `{pr_nr, pr_url, kopf_commit}`, `Aufgabe.pr_nr` wird gesetzt, Lauf bleibt `ergebnis`. Er wartet damit auf einen Menschen (den Merge) und bekommt den Kommentar nach 04 Abschnitt 5, dessen `stand` die `pr_nr` trägt. Benachrichtigung `merge_offen` an E+.
5. Der Abgleich (04 Abschnitt 9) beobachtet den PR. Wirkung von Merge, Schließung und geändertem Kopf: 03 Abschnitt 5.

Den Merge führt immer ein Mensch in Forgejo aus. Die Anwendung mergt nie.

Vorlage für den Text des PR:

```markdown
Bezug: #<issue_nr>

## Ziel
<plan.ziel>

## Umsetzung
<je Planschritt eine Zeile: Nummer, Ziel, Commit>

## Prüfungen
<je Prüfung eine Zeile: Name, bestanden oder nicht, sperrend oder nicht>

## Befunde
- belegt und behoben: <n>
- gewollt oder angenommen: <n, je mit Grund>
- vermutet, nicht sperrend: <n, als Liste mit Datei, Zeile, Titel>

## Sperrliste
<Kategorien oder „nicht berührt“>

[Verlauf in Schwabencode](<verweis>)
```

Das Wort `Closes` oder `Fixes` wird nicht verwendet: Das Issue schließt die Anwendung selbst am Ende der Kette.

## 2. Skripte im Projekt-Repo

| Datei | Aufruf | Bedeutung |
|---|---|---|
| `.schwabencode/deploy.sh` | `deploy.sh <umgebung> <commit>` | spielt den Commit auf der Umgebung ein. Exit-Code 0 = Erfolg. |
| `.schwabencode/smoke.sh` | `smoke.sh <umgebung>` | prüft, dass die Umgebung danach arbeitet. Exit-Code 0 = Erfolg. Fehlt die Datei, gilt der Smoke-Test als bestanden mit dem Vermerk „kein Smoke-Test hinterlegt“. |

`<umgebung>` ist `int` oder `live`. `<commit>` ist die volle Kennung von `merge_commit`.

**Woher das Skript kommt:** Die Anwendung liest beide Skripte aus ihrem Spiegel im Stand von `merge_commit` (`git show <merge_commit>:.schwabencode/deploy.sh`) und reicht den Inhalt über stdin an die Zielumgebung:

```
ssh … <benutzer>@<host> -- timeout --signal=TERM --kill-after=30 <zeitlimit_s> sh -c 'cd "$1" && shift && exec env SC_AUFGABE="$1" SC_PROJEKT="$2" bash -s -- "$3" "$4"' sh <arbeitsverzeichnis> <issue_nr> <kurz> <umgebung> <commit>   < deploy.sh
```

Folgen:
- Auf dem Ziel muss nichts von der Anwendung installiert sein. Nötig sind `bash`, `timeout` und das, was das Skript selbst braucht.
- Es läuft genau das Skript des ausgelieferten Commits, nie eine Fassung, die auf dem Ziel herumliegt.
- Wie das Skript an den Code kommt (eigener Abruf aus Forgejo mit einem Zugang des Ziels, Kopie, Paket), ist Sache des Projekts. Die Anwendung überträgt keinen Code und keine Zugangsdaten auf das Ziel.
- `arbeitsverzeichnis`, `umgebung` und `commit` werden einzeln maskiert. `commit` muss auf `^[0-9a-f]{40}$` passen, sonst wird nichts ausgeführt.

Umgebungsvariablen für das Skript: `SC_AUFGABE` (Issue-Nummer) und `SC_PROJEKT` (Kurzname), gesetzt über `env` wie in der Vorlage. Geheimnisse werden nie mitgegeben.

Zeitlimit: `[deploy].zeitlimit_s` aus `projekt.toml` (Vorgabe 1800). Für `smoke.sh` gelten 300 Sekunden.

## 3. Vorprüfungen (Deploy-Gate)

`deploy.vorpruefungen(aufgabe, umgebung, laeufe, projektdaten) -> list[Vorpruefung]` ist rein. Jede Vorprüfung hat `name`, `bestanden`, `sperrend`, `text`. Die Seite zum Auslösen zeigt alle. Ist eine sperrende nicht bestanden, ist die Schaltfläche gesperrt, und die Dienstfunktion lehnt `deploy_ausloesen` ab.

| Nr | Vorprüfung | Sperrend | Integration | Live |
|---|---|---|---|---|
| V1 | `merge_commit` ist gesetzt und Vorfahre oder gleich dem Kopf des Hauptzweigs im Spiegel | ja | ✓ | ✓ |
| V2 | Es gibt einen angenommenen Lauf `pruefungen` für den `kopf_commit`, der gemergt wurde | ja | ✓ | ✓ |
| V3 | `deploy.sh` existiert im Stand von `merge_commit` | ja | ✓ | ✓ |
| V4 | Die Umgebung hat eine getestete SSH-Verbindung (letzter Test erfolgreich und jünger als 24 Stunden, sonst wird er jetzt ausgeführt) | ja | ✓ | ✓ |
| V5 | Kein anderer Deploy-Lauf auf dieselbe Umgebung ist `wartend` oder `laeuft` | ja | ✓ | ✓ |
| V6 | Der auslösende Nutzer hat die nötige Rolle (E+ beziehungsweise P+). Für den Lauf, den das Programm bei `integration_automatisch` auf `int` selbst anlegt, gilt V6 als bestanden. Für `live` gibt es diese Ausnahme nicht. | ja | ✓ | ✓ |
| V7 | `deploy-integration` dieser Aufgabe ist mit demselben Commit erfolgreich gelaufen | ja, außer das Projekt hat keine Umgebung `int` oder die Leitung hat den Schritt mit Grund übersprungen. Dann nicht sperrend, aber als Warnung mit dem Grund angezeigt. | — | ✓ |
| V8 | Keine gescheiterte Outbox-Zeile der Aufgabe | nein | ✓ | ✓ |
| V9 | Der gemergte Diff berührt nicht `deploy` oder `schwabencode` (Sperrliste) | nein, Warnung „Diese Aufgabe hat die Auslieferung selbst geändert“ mit Verweis auf die beiden Diff-Review-Läufe | ✓ | ✓ |
| V10 | Auf der Umgebung liegt kein neuerer Stand: `Umgebung.stand_commit` ist leer, gleich oder Vorfahre von `merge_commit` | ja. P+ kann mit Grund übersteuern („bewusstes Zurückgehen“). | ✓ | ✓ |

## 4. Ablauf eines Deploy-Laufs

Gilt für `deploy-integration` und `deploy-live`. Art `programm`, Warteschlange `deploy` mit einer Sperre je Umgebung.

1. Vorprüfungen erneut ausführen (der Stand kann sich seit dem Klick geändert haben). Scheitert eine sperrende: Lauf `fehlgeschlagen`.
2. Spiegel aktualisieren, Skripte im Stand von `merge_commit` lesen, Hashes bilden.
3. `deploy.sh` ausführen. `Deployprotokoll` anlegen mit Ausgabe (geschwärzt), Exit-Code, Zeiten, Skript-Hash.
4. Bei Exit-Code 0: `smoke.sh` ausführen, zweites `Deployprotokoll`.
5. Beide erfolgreich: Lauf `ergebnis` mit `bestanden = true`, automatische Annahme, `Umgebung.stand_commit` = `merge_commit`.
6. Sonst: Lauf `fehlgeschlagen`. `stand_commit` bleibt unverändert, außer `deploy.sh` war erfolgreich und nur `smoke.sh` scheiterte: Dann wird `stand_commit` gesetzt und `Umgebung.smoke_gescheitert` wahr (die Übersicht zeigt „Smoke-Test gescheitert“). Jeder vollständig erfolgreiche Deploy setzt das Feld wieder auf falsch. Benachrichtigung `lauf_fehlgeschlagen` an E+ (Integration) oder P+ (Live). Weiter nach 03 Abschnitt 6.

Die Anwendung macht **kein automatisches Zurückrollen**. Zurück geht es durch einen erneuten Deploy eines älteren Commits über eine neue Aufgabe oder von Hand außerhalb der Anwendung. Begründung: Ein automatisches Zurückrollen ist ein zweiter, selten geübter Auslieferungsweg und damit selbst ein Risiko.

## 5. Live

Zusätzlich zu Abschnitt 4:

- `deploy-live` startet **nie** von selbst. Es gibt keine Einstellung, die das ändert.
- Auslösen kann nur ein angemeldeter Mensch mit Rolle Leitung oder Admin über das Formular der Seite. Das Formular verlangt die Eingabe von `Projekt.kurz` als Bestätigung.
- Die Dienstfunktion `deploy_ausloesen` nimmt für `live` nur Aufrufe an, die einen Nutzer tragen, und prüft dessen Rolle selbst. Jobs, Verwaltungsbefehle und KI-Läufe können sie für `live` nicht aufrufen: Die Funktion hat dafür keinen Parameter „ohne Nutzer“.
- Der Forgejo-Kommentar nennt den auslösenden Menschen, den Commit, die Ergebnisse der Vorprüfungen und beide Exit-Codes.
- Die KI kann einen Live-Deploy vorbereiten (alle Schritte davor), aber durch nichts auslösen.

## 6. Tests

- Vorprüfungen: je Zeile der Tabelle ein Fall bestanden und ein Fall nicht bestanden.
- Eigenschaftstest über die Dienstschicht (zusammen mit R2 aus 03): Für keine Folge von Ereignissen ohne `deploy_ausloesen` eines Nutzers mit Rolle P+ entsteht ein Deployprotokoll für eine Umgebung der Art `live`.
- Aufruf: Die erzeugte Befehlszeile maskiert Verzeichnis und Argumente. Ein Commit, der nicht auf das Muster passt, führt zu keinem SSH-Aufruf.
- Ende-zu-Ende (12): Testprojekt mit `deploy.sh`, das eine Markerdatei mit dem Commit schreibt, und `smoke.sh`, das sie prüft. Erfolgsfall, gescheiterter Deploy, gescheiterter Smoke-Test, Versuch mit Rolle Entwickler auf Live (abgelehnt, kein SSH-Aufruf).
