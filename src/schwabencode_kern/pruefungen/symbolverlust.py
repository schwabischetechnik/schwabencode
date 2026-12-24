# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 4: Symbole, die verschwunden sind und anderswo noch benutzt werden (08 Abschnitt 4)."""

import re
from collections.abc import Callable

from schwabencode_kern.pruefungen.ausnahme import ist_begruendete_ausnahme, zusammenfassung
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.symbole import definitionen, endung, pruefbar
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

_REGELN = {"symbolverlust"}
_SLASH = ("//", "/*", "* ", "*/")
_NUR_SLASH = frozenset({"js", "ts", "jsx", "tsx", "mjs", "go", "java", "kt", "cs"})


def _ist_kommentar(text: str, art: str) -> bool:
    gekuerzt = text.strip()
    if art not in ("py", "rb") and gekuerzt.startswith(_SLASH):
        return True
    return art not in _NUR_SLASH and gekuerzt.startswith("#")


def _mit_ausnahme(fund: Treffer, lesen: Callable[[str], str | None]) -> bool:
    """Ausweg in der Fundzeile oder der Zeile davor, gelesen aus dem neuen Stand der Datei."""
    if ist_begruendete_ausnahme(fund.text, _REGELN):
        return True
    inhalt = lesen(fund.datei)
    if inhalt is None:
        return False
    zeilen = inhalt.split("\n")
    nachbarn = zeilen[max(fund.zeile - 2, 0) : fund.zeile]
    return any(ist_begruendete_ausnahme(z, _REGELN) for z in nachbarn)


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    verschwunden: dict[str, set[str]] = {}
    neu_vorhanden: set[str] = set()
    nicht_unterstuetzt: set[str] = set()
    for aenderung in eingabe.dateien:
        neu = (
            definitionen(aenderung.pfad, aenderung.neu) if aenderung.neu is not None else {}
        ) or {}
        neu_vorhanden.update(neu)
        if aenderung.alt is None:
            continue
        alt = definitionen(aenderung.pfad, aenderung.alt)
        if alt is None:
            nicht_unterstuetzt.add(endung(aenderung.pfad) or aenderung.pfad)
            continue
        verschwunden[aenderung.pfad] = {n for n in alt if n not in neu and pruefbar(n)}

    verstoesse: list[Treffer] = []
    ausnahmen: list[Treffer] = []
    for pfad, namen in sorted(verschwunden.items()):
        # Ein Name, der in einer anderen geänderten Datei neu steht, ist verschoben, nicht verloren.
        for name in sorted(namen - neu_vorhanden):
            wort = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
            for fund in eingabe.suche(name):
                if fund.datei == pfad or not wort.search(fund.text):
                    continue
                if _ist_kommentar(fund.text, endung(fund.datei)):
                    continue
                ergebnis = treffer(fund.datei, fund.zeile, fund.text, f"symbolverlust:{name}")
                (ausnahmen if _mit_ausnahme(fund, eingabe.lesen) else verstoesse).append(ergebnis)
    hinweise = [f"Sprache nicht unterstützt: {e}" for e in sorted(nicht_unterstuetzt)]
    bestanden = not verstoesse
    return Pruefung(
        "symbolverlust",
        "vergleich",
        True,
        bestanden,
        0 if bestanden else 1,
        zusammenfassung(verstoesse, ausnahmen, hinweise),
        tuple(verstoesse),
    )
