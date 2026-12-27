# 05 Schrittdefinitionen

> Umsetzung: `schwabencode_kern/definition.py`, `paket.py`, `schema.py`, `befund.py`. Die mitgelieferten Definitionen liegen in `schritte/`. Grundlage: E9 (versionierte Definitionen, je Projekt überschreibbar), E10 (Mensch und KI füllen dasselbe Schema), E11 (Modell und Größe sind Einstellungen).
>
> **Alle Prompts in diesem Dokument sind ungeprüfte Erstfassungen (E11).** Sie werden nach der Messung (11) nachgeschärft. Ihr Aufbau und die Schemata sind dagegen verbindlich.

## 1. Dateien einer Schrittdefinition

```
schritte/
├── _gemeinsam/
│   ├── rahmen.md              fester Systemtext für alle KI-Schritte
│   ├── befund.schema.json     gemeinsames Schema eines Befunds
│   └── plan.schema.json       gemeinsames Schema eines Plans
├── plan-review/
│   ├── schritt.toml
│   ├── prompt.md
│   └── schema.json
├── audit/
│   ├── schritt.toml
│   ├── prompt.md
│   ├── schema.json
│   └── ebenen/                je Ebene die Prüfpunkte: db.md, logik.md, effizienz.md, redundanz.md, security.md, slop.md
└── …                          je Schrittkennung ein Ordner
```

Ordner gibt es für: `chat-nachricht`, `chat-entwurf`, `befund-linse` (die drei Linsen aus Abschnitt 10.12 als Fragen `ausfuehrung`, `absicht`, `umgebung` mit je eigenen `quellen`, gemeinsames Schema `{urteil, beleg, begruendung}`, `urteil` als Auswahl aller sieben Werte, die Zulässigkeit je Linse prüft eine Programmregel), `triage`, `erkundung`, `planentwurf`, `plan-review`, `entscheidungen`, `plankorrektur`, `plan-freigabe`, `umsetzung`, `pruefungen`, `audit`, `diff-review`, `befunde`, `pull-request`, `deploy-integration`, `deploy-live`, `rueckblick`, `f-sammeln`, `f-ursache`, `f-wege`, `f-validieren`, `f-freigabe`. Schritte ohne KI (`entscheidungen`, `plan-freigabe`, `pruefungen`, `befunde`, `pull-request`, `deploy-*`, `f-freigabe`) haben nur `schritt.toml` und `schema.json`. Die KI-Anfragen innerhalb von `befunde` laufen über die Definition `befund-linse`.

### `schritt.toml`

```toml
kennung = "plan-review"
version = 1
titel = "Kalter Plan-Review"
ausfuehrer = ["ki", "mensch"]          # erlaubte Arten, muss zu 03 passen
vorgabe_ausfuehrer = "ki"
zerlegung = "je_frage"                 # "keine" | "je_frage"
ueberlauf = "teilen"                   # "kuerzen" | "teilen" (Abschnitt 4)
blind = ["issue_text", "chat", "erkundung", "autor_urteil"]

[modell]
profil = "pruefer"                     # klein | pruefer | schreiber | chat
temperatur = 0.0

[budget]                               # leer = Werte des Modellprofils
eingabe_token = 0
ausgabe_token = 0

[lauf]
zeitlimit_s = 1800
wiederholungen = 1                     # neue Läufe nach technischem Fehler
reparaturversuche = 2                  # erneute Anfragen bei schemaungültiger Ausgabe

[[paket]]                              # Quellen in Rangfolge, erste = wichtigste
quelle = "plan"
pflicht = true

[[paket]]
quelle = "behauptungen_pruefung"
pflicht = true

[[paket]]
quelle = "dateien_aus_plan"
max_token = 8000

[[paket]]
quelle = "konsumenten"
max_token = 3000

[[frage]]
kennung = "radius"
text = "Fehlen im Plan Aufrufer, Gegenstücke oder Zwillinge der Stellen, die er ändert?"
quellen = []        # leer = die Quellen aus [[paket]]. Sonst: eigene Quellenliste nur für diese Frage, Form wie [[paket]].
felder = []         # leer = das ganze Schema. Sonst: die Felder der Wurzel, die diese Frage füllt.
```

**Fragen mit eigenen Feldern:** Trägt eine Frage `felder`, wird ihre Antwort gegen ein Teilschema geprüft, das aus `schema.json` nur diese Wurzelfelder enthält (alle davon Pflicht). Die Antworten aller Fragen werden zur Gesamtausgabe zusammengeführt, und erst diese wird gegen das ganze Schema geprüft. Jedes Wurzelfeld muss von genau einer Frage gefüllt werden oder von allen (dann sind es Listen, die aneinandergehängt werden).

**Schritte ohne KI** (`ausfuehrer` enthält nicht `ki`): `schritt.toml` hat nur `kennung`, `version`, `titel`, `ausfuehrer`, `vorgabe_ausfuehrer` und `[lauf]`. `[modell]`, `[budget]`, `[[paket]]`, `[[frage]]`, `zerlegung`, `ueberlauf` und `blind` entfallen und sind dort ein Ladefehler. Welche Quellen das Handformular solcher Schritte zeigt, steht fest im Programm und in Abschnitt 10.

**Von der Laufkennung zum Ordner:** Der Teil vor dem Doppelpunkt ist der Ordner, mit drei festen Ausnahmen. Die Ladeprüfung vergleicht `ausfuehrer` mit der Zeile des genannten Schritts in 03.

| Laufkennung | Ordner | Arten nach 03 aus der Zeile |
|---|---|---|
| `chat:nachricht` | `chat-nachricht` | `chat` |
| `chat:entwurf` | `chat-entwurf` | `chat` |
| KI-Anfragen innerhalb von `befunde` (kein eigener Lauf) | `befund-linse` | nur `ki`, ohne Zeile in 03 |
| `audit:<ebene>` | `audit`, Ebene als Parameter | `audit` |
| `diff-review:<n>`, `umsetzung:<x>` | `diff-review`, `umsetzung` | gleichnamig |
| alle anderen | gleichnamig | gleichnamig |

Nur `umsetzung` und `chat-nachricht` haben zusätzlich einen Abschnitt `[schleife]` mit den Grenzen der Arbeitsschleife (06 Abschnitt 4 und 5): `max_runden`, `max_beweisversuche`, `max_gleiche_aufrufe`. Auch `schleife.*` ist je Projekt überschreibbar.

Prüfung beim Laden (`definition.laden`), jeder Verstoß ist ein Ladefehler mit Datei und Feld:

- Pflichtfelder vorhanden, keine unbekannten Felder.
- `kennung` entspricht dem Ordnernamen. `ausfuehrer` und `vorgabe_ausfuehrer` passen zur Tabelle in 03.
- Jede `quelle` steht im Quellenkatalog (Abschnitt 3). Keine Quelle aus `blind` steht in `[[paket]]`.
- `zerlegung = "je_frage"` verlangt mindestens eine `[[frage]]`.
- `schema.json` ist ein gültiges JSON-Schema (Entwurf 2020-12), Wurzel vom Typ `object`, überall `additionalProperties: false` und alle Felder in `required` (damit strenge Schema-Modi der Anbieter es annehmen).
- In `prompt.md` vorkommende Platzhalter sind bekannt (Abschnitt 2).

### Hash
`definition_hash` = `sha256:` + SHA-256 über die Verkettung von `schritt.toml`, `prompt.md`, `schema.json`, bei `audit` zusätzlich der Ebenendatei, jeweils nach Einmischen der Projekt-Überschreibung, mit Trenner `\n---\n`, Zeilenenden auf `\n` vereinheitlicht. Der Hash steht in jedem Lauf und jedem Kommentar.

