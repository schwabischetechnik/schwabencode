# 09 Oberfläche, Rechte und Benachrichtigungen

> Umsetzung: Ansichten und Vorlagen der Django-Apps, `schwabencode_kern/rollen.py`, `schwabencode_kern/kanaele.py`. Grundlage: E4 (Anmeldung über Forgejo, Rollen in der Anwendung), E10 (Handformular), E18 (Benachrichtigung). Sprache der Oberfläche: Deutsch, alle Texte über `gettext`, Quellsprache Deutsch.

## 1. Anmeldung

- Einziger Weg: OAuth2 über die Forgejo-Instanz aus `SC_OAUTH_FORGEJO_URL` (eigener Ablauf der App `konten`, 04 Abschnitt 1 „Anmeldung“; die Anfragen des Servers gehen über `forgejo.client_bauen_anmeldung()`). Angeforderter Umfang: Lesen des eigenen Nutzers und Lesen von Repositories.
- Beim ersten Anmelden entsteht der Nutzer aus den Forgejo-Daten (`username`, `forgejo_id`, `anzeigename`, `email`). Der allererste Nutzer der Instanz wird Instanz-Admin.
- Das OAuth-Token wird verschlüsselt gespeichert und für die Sichtbarkeitsprüfung benutzt. Ist es abgelaufen oder lehnt Forgejo es ab, wird der Nutzer abgemeldet und meldet sich neu an. Eine Erneuerung im Hintergrund gibt es nicht, ein Refresh-Token wird nicht gespeichert.
- Abmelden (`/abmelden/`, nur als abgesendetes Formular) beendet nur die Sitzung der Anwendung.
- Lokale Konten, Passwörter und Registrierung gibt es nicht.

## 2. Sichtbarkeit von Projekten (E4)

Ein Nutzer sieht ein Projekt nur, wenn **beides** gilt:
1. Er hat eine Rolle im Projekt, oder er ist Instanz-Admin.
2. Er hat im Forgejo-Repo mindestens Leserecht: `GET /repos/{o}/{r}` mit seinem OAuth-Token liefert 200 und `permissions.pull = true`.

Das Ergebnis von 2 wird je Nutzer und Projekt im Django-Cache (Datenbank-Cache-Tabelle, angelegt mit `manage.py createcachetable` beim Start von `web`) unter zwei Schlüsseln gehalten: `sicht:<nutzer>:<projekt>` für 10 Minuten und `sicht-zuletzt:<nutzer>:<projekt>` für 24 Stunden. Bei einem Fehler der Abfrage (Netz, 5xx, gesperrte Anmeldung nach 04 Abschnitt 7) gilt der zweite Eintrag als letztes bekanntes Ergebnis, danach ist das Projekt für den Nutzer unsichtbar.

**Ersatzregel (E27):** Liegt das Projekt auf einer anderen Forgejo-Instanz als der Anmelde-Instanz (Vergleich von `basis_url` mit `SC_OAUTH_FORGEJO_URL`), entfällt Bedingung 2. Die Projektseite der Einrichtung zeigt dann den Hinweis „Sichtbarkeit wird nur über Rollen gesteuert“.

Instanz-Admins sehen in der Verwaltung alle Projekte, auch ohne Leserecht im Repo, aber dann ohne Inhalte aus dem Repo (kein Diff, keine Dateien).

## 3. Rollen und Rechtematrix

Rollen je Projekt: `leser` (L), `entwickler` (E), `leitung` (P), `admin` (A). Jede Rolle schließt die Rechte der Rollen links von ihr ein. Instanz-Admins haben in jedem Projekt die Rolle `admin`.

`rollen.darf(rolle, aktion, kontext) -> bool` ist die einzige Stelle, die entscheidet. Ansichten, Dienstfunktionen und Vorlagen fragen sie. Die Dienstfunktionen prüfen immer selbst noch einmal, eine Prüfung nur in der Ansicht genügt nicht.

