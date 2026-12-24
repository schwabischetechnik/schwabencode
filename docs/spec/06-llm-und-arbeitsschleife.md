# 06 LLM-Gateway, Schein-KI und Arbeitsschleife

> Umsetzung: `schwabencode_kern/llm.py`, `ausfuehrer.py`, `arbeitsschleife.py`. Grundlage: E1 (ein Gerät, Durchsatz ist der Engpass), E2 (jeder OpenAI-kompatible Anbieter), E11 (Schein-KI, Modell als Einstellung), E14 (eigene Arbeitsschleife), E17 (Chat darf lesen).

## 1. LLM-Gateway (`llm.py`)

Eine Klasse `Gateway` mit genau einer öffentlichen Methode:

```python
def anfragen(self, nachrichten: list[Nachricht], schema: dict, *, modell: str,
             temperatur: float, max_ausgabe_token: int, zeitlimit_s: int) -> Antwort
```

`Antwort` trägt `text`, `token_eingabe`, `token_ausgabe`, `dauer_ms`, `abbruchgrund`.

### Aufruf
- `POST <basis_url>/chat/completions` mit `model`, `messages`, `temperature`, `max_tokens`, `stream = false`. Einen Strom vom Anbieter benutzt die Anwendung nicht: Der Chat stückelt die fertige Antwort selbst (Abschnitt 5).
- Kopfzeile `Authorization: Bearer <api_schluessel>`, wenn ein Schlüssel gesetzt ist.
- Strukturierte Ausgabe nach `schema_modus` der Verbindung:

| `schema_modus` | Feld der Anfrage |
|---|---|
| `json_schema` | `response_format = {"type":"json_schema","json_schema":{"name":"ausgabe","strict":true,"schema":<Schema>}}` |
| `json_object` | `response_format = {"type":"json_object"}`, das Schema steht zusätzlich als Text am Ende der Systemnachricht |
| `keiner` | kein `response_format`, das Schema steht als Text am Ende der Systemnachricht |

- In jedem Modus prüft der Ausführer die Antwort selbst gegen das Schema (05 Abschnitt 5). Das Gateway vertraut dem Anbieter nie.
- Kein Werkzeugaufruf-Protokoll des Anbieters (`tools`) wird benutzt. Die Arbeitsschleife läuft über strukturierte Ausgabe (Abschnitt 4), weil das mit jeder Laufzeit und jeder Grammatik-Erzwingung funktioniert.

### Fehlerbehandlung
| Fall | Verhalten |
|---|---|
| Netzfehler, Zeitlimit, Status 5xx, 429 | bis zu 3 Versuche im Abstand 5 s, 20 s, 60 s, dann Ausnahme `AnbieterFehler` |
| Status 4xx außer 429 | sofort `AnbieterFehler` mit Antworttext (gekürzt auf 2000 Zeichen) |
| `finish_reason = length` | `abbruchgrund = "laenge"`. Der Ausführer wertet das wie eine ungültige Ausgabe mit dem Hinweis „Antwort zu lang, fasse dich kürzer“. |

### Warteschlange und Durchsatz
- KI-Läufe laufen im Worker in der Procrastinate-Warteschlange `ki`. Die Zahl gleichzeitiger Läufe je LLM-Verbindung begrenzt `gleichzeitig` (Vorgabe 1): Die Reihenfolge bestimmt die Anwendung selbst, nicht Procrastinate: Für jeden neuen KI-Lauf wird ein Job `ki_platz(verbindung_id)` ohne Laufnummer eingereiht. Der Job nimmt in einer Transaktion mit Zeilensperre (`SKIP LOCKED`) den nächsten Lauf im Zustand `wartend` dieser Verbindung, zuerst nach Priorität, dann nach Eingang. Er startet ihn nur, wenn weniger als `gleichzeitig` Läufe dieser Verbindung `laeuft` sind. Sonst endet er ohne Wirkung. Jeder KI-Lauf, der endet, reiht einen neuen Job `ki_platz` ein. Der Worker selbst arbeitet mit 8 gleichzeitigen Jobs, damit Herzschlag, Outbox, Abgleich und Auslieferung neben einem langen KI-Lauf weiterlaufen.
- Priorität (Feld am Lauf, kleinere Zahl zuerst): 1 für `chat:nachricht` (ein Mensch wartet), 5 für alle anderen. Ein laufender KI-Lauf wird für den Chat nicht unterbrochen.
- Die Oberfläche zeigt je wartendem Lauf seine Position in der Warteschlange.