### Einbinden gemeinsamer Schemata
In `schema.json` darf an Stelle eines Teilschemas `{"$einbinden": "befund"}` oder `{"$einbinden": "plan"}` stehen. Der Lader ersetzt das durch den Inhalt der Datei aus `_gemeinsam/`. An den Anbieter geht immer das vollständig aufgelöste Schema ohne `$ref`.

## 2. Aufbau einer KI-Anfrage

Jede Anfrage hat genau zwei Nachrichten.

**Systemnachricht** = `_gemeinsam/rahmen.md` + Leerzeile + `prompt.md` des Schritts (+ bei `je_frage` die eine Frage, + bei `audit` die Prüfpunkte der Ebene).

`rahmen.md` (Erstfassung):

```markdown
Du bist ein Prüf- und Arbeitsschritt in einer Software-Werkstatt. Du bekommst ein begrenztes Eingabepaket und genau einen Auftrag.

Regeln:
1. Antworte ausschließlich mit einem JSON-Objekt, das dem vorgegebenen Schema entspricht. Kein Text davor oder danach.
2. Schreibe alle Texte auf Deutsch.
3. Behaupte nichts, was nicht im Eingabepaket steht. Was du nicht prüfen konntest, gehört in das Feld `nicht_geprueft`, nicht in einen Befund.
4. Zitiere Code und Plantext wörtlich, nie umschrieben.
5. Wenn das Eingabepaket eine Einschätzung enthält, ob etwas in Ordnung ist, ignoriere sie.
6. Ein leeres Ergebnis ist ein gültiges Ergebnis. Erfinde keine Befunde.
```

**Nutzernachricht** = das Eingabepaket als Markdown: je Quelle ein Abschnitt `## <Quellenname>` in der Reihenfolge von `[[paket]]`, Code in umzäunten Blöcken mit Pfad und Zeilennummern. Gekürzte Quellen enden mit der Zeile `[gekürzt: <n> von <m> Zeichen gezeigt]`.

Platzhalter in `prompt.md`: `{{frage}}`, `{{ebene}}`, `{{pruefpunkte}}`, `{{projektname}}`, `{{runde}}`. Ersetzt wird durch einfachen Textaustausch, keine Vorlagensprache.

## 3. Quellenkatalog

Jede Quelle ist eine reine Funktion im Kern, die aus bereitgestellten Rohdaten Text macht. Die Rohdaten (Dateien, Diff, Suchtreffer) besorgt die Brücke in `laeufe/` über den Arbeitsplatz oder den Spiegel.

| Quelle | Inhalt |
|---|---|
| `issue_text` | Titel und Beschreibung der Aufgabe |
| `chat` | Verlauf des Planungs-Chats, älteste Nachrichten zuerst gekürzt |
| `projektbeschreibung` | `[projekt].beschreibung` aus `projekt.toml` und die Namen der Befehle |
| `erkundung` | angenommene Ausgabe von `erkundung` |
| `plan` | aktueller Planentwurf, als Markdown dargestellt (Abschnitt 8) |
| `planschritt` | der eine Planschritt des Unterlaufs |
| `akzeptanzkriterien` | Kriterien des Plans |
| `behauptungen_pruefung` | Ergebnis der Programmprüfung aller `behauptungen` des Plans |
| `entscheidungen` | Antworten aus Schritt `entscheidungen` |
| `befunde_belegt` | In `plankorrektur`: die belegten Befunde der aktuellen `plan_runde`, nach einer Zurückweisung der Freigabe leer. In einem Nacharbeit-Lauf von `umsetzung`: der eine belegte Befund, aus dem der Nacharbeit-Planschritt dieses Laufs entstand (er stammt aus dem vorigen Durchgang, sein Fingerabdruck steht im Planschritt in `Aufgabe.nacharbeit`). Jeweils mit Fingerabdruck. |
| `zurueckweisung` | Grund der letzten Zurückweisung |
| `dateien_aus_plan` | die im Plan genannten Dateien, ganz oder ausschnittweise |
| `diff` | `git diff <basis_commit>..<kopf_commit>`, einheitliches Format, 3 Zeilen Umgebung |
| `dateien_aus_diff` | die geänderten Dateien im neuen Stand, ganz oder ausschnittweise |
| `konsumenten` | Suchtreffer (Datei, Zeile, Zeile im Wortlaut) für die Namen geänderter oder genannter Funktionen, Klassen und Dateien |
| `treffer_suche` | Suchtreffer zu den Begriffen einer vorigen Frage |
| `werkzeug_treffer` | Kandidaten aus den mechanischen Prüfungen, die zur Ebene passen (08) |
| `pruefergebnisse` | Ergebnis von `pruefungen` |
| `befund` | ein einzelner Befund mit Code-Umgebung (±40 Zeilen) |
| `absichtsbelege` | Tests, Kommentare und Commit-Betreffzeilen zur Stelle eines Befunds; seit 27.12.2026 ohne die eigenen Commits der Arbeitsschleife (Zeile `Schwabencode-Lauf:`), deren Betreff Plantext ist (A1699) |
| `fehlerbericht` | Angaben aus dem Formular „Fehler melden“ |
| `letzte_commits` | die letzten 20 Commits des Hauptzweigs, die eine betroffene Datei berühren: Hash, Datum, Betreff |
| `sammlung` | angenommene Ausgabe von `f-sammeln` |
| `ursache` | angenommene Ausgabe von `f-ursache` mit dem gewählten Kandidaten |
| `wege` | angenommene Ausgabe von `f-wege` |
| `autor_urteil` | Zusammenfassungen der Läufe `umsetzung` (was der Umsetzende über seine Arbeit sagt). Steht in jeder Blind-Liste der Prüfschritte. |
| `laufstatistik` | je Schritt Zahl der Läufe, Runden, Fehlschläge, Dauer |
| `antwort:<frage>` | Ausgabe einer früheren Frage desselben Laufs |

Ausschnittweise heißt: Passt eine Datei nicht ins Budget, werden nur die Bereiche um die relevanten Zeilen (Diff-Stellen, Suchtreffer, im Plan genannte Namen) mit je 40 Zeilen Umgebung gezeigt, getrennt durch `[… Zeilen a–b ausgelassen …]`.

## 4. Eingabepaket, Budget, Überlauf

`paket.zusammenstellen(definition, profil, rohdaten) -> Paket` ist rein.

