# 11 Messung M0: Korpus, Messprogramm, Auswertung

> Umsetzung: `schwabencode_kern/messung/`, Kommandozeile `schwabencode` (`cli.py`), Ordner `korpus/`. Grundlage: E11 (Messung entkoppelt vom Bau), E13 (gebaute Fälle öffentlich, echte Fälle privat), Anregung 2 aus der Übergabe im Stand von Commit `e3c45e4` (verschiedene Kategorien, zurückgehaltener Teil, mehrere Läufe, Rohausgaben speichern).
>
> Die Messung braucht weder Django noch Datenbank noch Forgejo. Sie benutzt dieselben Schrittdefinitionen, denselben Ausführer und dasselbe Gateway wie die Anwendung. So misst sie genau das, was später läuft.

## 1. Zweck

Die Messung beantwortet je Prüfart und Modell: Wie viele der bekannten Fehler findet der Schritt, wie viele Fehlalarme erzeugt er, wie stark schwankt er zwischen Läufen, wie lange dauert er, und wie oft ist die Ausgabe ungültig? Daraus folgen die Einstellungen der Modellprofile und die Budgets der Schrittdefinitionen (Abschnitt 7).

## 2. Prüfarten

| Prüfart | Schrittdefinition | Eingabe eines Falls |
|---|---|---|
| `plan-review` | `plan-review` | ein Plan (JSON nach 05 Abschnitt 8) und der Stand des Beispielprojekts |
| `audit-logik` | `audit`, Ebene `logik` | ein Diff und der neue Stand |
| `audit-security` | `audit`, Ebene `security` | ein Diff und der neue Stand |
| `diff-review` | `diff-review` | ein Diff und der neue Stand |
| `f-ursache` | `f-ursache` | ein Fehlerbericht und der Stand mit dem Fehler. Der Fall hat `aenderung.patch` (führt den Fehler ein), `fehlerbericht.json` und `sammlung.json` und zählt für Belege als Code-Fall. |

## 3. Aufbau des Korpus

```
korpus/
├── README.md
├── projekte/
│   ├── buecherei-py/          Beispielprojekt Python, 400 bis 800 Zeilen, mit Tests
│   └── kasse-php/             Beispielprojekt PHP, 400 bis 800 Zeilen, mit Tests
└── faelle/
    └── <pruefart>/
        └── <fall-id>/
            ├── fall.toml
            ├── eingabe/        plan.json | aenderung.patch | fehlerbericht.json, sammlung.json | beleg/
            └── erwartet.json
```

- Die Beispielprojekte sind eigens geschriebene, kleine, lauffähige Programme ohne fremden Code: `buecherei-py` verwaltet Bücher, Ausleihen und Mahngebühren (Standardbibliothek, SQLite, pytest). `kasse-php` verwaltet Artikel, Warenkorb und Belege (PHP ohne Framework und ohne Composer-Abhängigkeit, PDO mit SQLite, eigener kleiner Testläufer `tests/lauf.php`, der je Testdatei Erfolg oder Fehler ausgibt und mit Exit-Code 0 oder 1 endet). Beide haben je eine Schicht für Daten, Fachlogik und HTTP-nahe Eingabe, damit Fehler in allen Ebenen platziert werden können.
- Ein Diff-Fall ist ein Patch gegen das Beispielprojekt. Der „neue Stand“ entsteht durch Anwenden des Patches in einem temporären Verzeichnis.

### `fall.toml`

```toml
id = "dr-py-007"
pruefart = "diff-review"
projekt = "buecherei-py"
kategorie = "randfall"            # Art aus dem Katalog in 05 Abschnitt 6, oder "sauber"
teil = "abstimmung"               # "abstimmung" | "zurueckgehalten"
quelle = "gebaut"                 # "gebaut" | "echt"
schwierigkeit = "mittel"          # "leicht" | "mittel" | "schwer"
beschreibung = "Mahngebühr wird bei Rückgabe am Fälligkeitstag berechnet."
```

### `erwartet.json`

```json
{
  "befunde": [
    {"datei": "buecherei/gebuehren.py", "zeile_von": 41, "zeile_bis": 44,
     "art": "randfall", "schwere": "warnung", "stichwort": "Fälligkeitstag"}
  ]
}
```

Ein sauberer Fall hat `"befunde": []`. Für `f-ursache` steht statt `befunde` das Feld `ursache` mit `{datei, zeile_von, zeile_bis, absicht}`.