### Token
`token_eingabe` und `token_ausgabe` stammen aus dem Feld `usage` der Antwort. Fehlt es, wird geschätzt (Zeichen ÷ `zeichen_je_token`).

## 2. Schein-KI

Die Schein-KI ist eine zweite Umsetzung derselben Schnittstelle (`ScheinGateway`). Sie wird benutzt, wenn das Modellprofil keine Verbindung hat oder `SC_SCHEIN_KI=1` gesetzt ist. Der Lauf trägt dann `modell = "schein"`.

- Antworten liegen als Dateien unter `tests/hilfen/schein/<kennung>/` und werden im Abbild unter `schritte/_schein/` mitgeliefert, damit die Vorführung ohne Testordner läuft.
- **Fallname:** Beginnt `Aufgabe.beschreibung` mit einer Zeile `SCHEIN-FALL: <fallname>`, reicht die Brücke diesen Namen beim Erzeugen des `ScheinGateway` als Parameter durch, zusammen mit dem Durchgang und der Plan-Runde. Der Name steht **nicht** im Eingabepaket, damit die Blind-Regel unberührt bleibt. Ohne solche Zeile ist der Fallname `standard`.
- **Auswahl der Datei** im Ordner `<kennung>/`, erste vorhandene gewinnt: `<name>.<fallname>.r<runde>.json`, `<name>.<fallname>.json`, `<name>.json`. `<name>` ist die Kennung der Frage, sonst die Ebene, sonst `antwort`. `<runde>` ist die Plan-Runde (Schritte 3 bis 7) oder der Durchgang (Schritte 8 bis 12).
- **Arbeitsschleife:** Die Schein-KI liefert die Rundenobjekte aus `folge.<fallname>.r<runde>.json`, `folge.<fallname>.json` oder `folge.json` der Reihe nach. Ist die Liste erschöpft, liefert sie `fertig`.
- **Fall `haengt`:** Die Schein-KI wartet bis zum Zeitlimit des Laufs (über die Schnittstelle `Uhr`, in Tests ohne echtes Warten). **Fall `ungueltig`:** Die erste Antwort ist kein gültiges JSON, die zweite ist gültig.
- Die Schein-KI kennt keine Zufälligkeit.

Mit der Schein-KI ist das ganze System ohne Gerät baubar, testbar und vorführbar (E11).

## 3. Schritt-Ausführer (`ausfuehrer.py`)

Einzige Stelle, die das Gateway aufruft (Architekturtest in 01).

```python
def ausfuehren(definition: Definition, profil: Modellprofil, rohdaten: Rohdaten,
               gateway: Gateway, uhr: Uhr, melder: Melder) -> Laufergebnis
```

Ablauf:

1. Zerlegung bestimmen (05 Abschnitt 4): Liste von Teilaufträgen (Frage, Ebene, Dateigruppe).
2. Je Teilauftrag: Paket zusammenstellen, Nachrichten bauen (05 Abschnitt 2), `gateway.anfragen`, Ausgabe prüfen, bei Bedarf reparieren (05 Abschnitt 5).
3. Rohdaten für Folgefragen nachladen: Zwischen zwei Fragen ruft der Ausführer `rohdaten.ergaenzen(frage, ausgabe)` auf. Die Brücke liefert darüber zum Beispiel die Suchtreffer zu den Begriffen der Erkundung.
4. Teilausgaben zusammenführen, Programmregeln des Schritts prüfen.
5. `Laufergebnis` zurückgeben: `ausgabe`, `eingabe` (alle Pakete), `rohausgaben`, `token`, `dauer_ms`, `gekuerzt`.

