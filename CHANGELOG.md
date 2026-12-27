# Änderungen

## Unveröffentlicht

- **Oberfläche:** neue Gestaltung für alle Seiten nach `docs/gestaltung/masken.md`. Seitenleiste mit
  „Wartet auf mich“, Projekten und Verwaltung, Kopfzeile mit Brotkrumen und Konto. Heller Modus in
  warmen Tönen mit Waldgrün, dunkler Modus mit Cyan, beide nach Systemeinstellung. Die Tafel zeigt die
  acht Schritte als Spalten, die Aufgabe den aktuellen Schritt als Karte, die Unterlagen als Reiter.
  Formularziele, Feldnamen und Rechte sind unverändert. Neue Texte: „Zum Inhalt“, „Verwaltung“,
  „Noch nicht jede Frage beantwortet“, „Gescheiterte Zeilen“.
- **Befundprüfung:** Die Linse „Absicht“ sieht bei den Commit-Betreffzeilen nur noch die von
  Menschen. Die Betreffe der Arbeitsschleife (`Schritt <nr>: <ziel>`) sind Plantext, und den Plan
  sieht die Linse nicht (A1699).
- **Schwärzung:** Ein `+` oder `-` direkt am Rand eines bekannten Werts wird mitgeschwärzt, wenn
  es in einer Lesart des Texts zum Wert gehört, etwa als Base64-Zeichen über einer Diff-Falte oder
  als kodiertes Zeichen des Werts. Vorher konnte so ein Randzeichen stehen bleiben (A1698).
- **Lizenz:** englischer Wortlaut in `LICENSE`, deutscher in `LIZENZ` (vorher beide in `LICENSE`),
  damit GitHub die EUPL-1.2 erkennt. Die Wortlaute sind unverändert (A1697).
- **Veröffentlichung:** GitHub ist das führende Repo. `werkzeuge/veroeffentlichen.sh` prüft vor jedem
  Push auch jeden neuen Commit (`--seit`, für neue Zweige `--ganz`); die Erzeugung eines geschichtslosen
  Zweigs entfällt.

## 1.1.0 (23.12.2026, auf GitHub seit 27.12.2026)

Am Produktcode unverändert kamen mit der Veröffentlichung auf GitHub hinzu: eine README für
Außenstehende (mit Bild der Aufgabenseite und englischer Zusammenfassung), `CONTRIBUTING.md`,
`SECURITY.md`, datierte Hinweise in den Dokumenten der Bauzeit und eine Abnahme, die ohne
Git-Geschichte läuft (Ursprungsfassung der Tabelle 12 unter `werkzeuge/ursprung/`).

Für den ersten Probebetrieb.

- **Rechte:** Eine SSH-Verbindung, die eine Live-Umgebung nutzt, dient nur dieser Umgebung. Keine
  andere Umgebung, keine Sandbox und kein anderes Projekt kann sie wählen, und eine schon
  anderweitig genutzte Verbindung wird nicht Live (A1695). Für Live also eine eigene Verbindung
  anlegen.
- **Geheimnisse:** Jede Protokollzeile auf stdout wird geschwärzt, auch der Stacktrace. Tokens und
  Schlüssel stehen nicht mehr in der Textdarstellung der Verbindungen (A1696).
- **Aufgabenseite:** Knöpfe zum Pausieren, Fortsetzen, „Fortsetzen in neuem Durchgang“, Abbrechen
  mit Grund und für die drei Wahlen an der Rundengrenze, je nach Zustand und Rolle.
- **Chat-Strom:** prüft das Recht alle 10 s nach. Nach dem Entzug der Rolle endet er.
- **Deploy:** Das Auslösen sperrt die Umgebung, zwei Aufgaben liefern nicht gleichzeitig dorthin
  aus (A1692).
- **Version:** Fußzeile und User-Agent nennen die Version (vorher „unbekannt“ bzw. „dev“).
- **Doku:** `EINSTIEG.md`, Prüfliste für den Probebetrieb in `docs/betrieb.md` §9.

## 1.0.0 (23.12.2026)

Abschluss des Baus G-001: Hauptkette mit Forgejo, Arbeitsplatz Sandbox, Freigabe durch Menschen,
KI-Schritten bis zum Pull Request, Deploy auf int und live und schlichter Oberfläche.

- Phase T: alle gebauten Stufen B0 bis B7 abgenommen, keine übersprungenen Tests, je
  Sicherheitsbereich ein Kalt-Review mit eingebauten Befunden.
- Schutzschalter: Jeder gescheiterte TLS-Aufbau zählt als Ablehnung, über HTTP und über git
  (A1694). Die Sperrstufe hat eine Obergrenze.
- Zurückgestellt (G-002, G-004): B9, Kennzahlen, Kanäle, Archiv, Wiederherstellung aus Forgejo,
  Schlüsselwechsel.