1. **Budget:** `eingabe_token` der Definition, wenn > 0, sonst `Modellprofil.eingabe_budget`. Abgezogen wird die geschätzte Größe der Systemnachricht. Schätzung: Zeichenzahl ÷ `Modellprofil.zeichen_je_token`, aufgerundet.
2. **Füllen:** Quellen in Rangfolge. Jede Quelle bekommt höchstens `max_token` (wenn gesetzt) und höchstens den Rest des Budgets.
3. **Pflichtquellen** (`pflicht = true`) werden nie weggelassen. Passen die Pflichtquellen allein nicht ins Budget, greift `ueberlauf`.
4. **`ueberlauf = "kuerzen"`:** Nicht-Pflichtquellen werden von hinten weggelassen, dann wird die letzte Pflichtquelle am Ende gekürzt. `gekuerzt = true`.
5. **`ueberlauf = "teilen"`:** Das Paket wird in mehrere Teilpakete zerlegt, je Teil eine Gruppe von Dateien (Diff und Dateiinhalt gehören zusammen), sodass jedes Teil ins Budget passt. Je Teil eine eigene Anfrage. Die Ausgaben werden zusammengeführt: Listenfelder aneinandergehängt, bei Textfeldern gewinnt das erste nichtleere. Ist eine einzelne Datei allein zu groß, wird sie ausschnittweise gezeigt und `gekuerzt = true` gesetzt.
6. **Blind-Regel:** Vor der Rückgabe prüft die Funktion, dass keine Quelle aus `blind` enthalten ist, und wirft sonst einen Fehler. Diese Prüfung ist zusätzlich zur Ladeprüfung da (Regel R11 in 03).
7. Das Paket wird als JSON `{"quellen":[{"name":…,"text":…,"gekuerzt":…}],"frage":…,"teil":…}` in `Schrittlauf.eingabe` gespeichert. `eingabe_hash` ist der SHA-256 über dieses JSON mit sortierten Schlüsseln.

### Zerlegung

| Wert | Ablauf |
|---|---|
| `keine` | eine Anfrage (bei Überlauf mit `teilen` mehrere Teile) |
| `je_frage` | je `[[frage]]` eine Anfrage in der Reihenfolge der Datei. Spätere Fragen dürfen `antwort:<frage>` und daraus abgeleitete Quellen benutzen. Die Ausgaben werden wie bei `teilen` zusammengeführt. |

Jede einzelne Anfrage und ihre Rohantwort stehen in `Schrittlauf.rohausgaben`.

## 5. Ausgabe prüfen und reparieren

1. Antwort als JSON lesen. Führende und folgende Umzäunung mit drei Backticks wird entfernt.
2. Gegen das aufgelöste Schema prüfen (`jsonschema`).
3. Zusätzliche Programmregeln des Schritts prüfen (in den Abschnitten unten als „Programmregel“ benannt).
4. Bei einem Fehler: erneute Anfrage mit angehängter Nutzernachricht „Deine Antwort war ungültig: <Fehlerliste>. Antworte erneut, vollständig, nur mit dem JSON-Objekt.“ Höchstens `reparaturversuche` Mal.
5. Danach: Lauf `fehlgeschlagen` mit dem Fehlertext „Ausgabe ungültig nach n Versuchen“.

## 6. Befund: Schema, Arten, Fingerabdruck

`_gemeinsam/befund.schema.json` (alle Felder Pflicht, `null` wo angegeben erlaubt):

| Feld | Typ | Inhalt |
|---|---|---|
| `art` | Auswahl aus dem Katalog unten | |
| `schwere` | `kritisch` oder `warnung` | `kritisch` nur bei Datenverlust, Sicherheitsbruch oder sicherem Absturz auf einem gewöhnlichen Weg. Bei Plan-Befunden: Der Plan führt so, wie er dasteht, zu einem dieser drei. |
| `datei` | Text oder `null` | Pfad, bei Plan-Befunden der Planabschnitt |
| `zeile` | Ganzzahl oder `null` | |
| `titel` | Text, höchstens 120 Zeichen | |
| `stelle` | Text | wörtliches Zitat |
| `folge` | Text | auslösende Eingabe oder Lage → was bricht |
| `vorschlag` | Text | die konkrete Änderung |
| `pruefung` | Objekt oder `null` | eine Prüfung, die ein Programm ausführen kann (Abschnitt 7) |

**Arten für Plan-Befunde:** `falsche_behauptung`, `fehlender_konsument`, `fehlendes_kriterium`, `nicht_pruefbar`, `luecke_fehlerfall`, `beispielwert_in_logik`, `umgehung`, `sonstiges`.

**Arten für Code-Befunde:** `logikfehler`, `randfall`, `fehlende_pruefung`, `fehlerbehandlung`, `fehlender_test`, `abgeschwaechter_test`, `toter_code`, `doppelung`, `ineffizienz`, `injektion`, `fehlende_berechtigung`, `geheimnis`, `datenverlust`, `schema_abweichung`, `fehlender_index`, `beispielwert_in_logik`, `slop`, `umgehung`, `sonstiges`.

**Fingerabdruck** (`befund.fingerabdruck`): die ersten 16 Hex-Zeichen von SHA-256 über `gruppe|datei|anker|art`.
- `gruppe` ist `plan` für Befunde aus `plan-review`, sonst `code`. Der Schritt selbst geht bewusst **nicht** ein, damit derselbe Befund aus Audit und Diff-Review zusammenfällt.
- `anker` ist die erste nichtleere Zeile von `stelle`, Leerraum auf je ein Leerzeichen zusammengezogen, Groß- und Kleinschreibung erhalten. Zeilennummern gehen nicht ein, weil sie sich zwischen Runden verschieben.
- `datei` leer wird als leere Zeichenkette gerechnet.

**Zusammenführen** (`befund.zusammenfuehren`): Befunde mit gleichem Fingerabdruck in derselben Runde werden ein Datensatz. Es gewinnt die höhere Schwere. Die Läufe werden in `weitere_laeufe` gesammelt. Ein Befund aus mindestens zwei Läufen gilt als **mehrfach gemeldet**.

## 7. Belegprüfung durch das Programm

Grundsatz: Was ein Programm prüfen kann, prüft ein Programm. Ein Befund oder eine Planbehauptung kann eine `pruefung` tragen:

| Feld | Inhalt |
|---|---|
| `art` | `datei_vorhanden`, `datei_fehlt`, `muster_vorhanden`, `muster_fehlt`, `anzahl_treffer` |
| `pfad` | Pfad oder Glob relativ zur Repo-Wurzel, ohne `..`, ohne führenden `/` |
| `muster` | fester Suchtext (kein regulärer Ausdruck), bei den Datei-Arten leer |
| `erwartet` | Ganzzahl bei `anzahl_treffer`, sonst `null` |

Die Aussage der Prüfung ist bei einem Befund immer: **„Der Befund trifft zu, wenn …“**. Bei einer Planbehauptung ist sie: **„Die Behauptung stimmt, wenn …“**. `anzahl_treffer` trifft zu, wenn die Zahl der Trefferzeilen **gleich** `erwartet` ist. Eine Planbehauptung mit `trifft_nicht_zu` wird ein Befund `falsche_behauptung` (Status `belegt`), mit `nicht_ausfuehrbar` ein Befund `nicht_pruefbar` (Status `vermutet`). `befund.pruefung_ausfuehren(pruefung, dateizugriff)` liefert `trifft_zu`, `trifft_nicht_zu` oder `nicht_ausfuehrbar` samt der gefundenen Treffer (höchstens 20 Zeilen). Ausgeführt wird gegen den Stand des Hauptzweigs (Plan-Befunde) oder des Arbeitszweigs (Code-Befunde).

| Ergebnis | Status des Befunds |
|---|---|
| `trifft_zu` | `belegt` |
| `trifft_nicht_zu` | `widerlegt` (bleibt sichtbar, sperrt nicht) |
| `nicht_ausfuehrbar` oder keine Prüfung | `vermutet` |

Nur `belegt` sperrt. Code-Befunde ohne Programmprüfung gehen in Schritt `befunde` durch die Linsenprüfung (Abschnitt 10.12).

## 8. Plan: Schema und Darstellung

`_gemeinsam/plan.schema.json`. Der Plan steht als JSON in `Aufgabe.plan_entwurf` und `Aufgabe.plan`. `kommentar.plan_als_markdown(plan)` erzeugt die lesbare Form für Forgejo und für Eingabepakete.