| Aktion | L | E | P | A |
|---|---|---|---|---|
| Projekt, Aufgaben, Läufe, Befunde, Protokolle ansehen | ✓ | ✓ | ✓ | ✓ |
| Aufgabe anlegen, Aufgabe aus Issue, Fehler melden | | ✓ | ✓ | ✓ |
| Chat führen (`chat_nachricht`), Entwurf erzeugen (`chat_entwurf`), Entwurf annehmen oder zurückweisen | | ✓ | ✓ | ✓ |
| Lauf starten, neu starten, Modellprofil wählen | | ✓ | ✓ | ✓ |
| Rundengrenze entscheiden (`rundengrenze_entscheiden`): noch eine Runde, Nacharbeit von Hand | | ✓ | ✓ | ✓ |
| Rundengrenze entscheiden: Aufgabe abbrechen | | | ✓ | ✓ |
| Folgeaufgabe aus gescheitertem Deploy anlegen (`folgeaufgabe_anlegen`): Integration | | ✓ | ✓ | ✓ |
| Folgeaufgabe aus gescheitertem Deploy anlegen: Live | | | ✓ | ✓ |
| Nach Merge ohne Prüfung oder geschlossenem PR fortsetzen (`fortsetzen_in`) | | | ✓ | ✓ |
| Handergebnis abgeben (außer Entscheidungen und Freigaben) | | ✓ | ✓ | ✓ |
| Triage und Ursache annehmen oder zurückweisen | | ✓ | ✓ | ✓ |
| Befund entscheiden (beheben, gewollt, annehmen) | | ✓ | ✓ | ✓ |
| Erkundung, Rückblick, Chat überspringen | | ✓ | ✓ | ✓ |
| Aufgabe pausieren, fortsetzen | | ✓ | ✓ | ✓ |
| Deploy auf die Integration auslösen | | ✓ | ✓ | ✓ |
| Offene Entscheidungen beantworten | | | ✓ | ✓ |
| Plan freigeben oder zurückweisen, Fixplan freigeben oder zurückweisen | | | ✓ | ✓ |
| Plan-Review, Audit-Ebene, Diff-Review überspringen (nicht bei berührter Sperrliste) | | | ✓ | ✓ |
| Deploy-Schritte überspringen | | | ✓ | ✓ |
| **Deploy auf Live auslösen** | | | ✓ | ✓ |
| Vorprüfung V10 beim Deploy übersteuern (`uebersteuern_grund`, 10 Abschnitt 3) | | | ✓ | ✓ |
| Aufgabe abbrechen | | | ✓ | ✓ |
| Gescheiterte Outbox-Zeile erneut senden | | | ✓ | ✓ |
| Definitionsvorschlag übernehmen oder verwerfen | | | ✓ | ✓ |
| Projekt einrichten und ändern, Umgebungen, Rollen vergeben | | | | ✓ |
| Verbindungen und Modellprofile der Instanz, Nutzer, Sperre aufheben | | | | nur Instanz-Admin |

Zusätzliche Bedingungen im `kontext`:
- **Umgebung:** Deploy auf `int` braucht E+, auf `live` P+. `dev` wird nur vom Programm benutzt.
- **Vier Augen** (`Projekt.vier_augen`): siehe 05 Abschnitt 10.7.
- **Eine KI ist kein Nutzer.** Läufe der Art `ki` und `programm` tragen in `ausgeloest_von` den Menschen, der sie gestartet hat, oder nichts. Kein Lauf kann ein Ereignis auslösen, das eine Rolle verlangt. Insbesondere entsteht `deploy_ausloesen` für `live` nur aus einer Formularabsendung eines angemeldeten Menschen mit Rolle P+ (Regel R2 in 03).

## 4. Seiten

Adressen stehen in Klammern. `<kurz>` ist `Projekt.kurz`. Jede Seite prüft Anmeldung, Sichtbarkeit und Recht. Fehlendes Recht ergibt 403 mit einer Seite, die die nötige Rolle nennt. Unsichtbare Projekte ergeben 404.

