# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 7: geänderte Abhängigkeitsdateien, setzt die Kategorie `abhaengigkeiten` (08 §7).

Die Liste der Dateien ist die feste Liste des Abbild-Schlüssels (07 Abschnitt 4).
"""

from fnmatch import fnmatchcase

from schwabencode_kern.pruefungen.ausnahme import zusammenfassung
from schwabencode_kern.pruefungen.diff import lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

_NAMEN = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "poetry.lock",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "composer.json",
        "composer.lock",
        "go.mod",
        "go.sum",
        "Cargo.toml",
        "Cargo.lock",
        "Gemfile",
        "Gemfile.lock",
    }
)


def ist_abhaengigkeitsdatei(pfad: str) -> bool:
    name = pfad.rsplit("/", 1)[-1]
    return name in _NAMEN or fnmatchcase(name, "requirements*.txt")


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    diff = lesen_diff(eingabe.diff)
    dateien = [
        p
        for p in dict.fromkeys([*(a.pfad for a in eingabe.dateien), *diff.pfade])
        if ist_abhaengigkeitsdatei(p)
    ]
    fundstellen: list[Treffer] = []
    for datei in dateien:
        zeilen = [z for z in diff.zeilen if z.datei == datei and z.art in "+-"]
        if not zeilen:
            fundstellen.append(treffer(datei, 0, "Datei geändert", "abhaengigkeiten:datei"))
        for z in zeilen:
            art = "hinzugefuegt" if z.art == "+" else "entfernt"
            fundstellen.append(treffer(datei, z.nummer, z.text, f"abhaengigkeiten:{art}"))
    return Pruefung(
        "abhaengigkeiten",
        "muster",
        False,
        True,
        0,
        zusammenfassung(fundstellen, leer="keine Abhängigkeitsdatei geändert"),
        tuple(fundstellen),
    )