| Feld | Typ | Inhalt |
|---|---|---|
| `ziel` | Text | ein Absatz |
| `nicht_teil` | Liste Text | was ausdrücklich nicht zur Aufgabe gehört |
| `mechanismus_heute` | Objekt oder `null` | `beschreibung`, `fundstellen` (Liste `{datei, zeile}`), `urteil` (`folgen` oder `abweichen`), `grund` |
| `behauptungen` | Liste | Tatsachen über den Code, auf denen der Plan ruht: `{text, pruefung}` (Prüfung nach Abschnitt 7, Pflicht) |
| `schritte` | Liste, mindestens 1 | `{nr, art, ziel, dateien, aenderung, beweis}`. `art` ist `aenderung`, `test` oder `nachstelltest`. `beweis` ist `{befehl, argumente, erwartet}`. |
| `akzeptanzkriterien` | Liste, 2 bis 8 | `{nr, text, beweis}`, `beweis` wie oben oder `null` (dann prüft ein Mensch) |
| `offene_entscheidungen` | Liste | `{nr, frage, warum, optionen, empfehlung, begruendung}`. `optionen` ist eine Liste `{titel, folge}` mit 2 bis 4 Einträgen, `empfehlung` der Titel einer Option. |
| `risiken` | Liste Text | |
| `sperrliste` | Liste aus den Kategorien in 08 Abschnitt 9 | was der Plan voraussichtlich berührt |

**Beweis-Kommando:** `befehl` ist der Name eines Befehls aus `[befehle]` in `projekt.toml`. `argumente` ist eine Liste von Zeichenketten, jede passt auf `^[A-Za-z0-9_./:=,@+-]{1,200}$`. `erwartet` ist `gruen` (Exit-Code 0) oder `rot` (Exit-Code ungleich 0, nur bei `art = nachstelltest`). Ausgeführt wird der Befehl mit den einzeln angehängten, für die Shell maskierten Argumenten (07). Freie Shell-Kommandos gibt es in Plänen nicht.

**Programmregeln für jeden Plan:**
- Schrittnummern laufen lückenlos ab 1.
- Jeder `befehl` existiert in `projekt.toml` des Hauptzweigs.
- Jede `datei` in `schritte` ist ein Pfad ohne `..` und ohne führenden `/`.
- `empfehlung` ist Titel einer Option.

## 9. Projektdatei `.schwabencode/projekt.toml`

Gelesen wird **immer vom Hauptzweig**, nie vom Arbeitszweig einer Aufgabe. Eine Änderung an Dateien unter `.schwabencode/` innerhalb einer Aufgabe wirkt erst nach dem Merge und zählt als Sperrlisten-Änderung (08).

```toml
[projekt]
beschreibung = "Kurzbeschreibung des Projekts in zwei bis fünf Sätzen: Zweck, Sprache, Aufbau."

[befehle]
einrichten = "pip install -e .[dev]"       # Pflicht, darf leer sein
test = "pytest -q"                          # Pflicht
lint = "ruff check ."                       # Pflicht, darf leer sein
# weitere benannte Befehle nach Belieben, Name passt auf ^[a-z][a-z0-9_]{0,30}$
typen = "mypy src"

[sandbox]
abbild = "docker.io/library/python:3.13"        # Pflicht bei Arbeitsort sandbox, muss git enthalten
netz_beim_einrichten = true                     # nur der Befehl einrichten bekommt Netz
speicher_mb = 4096
cpus = 2
zeitlimit_befehl_s = 900

[pruefungen]
sperrend = ["test", "lint"]                 # Befehle, die Schritt 9 bestehen müssen
zusatz = ["typen"]                          # laufen mit, sperren nicht

[sperrliste]
pfade = ["migrations/**", "**/auth/**"]     # zusätzliche Pfadmuster des Projekts, Kategorie "projekt"

[deploy]
zeitlimit_s = 1800
```

**Anforderung an `sandbox.abbild`:** Es enthält `git`, `sh`, `cat` sowie GNU coreutils (`timeout`, `realpath`) und GNU grep. Abbilder ohne git (etwa die `-slim`-Fassungen) und Abbilder mit BusyBox-Werkzeugen (etwa Alpine ohne Zusatzpakete) genügen nicht. „Projekt einrichten“ prüft das, indem es im Abbild jedes Werkzeug einzeln mit genau den Optionen aufruft, die 07 benutzt, und je gescheitertem Aufruf den Namen meldet: `git --version` (verlangt ist git ab 2.30, geprüft an der Ausgabe), `timeout --signal=TERM --kill-after=1 5 true`, `realpath -m -- /arbeit/x/y`, `grep -rnIF --exclude-dir=.git -e x -- /etc/hostname` (Exit-Code 0 oder 1 gilt als bestanden), `cat /dev/null`.

**Befehle in Plan und Prüfung:** Jeder Befehl, den ein Planschritt als Beweis nennt, und jeder Name in `[pruefungen]` muss in `[befehle]` stehen und am Arbeitsort erlaubt sein (02, `Umgebung.erlaubte_befehle`). Sonst ist das beim Plan eine verletzte Programmregel und bei `projekt.toml` ein Ladefehler.

Pflicht sind `[projekt].beschreibung` und in `[befehle]` die Namen `einrichten`, `test`, `lint`. Alles andere ist freiwillig mit diesen Vorgaben: `[sandbox]` `netz_beim_einrichten = true`, `speicher_mb = 4096`, `cpus = 2`, `zeitlimit_befehl_s = 900` (`abbild` ist Pflicht bei Arbeitsort `sandbox`). `[pruefungen]` `sperrend = ["test", "lint"]`, `zusatz = []`. `[sperrliste]` `pfade = []`. `[deploy]` `zeitlimit_s = 1800`. `zeitlimit_befehl_s` gilt für beide Arbeitsorte, die übrigen Werte von `[sandbox]` nur für die Sandbox.

Prüfung beim Lesen wie bei Schrittdefinitionen: Pflichtfelder, keine unbekannten Felder, Typen. Ein Fehler stoppt den Lauf mit klarer Meldung und benachrichtigt die Admins des Projekts.

### Überschreiben von Schrittdefinitionen

Unter `.schwabencode/schritte/<kennung>/` (Hauptzweig) darf ein Projekt ablegen:

| Datei | Wirkung |
|---|---|
| `schritt.toml` | nur diese Felder werden übernommen: `vorgabe_ausfuehrer`, `modell.profil`, `modell.temperatur`, `budget.*`, `lauf.*`, `schleife.*`. Jedes andere Feld ist ein Fehler. Das ist „Inhalt“ im Sinn von E12: Keines dieser Felder ändert die Kette, die Pflichtschritte oder wer annehmen darf. `vorgabe_ausfuehrer` kann nur eine Art wählen, die 03 für den Schritt erlaubt. |
| `prompt.md` | ersetzt den Prompt des Schritts. `rahmen.md` bleibt immer davor. |
| `ebenen/<ebene>.md` (nur `audit`) | ersetzt die Prüfpunkte der Ebene |

Nicht überschreibbar sind `schema.json`, `blind`, `[[paket]]`, `zerlegung`, `ausfuehrer` und alles in `_gemeinsam/`. Ein Lauf mit überschriebener Definition trägt `definition_quelle = projekt`.

## 10. Die Schritte im Einzelnen

