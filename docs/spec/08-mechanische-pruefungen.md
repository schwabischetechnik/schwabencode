# 08 Mechanische Prüfungen (Schritt 9)

> Umsetzung: `schwabencode_kern/pruefungen/`. Grundsatz aus dem Konzept: Was ein Programm prüfen kann, prüft ein Programm. Jede Prüfung ist eine reine Funktion über Texte (Diff, Dateiinhalte, Befehlsergebnisse). Die Befehle selbst führt die Brücke im Arbeitsplatz aus und reicht die Ergebnisse herein.
>
> Die Hooks von Code Guardian (`_cg_regeln_*.py`) werden **nicht** eingebunden: Sie hängen an Claude Code und sind je mehrere tausend Zeilen groß. Übernommen sind nur Musterlisten und Ideen.

## 1. Überblick

| Nr | Name | Art | Sperrend | Eingabe |
|---|---|---|---|---|
| 1 | Projektbefehle aus `[pruefungen].sperrend` (üblich `test`, `lint`) | Befehl | ja | Befehlsergebnis |
| 2 | Projektbefehle aus `[pruefungen].zusatz` | Befehl | nein | Befehlsergebnis |
| 3 | `geheimnisse` | Muster | ja | hinzugefügte Zeilen des Diffs, Commit-Nachrichten |
| 4 | `symbolverlust` | Vergleich | ja | alte und neue Fassung geänderter Dateien, Suchtreffer |
| 5 | `tests_abgeschwaecht` | Vergleich | ja | Diff der Testdateien |
| 6 | `migration` | Muster | nein, setzt Sperrliste | Diff, Dateinamen |
| 7 | `abhaengigkeiten` | Muster | nein, setzt Sperrliste | Dateinamen, Diff |
| 8 | `sperrliste` | Muster | nein, setzt Sperrliste | Dateinamen, Diff |
| 9 | `plan_abdeckung` | Vergleich | nein | Plan, geänderte Dateien |
| 10 | `kandidaten` (Klone, doppelte Adressen, Platzhalter) | Muster | nein, liefert `werkzeug_treffer` für das Audit | Diff, Dateien |

„Sperrend“: Scheitert die Prüfung, wird der Lauf `pruefungen` zurückgewiesen (03). Jede Prüfung liefert `{name, art, sperrend, bestanden, exit_code, ausgabe, treffer}`. `treffer` ist eine Liste `{datei, zeile, text, regel}`.

Reihenfolge im Lauf: zuerst 3 bis 10 (schnell, ohne Ausführung), dann 1 und 2. Alle Prüfungen laufen immer, auch wenn eine frühere scheitert, damit die Nacharbeit alles auf einmal sieht.

### Ausweg mit Begründung
Für die Prüfungen 3, 4 und 5 gibt es einen sichtbaren Ausweg: Steht in der betroffenen Zeile oder der Zeile davor ein Kommentar der Form `schwabencode: gewollt <Regel> — <Grund>` (in der Kommentarsyntax der Sprache), zählt der Treffer nicht als Verstoß, sondern wird als „begründete Ausnahme“ gelistet. Jede solche Ausnahme im Diff setzt die Sperrlisten-Kategorie `ausnahme` (zweiter Prüfarm im Diff-Review, 03). Der Grund muss mindestens 10 Zeichen haben.

## 2. Projektbefehle

Die Brücke führt jeden Befehl aus `sperrend` und `zusatz` im Arbeitsplatz aus (Zeitlimit `sandbox.zeitlimit_befehl_s`). Bestanden heißt Exit-Code 0. Zeitlimit erreicht heißt nicht bestanden. Die Ausgabe wird geschwärzt (Abschnitt 3) und auf die letzten 20000 Zeichen gekürzt.

Ist ein Befehl in `projekt.toml` leer, gilt die Prüfung als bestanden mit der Ausgabe „kein Befehl hinterlegt“.