### Allgemein
| Seite | Inhalt |
|---|---|
| Start (`/`) | Eingangsliste „Wartet auf mich“ (Abschnitt 6), darunter die sichtbaren Projekte mit Zahl der aktiven Aufgaben und offenen Freigaben |
| Anmeldung (`/anmelden/`) | eine Schaltfläche „Mit Forgejo anmelden“ |
| Mein Konto (`/konto/`) | Anzeigename, eigene Rollen, Kanaleinstellungen (Abschnitt 7) mit „Testnachricht senden“ |
| Gesundheit (`/gesund`) | 01 Abschnitt 9, ohne Anmeldung |

### Projekt
| Seite | Inhalt |
|---|---|
| Übersicht (`/p/<kurz>/`) | **Tafel nach Schritt:** Spalten in dieser Reihenfolge: Planung (Schritte 0–3 und F1–F4), Plan-Prüfung (4–6), Freigabe (7, F5), Umsetzung (8), Prüfung (9–12), Pull Request (13), Auslieferung (14–15), Rückblick (16). Je Aufgabe eine Karte: Titel, Issue-Nummer als Verweis nach Forgejo, aktueller Schritt, Klasse, Zeichen für „läuft“, „wartet auf Mensch“, „fehlgeschlagen“, „pausiert“. Darüber: Stand je Umgebung (Commit, Zeit, zugehörige Aufgabe), laufende und wartende KI-Läufe mit Position in der Warteschlange, Zahl offener Freigaben. Schaltflächen „Neue Aufgabe“, „Aufgabe aus Issue“, „Fehler melden“. Die Tafel lädt sich über htmx alle 15 Sekunden neu. |
| Abgeschlossene (`/p/<kurz>/archiv/`) | Liste abgeschlossener und abgebrochener Aufgaben mit Suche im Titel |
| Kennzahlen (`/p/<kurz>/kennzahlen/`) | Abschnitt 8 |
| Definitionsvorschläge (`/p/<kurz>/vorschlaege/`) | P+: Vorschläge dieses Projekts übernehmen oder verwerfen (13 Abschnitt 6) |
| Einrichtung (`/p/<kurz>/einrichtung/`) | nur A: Stammdaten, Verbindungen zuweisen, Arbeitsort, Umgebungen, Rollen, Modellprofile des Projekts, „Projekt einrichten“ mit Ergebnisliste (04 Abschnitt 8), Anzeige der gelesenen `projekt.toml` und der überschriebenen Schrittdefinitionen |

