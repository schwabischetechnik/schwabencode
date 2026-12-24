# SPDX-License-Identifier: EUPL-1.2
"""Prüfungen 1 und 2: Projektbefehle als Befehlsergebnisse lesen (docs/spec/08 Abschnitt 2).

Die Brücke führt die Befehle im Arbeitsplatz aus und reicht die Ergebnisse unter dem Befehlsnamen
herein. Fehlt ein Name, ist der Befehl in `projekt.toml` leer.
"""

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung

AUSGABE_GRENZE = 20000


def _eine(eingabe: Pruefeingabe, name: str, sperrend: bool) -> Pruefung:
    ergebnis = eingabe.befehlsergebnisse.get(name)
    if ergebnis is None:
        return Pruefung(name, "befehl", sperrend, True, 0, "kein Befehl hinterlegt")
    ausgabe = kuerzen_geschwaerzt(
        ergebnis.ausgabe, AUSGABE_GRENZE, bekannt=eingabe.bekannt, ende=True
    )
    if ergebnis.zeitlimit_erreicht:
        ausgabe = "Zeitlimit erreicht\n" + ausgabe
    bestanden = ergebnis.exit_code == 0 and not ergebnis.zeitlimit_erreicht
    return Pruefung(name, "befehl", sperrend, bestanden, ergebnis.exit_code, ausgabe)


def pruefen(eingabe: Pruefeingabe) -> tuple[Pruefung, ...]:
    """Erst die sperrenden, dann die zusätzlichen Befehle."""
    return (
        *(_eine(eingabe, n, True) for n in eingabe.sperrend),
        *(_eine(eingabe, n, False) for n in eingabe.zusatz),
    )