## 3. `geheimnisse`

`pruefungen/geheimnisse.py`: `finden(text) -> list[Treffer]` und `schwaerzen(text) -> str`.

Geprüft werden nur **hinzugefügte** Zeilen des Diffs und die Commit-Nachrichten des Zweigs. Muster (reguläre Ausdrücke mit dem Modul `re`, jeweils mit Regelname):

| Regel | Muster |
|---|---|
| `privater_schluessel` | `-----BEGIN [A-Z ]*PRIVATE KEY-----` |
| `aws_zugang` | `\bAKIA[0-9A-Z]{16}\b` |
| `github_token` | `\bgh[pousr]_[A-Za-z0-9]{36}\b`, `\bgithub_pat_[A-Za-z0-9_]{82}\b` |
| `gitlab_token` | `\bglpat-[A-Za-z0-9_-]{20,}\b` |
| `slack_token` | `\bxox[baprs]-[A-Za-z0-9-]{10,}\b` |
| `google_api` | `\bAIza[A-Za-z0-9_-]{35}\b` |
| `anthropic_openai` | `\bsk-ant-[A-Za-z0-9_-]{20,}\b`, `\bsk-(proj|svcacct)-[A-Za-z0-9_-]{20,}\b` |
| `jwt` | `\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b` |
| `paketregister` | `\bnpm_[A-Za-z0-9]{36}\b`, `\bpypi-[A-Za-z0-9_-]{50,}\b` |
| `webhook_adresse` | `https://hooks\.slack\.com/services/[A-Za-z0-9/]+`, `https://discord(app)?\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+` |
| `forgejo_token` | `\b[0-9a-f]{40}\b` in einer Zeile, die zugleich `token` oder `authorization` enthält (ohne Groß-/Kleinschreibung) |
| `zuweisung` | `(?i)\b(passwor[dt]|secret|api[_-]?key|token)\b\s*[:=]\s*["'][^"'\s]{12,}["']`, außer der Wert enthält `beispiel`, `example`, `changeme`, `xxx`, `<` oder `$` |
| `adresse_mit_zugang` | `[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s:@]{6,}@` |

`schwaerzen` ersetzt jeden Treffer durch `[geschwärzt]`. Es wird auf alle Befehlsausgaben, Deployprotokolle und Fehlertexte angewandt, bevor sie gespeichert werden.

Testfälle: je Regel mindestens zwei Treffer und zwei Nicht-Treffer. Die Treffer-Beispiele im Testcode werden zur Laufzeit aus Teilen zusammengesetzt, damit das Repo selbst keine Treffer enthält.

## 4. `symbolverlust`

Zweck: erkennen, wenn eine Änderung eine Funktion, Klasse oder Methode entfernt oder umbenennt, die anderswo noch benutzt wird.

1. Für jede geänderte oder gelöschte Datei: Symbolnamen der alten und der neuen Fassung bestimmen.
2. Verschwundene Namen = alt minus neu.
3. Für jeden verschwundenen Namen: Suchtreffer im neuen Stand des ganzen Repos (als ganzes Wort, ohne die Datei selbst). Die Suche führt die Brücke aus und reicht die Treffer herein.
4. Gibt es Treffer außerhalb von Kommentaren, ist das ein Verstoß: `{datei, zeile, text, regel: "symbolverlust:<name>"}`.

Symbolnamen je Sprache:

