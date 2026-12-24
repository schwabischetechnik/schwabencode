# 02 Datenmodell

> Alle Tabellen liegen in PostgreSQL und werden als Django-Modelle in den genannten Apps angelegt. Feldnamen sind deutsch und klein geschrieben. Jede Tabelle hat `id` (BigAutoField), `angelegt_am` und `geaendert_am` (Zeitstempel mit Zeitzone, UTC), sofern nicht anders vermerkt.

Abkürzungen: FS = Fremdschlüssel, „geheim“ = verschlüsseltes Feld (Bytes, Fernet, siehe 01 Abschnitt 8), „Auswahl“ = Textfeld mit festen Werten.

## 1. Konten (`konten`)

### Nutzer
Eigenes Nutzermodell auf Basis von `AbstractUser`.

| Feld | Typ | Regel |
|---|---|---|
| `username` | Text | Forgejo-Anmeldename, eindeutig |
| `forgejo_id` | Ganzzahl | Nutzer-ID in Forgejo, eindeutig |
| `anzeigename` | Text | aus Forgejo `full_name`, sonst `username` |
| `email` | Text | aus Forgejo, darf leer sein |
| `ist_instanz_admin` | Wahrheitswert | Vorgabe falsch. Der erste Nutzer, der sich je anmeldet, bekommt wahr. |
| `oauth_token` | geheim | Zugriffstoken des Nutzers für die Sichtbarkeitsprüfung |
| `oauth_token_ablauf` | Zeitstempel, leer erlaubt | |

Passwörter gibt es nicht. `set_unusable_password()` bei der Anlage.

### Kanaleinstellung
Welche zusätzlichen Kanäle ein Nutzer nutzt (E18).

| Feld | Typ | Regel |
|---|---|---|
| `nutzer` | FS Nutzer | |
| `kanal` | Auswahl `email`, `telegram`, `webhook` | eindeutig zusammen mit `nutzer` |
| `ziel` | geheim | E-Mail-Adresse, Telegram-Chat-ID oder Webhook-URL |
| `aktiv` | Wahrheitswert | Vorgabe wahr |

## 2. Projekte (`projekte`)

### Verbindung
Eine Verbindung ist ein Zugang zu einem fremden System. Verbindungen gehören der Instanz und werden Projekten und Umgebungen zugewiesen.

| Feld | Typ | Regel |
|---|---|---|
| `name` | Text | eindeutig |
| `art` | Auswahl `forgejo`, `ssh`, `llm` | |
| `einstellungen` | JSON | offene Angaben je Art, siehe unten |
| `geheimnisse` | geheim | verschlüsseltes JSON je Art, siehe unten |
| `zuletzt_geprueft_am` | Zeitstempel, leer erlaubt | |
| `zuletzt_geprueft_ergebnis` | Text | Ergebnis der Schaltfläche „Verbindung testen“ |

Inhalt je Art:

| Art | `einstellungen` | `geheimnisse` |
|---|---|---|
| `forgejo` | `basis_url`, `proxy_url` (leer erlaubt), `anfragen_je_sekunde` (Vorgabe 2.0), `stoss` (Vorgabe 5), `zeitlimit_s` (Vorgabe 30), `bot_name` | `kommentar_token`, `code_token`, `client_zertifikat_pem` (leer erlaubt), `client_schluessel_pem` (leer erlaubt), `ca_pem` (leer erlaubt) |
| `ssh` | `host`, `port` (Vorgabe 22), `benutzer`, `hostschluessel` (eine Zeile im Format von `known_hosts`, Pflicht) | `privater_schluessel` (OpenSSH-Format, ohne Passphrase) |
| `llm` | `basis_url` (endet auf `/v1`), `zeitlimit_s` (Vorgabe 600), `gleichzeitig` (Vorgabe 1), `schema_modus` (Auswahl `json_schema`, `json_object`, `keiner`; Vorgabe `json_schema`) | `api_schluessel` (leer erlaubt) |

Die zwei Tokens einer Forgejo-Verbindung setzen E21 um. Eine Forgejo-Verbindung gilt für eine Forgejo-Instanz und ein Bot-Konto und kann mehreren Projekten dienen. Wer je Projekt eigene Schlüssel will, legt je Projekt eine Verbindung an.

