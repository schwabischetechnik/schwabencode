# 04 Forgejo-Anbindung

> Umsetzung: `schwabencode_kern/forgejo.py` (Client), `schwabencode_kern/kommentar.py` (Format), App `forgejo` (Outbox, Abgleich, Wiederherstellung). Grundlage: E5 (ein Issue je Aufgabe, ein strukturierter Kommentar je Schritt, Etikett `schritt/<name>`, Plan in der Beschreibung), E16 (die Anwendung führt, Forgejo spiegelt; eingeschränkt durch E26, präzisiert durch E28), E21 (zwei Schlüssel).

## 1. Verbindung

- Basis: `<basis_url>/api/v1`. Die API ist Gitea-kompatibel. Es werden nur die Endpunkte aus Abschnitt 2 benutzt.
- Anmeldung je Anfrage mit Kopfzeile `Authorization: token <schluessel>`. Der Schlüssel steht nie in der URL.
- **mTLS:** Sind `client_zertifikat_pem` und `client_schluessel_pem` gesetzt, sendet der Client sie bei jeder Anfrage mit (httpx `cert`). Ist `ca_pem` gesetzt, wird nur gegen diese Zertifizierungsstelle geprüft. Die Zertifikatsprüfung lässt sich nicht abschalten.
- **Proxy:** `proxy_url`, wenn gesetzt.
- Zeitlimit je Anfrage: `zeitlimit_s`. Kopfzeile `User-Agent: schwabencode/<version>`.
- Für jede Verbindung gibt es **eine** Funktion, die den httpx-Client baut (`forgejo.client_bauen(verbindung, schluesselart)`). Kein anderer Code baut Anfragen an Forgejo. Ein Architekturtest (aufgeführt in 01 Abschnitt 6) prüft, dass das Attribut `basis_url` im Quelltext nur in `forgejo.py`, `git.py` und `llm.py` gelesen wird. So kann keine Anfrage ohne Zertifikat und ohne Ratenbegrenzung entstehen.
- **Anmeldung:** Die Anmeldung (09 Abschnitt 1) stellt vom Server aus zwei Anfragen an Forgejo: den Tausch des Codes gegen ein Token und die Abfrage des Nutzers. Beide laufen über `forgejo.client_bauen_anmeldung()`, ebenso die Sichtbarkeitsprüfung mit dem Token des Nutzers (09 Abschnitt 2). Diese Funktion liest `SC_OAUTH_FORGEJO_URL`, `SC_OAUTH_CLIENT_ZERT_DATEI`, `SC_OAUTH_CLIENT_SCHLUESSEL_DATEI`, `SC_OAUTH_CA_DATEI` und `SC_OAUTH_PROXY_URL`, nimmt je Anfrage eine Marke aus der Zeile `Ratenstand` ohne Verbindung und unterliegt dem Schutzschalter aus Abschnitt 7. Ist er offen, zeigt die Anmeldeseite „Anmeldung vorübergehend gesperrt“ und sendet nichts. Den OAuth2-Ablauf setzt die App `konten` selbst um (E24), ohne Fremdbibliothek: zwei Ansichten, `/anmelden/` (zeigt die Schaltfläche, ihr Absenden leitet mit `state` und PKCE zu Forgejo weiter) und `/anmelden/rueckkehr/` (Rückkehr mit Code-Tausch). Die Adresse der Weiterleitung liefert `forgejo.anmelde_adresse(state, pruefwert)`, damit `SC_OAUTH_FORGEJO_URL` nur in `forgejo.py` gelesen wird. Dazu kommt `/abmelden/` (09 Abschnitt 1).

### Zwei Schlüssel (E21)

| Schlüssel | Benutzt für |
|---|---|
| `kommentar_token` | Issues, Kommentare, Etiketten, Lesen von Issues, Kommentaren und PR-Zustand |
| `code_token` | git-Zugriff (Abrufen, Hochladen) und PR anlegen |

Welche Berechtigungsbereiche ein Token in Forgejo dafür braucht, steht in `13-betrieb.md`. Die Anwendung verlässt sich nicht auf Namen von Bereichen, sondern prüft bei „Verbindung testen“ die Fähigkeiten (Abschnitt 8).