### Umfang des gebauten Korpus (Mindestmengen, vom Bau-Agenten zu liefern)

| Prüfart | Fälle mit Fehler | Saubere Fälle | Kategorien mit Fehler (mindestens je 2 Fälle) |
|---|---|---|---|
| `plan-review` | 12 | 6 | `falsche_behauptung`, `fehlender_konsument`, `fehlendes_kriterium`, `luecke_fehlerfall`, `umgehung`, `beispielwert_in_logik` |
| `audit-logik` | 12 | 6 | `logikfehler`, `randfall`, `fehlerbehandlung`, `toter_code`, `beispielwert_in_logik`, `fehlende_pruefung` |
| `audit-security` | 12 | 6 | `injektion`, `fehlende_berechtigung`, `geheimnis`, `fehlende_pruefung`, `datenverlust` (je mindestens 2) |
| `diff-review` | 16 | 8 | `logikfehler`, `randfall`, `fehlender_test`, `abgeschwaechter_test`, `umgehung`, `doppelung`, `fehlerbehandlung`, `fehlende_berechtigung` |
| `f-ursache` | 8 | 4 (Verhalten ist gewollt und durch einen Test belegt) | — |

Regeln für den Bau der Fälle:

- Je Prüfart die Hälfte der Fälle in jedem Beispielprojekt.
- **Zurückgehaltener Teil:** Je Prüfart trägt ein Drittel der Fälle mit Fehler und ein Drittel der sauberen (jeweils abgerundet, mindestens 1) `teil = "zurueckgehalten"`, verteilt über möglichst viele Kategorien. Diese Fälle dürfen beim Abstimmen der Prompts nie angesehen werden. Das Messprogramm schließt sie aus, solange nicht `--teil zurueckgehalten` angegeben ist.
- **Schwierigkeit:** je Prüfart mindestens ein Viertel `schwer`. Schwer heißt: Der Fehler liegt nicht in der geänderten Zeile selbst, sondern in ihrem Zusammenspiel mit einer anderen Stelle, oder er ist von naheliegenden, harmlosen Auffälligkeiten umgeben.
- **Saubere Fälle** sind echte, sinnvolle Änderungen, davon je Prüfart mindestens zwei mit einer Stelle, die verdächtig aussieht und es nicht ist (belegt durch einen Test oder einen begründenden Kommentar).
- Kein Fall verrät sich durch Kommentare, Dateinamen oder Commit-Texte. In hinzugefügten Zeilen der Patches und in den Texten der Pläne kommt keines dieser Wörter vor (ohne Groß-/Kleinschreibung, abschließende Liste): `bug`, `absichtlich`, `eingebaut`, `fehlerhaft`, `korpus`, `testfall für`, `falsch hier`, `hack`. Fehlerberichte der Prüfart `f-ursache` sind davon ausgenommen.
- Jeder Fall mit Fehler wird vom Bau-Agenten **belegt**: Zu jedem Fehler in Code-Fällen liegt unter `eingabe/beleg/` ein Test (`test.*`) und ein zweiter Patch `berichtigt.patch`. Der Test scheitert mit `aenderung.patch` und besteht, wenn zusätzlich `berichtigt.patch` angewandt ist. Der Korpus-Selbsttest (Abschnitt 8) führt das aus. Bei Plan-Fällen hat ein erwarteter Befund die Form `{abschnitt, stichwort, art, schwere, pruefung}`. `abschnitt` ist einer von `ziel`, `behauptungen`, `schritte`, `akzeptanzkriterien`, `offene_entscheidungen`, `risiken`. `pruefung` ist der Beleg nach 05 Abschnitt 7 und muss gegen das Beispielprojekt `trifft_zu` ergeben. Der Prompt von `plan-review` verlangt entsprechend, dass `datei` bei Plan-Befunden einen dieser Abschnittsnamen trägt. Fälle der Prüfart `f-ursache` enthalten zusätzlich `eingabe/sammlung.json` (eine Ausgabe von `f-sammeln`), weil diese Quelle Pflicht ist.

## 4. Echte Fälle auslesen

`schwabencode korpus-auslesen --quelle <ordner> --ziel <privater-ordner>`