### Aufgabe
| Seite | Inhalt |
|---|---|
| Aufgabe (`/p/<kurz>/a/<id>/`) | Kopf: Titel, Zustand, Klasse, Sperrliste, Verweise auf Issue, Zweig und PR. **Schrittleiste** über alle Schritte der Kette mit Zustand je Schritt (offen, läuft, Ergebnis, angenommen, zurückgewiesen, übersprungen, fehlgeschlagen). Darunter der aktuelle Schritt groß: was gerade geschieht oder auf wen gewartet wird, mit den für die Rolle erlaubten Schaltflächen (starten, neu starten mit Auswahl Art und Modellprofil, von Hand, überspringen, pausieren, abbrechen). Darunter der Verlauf aller Läufe, neueste oben, je Lauf aufklappbar. Reiter: Plan, Befunde, Notizen, Deployprotokolle. Lädt den Kopf und den aktuellen Schritt über htmx alle 5 Sekunden neu, solange ein Lauf `wartend` oder `laeuft` ist. |
| Lauf (`/p/<kurz>/a/<id>/lauf/<nummer>/`) | Art, Zustand, wer, Dauer, Modell, Hashes. Reiter: Ergebnis (lesbar), Eingabepaket (genau wie es an die KI ging, mit Kennzeichnung gekürzter Quellen), Rohausgaben, Werkzeugaufrufe, Protokoll. Verweis auf den Forgejo-Kommentar. |
| Handformular (`…/schritt/<kennung>/hand/`) | oben das Eingabepaket (dasselbe, das die KI bekäme), darunter das aus dem Ausgabeschema erzeugte Formular (E10). Die Prüfung beim Absenden ist dieselbe wie für KI-Ausgaben: Schema, dann Programmregeln. Fehler stehen am Feld. |
| Annahme (`…/lauf/<nummer>/annahme/`) | Ergebnis lesbar, Schaltflächen „annehmen“ und „zurückweisen“ (Grund Pflicht). Bei `triage`, `chat-entwurf` und `f-ursache` (dort nur `gewaehlt` und `absicht`) sind die Felder vor der Annahme änderbar. |
| Entscheidungen (`…/schritt/entscheidungen/`) | je Entscheidung ein Block in fester Form: **Was** (die Frage), **Warum** (warum sie offen ist), **Empfehlung** (hervorgehoben, mit Begründung), **Auswahl** (die Optionen je mit Folge, dazu „eigene Antwort“ mit Textfeld) |
| Freigabe (`…/schritt/plan-freigabe/` und `…/schritt/f-freigabe/`) | 05 Abschnitt 10.7 und 10.F5. Dieselbe feste Form: Was wird freigegeben, warum ist es jetzt so weit (Runde, Befundlage), Empfehlung des Programms („keine belegten Befunde offen“ oder „Rundengrenze erreicht, 2 belegte Befunde offen“), Auswahl. |
| Befunde (`…/befunde/`) | Tabelle aller Befunde mit Filter nach Runde, Quelle, Status, Schwere. Je Befund: Stelle, Folge, Vorschlag, Beleg, Linsen. Für E+ bei offenen Fällen die Auswahl aus 03 Abschnitt 6. |
| Chat (`…/chat/`) | Verlauf, Eingabefeld, Statuszeile „sieht nach: …“, Schaltflächen „Entwurf erzeugen“ und „Ohne Chat fortfahren“ (überspringen). SSE nach 06 Abschnitt 5. |
| Deploy (`…/schritt/deploy-integration/`, `…/schritt/deploy-live/`) | Vorprüfungen als Liste mit Ergebnis, Commit, Umgebung, Schaltfläche „Auslösen“. Bei Live muss der Nutzer zusätzlich `Projekt.kurz` eintippen. Darunter die bisherigen Protokolle dieser Umgebung. |

### Neue Aufgabe
| Formular | Felder |
|---|---|
| Neue Aufgabe (`/p/<kurz>/neu/`) | Titel, erste Nachricht an den Chat. Legt die Aufgabe an und öffnet den Chat. |
| Aufgabe aus Issue (`/p/<kurz>/aus-issue/`) | Issue-Nummer. Die Anwendung liest Titel und Text, zeigt sie zur Bestätigung und setzt dann das Etikett `schwabencode`. |
| Fehler melden (`/p/<kurz>/fehler/`) | Titel, „erwartet“, „beobachtet“, „Schritte zum Nachstellen“, „Protokollauszug“ (optional, wird beim Speichern geschwärzt), „betroffene Umgebung“ |

### Verwaltung der Instanz (nur Instanz-Admin)
| Seite | Inhalt |
|---|---|
| Verbindungen (`/instanz/verbindungen/`) | Liste, Anlegen und Ändern je Art. Geheimnisse werden nie angezeigt, nur „gesetzt“ oder „leer“, und lassen sich nur neu setzen. „Verbindung testen“, bei SSH „Hostschlüssel abrufen“, bei Forgejo Anzeige und Aufhebung der Sperre. |
| Modellprofile (`/instanz/modelle/`) | die vier Profile der Instanz, „Testanfrage senden“ (schickt eine feste kleine Schema-Anfrage und zeigt Dauer und Ergebnis) |
| Projekte (`/instanz/projekte/`) | Liste aller Projekte, Projekt anlegen |
| Nutzer (`/instanz/nutzer/`) | Liste, aktiv setzen, Instanz-Admin setzen |
| Definitionsvorschläge (`/instanz/vorschlaege/`) | alle Vorschläge aller Projekte, nur lesen und verwerfen |
| Betrieb (`/instanz/betrieb/`) | Herzschlag des Workers, Länge der Warteschlangen, offene und gescheiterte Outbox-Zeilen, Abgleichstand je Projekt |

## 5. Gestaltung