## 2. Benutzte Endpunkte

| Zweck | Methode und Pfad | Schlüssel |
|---|---|---|
| Erreichbarkeit, Version | `GET /version` | ohne Schlüssel |
| Token prüfen | `GET /user` | beide, je einmal |
| Repo und Rechte | `GET /repos/{o}/{r}` | beide |
| Etiketten lesen | `GET /repos/{o}/{r}/labels?limit=50&page=n` | Kommentar |
| Issue anlegen | `POST /repos/{o}/{r}/issues` | Kommentar |
| Issue ändern, schließen, öffnen | `PATCH /repos/{o}/{r}/issues/{nr}` | Kommentar |
| Issue lesen | `GET /repos/{o}/{r}/issues/{nr}` | Kommentar |
| Issues seit Zeitpunkt | `GET /repos/{o}/{r}/issues?state=all&type=issues&labels=schwabencode&since=…&limit=50&page=n` | Kommentar |
| Etiketten eines Issues ersetzen | `PUT /repos/{o}/{r}/issues/{nr}/labels` | Kommentar |
| Kommentar anlegen | `POST /repos/{o}/{r}/issues/{nr}/comments` | Kommentar |
| Kommentar ändern | `PATCH /repos/{o}/{r}/issues/comments/{id}` | Kommentar |
| Kommentare seit Zeitpunkt | `GET /repos/{o}/{r}/issues/comments?since=…&limit=50&page=n` | Kommentar |
| Kommentare eines Issues | `GET /repos/{o}/{r}/issues/{nr}/comments` | Kommentar |
| PR anlegen | `POST /repos/{o}/{r}/pulls` | Code |
| PR lesen | `GET /repos/{o}/{r}/pulls/{nr}` | Kommentar |
| Offene PRs auflisten | `GET /repos/{o}/{r}/pulls?state=open&limit=50&page=n` | Code |
| Etikett anlegen (nur bei „Projekt einrichten“) | `POST /repos/{o}/{r}/labels` | Kommentar |
| Sichtbarkeit für einen Nutzer | `GET /repos/{o}/{r}` mit dem OAuth-Token des Nutzers | Nutzer |

Der Bau-Agent prüft jeden Endpunkt gegen die Swagger-Beschreibung des Test-Forgejo (`/api/swagger`). Weicht ein Pfad oder Parameter ab, gilt die Swagger-Beschreibung, und die Abweichung wird in `docs/annahmen.md` vermerkt.

## 3. Etiketten

Bei der Einrichtung eines Projekts legt die Anwendung fehlende Etiketten an. Vorhandene werden nicht verändert.

| Etikett | Farbe | Bedeutung |
|---|---|---|
| `schwabencode` | `#1f6feb` | Issue wird von der Anwendung geführt |
| `kette/haupt`, `kette/fehler` | `#6e7781` | Kette |
| `schritt/<kennung>` für alle 22 Schritte aus 03 | `#0e8a16` | aktueller Schritt, genau eines je Issue |
| `klasse/trivial`, `klasse/normal`, `klasse/gross` | `#bf8700` | Klasse nach der Triage |
| `wartet-auf-mensch` | `#d73a4a` | eine Annahme, Freigabe oder Entscheidung ist offen |
| `pausiert` | `#6e7781` | Aufgabe pausiert |

Die Funktion `kommentar.soll_etiketten(aufgabe) -> set[str]` berechnet die Etiketten aus dem Stand. Etiketten, die nicht in dieser Tabelle stehen, gehören den Menschen und bleiben immer unangetastet.

## 4. Form eines Issues

### Titel
Der Titel der Aufgabe. Bei einem Epic mit vorangestelltem `[Epic] `.

### Beschreibung

```markdown
<!-- schwabencode:aufgabe {"v":1,"aufgabe":42,"kette":"haupt"} -->

## Ausgangslage

<Beschreibung der Aufgabe, bei der Fehlerkette der Fehlerbericht>

<!-- schwabencode:plan:anfang -->
## Plan (freigegeben am 07.12.2026 von @name, Runde 2)

<Aufgabe.plan als Markdown, siehe 05 Abschnitt 8>
<!-- schwabencode:plan:ende -->
```