### Modellprofil
Bildet einen symbolischen Profilnamen auf Anbieter und Modell ab (E11). Schrittdefinitionen nennen nur den Profilnamen.

| Feld | Typ | Regel |
|---|---|---|
| `name` | Auswahl `klein`, `pruefer`, `schreiber`, `chat` | eindeutig zusammen mit `projekt` |
| `projekt` | FS Projekt, leer erlaubt | leer = Vorgabe der Instanz |
| `verbindung` | FS Verbindung (Art `llm`), leer erlaubt | leer = Schein-KI |
| `modell` | Text | Modellname beim Anbieter |
| `kontextfenster` | Ganzzahl | in Token, Vorgabe 32000 |
| `eingabe_budget` | Ganzzahl | Obergrenze für das Eingabepaket in Token, Vorgabe 16000 |
| `ausgabe_budget` | Ganzzahl | Vorgabe 4000 |
| `zeichen_je_token` | Dezimal | Schätzwert für die Budgetrechnung, Vorgabe 3.0 |

Bei der ersten Migration werden die vier Instanz-Profile mit `verbindung` leer angelegt. Die Auflösung für einen Lauf: erst das Profil des Projekts, sonst das der Instanz.

### Projekt

| Feld | Typ | Regel |
|---|---|---|
| `name` | Text | eindeutig |
| `kurz` | Text, `[a-z0-9-]{2,30}` | eindeutig, steht in Adressen |
| `forgejo` | FS Verbindung (Art `forgejo`) | |
| `repo_besitzer`, `repo_name` | Text | eindeutig zusammen mit `forgejo` |
| `hauptzweig` | Text | Vorgabe `main` |
| `arbeitsort` | Auswahl `sandbox`, `dev_ssh` | Vorgabe `sandbox` (E3) |
| `sandbox` | FS Verbindung (Art `ssh`), leer erlaubt | Pflicht, wenn `arbeitsort = sandbox` |
| `sandbox_laufzeit` | Auswahl `podman`, `docker` | Vorgabe `podman` |
| `chat_darf_lesen` | Wahrheitswert | Vorgabe wahr (E17) |
| `integration_automatisch` | Wahrheitswert | Vorgabe falsch |
| `vier_augen` | Wahrheitswert | Vorgabe falsch. Wahr: Wer einen Plan von Hand entworfen oder korrigiert hat, darf ihn nicht selbst freigeben. |
| `aktiv` | Wahrheitswert | Vorgabe wahr |
| `eingerichtet_am` | Zeitstempel, leer erlaubt | gesetzt, wenn die Einrichtung (Etiketten anlegen, Zugriff prüfen) erfolgreich war |

### Umgebung

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt | |
| `art` | Auswahl `dev`, `int`, `live` | eindeutig zusammen mit `projekt` |
| `ssh` | FS Verbindung (Art `ssh`) | |
| `arbeitsverzeichnis` | Text | absoluter Pfad auf dem Ziel. Bei `dev`: Basis für Arbeitsverzeichnisse je Aufgabe. Bei `int`/`live`: Verzeichnis, in dem das Deploy-Skript startet. |
| `erlaubte_befehle` | JSON-Liste | Namen der Befehle aus `projekt.toml`, die hier laufen dürfen. Nur bei `dev` von Bedeutung. Leere Liste (Vorgabe) heißt dort: alle Befehle aus `projekt.toml`. Eine gefüllte Liste schränkt darauf ein und muss `test` und `lint` enthalten. `einrichten` führt immer nur das Programm aus, nie die KI. In der Sandbox sind immer alle Befehle aus `projekt.toml` erlaubt. |
| `stand_commit` | Text, leer erlaubt | zuletzt erfolgreich eingespielter Commit |
| `stand_am` | Zeitstempel, leer erlaubt | |
| `smoke_gescheitert` | Wahrheitswert | Vorgabe falsch. Wahr, wenn der letzte Smoke-Test nach erfolgreichem Deploy scheiterte (10 Abschnitt 4). |

### Rolle

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt | |
| `nutzer` | FS Nutzer | eindeutig zusammen mit `projekt` |
| `rolle` | Auswahl `admin`, `leitung`, `entwickler`, `leser` | |