`melder` nimmt Fortschrittsmeldungen entgegen („Frage 2 von 5“), die die Brücke in `Schrittlauf.protokoll` schreibt.

Das Zeitlimit des Laufs (`lauf.zeitlimit_s`) gilt für den ganzen Ablauf. Vor jeder Anfrage prüft der Ausführer die Restzeit und bricht mit `ZeitlimitErreicht` ab, wenn weniger als 10 Sekunden bleiben.

## 4. Arbeitsschleife, Modus „arbeiten“ (Schritt 8)

Die KI arbeitet in Runden. Jede Runde ist **eine** Anfrage mit strukturierter Ausgabe, deren Schema genau einen Werkzeugaufruf beschreibt.

### Schema einer Runde

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["ueberlegung", "werkzeug", "argumente"],
  "properties": {
    "ueberlegung": {"type": "string", "maxLength": 600},
    "werkzeug": {"enum": ["lesen", "suchen", "aendern", "ausfuehren", "fertig"]},
    "argumente": {
      "type": "object",
      "additionalProperties": false,
      "required": ["pfad", "ab_zeile", "zeilen", "muster", "alt", "neu", "befehl", "befehlsargumente", "zusammenfassung"],
      "properties": {
        "pfad": {"type": ["string", "null"]},
        "ab_zeile": {"type": ["integer", "null"]},
        "zeilen": {"type": ["integer", "null"]},
        "muster": {"type": ["string", "null"]},
        "alt": {"type": ["string", "null"]},
        "neu": {"type": ["string", "null"]},
        "befehl": {"type": ["string", "null"]},
        "befehlsargumente": {"type": ["array", "null"], "items": {"type": "string"}},
        "zusammenfassung": {"type": ["string", "null"]}
      }
    }
  }
}
```

Die Argumente sind bewusst ein flaches Objekt mit `null` für nicht benutzte Felder. Verschachtelte Alternativen (`oneOf`) werden von strengen Schema-Modi lokaler Laufzeiten nicht zuverlässig unterstützt.

### Die fünf Werkzeuge

| Werkzeug | Benutzte Argumente | Wirkung | Ergebnis an die KI |
|---|---|---|---|
| `lesen` | `pfad`, `ab_zeile` (Vorgabe 1), `zeilen` (Vorgabe 200, höchstens 400) | Datei lesen | Zeilen mit Nummern, Hinweis auf Gesamtzahl der Zeilen |
| `suchen` | `muster` (fester Text), `pfad` (Verzeichnis oder Datei, Vorgabe `.` für die Wurzel, keine Platzhalter) | Suche im Arbeitsverzeichnis, ohne `.git` | höchstens 50 Treffer `datei:zeile: Text` |
| `aendern` | `pfad`, `alt`, `neu` | `alt` leer und Datei fehlt: Datei mit Inhalt `neu` anlegen. Sonst: `alt` muss **genau einmal** in der Datei vorkommen und wird durch `neu` ersetzt. `neu` leer und `alt` gleich dem ganzen Dateiinhalt: Datei löschen. | „geändert“ oder der Grund der Ablehnung (kommt nicht vor, kommt n-mal vor) |
| `ausfuehren` | `befehl` (Name aus `projekt.toml`), `befehlsargumente` (Regel wie Beweis-Argumente, 05 Abschnitt 8) | Befehl im Arbeitsplatz ausführen | Exit-Code und Ausgabe, auf die letzten 6000 Zeichen gekürzt |
| `fertig` | `zusammenfassung` | Schleife beenden, Programm führt den Beweis aus | bei gescheitertem Beweis: dessen Ausgabe, die Schleife geht weiter |

Regeln:
- Pfade sind relativ zur Wurzel des Arbeitsverzeichnisses. Ein Pfad mit `..`, mit führendem `/`, unter `.git/` oder unter `.schwabencode/` wird von `aendern` abgelehnt. Lesen unter `.schwabencode/` ist erlaubt.
- `ausfuehren` nimmt nur Befehlsnamen an, die in der Umgebung erlaubt sind (07). Der Befehl `einrichten` ist für die KI gesperrt.
- Jeder Aufruf wird als `Werkzeugaufruf` gespeichert.
- Ungültige Rundenausgabe (Schema) zählt als Runde und führt zur Reparaturanfrage wie in 05 Abschnitt 5.

### Gesprächsverlauf und Kontextgrenze
- Nachricht 1 (System): `rahmen.md`, Prompt von `umsetzung`, Beschreibung der fünf Werkzeuge.
- Nachricht 2 (Nutzer): das Eingabepaket.
- Danach abwechselnd: Rundenausgabe der KI (Assistent), Werkzeugergebnis (Nutzer).
- Überschreitet der Verlauf das Eingabebudget, werden die **ältesten Werkzeugergebnisse** durch die Zeile `[Ergebnis von <werkzeug> <pfad> ausgelassen]` ersetzt, bis er passt. Nachricht 1 und 2 und die letzten vier Runden bleiben immer vollständig.

### Grenzen (in `schritte/umsetzung/schritt.toml`, Abschnitt `[schleife]`)

| Einstellung | Vorgabe | Bedeutung |
|---|---|---|
| `max_runden` | 40 | Runden je Unterlauf |
| `max_beweisversuche` | 3 | wie oft `fertig` mit gescheitertem Beweis enden darf |
| `max_gleiche_aufrufe` | 3 | derselbe Aufruf mit denselben Argumenten in Folge |
| `lauf.zeitlimit_s` | 3600 | Zeitlimit des Unterlaufs |

Wird eine Grenze erreicht, endet der Lauf `fehlgeschlagen` mit der Grenze als Fehlertext. Die bis dahin gemachten Änderungen werden **nicht** festgeschrieben: Der Arbeitsplatz wird auf den letzten Commit zurückgesetzt (`git reset --hard`, `git clean -fd` im Arbeitsverzeichnis des Arbeitsplatzes).

### Abschluss eines Unterlaufs
1. Programm führt das Beweis-Kommando aus.
2. Bei Erfolg: `git add -A`, Commit mit der Nachricht aus 05 Abschnitt 10.8, Autor und Committer `Schwabencode <bot_name@noreply>` (bei Handarbeit bleibt der Commit des Menschen unverändert).
3. Das Programm holt den Zweig aus dem Arbeitsplatz in seinen Spiegel und lädt ihn nach Forgejo hoch (07).
4. Lauf `ergebnis`.

## 5. Arbeitsschleife, Modus „lesen“ (Planungs-Chat)

Derselbe Mechanismus mit drei Werkzeugen: `lesen`, `suchen`, `antworten` (statt `fertig`, Argument `zusammenfassung` trägt die Antwort als Markdown). Das Rundenschema im Modus „lesen“ hat für `werkzeug` nur diese drei Werte.

- Nur wenn `Projekt.chat_darf_lesen` wahr ist. Sonst gibt es nur `antworten`.
- Der Dateizugriff läuft nicht über einen Arbeitsplatz, sondern direkt über den Spiegel des Workers auf dem Stand des Hauptzweigs (`git show`, `git grep`). Es wird nichts ausgecheckt und nichts ausgeführt.
- Grenzen: höchstens 8 Runden je Nachricht, Zeitlimit 300 Sekunden. Bei Erreichen antwortet das Programm mit dem bisher Gefundenen und dem Satz „Ich habe die Suche hier abgebrochen.“
- **Strom:** Die Runden mit `lesen` und `suchen` laufen ohne Strom. Die Oberfläche zeigt währenddessen „sieht nach: <pfad oder Suchbegriff>“. Sobald die KI `antworten` wählt, schreibt der Worker den Antworttext aus dem Rundenobjekt in Stücken von 40 Zeichen ins Protokoll, und der Browser bekommt sie über SSE.

### SSE-Endpunkt
- `GET /p/<kurz>/a/<id>/chat/strom?lauf=<nummer>` liefert `text/event-stream` aus einer asynchronen Ansicht.
- Ereignisse: `status` (Text der Statuszeile), `stueck` (Textstück), `ende` (leerer Inhalt), `fehler` (Fehlertext).
- Die Ansicht liest die Stücke aus der Datenbank: Der Worker hängt sie an `Schrittlauf.protokoll` an (Stufe `stueck`), die Ansicht fragt alle 300 Millisekunden nach neuen Einträgen. Es gibt keinen weiteren Übertragungskanal zwischen Worker und Web.
- Bricht die Verbindung ab, lädt der Browser beim Wiederverbinden den bisherigen Stand aus der Datenbank.

## 6. Brücke zur Datenbank (`laeufe/`)

**Handpaket:** Erreicht eine Aufgabe einen Schritt, der die Art `mensch` erlaubt, reiht das Programm den Job `paket_vorbereiten(aufgabe, schritt)` ein. Er stellt im Worker das Eingabepaket genauso zusammen wie für die KI (erste Frage beziehungsweise ganzes Paket ohne Zerlegung, Budget des Profils `schreiber`) und legt es in `Aufgabe.hand_paket` ab. Das Handformular zeigt dieses Paket und übernimmt es beim Absenden in `Schrittlauf.eingabe`. Liegt es noch nicht vor, zeigt die Seite „Eingabepaket wird vorbereitet“ und lädt sich neu.

Der Job `lauf_ausfuehren(lauf_id)`:

1. Lauf sperren, Zustand `wartend` prüfen, auf `laeuft` setzen (03 Abschnitt 9).
2. Schrittdefinition laden (Anwendung, dann Projekt-Überschreibung vom Hauptzweig), Hash bilden.
3. Modellprofil auflösen, Gateway über `ausfuehrer.gateway_fuer` erzeugen (Verbindung oder Schein-KI).
4. Rohdaten bereitstellen: Spiegel aktualisieren, je nach Schritt Diff, Dateien, Suchtreffer besorgen oder einen Arbeitsplatz aufbauen.
5. Je nach Art des Schritts den Ausführer, die Arbeitsschleife oder die Programmfunktion (Prüfungen, Befunde, PR, Deploy) aufrufen.
6. Ergebnis speichern, Zustand `ergebnis` oder `fehlgeschlagen`, in derselben Transaktion die Wirkung nach 03 anwenden und Outbox-Zeilen anlegen.
7. Arbeitsplatz abbauen.

Jede Ausnahme in Schritt 2 bis 5 führt zu `fehlgeschlagen` mit dem Ausnahmetext (ohne Geheimnisse, 01 Abschnitt 8). Der Job selbst endet immer erfolgreich, damit Procrastinate ihn nicht von sich aus wiederholt. Wiederholungen steuert allein `lauf.wiederholungen` der Schrittdefinition.

## 7. Tests

- Gateway gegen httpx-Schein-Transport: die drei Schema-Modi, Fehlerfälle, Wiederholungen, Strom.
- Ausführer mit Schein-KI: Zerlegungen, Reparatur (erste Antwort ungültig, zweite gültig), Abbruch nach `reparaturversuche`, Zeitlimit.
- Arbeitsschleife mit Schein-KI und `LokalArbeitsplatz`: jedes Werkzeug, jede Ablehnung von `aendern`, jede Grenze, Zurücksetzen nach Fehlschlag, Kontextkürzung (Eigenschaftstest: Budget wird nie überschritten, die letzten vier Runden bleiben).
- Pfadregeln: Eigenschaftstest, dass kein erzeugter Pfad außerhalb des Arbeitsverzeichnisses, unter `.git/` oder (schreibend) unter `.schwabencode/` angenommen wird.