Für jeden Schritt: Profil und Zerlegung, Quellen in Rangfolge (P = Pflicht), Blind-Liste, Ausgabefelder, Fragen, Programmregeln, Kern des Prompts. **Das Handformular ist immer das Ausgabeschema als Formular** (E10): Textfelder für Text, Auswahlfelder für Auswahlen, wiederholbare Feldgruppen für Listen. Der Mensch sieht oberhalb des Formulars dasselbe Eingabepaket.

Alle KI-Ausgaben mit Befunden haben zusätzlich das Feld `nicht_geprueft` (Liste Text).

### 10.0 `chat` (Unterläufe `chat:nachricht` und `chat:entwurf`)

**`chat-nachricht`** — Profil `chat`, Arbeitsschleife im Modus „lesen“ (06 Abschnitt 5), Antwort als Strom.
- Quellen: `projektbeschreibung` P, `chat` P.
- Ausgabe: `{antwort}` (Markdown).
- Prompt: „Du hilfst, eine Aufgabe für dieses Projekt zu klären. Stelle höchstens eine Rückfrage je Antwort. Wenn du etwas über den vorhandenen Code wissen musst, sieh nach, statt zu raten. Schlage keinen Code vor. Ziel ist eine klare Aufgabenbeschreibung: was soll danach anders sein, woran erkennt man es, was gehört nicht dazu.“

**`chat-entwurf`** — Profil `schreiber`, Zerlegung `keine`. Ausgelöst durch die Schaltfläche „Entwurf erzeugen“.
- Quellen: `chat` P, `projektbeschreibung`.
- Ausgabe: `{art, titel, beschreibung, unteraufgaben, offene_punkte}`. `art` ist `aufgabe` oder `epic`. `unteraufgaben` ist eine Liste `{titel, beschreibung}`, bei `aufgabe` leer, bei `epic` 2 bis 12 Einträge.
- Annahme durch E+ (Text vorher änderbar). Wirkung bei `aufgabe`: Issue anlegen. Bei `epic`: Epic-Issue anlegen. Die Aufgabe, in der der Chat lief, wird zur ersten Unteraufgabe (Titel und Beschreibung des ersten Eintrags, eigenes Issue, weiter zu `triage`). Für jede **weitere** Unteraufgabe entsteht eine neue Aufgabe mit eigenem Issue und übersprungenem `chat` (Grund „aus Epic“) im Schritt `triage`. Aus n Unteraufgaben werden also genau n Aufgaben.

### 10.1 `triage`

Profil `klein`, Zerlegung `keine`.
- Vorarbeit des Programms: Sperrlisten-Stichwortsuche im Aufgabentext (08 Abschnitt 9) → Quelle `werkzeug_treffer`.
- Quellen: `issue_text` P, `projektbeschreibung`, `werkzeug_treffer`.
- Ausgabe: `{klasse, begruendung, sperrliste, unklarheiten}`. `klasse`: `trivial`, `normal`, `gross`.
- Programmregel: Enthält `werkzeug_treffer` eine Kategorie, muss sie in `sperrliste` stehen, und `klasse` ist dann mindestens `gross`. Das Programm setzt das selbst durch, statt reparieren zu lassen.
- Prompt: „Ordne die Aufgabe ein. `trivial`: eine vorhandene Datei, höchstens 20 Zeilen, eindeutig, umkehrbar. `normal`: mehrere Dateien oder gemeinsam genutzter Code. `gross`: Daten, Berechtigungen, Zahlung, Auslieferung, Abhängigkeiten, Geheimnisse oder eine unklare Anforderung. Im Zweifel die höhere Klasse.“

### 10.2 `erkundung`

Profil `klein`, Zerlegung `je_frage`.
- Frage `begriffe` — Quellen: `issue_text` P, `projektbeschreibung`. Ausgabe-Teil: `{begriffe}` (3 bis 12 Suchbegriffe: Namen, Synonyme, englische und deutsche Schreibweise).
- Das Programm sucht jeden Begriff im Hauptzweig (feste Zeichenkette, ohne Groß-/Kleinschreibung, höchstens 15 Treffer je Begriff, Verzeichnisse `.git`, `node_modules`, `vendor`, `dist`, `build` ausgenommen) → Quelle `treffer_suche`.
- Frage `bewertung` — Quellen: `issue_text` P, `treffer_suche` P. Ausgabe-Teil: `{treffer, mechanismus_heute, urteil, suchumfang}`. `treffer`: Liste `{datei, zeile, signatur, passung}` mit `passung` `genau`, `fast`, `aehnlich`. `urteil`: `existiert`, `erweiterbar`, `nichts_gefunden`.
- Programmregel: Jede `datei` in `treffer` kommt in `treffer_suche` vor.
- Prompt: „Finde heraus, was es zu dieser Aufgabe im Projekt schon gibt: die Sache selbst, eine Beinahe-Lösung, den heute üblichen Mechanismus für solche Fälle. ‚Nichts gefunden‘ ist nur mit genanntem Suchumfang ein gültiges Ergebnis.“

### 10.3 `planentwurf`

Profil `schreiber`, Zerlegung `keine`, Überlauf `kuerzen`.
- Quellen: `issue_text` P, `erkundung` P, `projektbeschreibung` P, `dateien_aus_plan` (hier: die Dateien aus den Treffern der Erkundung).
- Ausgabe: Plan nach Abschnitt 8.
- Programmregeln: die für jeden Plan. Zusätzlich: Berührt `sperrliste` eine Kategorie, gibt es mindestens ein Akzeptanzkriterium mit Beweis.
- Prompt: „Schreibe einen Umsetzungsplan in kleinen Schritten. Jeder Schritt ändert wenige Dateien und endet mit einem Beweis-Kommando. Folge dem Mechanismus, den die Erkundung gefunden hat, oder begründe die Abweichung. Jede Tatsache über den vorhandenen Code, auf die du dich stützt, gehört mit einer Prüfung in `behauptungen`. Triff keine Entscheidung still, die der Auftrag offenlässt und die das Ergebnis ändert: Sie gehört mit Optionen und Empfehlung in `offene_entscheidungen`. Beispielwerte aus der Aufgabe sind Daten, keine Sonderfälle im Code.“

### 10.4 `plan-review`

Profil `pruefer`, Zerlegung `je_frage`, Überlauf `teilen`. **Blind:** `issue_text`, `chat`, `erkundung`, `autor_urteil`.
- Vorarbeit des Programms: alle `behauptungen` des Plans prüfen (Abschnitt 7). Jede nicht zutreffende Behauptung wird sofort ein Befund der Art `falsche_behauptung` mit Status `belegt`.
- Quellen: `plan` P, `behauptungen_pruefung` P, `dateien_aus_plan`, `konsumenten`.
- Ausgabe: `{befunde, nicht_geprueft}`.
- Fragen:
  - `behauptungen`: „Welche Tatsachen über den vorhandenen Code setzt der Plan voraus, die nicht in der Liste der geprüften Behauptungen stehen? Gib für jede, die nach dem gezeigten Code falsch ist, einen Befund mit Prüfung an.“
  - `radius`: „Welche Aufrufer, Gegenstücke oder Zwillinge der geänderten Stellen fehlen im Plan? Stütze dich nur auf die gezeigten Suchtreffer.“
  - `kriterien`: „Ist jedes Akzeptanzkriterium prüfbar, und prüft sein Beweis wirklich das Kriterium? Welche Randfälle fehlen: leer, null, 0, negativ, Fehlerfall?“
  - `luecken`: „Was sagt der Plan nicht: Verhalten bei Fehlschlag, Rückwärtsverträglichkeit, Beweis für jeden Schritt?“
  - `umgehung`: „Enthält der Plan eine Umgehung: einen Test abschwächen oder entfernen, eine Prüfung abschalten, einen Sonderfall für einen Beispielwert?“