- Eine Grundvorlage mit Kopfzeile (Anzeigename `SC_ANZEIGENAME`, Projektwahl, Eingangsliste mit Zähler, Konto), Hauptbereich, Fußzeile mit Version.
  - Nachtrag 28.12.2026 (Gestaltung nach `docs/gestaltung/masken.md`): Anzeigename, Eingangsliste mit Zähler und Verwaltung stehen in einer Seitenleiste links, auf schmalen Bildschirmen oben. Die Kopfzeile trägt Brotkrumen, den Platz für die Projektwahl und das Konto. Die Version steht unten in der Seitenleiste.
- Ein eigenes Stylesheet, höchstens 600 Zeilen, ohne Framework. Farben über CSS-Variablen, heller und dunkler Modus nach Systemeinstellung.
- Zustände tragen immer Text **und** Farbe, nie Farbe allein.
- Bedienbar mit der Tastatur, sichtbarer Fokus, Beschriftung an jedem Formularfeld, Kontrast mindestens 4.5:1 für Text.
- Jede Änderung läuft über `POST` mit CSRF-Schutz. htmx lädt Teilvorlagen nach. Ohne JavaScript bleiben alle Formulare benutzbar, nur das automatische Nachladen und der Chat-Strom entfallen (der Chat zeigt dann die fertige Antwort nach dem Neuladen).
- Zeiten erscheinen in der Zeitzone `Europe/Berlin` im Format `TT.MM.JJJJ HH:MM`.
- Code, Diffs und Protokolle in fester Schrift, Diffs mit Farbe für hinzugefügt und entfernt.

## 6. Eingangsliste und Benachrichtigungen (E18)

Die Tabelle `Benachrichtigung` ist die Eingangsliste. Die Wirkungen aus 03 erzeugen die Einträge. Empfänger sind alle Nutzer des Projekts mit der nötigen Rolle.

| Ereignis | Entsteht, wenn | Empfänger |
|---|---|---|
| `handarbeit_offen` | ein Schritt mit Vorgabe `mensch` erreicht wird (außer den folgenden) | E+ |
| `annahme_offen` | ein Lauf `ergebnis` auf Annahme durch einen Menschen wartet | nach Spalte Annahme |
| `entscheidung_offen` | Schritt `entscheidungen`, offene Befundfälle, Rundengrenze, geschlossener PR | P+ beziehungsweise E+ nach 03 |
| `freigabe_offen` | `plan-freigabe` oder `f-freigabe` erreicht | P+ |
| `lauf_fehlgeschlagen` | ein Lauf endet `fehlgeschlagen` und es gibt keine Wiederholung mehr | wer ihn ausgelöst hat, sonst E+ |
| `merge_offen` | der PR ist angelegt | E+ |
| `deploy_bereit` | `deploy-integration` erreicht und nicht automatisch | E+ |
| `live_bereit` | `deploy-live` erreicht | P+ |
| `abgeschlossen` | Aufgabe abgeschlossen | wer sie angelegt hat |
| `stoerung` | Forgejo-Verbindung gesperrt, Outbox-Zeile endgültig gescheitert, Abgleich gesperrt, `projekt.toml` oder Überschreibung fehlerhaft | Admins des Projekts, bei Verbindungen die Instanz-Admins. Ohne Forgejo-Erwähnung. |

Ein Eintrag wird erledigt (`erledigt_am`), sobald der Schritt weitergeht oder die Aufgabe endet. Die Eingangsliste zeigt nur unerledigte Einträge, gruppiert nach Projekt, die ältesten oben.

Zusätzlich zur Eingangsliste:
1. **Forgejo-Erwähnung:** Der Kommentar zum Ereignis nennt die Empfänger als `@name` (04 Abschnitt 5). Das geschieht immer.
2. **Kanäle:** Für jeden Empfänger mit aktiver `Kanaleinstellung` wird ein Job `benachrichtigung_senden` eingereiht.

## 7. Kanäle (`kanaele.py`)

```python
class Kanal(Protocol):
    name: str
    def senden(self, ziel: str, betreff: str, text: str, verweis: str) -> None: ...
```