Die Rechtematrix steht in 09.

## 3. Aufgaben (`aufgaben`)

### Epic

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt | |
| `titel` | Text | |
| `issue_nr` | Ganzzahl, leer erlaubt | Nummer des Epic-Issues in Forgejo |

### Aufgabe

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt | |
| `epic` | FS Epic, leer erlaubt | |
| `kette` | Auswahl `haupt`, `fehler` | |
| `titel` | Text | |
| `beschreibung` | Text | Ausgangstext der Aufgabe |
| `issue_nr` | Ganzzahl, leer erlaubt | eindeutig zusammen mit `projekt`, sobald gesetzt |
| `zustand` | Auswahl `aktiv`, `pausiert`, `abgeschlossen`, `abgebrochen` | Vorgabe `aktiv` |
| `pause_grund` | Auswahl leer, `nutzer`, `issue_geschlossen`, `pr_geschlossen`, `merge_ohne_pruefung`, `issue_anlegen_gescheitert` | gesetzt beim Pausieren, geleert beim Fortsetzen (03 Abschnitt 8) |
| `schritt` | Text | Kennung des aktuellen Schritts (03) |
| `klasse` | Auswahl `unbestimmt`, `trivial`, `normal`, `gross` | Vorgabe `unbestimmt`, gesetzt durch Schritt `triage` |
| `sperrliste` | JSON-Liste | berührte Sperrlisten-Kategorien (08 Abschnitt 9) |
| `plan` | JSON, leer erlaubt | der zuletzt freigegebene Plan (Schema in 05 Abschnitt 8) |
| `plan_entwurf` | JSON, leer erlaubt | der aktuelle, noch nicht freigegebene Plan |
| `plan_runde` | Ganzzahl | Zähler der Review-Runden, Vorgabe 0. Zählt fortlaufend und wird nie zurückgesetzt. |
| `plan_grenze` | Ganzzahl | Vorgabe 3. Runde, nach der die Plankorrektur ohne weiteren Review zur Freigabe führt. Wird bei Zurückweisung der Freigabe auf `plan_runde` + 2 gesetzt (03 Abschnitt 5). |
| `pruef_runde` | Ganzzahl | Zähler der Rücksprünge von Prüfung nach Umsetzung, Vorgabe 0. Zählt nur für die Rundengrenze. |
| `durchgang` | Ganzzahl | Vorgabe 0. Steigt um 1 bei **jedem** Eintritt in `umsetzung` und bei jeder Rückkehr nach `pruefungen` (03 Abschnitt 5). Kennzeichnet, welche Läufe und Befunde der Schritte 8 bis 12 zusammengehören. |
| `nacharbeit` | JSON-Liste | Nacharbeit-Planschritte des aktuellen Durchgangs (03 Abschnitt 3) |
| `hand_paket` | JSON, leer erlaubt | vorbereitetes Eingabepaket für das Handformular des aktuellen Schritts (06 Abschnitt 6) |
| `zweig` | Text | Arbeitszweig, `schwabencode/<issue_nr>-<kurztitel>` |
| `basis_commit` | Text | Commit des Hauptzweigs, von dem der Zweig abgeht |
| `kopf_commit` | Text | letzter Commit des Arbeitszweigs |
| `pr_nr` | Ganzzahl, leer erlaubt | |
| `merge_commit` | Text | Commit auf dem Hauptzweig nach dem Merge |
| `angelegt_von` | FS Nutzer | |
| `version` | Ganzzahl | Zähler für optimistisches Sperren, bei jedem Wechsel +1 |

`kurztitel` entsteht aus `titel`: Kleinbuchstaben, Umlaute umschrieben (ä→ae, ö→oe, ü→ue, ß→ss), alles außer `[a-z0-9]` wird `-`, mehrfache `-` zusammengezogen, höchstens 40 Zeichen.

