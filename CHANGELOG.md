# Änderungen

## Unveröffentlicht

- **Doku:** neue README für Außenstehende (mit Bild der Aufgabenseite und englischer
  Zusammenfassung), `CONTRIBUTING.md`, `SECURITY.md`; datierte Hinweise in den Dokumenten der Bauzeit.
- **Abnahme:** läuft ohne Git-Geschichte, die Ursprungsfassung der Tabelle 12 liegt unter
  `werkzeuge/ursprung/`.
- **Veröffentlichung:** `.gitattributes` hält interne Arbeitsdateien aus der öffentlichen Fassung
  heraus, `werkzeuge/veroeffentlichen.sh` erzeugt und prüft sie.

## 1.1.0 (23.12.2026)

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
