# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 6: Datenbankänderungen erkennen, setzt die Sperrlisten-Kategorie `datenbank` (08 §6)."""

import re
from collections.abc import Collection

from schwabencode_kern.pruefungen.ausnahme import zusammenfassung
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, Diff, lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

PFAD = re.compile(r"(?:^|/)(?:migrations|migrate)/|(?:^|/)alembic/versions/|\.sql$")
SQL = re.compile(
    r"\b(?:ALTER\s+TABLE|DROP\s+TABLE|DROP\s+COLUMN|DROP\s+DATABASE|DROP\s+INDEX|TRUNCATE"
    r"|RENAME\s+TABLE|CREATE\s+INDEX|CREATE\s+TRIGGER|CREATE\s+TABLE)\b",
    re.IGNORECASE,
)
_ZERSTOEREND = re.compile(r"\b(?:DROP\s+(?:TABLE|COLUMN|DATABASE|INDEX)|TRUNCATE)\b", re.IGNORECASE)


def pfad_ist_migration(pfad: str) -> bool:
    return PFAD.search(pfad) is not None


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    diff = lesen_diff(eingabe.diff)
    pfade = dict.fromkeys([*(a.pfad for a in eingabe.dateien), *diff.pfade])
    return erkennen(pfade, diff)


def erkennen(pfade: Collection[str], diff: Diff) -> Pruefung:
    fundstellen: list[Treffer] = [
        treffer(p, 0, "Migrations- oder SQL-Datei", "migration:pfad")
        for p in pfade
        if pfad_ist_migration(p)
    ]
    werkzeug: list[tuple[str, Treffer]] = []
    for z in diff.zeilen:
        if z.art != "+" or SQL.search(z.text, 0, ZEILENGRENZE) is None:
            continue
        fund = treffer(z.datei, z.nummer, z.text, "migration:sql")
        fundstellen.append(fund)
        if _ZERSTOEREND.search(z.text, 0, ZEILENGRENZE):
            zerstoerend = treffer(z.datei, z.nummer, f"zerstörend: {z.text}", "zerstoerend")
            werkzeug.extend([("db", zerstoerend), ("security", zerstoerend)])
    return Pruefung(
        "migration",
        "muster",
        False,
        True,
        0,
        zusammenfassung(fundstellen, leer="keine Datenbankänderung"),
        tuple(fundstellen),
        tuple(werkzeug),
    )