### Schrittlauf
Ein Schrittlauf ist **ein Versuch**, einen Schritt auszuführen. Ein Schritt kann viele Läufe haben.

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `schritt` | Text | Kennung, bei Audit mit Ebene: `audit:logik` |
| `prioritaet` | Ganzzahl | Vorgabe 5, bei `chat:nachricht` 1 (06 Abschnitt 1) |
| `runde` | Ganzzahl | beim Anlegen: `plan_runde` für die Schritte 3 bis 7, `durchgang` für die Schritte 8 bis 12, sonst 0 |
| `nummer` | Ganzzahl | fortlaufend je Aufgabe, eindeutig zusammen mit `aufgabe` |
| `art` | Auswahl `ki`, `mensch`, `programm`, `uebersprungen` | |
| `zustand` | Auswahl `wartend`, `laeuft`, `ergebnis`, `angenommen`, `zurueckgewiesen`, `fehlgeschlagen`, `abgebrochen` | |
| `ausgeloest_von` | FS Nutzer, leer erlaubt | leer = vom Programm ausgelöst |
| `ausgefuehrt_von` | FS Nutzer, leer erlaubt | gesetzt bei `art = mensch` |
| `entschieden_von` | FS Nutzer, leer erlaubt | wer angenommen oder zurückgewiesen hat |
| `grund` | Text | Pflicht bei `uebersprungen` und bei `zurueckgewiesen` |
| `definition_hash` | Text | Hash der benutzten Schrittdefinition (05) |
| `definition_quelle` | Auswahl `anwendung`, `projekt` | |
| `modellprofil` | Text | Profilname |
| `modell` | Text | tatsächlicher Modellname, `schein` bei der Schein-KI, leer bei Mensch und Programm |
| `eingabe` | JSON | das vollständige Eingabepaket (05 Abschnitt 4) |
| `eingabe_hash` | Text | SHA-256 über die kanonische JSON-Form von `eingabe` |
| `gekuerzt` | Wahrheitswert | wahr, wenn das Paket gekürzt wurde |
| `ausgabe` | JSON, leer erlaubt | das schemagültige Ergebnis |
| `rohausgaben` | JSON-Liste | alle rohen Modellantworten, auch ungültige |
| `protokoll` | JSON-Liste | Ereignisse `{zeit, stufe, text}` |
| `fehler` | Text | Fehlertext bei `fehlgeschlagen` |
| `begonnen_am`, `beendet_am` | Zeitstempel, leer erlaubt | |
| `dauer_ms` | Ganzzahl, leer erlaubt | |
| `token_eingabe`, `token_ausgabe` | Ganzzahl, leer erlaubt | laut Anbieter, sonst Schätzung |
| `kommentar_id` | Ganzzahl, leer erlaubt | ID des zugehörigen Forgejo-Kommentars |

Index auf (`aufgabe`, `schritt`, `runde`). Höchstens ein Lauf je Aufgabe darf im Zustand `wartend` oder `laeuft` sein, mit zwei Ausnahmen: die Audit-Läufe eines Durchgangs und die beiden Arme von `diff-review`. Das sichert eine Prüfung in der Übergangsfunktion, keine Datenbankregel.

### Befund

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `lauf` | FS Schrittlauf | der Lauf, der ihn zuerst gemeldet hat |
| `weitere_laeufe` | Viele-zu-viele Schrittlauf | Läufe, die denselben Fingerabdruck gemeldet haben |
| `fingerabdruck` | Text | 05 Abschnitt 6. Eindeutig zusammen mit `aufgabe` und `runde`. |
| `runde` | Ganzzahl | wie beim Lauf: `plan_runde` für Plan-Befunde, `durchgang` für Code-Befunde |
| `quelle` | Text | Schrittkennung, z. B. `plan-review`, `audit:security`, `diff-review` |
| `art` | Text | Fehlerart aus dem festen Katalog (05 Abschnitt 6) |
| `schwere` | Auswahl `kritisch`, `warnung` | |
| `datei` | Text, leer erlaubt | Pfad relativ zur Repo-Wurzel, bei Plan-Befunden der Planabschnitt |
| `zeile` | Ganzzahl, leer erlaubt | |
| `titel` | Text | höchstens 120 Zeichen |
| `stelle` | Text | wörtlich zitierter Code oder Plantext |
| `folge` | Text | was bricht, bei welcher Eingabe |
| `vorschlag` | Text | die konkrete Änderung |
| `beleg` | JSON, leer erlaubt | Belegprüfung und ihr Ergebnis (05 Abschnitt 7) |
| `status` | Auswahl `vermutet`, `belegt`, `widerlegt`, `gewollt`, `unentschieden`, `behoben`, `angenommen` | Vorgabe `vermutet` |
| `status_grund` | Text | Pflicht bei `gewollt` und `angenommen` |
| `entschieden_von` | FS Nutzer, leer erlaubt | |