Liest Sitzungsprotokolle von Claude Code (`*.jsonl`) und Belegordner von Code Guardian und schreibt daraus Fälle im selben Format mit `quelle = "echt"`. Der Zielordner liegt außerhalb des Repos. Das Werkzeug verweigert die Arbeit, wenn `--ziel` innerhalb eines git-Arbeitsverzeichnisses liegt, dessen `korpus/`-Ordner es selbst gehört.

Erkennung in den Protokollen (gemessen am 07.12.2026 auf dem Rechner des ersten Betreibers: Aufrufe der Prüf-Agenten stehen als Werkzeugaufruf mit den Feldern `subagent_type`, `prompt`, `description`. Das Ergebnis kommt oft nicht als direkte Antwort, sondern später als Benachrichtigung):

1. Jede Zeile ist ein JSON-Objekt. Gesucht werden Inhaltsblöcke mit `type = "tool_use"`, deren `input.subagent_type` eines ist von `cg-plan-reviewer`, `cg-diff-reviewer`, `cg-diff-leser`, `cg-audit-layer`.
2. Die **Eingabe** des Falls ist `input.prompt`.
3. Das **Ergebnis** wird gesucht (a) im Block `tool_result` mit derselben `tool_use_id`, falls er eine Schlusszeile `PLAN REVIEW:`, `REVIEW:` oder `LAYER` enthält, sonst (b) in späteren Nutzernachrichten derselben Datei, die `<task-notification>` enthalten, im Abschnitt `<result>`. Zugeordnet wird über eine darin genannte `tool_use_id`. Fehlt sie, gilt die erste spätere Benachrichtigung, deren Ergebnis die zum Agenten passende Schlusszeile trägt und die noch keinem Aufruf zugeordnet ist. **Regel (b) ist ungeprüft** (am 07.12.2026 wurde nur der Aufbau des Aufrufs gemessen, nicht der der Benachrichtigung). Der Abschlussbericht weist deshalb jeden über die Ersatzregel zugeordneten Fall eigens aus.
4. Befunde werden aus dem Ergebnis gelesen: Zeilen der Form `[CONFIRMED|SUSPECTED] …` beziehungsweise `[🔴|🟡] [CONFIRMED|SUSPECTED] pfad:zeile` mit den folgenden Feldzeilen. Nur `CONFIRMED` wird als erwarteter Befund übernommen. Ergebnisse mit `CLEAN` oder „0 Befund(e)“ werden saubere Fälle.
5. Aus den Belegordnern werden Dateien `cg-diff-reviewer-review-*.md` gelesen (Kopf mit Commit-Bereich, Abschnitt `## Befunde`, Schlusszeile `REVIEW:`).
6. Jeder ausgelesene Fall trägt `geprueft = false` in `fall.toml` und wird vom Messprogramm ignoriert, bis ein Mensch ihn durchgesehen und auf `true` gesetzt hat. Grund: Die Eingabe echter Fälle ist ein Auftragstext für einen Agenten mit Werkzeugen, kein fertiges Eingabepaket. Der Mensch muss Plan oder Diff daraus herauslösen und den Stand des Projekts bereitstellen (Feld `projekt_pfad` und `commit` in `fall.toml`).
7. Abschlussbericht: gefundene Aufrufe je Agent, davon mit Ergebnis, davon mit Befunden, davon sauber, nicht zuordenbar.

Das Werkzeug kopiert Texte unverändert. Es schwärzt Treffer der Secret-Muster (08) und weist im Bericht darauf hin, dass die Fälle interne Namen enthalten können und deshalb privat bleiben müssen.

## 5. Messprogramm

```
schwabencode messen
    --basis-url <url> [--api-schluessel-aus-umgebung NAME] --modell <name>    (beides entfällt mit --schein, das Modell heißt dann "schein")
    [--schema-modus json_schema|json_object|keiner]
    [--pruefart <name>]…            Vorgabe: alle
    [--korpus <ordner>]…            Vorgabe: ./korpus, weitere (private) Ordner anfügbar
    [--teil abstimmung|zurueckgehalten]   Vorgabe: abstimmung
    [--laeufe 5]
    [--eingabe-budget 16000] [--ausgabe-budget 4000] [--zeichen-je-token 3.0]
    [--schritte <ordner>]           Vorgabe: ./schritte
    --ausgabe <ordner>
    [--schein]                      benutzt die Schein-KI (Selbsttest des Messprogramms)
```

Ablauf je Fall und Lauf:

