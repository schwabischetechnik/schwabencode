# SPDX-License-Identifier: EUPL-1.2
"""Prüft die Abdeckungsgrenzen aus docs/spec/12-tests-und-abnahme.md Abschnitt 1.

Aufruf: python werkzeuge/abdeckung.py coverage.json
Die Module `kette`, `zustand`, `rollen`, `paket`, `schema`, `befund`, `kommentar`, `definition`,
`deploy` und alles unter `pruefungen/` brauchen 95 % Zeilen und 90 % Zweige, der übrige Kern
85 % Zeilen. Dateien ohne Anweisungen (leere Pakete) zählen nicht. Exit 0 = Grenzen eingehalten.
"""

import json
import sys
from pathlib import PurePosixPath

STRENGE_MODULE = {
    "kette",
    "zustand",
    "rollen",
    "paket",
    "schema",
    "befund",
    "kommentar",
    "definition",
    "deploy",
}
STRENG_ZEILEN = 95.0
STRENG_ZWEIGE = 90.0
SONST_ZEILEN = 85.0


def ist_streng(pfad: str) -> bool:
    teile = PurePosixPath(pfad).parts
    return "pruefungen" in teile[:-1] or PurePosixPath(pfad).stem in STRENGE_MODULE


def prozent(gedeckt: int, gesamt: int) -> float:
    return 100.0 if gesamt == 0 else 100.0 * gedeckt / gesamt


def pruefe(daten: dict) -> list[str]:
    """Liefert eine Meldung je verletzter Grenze (leer = alles in Ordnung)."""
    meldungen = []
    for pfad, eintrag in sorted(daten["files"].items()):
        s = eintrag["summary"]
        if s["num_statements"] == 0:
            continue
        zeilen = prozent(s["covered_lines"], s["num_statements"])
        grenze = STRENG_ZEILEN if ist_streng(pfad) else SONST_ZEILEN
        if zeilen < grenze:
            meldungen.append(f"{pfad}: Zeilen {zeilen:.1f} % < {grenze:.0f} %")
        if ist_streng(pfad):
            zweige = prozent(s.get("covered_branches", 0), s.get("num_branches", 0))
            if zweige < STRENG_ZWEIGE:
                meldungen.append(f"{pfad}: Zweige {zweige:.1f} % < {STRENG_ZWEIGE:.0f} %")
    return meldungen


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Aufruf: python werkzeuge/abdeckung.py coverage.json", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as datei:
        meldungen = pruefe(json.load(datei))
    for meldung in meldungen:
        print(meldung)
    print("Abdeckungsgrenzen eingehalten." if not meldungen else "Abdeckungsgrenzen verletzt.")
    return 1 if meldungen else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