### Werkzeugaufruf
Jeder Werkzeugaufruf der Arbeitsschleife (06).

| Feld | Typ | Regel |
|---|---|---|
| `lauf` | FS Schrittlauf | |
| `nummer` | Ganzzahl | fortlaufend je Lauf |
| `werkzeug` | Auswahl `lesen`, `suchen`, `aendern`, `ausfuehren`, `fertig`, `antworten` | |
| `argumente` | JSON | |
| `ergebnis` | Text | gekürzt auf 20000 Zeichen |
| `erfolg` | Wahrheitswert | |
| `dauer_ms` | Ganzzahl | |

### Chatnachricht
Verlauf des Planungs-Chats (Schritt `chat`).

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `rolle` | Auswahl `nutzer`, `ki`, `werkzeug` | |
| `nutzer` | FS Nutzer, leer erlaubt | |
| `text` | Text | |
| `lauf` | FS Schrittlauf, leer erlaubt | der Lauf, der die KI-Antwort erzeugt hat |

### Notiz
Freie Kommentare von Menschen aus Forgejo (E16) und Hinweise der Anwendung.

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `quelle` | Auswahl `forgejo`, `anwendung` | |
| `autor_name` | Text | |
| `text` | Text | |
| `forgejo_kommentar_id` | Ganzzahl, leer erlaubt | eindeutig, sobald gesetzt |

### Deployprotokoll

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `lauf` | FS Schrittlauf | |
| `umgebung` | FS Umgebung | |
| `commit` | Text | |
| `skript` | Auswahl `deploy`, `smoke` | |
| `skript_hash` | Text | SHA-256 des ausgeführten Skripts |
| `exit_code` | Ganzzahl, leer erlaubt | |
| `ausgabe` | Text | geschwärzt, gekürzt auf 200000 Zeichen (Anfang und Ende je zur Hälfte) |
| `begonnen_am`, `beendet_am` | Zeitstempel | |
| `ausgeloest_von` | FS Nutzer, leer erlaubt | |

## 4. Forgejo (`forgejo`)

### Outbox
Jeder Schreibvorgang nach Forgejo ist eine Zeile, bis auf die drei Ausnahmen in 04 Abschnitt 6.

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt | |
| `aufgabe` | FS Aufgabe, leer erlaubt | |
| `epic` | FS Epic, leer erlaubt | gesetzt für Schreibvorgänge am Epic-Issue. Genau eines von `aufgabe` und `epic` ist gesetzt. |
| `aktion` | Auswahl `issue_anlegen`, `issue_aendern`, `kommentar_anlegen`, `kommentar_aendern`, `etiketten_setzen`, `issue_schliessen`, `issue_oeffnen` | |
| `nutzlast` | JSON | |
| `schluessel` | Text | Idempotenzschlüssel, eindeutig |
| `folge` | Ganzzahl | Reihenfolge je Aufgabe beziehungsweise je Epic, fortlaufend. |
| `zustand` | Auswahl `offen`, `gesendet`, `gescheitert` | Vorgabe `offen` |
| `versuche` | Ganzzahl | Vorgabe 0 |
| `naechster_versuch_am` | Zeitstempel | |
| `letzter_fehler` | Text | |
| `antwort` | JSON, leer erlaubt | relevante Teile der Forgejo-Antwort (IDs) |
| `lauf` | FS Schrittlauf, leer erlaubt | |

### Abgleichstand

| Feld | Typ | Regel |
|---|---|---|
| `projekt` | FS Projekt, eindeutig | |
| `zuletzt_am` | Zeitstempel, leer erlaubt | Beginn des letzten erfolgreichen Abgleichs |
| `letzter_fehler` | Text | |
| `fehler_in_folge` | Ganzzahl | Vorgabe 0 |
| `gesperrt_bis` | Zeitstempel, leer erlaubt | Abklingzeit nach wiederholten Fehlern (04 Abschnitt 9) |

