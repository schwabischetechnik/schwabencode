# SPDX-License-Identifier: EUPL-1.2
"""Alle mechanischen Prüfungen in der festen Reihenfolge (docs/spec/08 Abschnitte 1 und 11)."""

from schwabencode_kern.pruefungen import (
    abhaengigkeiten,
    befehle,
    geheimnisse,
    kandidaten,
    migration,
    plan_abdeckung,
    sperrliste,
    symbolverlust,
    tests_abgeschwaecht,
)
from schwabencode_kern.pruefungen.typen import Pruefbericht, Pruefeingabe, Pruefung, Treffer


def alle_ausfuehren(eingabe: Pruefeingabe) -> Pruefbericht:
    """Erst 3 bis 10 (ohne Ausführung), dann die Projektbefehle. Es laufen immer alle."""
    schnelle: tuple[Pruefung, ...] = (
        geheimnisse.pruefen(eingabe),
        symbolverlust.pruefen(eingabe),
        tests_abgeschwaecht.pruefen(eingabe),
        migration.pruefen(eingabe),
        abhaengigkeiten.pruefen(eingabe),
        sperrliste.pruefen(eingabe),
        plan_abdeckung.pruefen(eingabe),
        kandidaten.pruefen(eingabe),
    )
    alle = (*schnelle, *befehle.pruefen(eingabe))
    # Die Treffer der Sperrlisten-Prüfung tragen die Kategorie als `regel`.
    kategorien = tuple(
        dict.fromkeys(t.regel for p in alle if p.name == "sperrliste" for t in p.treffer)
    )
    je_ebene: dict[str, list[Treffer]] = {}
    for pruefung in alle:
        for ebene, fund in pruefung.werkzeug:
            je_ebene.setdefault(ebene, []).append(fund)
    return Pruefbericht(
        alle,
        kategorien,
        all(p.bestanden for p in alle if p.sperrend),
        {e: tuple(f) for e, f in je_ebene.items()},
    )