Vor der Freigabe steht zwischen den Marken der Satz „Noch kein freigegebener Plan.“ Text außerhalb der Marken dürfen Menschen frei ändern. Der Bereich zwischen den Plan-Marken und die erste Zeile gehören der Anwendung und werden beim Abgleich wiederhergestellt.

### Epic
Das Epic-Issue trägt das Etikett `schwabencode` und in der ersten Zeile der Beschreibung die Marke `<!-- schwabencode:epic {"v":1,"epic":<id>} -->`. Die Checkliste wird neu geschrieben (Outbox `issue_aendern` mit `epic` gesetzt), sobald eine Unteraufgabe ihre `issue_nr` bekommt und sobald eine Unteraufgabe abgeschlossen oder abgebrochen wird (abgebrochene erscheinen durchgestrichen). Die Beschreibung eines Epics enthält zwischen den Marken `<!-- schwabencode:epic:anfang -->` und `<!-- schwabencode:epic:ende -->` eine Checkliste seiner Aufgaben: `- [ ] #12 Titel` beziehungsweise `- [x] #12 Titel`, sobald die Aufgabe `abgeschlossen` ist.

## 5. Kommentarformat

Jeder Lauf, der einen Endzustand erreicht (`angenommen`, `zurueckgewiesen`, `fehlgeschlagen`, `abgebrochen`), erzeugt **einen** Kommentar. Ausnahme: Läufe `chat:nachricht` erzeugen keinen. Stattdessen folgt auf das Anlegen des Issues ein Sammelkommentar der Art `hinweis` (`"hinweis":"chatverlauf"`) mit dem Chatverlauf als Zitatblöcken, gekürzt auf 20000 Zeichen. Solange eine Aufgabe keine `issue_nr` hat, entstehen ihre Outbox-Zeilen wie sonst auch, verschickt werden sie aber erst nach der gesendeten Zeile `issue_anlegen` (Reihenfolge über `folge`). Zeilen für Kommentare tragen die Issue-Nummer nicht in der Nutzlast, der Versand liest sie beim Senden aus der Aufgabe. Ein Lauf im Zustand `ergebnis`, der auf einen Menschen wartet, erzeugt ebenfalls einen Kommentar. Dieser wird beim späteren Endzustand des Laufs **geändert**, nicht verdoppelt. Entscheidungen aus 03 Abschnitt 6, Pausen, Abbrüche und zurückgesetzte Handeingriffe erzeugen je einen kurzen Kommentar der Art `hinweis`.

Aufbau:

```markdown
### Schritt 4 · Kalter Plan-Review · Runde 1 · angenommen

**Ausgeführt von:** KI (Profil `pruefer`, Modell `beispiel-modell`) · **Ausgelöst von:** @anna · **Dauer:** 3 min 12 s

<lesbarer Teil, je Schritt aus der Ausgabe erzeugt, siehe unten>

@berta: Bitte Entscheidungen treffen.   ← nur, wenn ein Mensch handeln muss

[In Schwabencode ansehen](https://<SC_BASIS_URL>/p/<kurz>/a/<id>/lauf/<nummer>)

<!-- schwabencode:v1
{"lauf":17,"schritt":"plan-review","runde":1,"art":"ki","zustand":"angenommen","eingabe_hash":"sha256:…","definition_hash":"sha256:…","definition_quelle":"anwendung","modellprofil":"pruefer","modell":"beispiel-modell","gekuerzt":false,"dauer_ms":192000,"ausgeloest_von":"anna","ausgefuehrt_von":null,"entschieden_von":null,"grund":"","befunde":["a1b2c3d4e5f6a7b8"],"ausgabe":{}}
-->
```

Regeln:

- **Kopfzeile:** `### Schritt <Nr> · <Titel> · Runde <n> · <Zustand>`. Bei Unterläufen steht der Zusatz hinter dem Titel, z. B. „Audit-Ebenen: Security“.
- **Zeile „Ausgeführt von“:** bei Mensch `@name`, bei Programm „Programm“, bei Überspringen „übersprungen von @name: <Grund>“.
- **Lesbarer Teil:** Jede Schrittdefinition hat eine Darstellungsfunktion `kommentar.lesbar(schritt, ausgabe) -> str` im Kern. Sie erzeugt aus der Ausgabe Markdown: Zusammenfassung in höchstens drei Sätzen, dann Befunde oder Ergebnisse als Liste. Befunde erscheinen als `- **[kritisch · belegt]** datei:zeile: Titel` mit eingerückter Folge und Vorschlag. Höchstens 6000 Zeichen, danach „… gekürzt, vollständig in Schwabencode“.
- **Erwähnung:** Wenn ein Mensch handeln muss, nennt eine Zeile alle Nutzer mit der nötigen Rolle im Projekt als `@name` (E18).
- **Maschinenblock:** ein HTML-Kommentar, der mit `<!-- schwabencode:v1` beginnt, dann genau eine Zeile JSON, dann `-->`. Das JSON ist mit sortierten Schlüsseln und ohne Leerzeichen serialisiert. Jeder Bindestrich innerhalb des JSON, auf den unmittelbar ein weiterer Bindestrich folgt, wird als JSON-Maskierung `\u002d` geschrieben (aus zwei Bindestrichen wird also `\u002d\u002d`), damit der HTML-Kommentar nicht vorzeitig endet. Beim Lesen löst der JSON-Leser die Maskierung von selbst auf.
- **Feld `ausgabe`:** die vollständige Ausgabe des Laufs. Ist das JSON des Blocks länger als 40000 Zeichen, steht stattdessen `{"ausgelassen":true}`.
- **Feld `befunde`:** die Fingerabdrücke der Befunde dieses Laufs.
- **Feld `lauf`:** `Schrittlauf.nummer` (fortlaufend je Aufgabe), nicht die Datenbank-ID.
- **Feld `stand`:** der Stand der Aufgabe nach der Wirkung dieses Laufs: siehe unten. Daraus liest die Wiederherstellung diese Felder.
- Für Kommentare der Art `hinweis` lautet der Block `<!-- schwabencode:v1 {"hinweis":"<art>","von":"<name>","grund":"…","stand":{…}} -->`. `stand` ist freiwillig.
- **Feld `stand`** hat in beiden Blockarten dieselbe Form: `{klasse, sperrliste, plan_runde, plan_grenze, pruef_runde, durchgang, basis_commit, kopf_commit, pr_nr, pause_grund}`. Jedes Ereignis, das eines dieser Felder ohne Lauf-Ende ändert (`pausieren`, `fortsetzen`, `fortsetzen_in`, `rundengrenze_entscheiden`, `befund_entscheiden`, der Job `zweig_vorbereiten`, Pausen durch den Abgleich), schreibt einen Hinweis-Kommentar mit `stand`. Der Beispielblock oben ist um `stand` gekürzt.

`kommentar.erzeugen(...)` und `kommentar.lesen(text) -> Block | None` sind rein und gegeneinander getestet: Für jede zufällig erzeugte Ausgabe gilt `lesen(erzeugen(x)) == x` (Eigenschaftstest).

## 6. Outbox

Jeder Schreibvorgang nach Forgejo (mit drei Ausnahmen, die direkt geschehen, weil ihr Ergebnis sofort gebraucht wird: das Hochladen eines Zweigs mit git, das Anlegen des Pull Requests, 10 Abschnitt 1, und das Anlegen fehlender Etiketten bei „Projekt einrichten“, Abschnitt 8) entsteht als Zeile in `Outbox` in derselben Transaktion wie der Zustandswechsel, der ihn auslöst. Ein Job `outbox_senden` verschickt sie.