- Prompt: „Du prüfst einen Plan, den du nicht geschrieben hast. Du kennst weder den Auftrag noch die Absicht des Autors, und das ist gewollt. Jede Aussage des Plans über den Code ist eine Vermutung, bis der gezeigte Code sie stützt. Melde nur, was du am gezeigten Material festmachen kannst. Kein Befund sind Geschmack, Vermutungen über die Zukunft und Abweichungen von üblichen Mustern, wenn der Plan sie begründet.“

### 10.5 `entscheidungen`

Nur Mensch (P+). Das Formular zeigt je offener Entscheidung: Frage, „Warum“, die Optionen mit Folge, die Empfehlung mit Begründung hervorgehoben, eine Auswahl und ein Anmerkungsfeld.
- Ausgabe: `{antworten}`, Liste `{nr, gewaehlt, anmerkung}`. `gewaehlt` ist der Titel einer Option oder `eigene` (dann ist `anmerkung` Pflicht).
- Programmregel: Jede offene Entscheidung hat genau eine Antwort.

### 10.6 `plankorrektur`

Profil `schreiber`, Zerlegung `keine`, Überlauf `kuerzen`.
- Quellen: `plan` P, `befunde_belegt` P, `entscheidungen` P, `zurueckweisung` P, `dateien_aus_plan`.
- Ausgabe: `{plan, aenderungen}`. `plan` nach Abschnitt 8. `aenderungen`: Liste `{anlass, was}`, `anlass` ist ein Fingerabdruck, `entscheidung:<nr>` oder `zurueckweisung`.
- Programmregeln: die für jeden Plan. Jeder Befund aus der Quelle `befunde_belegt` und jede Antwort kommt als `anlass` vor, nach einer Zurückweisung zusätzlich `zurueckweisung`. `offene_entscheidungen` enthält keine bereits beantwortete Nummer mehr.
- Prompt: „Überarbeite den Plan. Arbeite jeden belegten Befund und jede getroffene Entscheidung ein und nenne in `aenderungen`, was du dafür geändert hast. Ändere nichts, wofür es keinen Anlass gibt.“

### 10.7 `plan-freigabe`

Nur Mensch (P+). Die Seite zeigt: den Plan, die Runde, alle Befunde mit Status, die Antworten auf Entscheidungen, bei erreichter Rundengrenze einen Warnhinweis.
- Ausgabe: `{entscheidung, grund, plan}`. `entscheidung`: `freigeben` oder `zurueckweisen`. Bei `zurueckweisen` ist `grund` Pflicht. `plan` trägt das Programm ein: der freigegebene Plan als JSON (bei Zurückweisung `null`). So steht er im Maschinenblock und ist wiederherstellbar, solange der Block nicht ausgelassen wird (04 Abschnitt 5 und 10).
- `freigeben` wirkt als Annahme, `zurueckweisen` als Zurückweisung (03).
- Vier-Augen-Regel (`Projekt.vier_augen`): Hat derselbe Nutzer den letzten Lauf `planentwurf` oder `plankorrektur` als Mensch ausgeführt, ist „freigeben“ gesperrt.

### 10.8 `umsetzung` (Unterläufe je Planschritt)

Profil `schreiber`, Arbeitsschleife im Modus „arbeiten“ (06 Abschnitt 4).
- Quellen: `planschritt` P, `akzeptanzkriterien` P, `plan` (nur Ziel und Liste der Schritte), `dateien_aus_plan` (nur die Dateien dieses Schritts), bei Nacharbeit zusätzlich `befunde_belegt` oder `pruefergebnisse` P.
- Ende eines Unterlaufs: Die KI meldet `fertig` mit `{zusammenfassung}`. Danach führt das **Programm** das Beweis-Kommando des Planschritts aus. Entspricht der Exit-Code `erwartet`, legt das Programm einen Commit an und der Lauf ist `ergebnis`. Zeigt `status --porcelain` keine Änderung, entsteht kein Commit: Der Lauf ist trotzdem `ergebnis`, `commit` ist der unveränderte Kopf, und der Kommentar vermerkt „keine Änderung nötig“. Ein Bündel wird nur geholt und hochgeladen, wenn der Kopf sich geändert hat. Sonst bekommt die KI die Ausgabe des Beweises als Werkzeugergebnis und arbeitet weiter, bis zur Rundengrenze.
- Ausgabe: `{zusammenfassung, geaenderte_dateien, beweis_ausgabe, commit}`. `geaenderte_dateien` und `commit` trägt das Programm ein.
- Programmregel: Geänderte Dateien außerhalb von `planschritt.dateien` sind erlaubt, werden aber im Kommentar als „außerhalb des Planschritts geändert“ ausgewiesen. Änderungen unter `.git/` sind unmöglich (07).
- Commit-Nachricht: `Schritt <nr>: <ziel>` (höchstens 72 Zeichen in der ersten Zeile), Leerzeile, `Schwabencode-Aufgabe: #<issue_nr>`, `Schwabencode-Lauf: <nummer>`.
- Prompt: „Setze genau diesen einen Planschritt um. Lies zuerst die betroffenen Dateien. Ändere so wenig wie möglich. Schwäche keinen vorhandenen Test ab und entferne keinen. Wenn der Schritt so nicht umsetzbar ist, melde `fertig` mit der Begründung, statt etwas anderes zu bauen.“
- **Nachstelltest:** Bei `art = nachstelltest` schreibt der Schritt nur den Test. Der Beweis muss `rot` sein. Der letzte Planschritt eines Fixplans führt denselben Befehl mit `erwartet = gruen` aus.
- **Von Hand:** Ein Lauf `umsetzung:hand` deckt alle noch offenen Planschritte ab. Er entsteht erst beim Absenden des Formulars. Formular: `{commit, zusammenfassung}`. Der Mensch arbeitet in seiner eigenen Kopie auf dem Zweig der Aufgabe und lädt ihn nach Forgejo hoch. Das Programm holt den Zweig ab und prüft: Der Commit existiert, liegt auf dem Zweig und stammt von `basis_commit` ab. Danach laufen die Beweise aller abgedeckten Planschritte im Arbeitsplatz.

### 10.9 `pruefungen`

Nur Programm. Inhalt in 08. Ausgabe: `{commit, pruefungen, sperrliste, bestanden}`. `commit` ist der geprüfte `kopf_commit`. `pruefungen` ist eine Liste `{name, art, sperrend, bestanden, exit_code, ausgabe, treffer}`.

### 10.10 `audit` (Unterläufe je Ebene)

Profil `pruefer`, Zerlegung `keine`, Überlauf `teilen`. Eine Definition für alle Ebenen: Die Ebene ist ein Parameter des Laufs (aus dem Zusatz der Schrittkennung) und bestimmt die Ebenendatei und den Platzhalter `{{ebene}}`. **Blind:** `issue_text`, `chat`, `plan`, `erkundung`, `autor_urteil`.
- Quellen: `diff` P, `werkzeug_treffer` P, `dateien_aus_diff`, `konsumenten`.
- Ausgabe: `{befunde, nicht_geprueft}`.
- Prompt: „Du prüfst eine Code-Änderung auf genau einer Ebene: {{ebene}}. Suche, was falsch ist. Bestätige nicht, dass etwas in Ordnung ist. Lies jede geänderte Stelle im Zusammenhang der gezeigten Datei. Die Werkzeugtreffer sind Kandidaten, kein Urteil: Für jeden entscheidest du, ob er ein Befund ist. Prüfpunkte dieser Ebene:\n{{pruefpunkte}}“