| Dateiendung | Verfahren |
|---|---|
| `.py` | Modul `ast`: Namen aller `FunctionDef`, `AsyncFunctionDef`, `ClassDef` (auch verschachtelt, als einfache Namen). Lässt sich die Datei nicht lesen, greift das Muster-Verfahren. |
| `.php` | Muster `\bfunction\s+&?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(` und `\b(?:class|interface|trait|enum)\s+([A-Za-z_][A-Za-z0-9_]*)` |
| `.js`, `.ts`, `.jsx`, `.tsx`, `.mjs` | Muster `\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(`, `\bclass\s+([A-Za-z_$][\w$]*)`, `\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)` |
| `.go` | `\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(`, `\btype\s+([A-Za-z_]\w*)\s+` |
| `.rb` | `\bdef\s+(?:self\.)?([A-Za-z_]\w*[?!=]?)`, `\b(?:class|module)\s+([A-Z]\w*)` |
| `.java`, `.kt`, `.cs` | `\b(?:class|interface|enum|record)\s+([A-Za-z_]\w*)` und Methoden nach `\b([A-Za-z_]\w*)\s*\([^;{]*\)\s*(?:throws [^{]+)?\{` ohne die Schlüsselwörter `if`, `for`, `while`, `switch`, `catch` |
| andere | Datei wird übersprungen, die Prüfung vermerkt „Sprache nicht unterstützt: <Endung>“ |

Namen mit weniger als 4 Zeichen und die Namen `main`, `init`, `__init__`, `setUp`, `tearDown`, `test`, `run`, `get`, `set` werden nicht geprüft (zu viele zufällige Treffer).

## 5. `tests_abgeschwaecht`

Zweck: erkennen, wenn die Umsetzung Tests entfernt oder aufweicht, statt den Code zu richten.

**Testdatei** ist jede Datei, deren Pfad auf eines passt: `(^|/)tests?/`, `(^|/)spec/`, `(^|/)__tests__/`, `test_[^/]*\.py$`, `[^/]*_test\.(py|go)$`, `[^/]*Test\.(php|java|kt|cs)$`, `[^/]*\.(test|spec)\.(js|ts|jsx|tsx|mjs)$`, `[^/]*_spec\.rb$`.

Verstöße im Diff einer Testdatei. Alle Muster dieser Tabelle sind reguläre Ausdrücke für Pythons `re`:

| Regel | Erkennung |
|---|---|
| `test_entfernt` | Eine Testfunktion der alten Fassung fehlt in der neuen (Namen nach Abschnitt 4, die mit `test` beginnen oder in JS/TS als erstes Argument von `it(` oder `test(` stehen), oder die ganze Testdatei wurde gelöscht. |
| `pruefung_entfernt` | Die Zahl der Prüfzeilen in einer geänderten Testfunktion sinkt. Prüfzeile = Zeile mit `\bassert\w*\b`, `\bexpect\s*\(`, `->assert\w+\(`, `\bshould\b`, `\brequire\.\w+\(`. |
| `test_uebersprungen` | Eine hinzugefügte Zeile enthält `@pytest\.mark\.skip`, `@unittest\.skip`, `pytest\.skip\(`, `markTestSkipped`, `markTestIncomplete`, `\b(it|test|describe)\.skip\(`, `\bx(it|describe)\(`, `@Ignore`, `@Disabled`, `\bt\.Skip\(`. |
| `pruefung_aufgeweicht` | Eine entfernte Prüfzeile mit Vergleich auf Gleichheit (`==`, `assertEqual`, `assertSame`, `toBe\(`, `toEqual\(`) steht einer hinzugefügten Prüfzeile an derselben Stelle gegenüber, die nur noch Wahrheit oder Vorhandensein prüft (`assertTrue`, `assertNotNull`, `toBeTruthy`, `toBeDefined`, `is not None`). |

Ausnahme ohne Kommentar: Ein Planschritt mit `art = test`, dessen `dateien` die Testdatei nennt, darf Tests ändern. `test_entfernt` und `test_uebersprungen` bleiben auch dann Verstöße.

## 6. `migration`