- **Reihenfolge:** je Aufgabe streng nach `folge`. Die nächste Zeile einer Aufgabe wird erst gesendet, wenn die vorige `gesendet` ist. Verschiedene Aufgaben blockieren einander nicht.
- **Idempotenz:** `schluessel` hat die Form `a<aufgabe_id>:<lauf_nummer oder 0>:<aktion>:<zaehler>`, für Zeilen eines Epics `e<epic_id>:0:<aktion>:<zaehler>`. `<zaehler>` ist die laufende Zahl der Zeilen mit sonst gleichem Schlüssel, beginnend bei 1. Eine Zeile `kommentar_aendern` trägt keine Kommentar-ID in der Nutzlast: Der Versand liest `Schrittlauf.kommentar_id`, die die vorige Zeile `kommentar_anlegen` beim Senden gesetzt hat. Vor `kommentar_anlegen` und `issue_anlegen` prüft der Job nicht bei Forgejo nach, sondern verlässt sich auf den Zustand der Zeile. Für den Fall „gesendet, aber Antwort verloren“ gilt: Der Maschinenblock enthält `lauf`. Der Abgleich erkennt zwei Kommentare mit demselben `lauf` und derselben Art. Der ältere gilt, `Schrittlauf.kommentar_id` wird auf ihn gesetzt. Der jüngere bleibt unverändert stehen. Abgleich und Wiederherstellung übergehen ihn. Für `issue_anlegen` schreibt der Job die Marke `schwabencode:aufgabe` in die Beschreibung, und der Abgleich ordnet ein so gefundenes Issue der Aufgabe zu, statt ein zweites anzulegen.
- **Auslöser:** Nach jedem Commit einer Transaktion mit neuen Outbox-Zeilen wird der Job eingereiht. Zusätzlich läuft er alle 30 Sekunden.
- **Wiederholung:** Scheitert eine Zeile mit Netzfehler, Zeitlimit, Status 429 oder 5xx, bleibt sie `offen`, `versuche` + 1, `naechster_versuch_am` = jetzt + min(30 s · 2^versuche, 1 h). Eine Kopfzeile `Retry-After` hat Vorrang. Es gibt keine Höchstzahl von Versuchen: Ein Forgejo-Ausfall verliert keinen Schritt.
- **Endgültiges Scheitern:** Status 404, 409 oder 422 setzt die Zeile auf `gescheitert`, speichert den Fehler und benachrichtigt die Admins des Projekts (Ereignis `stoerung`). Die Aufgabe läuft weiter, und eine gescheiterte Zeile blockiert die folgenden Zeilen der Aufgabe **nicht**. Ausnahme: Scheitert `issue_anlegen` endgültig, wird die Aufgabe `pausiert`. Die Seite der Aufgabe zeigt „Forgejo-Spiegel unvollständig“ mit einer Schaltfläche „erneut senden“ für P+.
- **Status 400, 401, 403:** siehe Abschnitt 7 (Schutzschalter).

## 7. Ratenbegrenzung und Schutzschalter

Lehre aus drei IP-Sperren beim ersten Betreiber (E2): Die Anwendung darf nie in schneller Folge Anfragen senden, und sie darf nach Ablehnungen nicht weiterprobieren.

### Ratenbegrenzung
- Je Forgejo-Verbindung ein Token-Eimer: `anfragen_je_sekunde` (Vorgabe 2.0) mit Fassungsvermögen `stoss` (Vorgabe 5).
- Der Stand liegt in der Tabelle `Ratenstand` (`verbindung` eindeutig, `marken` Dezimal, `zuletzt_am`), damit `web` und `worker` denselben Eimer teilen. `forgejo.marke_nehmen(verbindung)` sperrt die Zeile, füllt nach verstrichener Zeit auf, nimmt eine Marke oder liefert die Wartezeit zurück. Der Aufrufer wartet und versucht es erneut.
- Jede Anfrage an Forgejo, auch die Sichtbarkeitsprüfung mit Nutzer-Token und die beiden Anfragen der Anmeldung (diese drei aus der Zeile `Ratenstand` ohne Verbindung, für die die Vorgabewerte aus 02 gelten: 2.0 je Sekunde, Stoß 5, Zeitlimit 30 Sekunden), nimmt vorher eine Marke. git-Zugriffe (07) nehmen je Aufruf drei Marken.