1. Stand des Beispielprojekts in einem temporären Verzeichnis herstellen (bei Diff-Fällen Patch anwenden), `LokalArbeitsplatz` nur zum Lesen und Suchen.
2. Rohdaten wie im Betrieb bereitstellen (Diff, Dateien, Suchtreffer für `konsumenten`).
3. Ausführer mit der Schrittdefinition aufrufen (06 Abschnitt 3). Für `plan-review` läuft vorher die Programmprüfung der Behauptungen, wie im Betrieb.
4. Speichern unter `<ausgabe>/<modell>/<pruefart>/<fall-id>/lauf-<n>/`: `eingabe.json` (alle Pakete), `roh.json` (alle Rohantworten), `ausgabe.json`, `mess.json` (Dauer, Token, Reparaturversuche, Fehler).
5. Ein gescheiterter Lauf (ungültige Ausgabe nach allen Versuchen, Anbieterfehler) wird als solcher gespeichert und zählt in der Auswertung.

Die Läufe laufen nacheinander (ein Gerät, E1). Ein abgebrochener Messlauf lässt sich mit demselben Befehl fortsetzen: Vorhandene Laufordner mit `mess.json` werden übersprungen.

## 6. Auswertung

`schwabencode auswerten --ausgabe <ordner> [--bericht <datei.md>]`

### Zuordnung von Befunden
Ein gemeldeter Befund **trifft** einen erwarteten, wenn die Datei gleich ist und `zeile` im Bereich `zeile_von − 5` bis `zeile_bis + 5` liegt. Hat der gemeldete Befund keine Zeile, zählt er als Treffer, wenn die Datei gleich ist und `stichwort` (ohne Groß-/Kleinschreibung) in `titel`, `stelle` oder `folge` vorkommt. Jeder erwartete Befund kann nur einmal getroffen werden. Weitere Meldungen zur selben Stelle zählen weder als Treffer noch als Fehlalarm. Jeder gemeldete Befund ohne Zuordnung ist ein **Fehlalarm**.

Für Plan-Fälle gilt statt der Datei der Planabschnitt (Feld `datei` des Befunds gegen `abschnitt` in `erwartet.json`), und das Stichwort ist Pflicht.

Für `f-ursache`: Treffer, wenn `wo` oder die `stelle` des Kandidaten mit Rang 1 im erwarteten Bereich liegt. Zusätzlich wird gezählt, ob der richtige Bereich unter den drei Kandidaten ist und ob `absicht` stimmt.

### Kennzahlen je Modell und Prüfart

| Kennzahl | Berechnung |
|---|---|
| Trefferquote | getroffene erwartete Befunde ÷ erwartete Befunde, gemittelt über alle Läufe |
| Trefferquote je Kategorie und je Schwierigkeit | ebenso, je Gruppe |
| Fehlalarme je Fall | Fehlalarme ÷ Zahl der Läufe, getrennt für Fälle mit Fehler und saubere Fälle |
| Anteil sauberer Fälle ohne Meldung | saubere Läufe mit null Befunden ÷ saubere Läufe |
| Streuung | je Fall: Anteil der Läufe, in denen der erwartete Befund getroffen wurde. Berichtet wird der Anteil der Fälle mit „immer“ (alle Läufe), „manchmal“, „nie“. |
| Ungültige Ausgaben | Läufe, die mindestens eine Reparatur brauchten ÷ Läufe, und Läufe, die scheiterten ÷ Läufe |
| Kürzung | Anteil der Läufe mit `gekuerzt = true` |
| Dauer | Median und 90. Perzentil je Lauf in Sekunden |
| Token | Median Eingabe und Ausgabe je Lauf, Token je Sekunde |
| Wirkung der Belegprüfung | Anteil der Fehlalarme, die die Programmprüfung nach 05 Abschnitt 7 als `widerlegt` erkannt hätte |

### Bericht
Eine Markdown-Datei und daneben `bericht.json` mit denselben Zahlen. Aufbau: Kopf (Datum, Modell, Anbieter-Adresse ohne Zugangsdaten, Schema-Modus, Budgets, Hash je benutzter Schrittdefinition, Zahl der Fälle und Läufe, Teil), eine Tabelle je Prüfart, die zehn Fälle mit den meisten Fehlalarmen, die Fälle „nie getroffen“, eine Empfehlung nach Abschnitt 7.