Setzt die Sperrlisten-Kategorie `datenbank`, wenn eines zutrifft:
- Eine geänderte oder neue Datei liegt unter einem Pfad mit `migrations/`, `migrate/`, `db/migrate/`, `database/migrations/`, `alembic/versions/` oder endet auf `.sql`.
- Eine hinzugefügte Zeile enthält (ohne Groß-/Kleinschreibung) `ALTER TABLE`, `DROP TABLE`, `DROP COLUMN`, `DROP DATABASE`, `DROP INDEX`, `TRUNCATE`, `RENAME TABLE`, `CREATE INDEX`, `CREATE TRIGGER`, `CREATE TABLE`.

Treffer mit `DROP` oder `TRUNCATE` erscheinen zusätzlich als `werkzeug_treffer` für die Ebenen `db` und `security` mit dem Vermerk „zerstörend“.

## 7. `abhaengigkeiten`

Setzt die Kategorie `abhaengigkeiten`, wenn eine der Dateien aus der Liste in 07 Abschnitt 4 (Schlüssel des Abbilds) geändert wurde. Die Prüfung listet hinzugefügte und entfernte Zeilen dieser Dateien als Treffer.

## 8. `plan_abdeckung`

Vergleicht die Dateien aus `plan.schritte[].dateien` mit den tatsächlich geänderten Dateien. Ausgabe: „im Plan, nicht geändert“ und „geändert, nicht im Plan“. Sperrt nicht. Beide Listen stehen im Kommentar und gehen als `werkzeug_treffer` an die Ebene `logik`.

## 9. `sperrliste`

`pruefungen/sperrliste.py` hat zwei Funktionen: `aus_text(text)` für die Triage (Stichwörter im Aufgabentext) und `aus_diff(dateien, diff, projektmuster)` für Schritt 9.

| Kategorie | Pfadmuster (Diff) | Stichwörter (Aufgabentext, ohne Groß-/Kleinschreibung) |
|---|---|---|
| `datenbank` | Abschnitt 6 | `migration`, `schema`, `tabelle`, `spalte`, `datenbank`, `index` |
| `berechtigung` | `auth`, `login`, `permission`, `policy`, `policies`, `rollen`, `rechte`, `acl`, `oauth`, `session` als Pfadbestandteil oder im Dateinamen | `anmeldung`, `login`, `berechtigung`, `rechte`, `rolle`, `passwort`, `oauth`, `sitzung` |
| `zahlung` | `payment`, `zahlung`, `billing`, `invoice`, `rechnung`, `checkout`, `stripe`, `paypal` | `zahlung`, `rechnung`, `bezahl`, `abrechnung`, `preis` |
| `deploy` | `.schwabencode/deploy.sh`, `.schwabencode/smoke.sh`, `Dockerfile`, `compose*.yml`, `docker-compose*.yml`, `.forgejo/`, `.gitea/`, `.github/workflows/`, `deploy`, `ansible`, `terraform`, `k8s`, `helm` | `deploy`, `auslieferung`, `release`, `live stellen`, `server` |
| `abhaengigkeiten` | Abschnitt 7 | `abhängigkeit`, `paket`, `bibliothek`, `update`, `upgrade` |
| `geheimnisse` | `.env`, `secrets`, `credentials`, `vault`, `*.pem`, `*.key` | `geheimnis`, `schlüssel`, `token`, `zugangsdaten`, `zertifikat` |
| `produktionsdaten` | — | `produktionsdaten`, `live-daten`, `echtdaten`, `kundendaten`, `backup`, `löschen von daten` |
| `schwabencode` | alles unter `.schwabencode/` | — |
| `projekt` | `[sperrliste].pfade` aus `projekt.toml` | — |
| `ausnahme` | ein Kommentar `schwabencode: gewollt` im Diff (Abschnitt 1) | — |

Jede Kategorie mit mindestens einem Treffer steht in der Ausgabe `sperrliste`. Wirkung: 03 Abschnitt 7 (Klasse mindestens `gross`, zwei Arme im Diff-Review, kein Überspringen der Prüfschritte). Ist `deploy` oder `schwabencode` berührt, zeigt die Live-Freigabe (10) zusätzlich den Hinweis „Diese Aufgabe hat die Auslieferung selbst geändert“.