### Schutzschalter
- Die Tabelle `Ratenstand` trägt zusätzlich `ablehnungen_in_folge`, `gesperrt_bis`, `sperrstufe`.
- Antwortet Forgejo mit 400, 401 oder 403, oder scheitert der TLS-Aufbau, zählt das als Ablehnung. Ausgenommen ist eine 401 auf eine Anfrage mit Nutzer-Token: Sie heißt nur, dass dieses Token nicht mehr gilt (09 Abschnitt 1). Jede erfolgreiche Antwort setzt `ablehnungen_in_folge` auf 0.
- Bei der **dritten** Ablehnung in Folge wird die Verbindung gesperrt: `gesperrt_bis` = jetzt + 15 Minuten · 2^`sperrstufe` (höchstens 4 Stunden), `sperrstufe` + 1. Während der Sperre sendet die Anwendung über diese Verbindung **keine einzige Anfrage**. Outbox-Zeilen warten, der Abgleich setzt aus.
- Die Admins der Instanz bekommen eine Benachrichtigung „Forgejo-Verbindung <name> gesperrt bis <Zeit>: <letzter Fehler>“. Die Verbindungsseite zeigt die Sperre und eine Schaltfläche „Sperre aufheben“ (nur Instanz-Admin). Für die Zeile der Anmeldung (ohne Verbindung) lautet der Text „Anmeldung über Forgejo gesperrt bis <Zeit>“. Aufheben lässt sie sich nur mit `manage.py anmeldesperre_aufheben`, weil sich währenddessen niemand anmelden kann.
- Eine Stunde ohne Ablehnung setzt `sperrstufe` auf 0.

## 8. Einrichtung und „Verbindung testen“

Die Schaltfläche „Verbindung testen“ einer Forgejo-Verbindung führt nacheinander aus und zeigt je Zeile Erfolg oder Fehler:

1. `GET /version` ohne Token.
2. `GET /user` mit dem Kommentar-Schlüssel, dann mit dem Code-Schlüssel. Der gemeldete Anmeldename muss `bot_name` entsprechen.

Die Einrichtung eines Projekts (Schaltfläche „Projekt einrichten“, Rolle Admin) führt zusätzlich aus:

3. `GET /repos/{o}/{r}` mit beiden Schlüsseln. Erwartet: Kommentar-Schlüssel hat `permissions.pull`, Code-Schlüssel hat `permissions.push`.
4. Etiketten lesen und fehlende anlegen (Abschnitt 3). Das geschieht direkt und nicht über die Outbox (dritte Ausnahme neben git-Upload und Pull Request), weil die Einrichtung das Ergebnis braucht.
5. `git ls-remote` über den Code-Schlüssel (07) und Prüfung, dass `hauptzweig` existiert.
6. Datei `.schwabencode/projekt.toml` auf dem Hauptzweig lesen und prüfen (05 Abschnitt 9). Fehlt sie, wird die Einrichtung mit einem Hinweis und einer Vorlage zum Kopieren abgebrochen.
7. Bei `arbeitsort = sandbox`: SSH-Verbindung zum Sandbox-Rechner prüfen und `<laufzeit> version` ausführen (07).
8. Bei `arbeitsort = sandbox`: die Werkzeugprüfung des Abbilds aus 05 Abschnitt 9 in einem Container mit `--network none`. Das Abbild wird dafür bei Bedarf geladen.

Erst wenn alle Schritte gelingen, wird `eingerichtet_am` gesetzt. Vorher lassen sich keine Aufgaben anlegen.

## 9. Abgleich

Ein Job `abgleich(projekt)` läuft je eingerichtetem, aktivem Projekt alle `SC_ABGLEICH_TAKT_S` Sekunden (Vorgabe 60). Es gibt keine Webhooks. Begründung: Ein Abgleich ist für verlorene Webhooks ohnehin nötig, und Forgejo müsste die Anwendung erreichen können. So gibt es nur einen Mechanismus.

Ablauf mit `seit` = `Abgleichstand.zuletzt_am` minus 120 Sekunden (beim ersten Lauf: `eingerichtet_am`):