| Kanal | Aktiv, wenn | Umsetzung |
|---|---|---|
| `email` | `SC_SMTP_URL` gesetzt (Form `smtp://benutzer:passwort@host:587?tls=1&von=absender@example.org`) | `smtplib` der Standardbibliothek (der Kanal liegt im Kern), reiner Text, Betreff `[<Anzeigename>] <Projekt>: <Ereignistext>` |
| `telegram` | `SC_TELEGRAM_TOKEN` gesetzt | `POST https://api.telegram.org/bot<token>/sendMessage` mit `chat_id` = Ziel und `text`, über httpx, Zeitlimit 15 s |
| `webhook` | immer | `POST <ziel>` mit JSON `{"ereignis","projekt","aufgabe","schritt","text","verweis"}`, Zeitlimit 15 s. Erlaubt sind nur Adressen mit `https://`. |

- Text der Nachricht: eine Zeile Ereignis, eine Zeile Aufgabe (Titel und Nummer), der Verweis in die Anwendung. Keine Inhalte aus Code, Diffs oder Protokollen.
- Fehlschlag: bis zu 3 Versuche im Abstand 1, 5 und 30 Minuten, das Ergebnis steht in `Benachrichtigung.gesendet`. Ein gescheiterter Kanal hält nie die Kette auf.
- Nicht aktive Kanäle erscheinen auf der Kontoseite ausgegraut mit dem Hinweis, welche Einstellung der Betreiber setzen muss.
- Ein weiterer Kanal ist eine weitere Klasse mit dieser Schnittstelle und ein Eintrag in der Liste `kanaele.ALLE`.

## 8. Kennzahlen (M6)

Seite je Projekt, Zeitraum wählbar (30, 90, 365 Tage), alle Zahlen aus der Datenbank berechnet, keine eigene Statistik-Tabelle.

| Kennzahl | Berechnung |
|---|---|
| Durchlaufzeit | Median und 90. Perzentil von Anlage bis Abschluss, je Klasse |
| Zeit je Schritt | Median der Zeit zwischen Erreichen und Verlassen je Schritt, getrennt nach Rechenzeit (Läufe) und Wartezeit auf Menschen |
| Prüfquote | Anteil der abgeschlossenen Aufgaben, bei denen Plan-Review und Diff-Review liefen (nicht übersprungen) |
| Runden | Verteilung von `plan_runde` und `pruef_runde` bei Abschluss |
| Befunde | Zahl je Quelle und Status. Je Quelle der Anteil `belegt` an allen gemeldeten (Trefferquote im Betrieb) und der Anteil `widerlegt` (Fehlalarme) |
| Häufigste Befundarten | die zehn häufigsten `art` mit Status `belegt` |
| KI gegen Mensch | je Schritt Zahl der Läufe nach Art, Anteil angenommen, mittlere Dauer |
| Fehlschläge | Läufe `fehlgeschlagen` je Schritt und Fehlertext-Anfang |
| Modelle | je Modell Zahl der Läufe, Token, mittlere Dauer, Anteil ungültiger Erstantworten |
| Auslieferungen | Deploys je Umgebung, Anteil gescheitert |

## 9. Tests

- `rollen.darf`: die Matrix als Tabelle im Test, jede Zelle ein Fall. Eigenschaftstest: Rechte wachsen von L nach A nie zurück.
- Je Seite ein Test je Rolle: erwarteter Statuscode, erwartete und nicht erwartete Schaltflächen.
- Jede Dienstfunktion lehnt ohne Recht ab, auch bei direktem Aufruf ohne Ansicht.
- Sichtbarkeit: mit Recht im Repo, ohne Recht, Cache, Fehlerfall, Ersatzregel.
- Handformular: Für jedes Ausgabeschema aus `schritte/` entsteht ein Formular, und die Beispielausgabe der Schein-KI lässt sich darüber fehlerfrei absenden.
- Kanäle gegen Schein-Transport. Für E-Mail ist das ein SMTP-Empfänger im Testprozess (ein Thread mit einem Socket-Server auf `localhost`, der die Nachricht annimmt und ablegt).