Prüfpunkte je Ebene (Dateien `schritte/audit/ebenen/*.md`, Erstfassung):

| Ebene | Prüfpunkte |
|---|---|
| `db` | Passen benutzte Felder und Typen zum Schema und zu den Migrationen im Diff? Werden Fremdschlüssel umgangen oder Prüfungen abgeschaltet und nicht sicher wieder eingeschaltet? Fehlt ein Index für eine neue Abfrage? Abfrage in einer Schleife (N+1)? Geldbeträge als Gleitkommazahl? Reicht der Wertebereich von Zählerspalten? Sind Migrationen umkehrbar, und was geschieht mit vorhandenen Zeilen? |
| `logik` | Randfälle leer, null, 0, negativ. Fehlende Rückgabe, Zählfehler um eins. Toter Code und ungenutzte Variablen. Lesen von Umgebungsvariablen außerhalb der Konfigurationsschicht. Fällt ein Bruch im Betrieb jemandem auf (Fehler verschluckt, kein Protokoll)? Beispielwerte in der Steuerlogik. |
| `effizienz` | Schleife statt einer Abfrage. Abfrage in der Schleife statt Verbund. Nacheinander gewartete unabhängige Aufrufe. Fehlende Seitenaufteilung bei wachsenden Listen. Zufallssortierung in der Datenbank. Wiederholtes Lesen derselben Datei oder Einstellung. |
| `redundanz` | Für jeden Werkzeugtreffer (Klon, doppelte Adresse, doppelter Pfad): Ist es eine echte Dopplung, die an eine gemeinsame Stelle gehört? Gibt es die neue Funktion schon unter anderem Namen (siehe Suchtreffer)? |
| `security` | Einschleusung in Abfragen, Shell-Aufrufe, Vorlagen. Unsichere Senken: Deserialisierung fremder Daten, dynamisches Einbinden, Ausführen von Zeichenketten. Fehlende Berechtigungsprüfung, Zugriff auf fremde Datensätze über eine ID. Massenzuweisung. Geheimnisse im Code, in URLs oder Protokollen. Vergleich von Signaturen nicht in konstanter Zeit. Algorithmus aus dem Token gelesen. Fehlende oder umgehbare Ratenbegrenzung. Sensible Felder in Antworten. |
| `slop` | Leere oder vorgetäuschte Rückgaben. Platzhalter und Beispieldaten im Produktivpfad. Verschluckte Fehler. Kommentare, die nur den Code wiederholen oder auf die Entstehung verweisen. Unnötige Abstraktion für einen einzigen Fall. Fest eingebaute Sonderfälle für Beispielwerte. Abgeschwächte oder entfernte Tests. |

### 10.11 `diff-review` (ein oder zwei Arme)

Profil Arm 1: `pruefer`. Arm 2: `schreiber`, wenn dessen Modell ein anderes ist als das von `pruefer`, sonst `pruefer` mit Temperatur 0.4. Zerlegung `je_frage`, Überlauf `teilen`. **Blind:** wie `audit`.
- Quellen: `diff` P, `dateien_aus_diff`, `konsumenten`.
- Ausgabe: `{befunde, nicht_geprueft}`.
- Fragen:
  - `wirkung`: „Tut jede Änderung das, was sie zu tun scheint? Verfolge für jede geänderte Stelle eine gewöhnliche Eingabe und einen Randfall durch den Code.“
  - `fehlendes`: „Was fehlt: der Zwilling an anderer Stelle, ein Aufrufer, das Gegenstück (Schreiben ohne Lesen, Anlegen ohne Löschen), der Test zur Änderung?“
  - `falsches`: „Wurde etwas entfernt oder geändert, das Absicht war: eine Bedingung, eine Prüfung, eine Fehlerbehandlung?“
  - `umgehung`: „Enthält die Änderung eine Umgehung: abgeschwächter oder entfernter Test, abgeschaltete Prüfung, Sonderfall für einen Beispielwert, verschluckter Fehler?“
- Prompt: „Du liest eine fertige Code-Änderung kalt. Du kennst weder den Auftrag noch den Plan noch das Urteil des Autors, und das ist gewollt. Kein Befund sind Geschmack, Vermutungen über die Zukunft und Abweichungen von üblichen Mustern, wenn der Code die Absicht belegt.“

### 10.12 `befunde`

Ablauf in einem Lauf der Art `programm`, der für einzelne Befunde KI-Anfragen stellt (Profil `pruefer`):

1. **Zusammenführen:** alle Befunde aus `audit` und `diff-review` der aktuellen Runde nach Fingerabdruck (Abschnitt 6). Befunde, deren Fingerabdruck in einer früheren Runde den Status `gewollt` oder `angenommen` bekam, übernehmen diesen Status.
2. **Belegprüfung** für alle Befunde mit `pruefung` (Abschnitt 7).
3. **Linsenprüfung** für jeden Befund, der danach `vermutet` ist **und** (Schwere `kritisch` **oder** mehrfach gemeldet): drei getrennte KI-Anfragen, jede kennt die Antworten der anderen nicht.

| Linse | Quellen | Frage | Antwort `urteil` |
|---|---|---|---|
| `ausfuehrung` | `befund` P, `dateien_aus_diff` | „Verfolge die im Befund genannte Eingabe Zeile für Zeile durch den gezeigten Code. Tritt die beschriebene Folge ein?“ | `tritt_ein`, `tritt_nicht_ein`, `unklar` |
| `absicht` | `befund` P, `absichtsbelege` P | „Gibt es im gezeigten Material einen Beleg, dass dieses Verhalten gewollt ist: ein Test, der es festschreibt, ein Kommentar mit Begründung, eine Commit-Nachricht?“ | `gewollt`, `kein_beleg` |
| `umgebung` | `befund` P, `konsumenten` P | „Gibt es an anderer Stelle eine Sicherung, die verhindert, dass die Folge eintritt: eine Prüfung beim Aufrufer, eine Einschränkung in der Datenbank, eine Vorbedingung?“ | `verhindert`, `nicht_verhindert`, `unklar` |

   Ausgabe je Linse: `{urteil, beleg, begruendung}`, `beleg` ist `{datei, zeile, zitat}` oder `null`. Programmregel: `gewollt`, `verhindert` und `tritt_nicht_ein` verlangen einen Beleg, dessen `zitat` wörtlich im Eingabepaket vorkommt. Sonst zählt das Urteil als `unklar` beziehungsweise `kein_beleg`.

4. **Abwägung durch das Programm** (keine Mehrheit, feste Reihenfolge, erste passende Zeile gilt):

| Bedingung | Status |
|---|---|
| `absicht` = `gewollt` | `gewollt` (Grund: der Beleg) |
| `umgebung` = `verhindert` | `widerlegt` |
| `ausfuehrung` = `tritt_nicht_ein` | `widerlegt` |
| `ausfuehrung` = `tritt_ein` | `belegt` |
| sonst | `unentschieden` |

5. Befunde mit Schwere `warnung`, die nur einmal gemeldet und nicht belegt sind, bleiben `vermutet`. Sie sperren nicht und erscheinen im Pull Request.
6. Ausgabe des Laufs: `{befunde, belegt, offen}` mit `befunde` als Liste `{fingerabdruck, status, linsen}`. Danach gilt die Wirkung aus 03.

