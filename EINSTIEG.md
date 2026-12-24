# Einstieg in Schwabencode

Für alle, die neu im Projekt sind, Menschen wie KI-Sitzungen. Lies in dieser Reihenfolge und nur so
weit, wie deine Aufgabe es verlangt.

## 1. Worum es geht
[`README.md`](README.md): was die Anwendung tut, ihr Aufbau, die Befehle, die Grenzen der Tests.

## 2. Was gerade gilt
Abschnitt „Stand“ in der [`README.md`](README.md) und [`CHANGELOG.md`](CHANGELOG.md): was gebaut
ist, was noch fehlt, was sich je Version geändert hat.

## 3. Wie hier gearbeitet wird
[`CONTRIBUTING.md`](CONTRIBUTING.md): Bauen, Prüfen, Ablauf einer Änderung, Begriffe der Bauzeit.
[`docs/ARBEITSREGELN.md`](docs/ARBEITSREGELN.md): welche Dokumentart wann, Vorlagen unter
`docs/vorlagen/`. Beides gilt für Menschen und KI-Werkzeuge gleich.

## 4. Warum es so gebaut ist
[`docs/konzept.md`](docs/konzept.md) mit den Entscheidungen E1 bis E32, ab E33 je Entscheidung ein
Dokument unter `docs/entscheidungen/`. Die Entscheidungen sind getroffen; neu bewertet wird nur bei
neuen Fakten.

## 5. Was genau gebaut wird
[`docs/spec/`](docs/spec/), beginnend mit `00-bauauftrag.md` (Regeln, Baustufen, Abnahme). Wo die
Spezifikation offen ist, steht die gewählte Auslegung in [`docs/annahmen.md`](docs/annahmen.md), je
Annahme eine Zeile. `docs/annahmen-archiv.md` ist groß: nur darin suchen, nie ganz lesen.

## 6. Betreiben
[`docs/betrieb.md`](docs/betrieb.md): Installation, Vorbereitung von Forgejo und Rechnern, Sicherung
und Wiederherstellung, Aktualisierung, Störungen.

## Erste Handgriffe

1. `make abbild` baut die Abbilder.
2. `make vorfuehrung` startet die Anwendung mit Schein-KI unter `http://127.0.0.1:8000/`.
3. `make pruefen` lässt Lint, Typprüfung und Tests laufen. Vor einer Übergabe zusätzlich
   `make abnahme STUFE=B7`, das dauert gut eine halbe Stunde.

Das Git-Log ist das Protokoll der Arbeit. Commit-Nachrichten sind deutsch und nennen den Grund.