**Datenbankbezug** (für die Wahl der Audit-Ebene `db` bei Klasse `normal`): Kategorie `datenbank` berührt, oder eine hinzugefügte Zeile passt auf `(?i)\b(select|insert|update|delete)\b.+\b(from|into|set)\b`, `->where\(`, `\.objects\.`, `\.query\(`, `\bJOIN\b`.

## 10. `kandidaten`

Liefert keine Urteile, nur Kandidaten als `werkzeug_treffer` für das Audit.

| Kandidat | Ebene | Erkennung |
|---|---|---|
| Code-Klon | `redundanz` | Ein hinzugefügter Block von mindestens 8 aufeinanderfolgenden nichtleeren Zeilen kommt (nach Entfernen von Leerraum am Zeilenanfang und -ende) an anderer Stelle im neuen Stand des Repos wörtlich vor. Suche über die erste Zeile des Blocks als Vorfilter, dann Vergleich. |
| Doppelte Adresse oder doppelter Pfad | `redundanz` | Eine hinzugefügte Zeichenkette, die auf `https?://[^\s"']+`, eine E-Mail-Adresse oder einen absoluten Pfad mit mindestens zwei Bestandteilen passt, kommt in mindestens einer weiteren Datei vor. |
| Platzhalter | `slop` | Hinzugefügte Zeile außerhalb von Testdateien mit `TODO`, `FIXME`, `XXX`, `lorem ipsum`, `foo@example`, `dummy`, `placeholder`, `not implemented`, `pass  # ` oder einer Funktion, deren Rumpf nur aus `pass`, `return null;`, `return None`, `return [];`, `return {}` besteht. |
| Verschluckter Fehler | `slop`, `logik` | Hinzugefügt: `except:` oder `except Exception:` gefolgt von `pass`, leerer `catch`-Block, `@`-Fehlerunterdrückung in PHP. |
| Beispielwert in der Logik | `logik`, `slop` | Ein Wort oder eine Zahl mit mindestens 4 Zeichen, die im Aufgabentext in Anführungszeichen steht, kommt in einer hinzugefügten Zeile außerhalb von Testdateien in einem Vergleich (`==`, `===`, `in [`, `case`) vor. |
| Zerstörende Datenbankanweisung | `db`, `security` | Abschnitt 6 |

## 11. Schnittstelle

```python
def alle_ausfuehren(eingabe: Pruefeingabe) -> Pruefbericht
```

`Pruefeingabe` trägt: Plan, Aufgabentext, Diff, Liste geänderter Dateien mit alter und neuer Fassung, Commit-Nachrichten, Befehlsergebnisse nach Name, die Einstellungen `[pruefungen]` und `[sperrliste]`, und eine Suchfunktion `suche(wort) -> list[Treffer]`, die die Brücke bereitstellt. `Pruefbericht` trägt die Liste der Prüfungen, `sperrliste`, `bestanden` und `werkzeug_treffer` nach Ebene.

## 12. Tests

- Je Prüfung und je Regel mindestens ein Treffer- und ein Nicht-Treffer-Beispiel als Tabelle im Test.
- `symbolverlust` für jede unterstützte Sprache: Umbenennung mit verbliebenem Aufrufer wird gefunden, Umbenennung ohne Aufrufer nicht, Kommentartreffer zählen nicht.
- `tests_abgeschwaecht`: jede der vier Regeln, die Ausnahme für Planschritte der Art `test`, der Ausweg-Kommentar.
- Eigenschaftstest: `schwaerzen(text)` enthält keinen Treffer von `finden` mehr, und `schwaerzen` verändert Texte ohne Treffer nicht.
- Eigenschaftstest: Keine Prüfung wirft bei beliebigem Text als Diff oder Dateiinhalt eine Ausnahme.
