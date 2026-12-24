# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 9: Dateien des Plans gegen die tatsächlich geänderten Dateien (08 Abschnitt 8)."""

from schwabencode_kern.pruefungen.ausnahme import zusammenfassung
from schwabencode_kern.pruefungen.diff import lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    im_plan = dict.fromkeys(d for schritt in eingabe.plan for d in schritt.dateien)
    geaendert = dict.fromkeys([*(a.pfad for a in eingabe.dateien), *lesen_diff(eingabe.diff).pfade])
    fehlt: list[Treffer] = [
        treffer(d, 0, "im Plan, nicht geändert", "im_plan_nicht_geaendert")
        for d in im_plan
        if d not in geaendert
    ]
    zusaetzlich = [
        treffer(d, 0, "geändert, nicht im Plan", "geaendert_nicht_im_plan")
        for d in geaendert
        if d not in im_plan
    ]
    fundstellen = [*fehlt, *zusaetzlich]
    return Pruefung(
        "plan_abdeckung",
        "vergleich",
        False,
        True,
        0,
        zusammenfassung(fundstellen, leer="Plan und Änderung decken sich"),
        tuple(fundstellen),
        tuple(("logik", t) for t in fundstellen),
    )