### Ratenstand
Gemeinsamer Stand von Ratenbegrenzung und Schutzschalter je Forgejo-Verbindung (04 Abschnitt 7). `verbindung` darf leer sein: Die eine Zeile ohne Verbindung gehört der Anmeldung (04 Abschnitt 1).

| Feld | Typ | Regel |
|---|---|---|
| `verbindung` | FS Verbindung, leer erlaubt, eindeutig | Die Eindeutigkeit gilt auch für den leeren Wert (in Django `UniqueConstraint(..., nulls_distinct=False)`), damit es genau eine Zeile für die Anmeldung gibt. Eine Migration legt sie an. |
| `marken` | Dezimal | aktueller Füllstand des Eimers |
| `zuletzt_am` | Zeitstempel | Zeitpunkt der letzten Auffüllung |
| `ablehnungen_in_folge` | Ganzzahl | Vorgabe 0 |
| `sperrstufe` | Ganzzahl | Vorgabe 0 |
| `gesperrt_bis` | Zeitstempel, leer erlaubt | |
| `letzte_ablehnung_am` | Zeitstempel, leer erlaubt | |

## 5. Übersicht (`uebersicht`)

### Benachrichtigung
Zugleich die Eingangsliste „wartet auf mich“.

| Feld | Typ | Regel |
|---|---|---|
| `nutzer` | FS Nutzer | |
| `projekt` | FS Projekt, leer erlaubt | leer bei Störungen der Instanz |
| `aufgabe` | FS Aufgabe, leer erlaubt | leer bei Ereignis `stoerung` |
| `ereignis` | Auswahl `stoerung`, `handarbeit_offen`, `annahme_offen`, `freigabe_offen`, `entscheidung_offen`, `lauf_fehlgeschlagen`, `merge_offen`, `deploy_bereit`, `live_bereit`, `abgeschlossen` | |
| `schritt` | Text | leer bei `stoerung` |
| `text` | Text | |
| `erledigt_am` | Zeitstempel, leer erlaubt | gesetzt, sobald der Schritt weitergeht. Bei `stoerung` (Verbindung gesperrt, Outbox-Zeile gescheitert, Abgleich gesperrt, `projekt.toml` oder Überschreibung fehlerhaft) setzt es der Empfänger mit „gelesen“. |
| `gesendet` | JSON | je Kanal Zeitstempel oder Fehlertext |

Eindeutig: (`nutzer`, `aufgabe`, `schritt`, `ereignis`) mit `erledigt_am` leer.

### Herzschlag
Eine Zeile, die der Worker alle 30 Sekunden aktualisiert (`zuletzt_am`). Grundlage für `/gesund`.

### Definitionsvorschlag
Vorschlag einer neuen Version einer Schrittdefinition aus dem Rückblick (13 Abschnitt 6).

| Feld | Typ | Regel |
|---|---|---|
| `aufgabe` | FS Aufgabe | |
| `schritt` | Text | Kennung der betroffenen Definition |
| `begruendung` | Text | |
| `aenderung` | Text | vorgeschlagener neuer Prompt-Text oder geänderte Einstellung, als Diff |
| `status` | Auswahl `offen`, `uebernommen`, `verworfen` | |
| `entschieden_von` | FS Nutzer, leer erlaubt | |

## 6. Regeln über alle Tabellen

- **Löschen:** Aufgaben, Läufe, Befunde, Outbox-Zeilen und Deployprotokolle werden nie gelöscht. FS auf Nutzer stehen auf `PROTECT`, Nutzer werden nur deaktiviert.
- **Schreiben nur über Dienstfunktionen:** Jede App hat ein Modul `dienste.py`. Nur dort werden Zustände geändert, immer in `transaction.atomic()` und mit `select_for_update()` auf der Aufgabe. Ansichten und Jobs rufen diese Funktionen auf.
- **Optimistisches Sperren:** Formulare tragen `Aufgabe.version` mit. Stimmt sie beim Absenden nicht mehr, wird nichts geändert und die Seite zeigt „Der Stand hat sich geändert, bitte neu laden“.
- **Admin-Oberfläche von Django:** aktiv unter `/verwaltung/`, nur für `ist_instanz_admin`. Alle Tabellen sind dort **nur lesbar** eingetragen, außer Nutzer (Feld `is_active`, `ist_instanz_admin`).