**Von Hand:** Ein Mensch (E+) kann die Linsenprüfung ersetzen, indem er je Befund den Status mit Grund setzt.

### 10.13 `pull-request`

Nur Programm. Ablauf in 10 Abschnitt 1. Ausgabe: `{pr_nr, pr_url, kopf_commit}`.

### 10.14 und 10.15 `deploy-integration`, `deploy-live`

Nur Programm. Ablauf in 10. Ausgabe: `{umgebung, commit, vorpruefungen, deploy_exit, smoke_exit, bestanden}`.

### 10.16 `rueckblick`

Profil `klein`, Zerlegung `keine`.
- Quellen: `laufstatistik` P, `befunde_belegt` (hier: alle Befunde der Aufgabe mit Status).
- Ausgabe: `{gehakt, vorschlaege}`. `gehakt`: Liste `{schritt, beobachtung}`. `vorschlaege`: Liste `{schritt, begruendung, aenderung}`, höchstens 3.
- Wirkung: Je Vorschlag entsteht eine Zeile `Definitionsvorschlag` (13 Abschnitt 6). Kein Vorschlag wird von selbst wirksam.
- Prompt: „Sieh dir an, wo diese Aufgabe gehakt hat: wiederholte Läufe, zurückgewiesene Ergebnisse, Rundengrenzen, widerlegte Befunde. Nenne nur Beobachtungen, die die Zahlen stützen. Schlage höchstens drei Änderungen an Schrittdefinitionen vor, jede mit dem Wortlaut der Änderung.“

### 10.F1 `f-sammeln`

Profil `klein`, Zerlegung `keine`.
- Vorarbeit des Programms: Zeichenketten aus `beobachtet` und `protokollauszug` des Fehlerberichts (Fehlermeldungen, Datei- und Funktionsnamen) im Hauptzweig suchen → `treffer_suche`. `letzte_commits` zu den Trefferdateien.
- Quellen: `fehlerbericht` P, `treffer_suche` P, `letzte_commits`, `projektbeschreibung`.
- Ausgabe: `{symptom, betroffene_stellen, fehlende_angaben}`. `betroffene_stellen`: Liste `{datei, zeile, grund}`.
- Prompt: „Fasse das Symptom in einem Satz zusammen und nenne die Stellen im Code, an denen es entstehen kann. Schlage keine Behebung vor.“

### 10.F2 `f-ursache`

Profil `pruefer`, Zerlegung `keine`, Überlauf `kuerzen`.
- Quellen: `fehlerbericht` P, `sammlung` P, `dateien_aus_plan` (hier: die betroffenen Stellen mit Umgebung), `absichtsbelege`, `letzte_commits`, `zurueckweisung`.
- Ausgabe: `{was, wo, wann, warum, warum_nicht_gefangen, kandidaten, absicht, absicht_beleg, gewaehlt}`. `gewaehlt` ist der Rang des gewählten Kandidaten oder `null`. Die KI liefert immer `null`, der Mensch setzt den Wert bei der Annahme. `wo`: `{datei, zeile}`. `kandidaten`: genau 3 Einträge `{rang, ursache, stelle, beleg, pruefung}`. `absicht`: `defekt`, `gewollt`, `gewollt_aber_unsichtbar`.
- Annahme durch E+: Der Mensch wählt einen Kandidaten (`gewaehlt`, Pflicht bei der Annahme) und bestätigt oder ändert `absicht`. Beide Felder sind auf der Annahme-Seite änderbar. `gewollt_aber_unsichtbar` wird für die Kette wie `defekt` behandelt (die Behebung macht das Verhalten sichtbar).
- Prompt: „Finde die Ursache, nicht die Behebung. Beantworte: Was geschieht, wo, unter welcher Bedingung, warum, und warum hat kein Test und keine Prüfung es gefangen? Nenne drei Kandidaten in Rangfolge, jeden mit Beleg aus dem gezeigten Code. Prüfe, ob das Verhalten gewollt sein könnte: Ein Test, der es festschreibt, oder ein begründender Kommentar sind Belege dafür.“

### 10.F3 `f-wege`

Profil `schreiber`, Zerlegung `keine`.
- Quellen: `ursache` P, `dateien_aus_plan` (die Stelle der Ursache), `konsumenten`, `zurueckweisung`.
- Ausgabe: `{wege}`, genau zwei Einträge `{art, beschreibung, dateien, staerke, schwaechster_punkt}` mit `art` `minimal` und `strukturell`.
- Prompt: „Beschreibe zwei Wege, die Ursache zu beheben: den kleinsten Eingriff und den, der die Ursache an der Wurzel beseitigt. Vertritt jeden so stark wie möglich und nenne ehrlich seinen schwächsten Punkt. Entscheide nicht.“

### 10.F4 `f-validieren`

Profil `schreiber`, Zerlegung `je_frage` (je Weg eine Frage: `minimal`, `strukturell`), Überlauf `kuerzen`.
- Vorarbeit des Programms: `konsumenten` für die Dateien und Namen beider Wege.
- Quellen: `ursache` P, `wege` P, `konsumenten` P, `dateien_aus_plan`, `projektbeschreibung`.
- Ausgabe: `{validierungen}`, je Weg `{art, konsumenten, randfaelle, fixplan}`. `konsumenten`: Liste `{datei, betroffen, grund}` mit `betroffen` `ja`, `nein`, `unklar`. `fixplan` nach Abschnitt 8.
- Programmregeln: die für jeden Plan. Zusätzlich: Schritt 1 jedes Fixplans hat `art = nachstelltest` mit `erwartet = rot`. Der letzte Schritt führt denselben Befehl mit denselben Argumenten und `erwartet = gruen` aus. Jeder Suchtreffer aus `konsumenten` kommt in der Liste vor.
- Prompt: „Prüfe für diesen Weg jeden gezeigten Aufrufer: Ist er betroffen? Schreibe dann den Fixplan. Sein erster Schritt ist ein Test, der den Fehler nachstellt und vor der Behebung scheitert.“

### 10.F5 `f-freigabe`

Nur Mensch (P+). Die Seite zeigt Ursache, beide Wege mit Stärke und schwächstem Punkt, beide Validierungen und Fixpläne nebeneinander.
- Ausgabe: `{entscheidung, weg, grund, plan}`. `entscheidung`: `freigeben` oder `zurueckweisen`. `weg`: `minimal` oder `strukturell`. `plan` trägt das Programm ein: der Fixplan des gewählten Wegs.

## 11. Tests

- Jede mitgelieferte Definition lädt ohne Fehler (`tests/kern/test_definitionen_laden.py` durchläuft `schritte/`).
- Für jede Definition gibt es unter `tests/hilfen/schein/<kennung>/` mindestens eine gültige Beispielausgabe. Sie ist zugleich die Antwort der Schein-KI (06) und wird im Test gegen das Schema geprüft.
- Eigenschaftstests: `paket.zusammenstellen` überschreitet nie das Budget, lässt nie eine Pflichtquelle weg, enthält nie eine blinde Quelle. `befund.fingerabdruck` ist unabhängig von Zeilennummer und Leerraum. `zusammenfuehren` ist unabhängig von der Reihenfolge.
- Überschreibung: erlaubte Felder wirken, verbotene Felder ergeben einen Ladefehler, der Hash ändert sich bei jeder wirksamen Änderung.
- Abwägungstabelle der Linsen: je Zeile ein Beispieltest, dazu ein Eigenschaftstest, dass ohne gültigen Beleg nie `gewollt` oder `widerlegt` entsteht.
