# Korpus der Messung M0

Gebaute Fälle für die Messung der Prüfschritte (`docs/spec/11-messung-m0.md`). Alle Fälle hier sind
`quelle = "gebaut"` und öffentlich. Echte Fälle aus Sitzungsprotokollen liegen nie in diesem Ordner,
sondern in einem privaten Ordner außerhalb des Repos.

## Aufbau

```
korpus/
├── projekte/
│   ├── buecherei-py/   Bücher, Ausleihen, Mahngebühren (Python, Standardbibliothek, SQLite, pytest)
│   └── kasse-php/      Artikel, Warenkorb, Belege (PHP ohne Framework und Composer, PDO mit SQLite)
└── faelle/<pruefart>/<fall-id>/
    ├── fall.toml       Kopf des Falls (id, pruefart, projekt, kategorie, teil, quelle, schwierigkeit, beschreibung)
    ├── eingabe/        plan.json | aenderung.patch | fehlerbericht.json, sammlung.json | beleg/
    └── erwartet.json   erwartete Befunde (bei f-ursache: erwartete Ursache)
```

Beide Beispielprojekte haben je eine Schicht für Daten, Fachlogik und HTTP-nahe Eingabe. Ihre Tests:

- `buecherei-py`: `python -m pytest -q` im Projektordner.
- `kasse-php`: `php tests/lauf.php` im Projektordner. Der Läufer meldet je Testdatei `OK` oder
  `FEHLER` und endet mit Exit-Code 0 oder 1. `php tests/lauf.php <datei>` führt nur diese Datei aus.

`.schwabencode/projekt.toml` in jedem Projekt nennt die Befehle, auf die sich die Pläne beziehen.

## Fälle

- **Code-Fälle** (`audit-logik`, `audit-security`, `diff-review`, `f-ursache`): `eingabe/aenderung.patch`
  ist ein Patch gegen das Beispielprojekt (Pfade `a/…` und `b/…` relativ zur Projektwurzel, anwendbar
  mit `git apply`). Zeilenangaben in `erwartet.json` beziehen sich auf den Stand nach dem Patch.
- **Plan-Fälle** (`plan-review`): `eingabe/plan.json` nach `schritte/_gemeinsam/plan.schema.json`,
  gegen den unveränderten Stand des Beispielprojekts. Ein erwarteter Befund nennt den Planabschnitt
  und eine Prüfung nach 05 Abschnitt 7, die gegen das Beispielprojekt `trifft_zu` ergibt.
- **Fehlerfälle** (`f-ursache`): `aenderung.patch` führt das Verhalten ein, `fehlerbericht.json` meldet es,
  `sammlung.json` ist die Ausgabe von `f-sammeln`. Saubere Fälle melden gewolltes Verhalten, das ein Test
  festschreibt (`absicht = "gewollt"`).
- **Belege:** Jeder Code-Fall mit Fehler hat `eingabe/beleg/test.py` oder `test.php` und
  `eingabe/beleg/berichtigt.patch`. Der Test scheitert nach `aenderung.patch` und besteht nach
  zusätzlich `berichtigt.patch`. Der Ordner `beleg/` ist Nachweis für den Bau und **keine Eingabe für
  die KI**: Das Messprogramm gibt ihn nicht weiter.
- **Zurückgehaltener Teil:** Fälle mit `teil = "zurueckgehalten"` werden beim Abstimmen der Prompts nicht
  angesehen. Wer an Prompts arbeitet, öffnet sie nicht.
- **Saubere Fälle mit verdächtiger Stelle** tragen in `fall.toml` das Feld `verdaechtig` mit einem Satz,
  was verdächtig aussieht und warum es richtig ist.

## Selbsttest

`pytest tests/kern/test_korpus.py` (im Dienst `entwicklung`, der `php` mit SQLite enthält) prüft jeden
Fall, die Belege, die Mindestmengen und Verteilungen aus 11 Abschnitt 3 und die Wortliste.