1. Geänderte Issues mit Etikett `schwabencode` seit `seit` lesen.
2. Geänderte Kommentare des Repos seit `seit` lesen.
3. Für jede aktive oder pausierte Aufgabe mit `pr_nr` und leerem `merge_commit`: PR lesen.
4. Gefundenes nach der folgenden Tabelle verarbeiten.
5. `zuletzt_am` auf den Beginn dieses Laufs setzen, `fehler_in_folge` = 0.

Ein Projekt ohne Änderungen kostet damit zwei Anfragen je Takt.

| Beobachtung | Reaktion |
|---|---|
| Etiketten eines Issues weichen bei den Etiketten aus Abschnitt 3 vom Soll ab | Outbox `etiketten_setzen` mit dem Soll (fremde Etiketten bleiben), dazu ein Hinweis-Kommentar „Die Etiketten dieses Issues führt Schwabencode. Eine Änderung von Hand wurde zurückgesetzt.“ (ohne Namen, er ist über die benutzten Endpunkte nicht ermittelbar). Höchstens ein solcher Hinweis je Issue und Stunde. |
| Issue geschlossen, Aufgabe `aktiv` | Ereignis `issue_geschlossen`: Aufgabe `pausiert`, Hinweis-Kommentar „Aufgabe pausiert, weil das Issue geschlossen wurde. Fortsetzen in Schwabencode öffnet es wieder.“ `fortsetzen` erzeugt Outbox `issue_oeffnen`. |
| Issue geöffnet, Aufgabe `abgeschlossen` oder `abgebrochen` | Notiz und Hinweis-Kommentar „Diese Aufgabe ist beendet. Für weitere Arbeit bitte eine neue Aufgabe anlegen.“ Das Issue bleibt offen. |
| Kommentar eines Menschen (Autor ist nicht `bot_name`) an einem geführten Issue | `Notiz` anlegen oder aktualisieren (`forgejo_kommentar_id`). Keine Wirkung auf die Kette. |
| Kommentar eines Laufs (`Schrittlauf.kommentar_id`) wurde von jemand anderem geändert (Text weicht vom Soll ab; Soll ist der Text in der Nutzlast der letzten gesendeten Outbox-Zeile dieses Laufs) | Outbox `kommentar_aendern` mit dem Soll. Hinweis-Kommentare werden nicht verglichen. |
| Plan-Bereich oder erste Zeile der Beschreibung weicht vom Soll ab | Outbox `issue_aendern`, der Text außerhalb der Marken bleibt erhalten |
| PR gemergt | Ereignis `pr_gemergt` mit `merge_commit_sha` |
| PR geschlossen ohne Merge | Ereignis `pr_geschlossen` |
| PR-Kopf weicht von `kopf_commit` ab und die Aufgabe steht im Schritt `pull-request` | Ereignis `pr_kopf_geaendert` |
| Issue mit Marke `schwabencode:aufgabe`, deren Aufgabe noch keine `issue_nr` hat | `issue_nr` zuordnen (siehe Abschnitt 6) |
| Issue mit Marke `schwabencode:epic`, dessen Epic noch keine `issue_nr` hat | `issue_nr` des Epics zuordnen |

**Vollabgleich:** Einmal in 24 Stunden je Projekt liest der Job für jede aktive Aufgabe alle Kommentare des Issues und legt fehlende Bot-Kommentare neu an (gelöschte Kommentare erkennt der normale Abgleich nicht).

**Fehler:** Scheitert der Abgleich, wird `letzter_fehler` gesetzt und `fehler_in_folge` + 1. Ab 5 Fehlern in Folge wird `gesperrt_bis` = jetzt + 15 Minuten gesetzt und die Admins werden benachrichtigt. Der Schutzschalter aus Abschnitt 7 gilt unabhängig davon.

## 10. Wiederherstellung aus Forgejo

`manage.py aus_forgejo_wiederherstellen --projekt <kurz> [--probe]`

Voraussetzung: Projekt und Forgejo-Verbindung sind in der (neuen) Datenbank angelegt, das Projekt hat keine Aufgaben.

Ablauf:

1. Alle Issues mit Etikett `schwabencode` lesen, je Issue alle Kommentare.
2. Issues mit der Marke `schwabencode:epic` werden Epics. Die Zugehörigkeit der Aufgaben ergibt sich aus der Checkliste. Je übrigem Issue eine Aufgabe anlegen: Kette aus der Marke, Titel, Beschreibung (Abschnitt „Ausgangslage“). Der Plan kommt aus dem Feld `plan` in der Ausgabe des letzten angenommenen Laufs `plan-freigabe` oder `f-freigabe` (Schritt 3), nicht aus dem Markdown der Beschreibung. Ist diese Ausgabe ausgelassen (Abschnitt 5), wird für das Issue keine Aufgabe angelegt. Der Bericht nennt es, und es lässt sich danach mit `aufgabe_aus_issue` neu übernehmen (E26). `klasse`, `sperrliste`, `plan_runde`, `plan_grenze`, `pruef_runde`, `durchgang`, `basis_commit`, `kopf_commit`, `pr_nr` und `pause_grund` kommen aus dem Feld `stand` des jüngsten Kommentars, der eines trägt (Lauf- oder Hinweis-Block). `angelegt_von` ist der Nutzer aus dem ältesten Block der Aufgabe, ohne einen solchen der Nutzer, der die Wiederherstellung ausführt. `merge_commit` aus einer Abfrage dieses PR, `zweig` wird aus Issue-Nummer und Titel neu gebildet, `plan_entwurf` kommt aus der Ausgabe des letzten Laufs `planentwurf` oder `plankorrektur`, `nacharbeit` wird aus den belegten Befunden des letzten Durchgangs und den gescheiterten sperrenden Prüfungen des letzten Laufs `pruefungen` neu gebildet.
3. Die Maschinenblöcke nach `lauf` sortieren und je Block einen Schrittlauf mit den Feldern des Blocks anlegen. `eingabe` bleibt leer, `eingabe_hash` wird übernommen. Befunde werden aus `ausgabe` neu erzeugt. Blöcke mit `{"ausgelassen":true}` ergeben Läufe mit dem Protokolleintrag „Ausgabe nicht wiederherstellbar“.
4. Nutzernamen werden vorhandenen Nutzern zugeordnet. Für unbekannte Namen entsteht ein inaktiver Nutzer.
5. Zustand der Aufgabe: Schritt aus dem Etikett `schritt/…`, `pausiert` aus dem Etikett (es hat Vorrang vor allem Folgenden, auch bei geschlossenem Issue), `abgeschlossen`, wenn das Issue geschlossen ist und der letzte Block zu `rueckblick` gehört, sonst bei geschlossenem Issue `abgebrochen`.
6. Freie Kommentare von Menschen werden Notizen.
7. Bericht: Zahl der Aufgaben, Läufe, nicht wiederherstellbaren Ausgaben, nicht zuordenbaren Kommentare, dazu die Nummern der nicht wiederhergestellten Issues.

Mit `--probe` wird nichts geschrieben, nur der Bericht ausgegeben. Nicht wiederherstellbar sind Eingabepakete, Rohausgaben, Werkzeugaufrufe, Chatverläufe, Deployprotokolle und die Entscheidungen von Menschen zu einzelnen Befunden (03 Abschnitt 6, E26): Solche Befunde haben danach wieder den Status aus der Ausgabe ihres Laufs und werden neu entschieden. Der Bericht nennt das ausdrücklich.

## 11. Tests

- Einheitentests des Clients gegen einen httpx-Schein-Transport: Kopfzeilen, mTLS-Parameter, Proxy, Zeitlimit, Seitenweises Lesen.
- Ratenbegrenzung: Eigenschaftstest, dass in keinem Zeitfenster von 1 Sekunde mehr als `stoss` + `anfragen_je_sekunde` Marken vergeben werden.
- Schutzschalter: Nach drei Ablehnungen wird bis `gesperrt_bis` keine Anfrage gesendet (Zähler am Schein-Transport).
- Outbox: Reihenfolge je Aufgabe, Wiederholung mit Backoff, kein Verlust bei simuliertem Ausfall über 100 Versuche.
- Ende-zu-Ende gegen das Test-Forgejo (12): Issue, Kommentare, Etiketten, Handeingriff und Rücksetzung, PR und Merge, Wiederherstellung.
