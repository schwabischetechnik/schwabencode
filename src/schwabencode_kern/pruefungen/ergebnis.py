# SPDX-License-Identifier: EUPL-1.2
"""Treffer so bauen, dass ein Prüfbericht nie ein Geheimnis trägt (docs/spec/08 Abschnitt 3)."""

from schwabencode_kern.pruefungen.diff import ZEILENGRENZE
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.pruefungen.typen import Treffer


def treffer(datei: str, zeile: int, text: str, regel: str) -> Treffer:
    """Der Text wird gekürzt und geschwärzt: Fundzeilen stammen aus dem Diff des Projekts."""
    return Treffer(datei, zeile, kuerzen_geschwaerzt(text.strip(), ZEILENGRENZE), regel)