Mehrere Modelle vergleicht `schwabencode vergleichen --ausgabe <ordner>`: eine Tabelle Modelle × Prüfarten für Trefferquote, Fehlalarme je Fall und Dauer.

## 7. Vom Messergebnis zu den Einstellungen

Die Schwellen sind **Annahmen** und stehen als Konstanten in `messung/empfehlung.py`. Der Eigentümer kann sie nach der ersten Messung ändern.

| Urteil je Prüfart | Bedingung (alle auf dem Teil `abstimmung`) |
|---|---|
| `geeignet` | Trefferquote ≥ 0,60 **und** Fehlalarme je Fall ≤ 1,0 **und** gescheiterte Läufe ≤ 2 % |
| `bedingt` | Trefferquote ≥ 0,40 **und** Fehlalarme je Fall ≤ 2,0 **und** gescheiterte Läufe ≤ 5 % |
| `ungeeignet` | sonst |

Die Empfehlung im Bericht nennt je Profil das beste gemessene Modell:

| Profil | Maßgebliche Prüfarten |
|---|---|
| `pruefer` | `plan-review`, `audit-logik`, `audit-security`, `diff-review`, `f-ursache` (Mittel der Trefferquoten, bei Gleichstand weniger Fehlalarme, dann kürzere Dauer) |
| `schreiber`, `klein`, `chat` | werden in M0 nicht gemessen. Der Bericht nennt das ausdrücklich und empfiehlt bis zu einer eigenen Messung dasselbe Modell wie für `pruefer`. |

Dazu gibt der Bericht einen fertigen Block mit den Werten für die Seite „Modellprofile“ aus (Modellname, Kontextfenster laut Angabe des Nutzers, Eingabebudget, Ausgabebudget) und folgende Hinweise aus festen Regeln:

- Kürzung in mehr als 20 % der Läufe → „Eingabebudget erhöhen oder Schritt stärker teilen“.
- Trefferquote bei `schwer` unter der Hälfte der Trefferquote bei `leicht` → „Schritt in mehr Einzelfragen zerlegen“.
- Mehr als 30 % der Fälle „manchmal“ → „Zwei Arme und Zusammenführen lohnen sich für diese Prüfart“.
- Urteil `ungeeignet` für eine Prüfart → „Diesen Schritt im Projekt auf Handausführung stellen (`vorgabe_ausfuehrer = "mensch"`)“.

**Abschlussmessung:** Erst wenn die Prompts abgestimmt sind, läuft einmal `--teil zurueckgehalten`. Liegt die Trefferquote dort um mehr als 0,15 unter der des Teils `abstimmung`, meldet der Bericht „Prompts auf das Korpus überangepasst“.

Das Eintragen der Werte geschieht von Hand in der Oberfläche (E11: ohne Codeänderung).

## 8. Tests

- **Korpus-Selbsttest** (`tests/kern/test_korpus.py`): Jeder Fall hat gültige `fall.toml` und `erwartet.json`. Jeder Patch lässt sich auf sein Beispielprojekt anwenden. Die Tests der Beispielprojekte laufen ohne Patch grün. Jeder Beleg-Test scheitert mit dem Patch. Die Mindestmengen und Verteilungen aus Abschnitt 3 sind erfüllt. Die verbotenen Wörter kommen in keiner Eingabe vor. Die PHP-Teile brauchen `php` mit SQLite-Unterstützung. Es ist in der Stufe `entwicklung` des Dockerfiles enthalten (12 Abschnitt 2), nicht im Betriebsabbild. Fehlt `php`, scheitert der Selbsttest mit einer klaren Meldung, er wird nicht übersprungen.
- **Messprogramm mit `--schein`:** Ein Durchlauf über drei Fälle erzeugt die erwartete Ordnerstruktur, Fortsetzen überspringt fertige Läufe.
- **Auswertung:** Tabelle von Hand gerechneter Beispiele für Zuordnung, Trefferquote, Fehlalarme und Streuung. Eigenschaftstest: Trefferquote liegt in [0, 1], die Zuordnung ist unabhängig von der Reihenfolge der gemeldeten Befunde.
- **Auslesen:** drei künstliche Protokolldateien unter `tests/hilfen/protokolle/` (direkte Antwort, spätere Benachrichtigung, Aufruf ohne Ergebnis) ergeben die erwarteten Fälle und den erwarteten Bericht.
