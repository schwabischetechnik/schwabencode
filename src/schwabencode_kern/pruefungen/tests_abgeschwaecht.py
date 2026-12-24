# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 5: Tests, die entfernt oder aufgeweicht wurden (08 Abschnitt 5)."""

import re

from schwabencode_kern.pruefungen.ausnahme import im_umfeld, zusammenfassung
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, Diff, lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.symbole import bereich, test_definitionen
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

TESTDATEI = re.compile(
    r"(?:^|/)tests?/|(?:^|/)spec/|(?:^|/)__tests__/|(?:^|/)test_[^/]*\.py$"
    r"|[^/]*_test\.(?:py|go)$|[^/]*Test\.(?:php|java|kt|cs)$"
    r"|[^/]*\.(?:test|spec)\.(?:js|ts|jsx|tsx|mjs)$|[^/]*_spec\.rb$"
)
_PRUEFZEILE = re.compile(r"\bassert\w*\b|\bexpect\s*\(|->assert\w+\(|\bshould\b|\brequire\.\w+\(")
_GLEICHHEIT = re.compile(r"==|\bassertEqual|\bassertSame|\btoBe\(|\btoEqual\(")
_NUR_WAHRHEIT = re.compile(r"\bassertTrue|\bassertNotNull|\btoBeTruthy|\btoBeDefined|is not None")
_UEBERSPRUNGEN = re.compile(
    r"@pytest\.mark\.skip|@unittest\.skip|pytest\.skip\(|markTestSkipped|markTestIncomplete"
    r"|\b(?:it|test|describe)\.skip\(|\bx(?:it|describe)\(|@Ignore|@Disabled|\bt\.Skip\("
)
_REGELN = {
    "tests_abgeschwaecht",
    "test_entfernt",
    "pruefung_entfernt",
    "test_uebersprungen",
    "pruefung_aufgeweicht",
}


def ist_testdatei(pfad: str) -> bool:
    return TESTDATEI.search(pfad) is not None


def _ist_pruefzeile(text: str) -> bool:
    return _PRUEFZEILE.search(text, 0, ZEILENGRENZE) is not None


def _erste_entfernte(diff: Diff, datei: str, name: str | None) -> int | None:
    """Index der ersten entfernten Zeile der Datei mit dem Namen (ohne Namen: einer Prüfzeile)."""
    for index, z in enumerate(diff.zeilen):
        if z.datei == datei and z.art == "-":
            if (name in z.text) if name is not None else _ist_pruefzeile(z.text):
                return index
    return None


def _pruefzeilen_je_name(pfad: str, text: str) -> dict[str, int]:
    zeilen = text.split("\n")
    ergebnis: dict[str, int] = {}
    for name, starts in test_definitionen(pfad, text).items():
        for start in starts:
            von, bis = bereich(zeilen, start)
            anzahl = sum(1 for z in zeilen[von - 1 : bis] if _ist_pruefzeile(z))
            ergebnis[name] = ergebnis.get(name, 0) + anzahl
    return ergebnis


def _ist_verschoben(pfad: str, alt: str, neue_pruefzeilen: dict[str, int]) -> bool:
    """Steht jeder Test der gelöschten Datei mit mindestens ebenso vielen Prüfzeilen in einer
    neu angelegten Testdatei derselben Änderung? Dann wurde die Datei verschoben, nicht gelöscht
    (der Diff liefert ohne Umbenennungserkennung Löschen plus Anlegen)."""
    vorher = _pruefzeilen_je_name(pfad, alt)
    return bool(vorher) and all(neue_pruefzeilen.get(n, -1) >= c for n, c in vorher.items())


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    diff = lesen_diff(eingabe.diff)
    erlaubt = {d for schritt in eingabe.plan if schritt.art == "test" for d in schritt.dateien}
    verstoesse: list[Treffer] = []
    ausnahmen: list[Treffer] = []

    def melden(index: int | None, ergebnis: Treffer) -> None:
        mit = index is not None and im_umfeld(diff.zeilen, index, _REGELN)
        (ausnahmen if mit else verstoesse).append(ergebnis)

    neue_pruefzeilen: dict[str, int] = {}
    for a in eingabe.dateien:
        if a.alt is None and a.neu is not None and ist_testdatei(a.pfad):
            for name, anzahl in _pruefzeilen_je_name(a.pfad, a.neu).items():
                neue_pruefzeilen[name] = neue_pruefzeilen.get(name, 0) + anzahl

    for aenderung in eingabe.dateien:
        pfad = aenderung.pfad
        if not ist_testdatei(pfad) or aenderung.alt is None:
            continue
        if aenderung.neu is None:
            if _ist_verschoben(aenderung.pfad, aenderung.alt, neue_pruefzeilen):
                continue
            melden(
                _erste_entfernte(diff, pfad, None),
                treffer(pfad, 0, "Testdatei gelöscht", "test_entfernt"),
            )
            continue
        alt = _pruefzeilen_je_name(pfad, aenderung.alt)
        neu = _pruefzeilen_je_name(pfad, aenderung.neu)
        for name in sorted(alt.keys() - neu.keys()):
            melden(
                _erste_entfernte(diff, pfad, name),
                treffer(
                    pfad, 0, f"Testfunktion {name} fehlt in der neuen Fassung", "test_entfernt"
                ),
            )
        if pfad in erlaubt:
            continue
        for name in sorted(alt.keys() & neu.keys()):
            if neu[name] < alt[name]:
                text = f"{name}: Prüfzeilen {alt[name]} -> {neu[name]}"
                melden(
                    _erste_entfernte(diff, pfad, None), treffer(pfad, 0, text, "pruefung_entfernt")
                )

    for index, z in enumerate(diff.zeilen):
        if (
            z.art == "+"
            and ist_testdatei(z.datei)
            and _UEBERSPRUNGEN.search(z.text, 0, ZEILENGRENZE)
        ):
            melden(index, treffer(z.datei, z.nummer, z.text, "test_uebersprungen"))

    for block in sorted({z.block for z in diff.zeilen if z.block}):
        indizes = [i for i, z in enumerate(diff.zeilen) if z.block == block]
        datei = diff.zeilen[indizes[0]].datei
        if not ist_testdatei(datei) or datei in erlaubt:
            continue
        entfernt = [
            i for i in indizes if diff.zeilen[i].art == "-" and _ist_pruefzeile(diff.zeilen[i].text)
        ]
        hinzu = [
            i for i in indizes if diff.zeilen[i].art == "+" and _ist_pruefzeile(diff.zeilen[i].text)
        ]
        for alt_i, neu_i in zip(entfernt, hinzu, strict=False):
            alt_z, neu_z = diff.zeilen[alt_i], diff.zeilen[neu_i]
            if (
                _GLEICHHEIT.search(alt_z.text, 0, ZEILENGRENZE)
                and _NUR_WAHRHEIT.search(neu_z.text, 0, ZEILENGRENZE)
                and not _GLEICHHEIT.search(neu_z.text, 0, ZEILENGRENZE)
            ):
                melden(neu_i, treffer(datei, neu_z.nummer, neu_z.text, "pruefung_aufgeweicht"))

    bestanden = not verstoesse
    return Pruefung(
        "tests_abgeschwaecht",
        "vergleich",
        True,
        bestanden,
        0 if bestanden else 1,
        zusammenfassung(verstoesse, ausnahmen),
        tuple(verstoesse),
    )
