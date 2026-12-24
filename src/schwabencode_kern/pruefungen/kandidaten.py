# SPDX-License-Identifier: EUPL-1.2
"""Prüfung 10: Kandidaten für das Audit, keine Urteile (docs/spec/08 Abschnitt 10).

Die Zeile „Zerstörende Datenbankanweisung“ der Spezifikation liefert `migration` (Abschnitt 6),
hier käme sie ein zweites Mal in den Bericht.
"""

import ast
import re
from collections import defaultdict

from schwabencode_kern.pruefungen.ausnahme import zusammenfassung
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, Zeile, lesen_diff
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.symbole import endung
from schwabencode_kern.pruefungen.tests_abgeschwaecht import ist_testdatei
from schwabencode_kern.pruefungen.typen import Pruefeingabe, Pruefung, Treffer

BLOCKLAENGE = 8
# Jede Suche läuft in der Brücke als Prozess: eine Obergrenze hält den Lauf kurz.
MAX_SUCHEN = 30
MINDESTLAENGE_SUCHZEILE = 6

_ADRESSE = re.compile(
    r"https?://[^\s\"']+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<![\w:/.~$-])/(?:[\w.-]+/)+[\w.-]+"
)
_PLATZHALTER_GROSS = re.compile(r"\b(?:TODO|FIXME|XXX)\b")
_PLATZHALTER_KLEIN = re.compile(
    r"lorem ipsum|foo@example|\bdummy\b|\bplaceholder\b|not implemented|\bpass\s+# ", re.IGNORECASE
)
_LEERER_RUMPF = re.compile(r"(?s)\bfunction\b[^{};]*\{\s*return\s+(?:null|\[\]|\{\});?\s*\}")
_EXCEPT = re.compile(r"^\s*except(?:\s+Exception(?:\s+as\s+\w+)?)?\s*:\s*(pass)?\s*(?:#.*)?$")
_CATCH_LEER = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}")
_CATCH_OFFEN = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*$")
_PHP_UNTERDRUECKT = re.compile(r"(?<![\w@])@\s*(?:\$\w+|[A-Za-z_\\][\w\\]*\s*\()")
_KOMMENTARZEILE = ("*", "//", "/*", "#")
_ZITAT = re.compile(r"\"([^\"\n]+)\"|„([^“”\"\n]+)[“”\"]|“([^”\n]+)”|(?<!\w)'([^'\n]+)'(?!\w)")
_BEISPIELWERT = re.compile(r"[\w.-]{4,}")
_VERGLEICH = re.compile(r"==|\bin\s*\[|\bcase\b")


class _Sammler:
    def __init__(self) -> None:
        self.fundstellen: list[Treffer] = []
        self.werkzeug: list[tuple[str, Treffer]] = []

    def melden(self, ebenen: tuple[str, ...], fund: Treffer) -> None:
        self.fundstellen.append(fund)
        self.werkzeug.extend((e, fund) for e in ebenen)


def _laeufe(zeilen: list[Zeile]) -> list[list[Zeile]]:
    """Zusammenhängende hinzugefügte, nichtleere Zeilen einer Datei."""
    laeufe: list[list[Zeile]] = []
    for z in zeilen:
        if not z.text.strip():
            laeufe.append([])
        elif laeufe and laeufe[-1] and laeufe[-1][-1].nummer == z.nummer - 1:
            laeufe[-1].append(z)
        else:
            laeufe.append([z])
    return [lauf for lauf in laeufe if lauf]


def _klone(
    eingabe: Pruefeingabe, hinzu: dict[str, list[Zeile]], sammler: _Sammler, suchen: list[int]
) -> None:
    for datei, zeilen in hinzu.items():
        for lauf in _laeufe(zeilen):
            _klon_im_lauf(eingabe, datei, lauf, sammler, suchen)


def _klon_im_lauf(
    eingabe: Pruefeingabe, datei: str, lauf: list[Zeile], sammler: _Sammler, suchen: list[int]
) -> None:
    """Fenster aus BLOCKLAENGE Zeilen; gesucht wird nach der ersten Zeile des Fensters.

    Das Fenster wandert durch den Lauf, denn ein Klon beginnt selten genau an der ersten neuen
    Zeile (die Kopfzeile der Funktion heißt anders). Kurze Zeilen wie `}` suchen nicht: sie
    stehen überall und würden die Suchen aufbrauchen.
    """
    for start in range(len(lauf) - BLOCKLAENGE + 1):
        if suchen[0] <= 0:
            return
        erwartet = [z.text.strip() for z in lauf[start : start + BLOCKLAENGE]]
        if len(erwartet[0]) < MINDESTLAENGE_SUCHZEILE:
            continue
        suchen[0] -= 1
        anfang, ende = lauf[start].nummer, lauf[-1].nummer
        for fund in eingabe.suche(erwartet[0]):
            if fund.datei == datei and anfang <= fund.zeile <= ende:
                continue
            inhalt = eingabe.lesen(fund.datei)
            if inhalt is None:
                continue
            stelle = inhalt.split("\n")[fund.zeile - 1 : fund.zeile - 1 + BLOCKLAENGE]
            if [s.strip() for s in stelle] == erwartet:
                text = f"Block entspricht {fund.datei}:{fund.zeile}"
                sammler.melden(("redundanz",), treffer(datei, anfang, text, "code_klon"))
                return


def _adressen_der_zeile(text: str) -> list[str]:
    """Adressen bis ZEILENGRENZE. Ein Treffer, der genau am Suchende endet, kann eine halbierte
    Adresse sein und fällt weg (A823): Er würde selbst Treffertext."""
    return [
        m.group(0)
        for m in _ADRESSE.finditer(text, 0, ZEILENGRENZE)
        if m.end() < ZEILENGRENZE or len(text) <= ZEILENGRENZE
    ]


def _adressen(
    eingabe: Pruefeingabe, hinzu: dict[str, list[Zeile]], sammler: _Sammler, suchen: list[int]
) -> None:
    gesehen: set[tuple[str, str]] = set()
    for datei, zeilen in hinzu.items():
        for z in zeilen:
            for wert in _adressen_der_zeile(z.text):
                if (datei, wert) in gesehen or suchen[0] <= 0:
                    continue
                gesehen.add((datei, wert))
                suchen[0] -= 1
                if any(f.datei != datei and wert in f.text for f in eingabe.suche(wert)):
                    sammler.melden(
                        ("redundanz",), treffer(datei, z.nummer, wert, "doppelte_adresse")
                    )


def _leere_rumpf_zeilen_py(text: str, hinzugefuegt: set[int]) -> list[int]:
    try:
        baum = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    gefunden: list[int] = []
    for knoten in ast.walk(baum):
        if not isinstance(knoten, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        rumpf = [
            k
            for i, k in enumerate(knoten.body)
            if not (i == 0 and isinstance(k, ast.Expr) and isinstance(k.value, ast.Constant))
        ]
        if len(rumpf) != 1 or knoten.lineno not in hinzugefuegt:
            continue
        einzig = rumpf[0]
        leer_rueckgabe = isinstance(einzig, ast.Return) and (
            einzig.value is None
            or (isinstance(einzig.value, ast.Constant) and einzig.value.value is None)
            or (isinstance(einzig.value, ast.List | ast.Dict) and not _hat_inhalt(einzig.value))
        )
        if isinstance(einzig, ast.Pass) or leer_rueckgabe:
            gefunden.append(knoten.lineno)
    return gefunden


def _hat_inhalt(knoten: ast.List | ast.Dict) -> bool:
    return bool(knoten.elts if isinstance(knoten, ast.List) else knoten.keys)


def _platzhalter(eingabe: Pruefeingabe, hinzu: dict[str, list[Zeile]], sammler: _Sammler) -> None:
    for datei, zeilen in hinzu.items():
        if ist_testdatei(datei):
            continue
        for z in zeilen:
            text = z.text
            if _PLATZHALTER_GROSS.search(text, 0, ZEILENGRENZE) or _PLATZHALTER_KLEIN.search(
                text, 0, ZEILENGRENZE
            ):
                sammler.melden(("slop",), treffer(datei, z.nummer, z.text, "platzhalter"))
    for aenderung in eingabe.dateien:
        pfad = aenderung.pfad
        if aenderung.neu is None or ist_testdatei(pfad) or pfad not in hinzu:
            continue
        nummern = {z.nummer for z in hinzu[pfad]}
        zeilen_mit_rumpf: list[int] = []
        if endung(pfad) == "py":
            zeilen_mit_rumpf = _leere_rumpf_zeilen_py(aenderung.neu, nummern)
        else:
            for m in _LEERER_RUMPF.finditer(aenderung.neu):
                nummer = aenderung.neu.count("\n", 0, m.start()) + 1
                if nummer in nummern:
                    zeilen_mit_rumpf.append(nummer)
        for nummer in zeilen_mit_rumpf:
            sammler.melden(("slop",), treffer(pfad, nummer, "Funktion ohne Inhalt", "platzhalter"))


def _verschluckt(hinzu: dict[str, list[Zeile]], sammler: _Sammler) -> None:
    for datei, zeilen in hinzu.items():
        for i, z in enumerate(zeilen):
            text = z.text
            folgezeile = (
                zeilen[i + 1]
                if i + 1 < len(zeilen) and zeilen[i + 1].nummer == z.nummer + 1
                else None
            )
            folge = folgezeile.text.strip() if folgezeile is not None else ""
            g = ZEILENGRENZE
            m = _EXCEPT.match(text, 0, g)
            verschluckt = (m is not None and (m.group(1) is not None or folge == "pass")) or bool(
                _CATCH_LEER.search(text, 0, g) or (_CATCH_OFFEN.search(text, 0, g) and folge == "}")
            )
            if endung(datei) == "php" and not text.strip().startswith(_KOMMENTARZEILE):
                verschluckt = verschluckt or _PHP_UNTERDRUECKT.search(text, 0, g) is not None
            if verschluckt:
                sammler.melden(
                    ("slop", "logik"), treffer(datei, z.nummer, z.text, "verschluckter_fehler")
                )


def _beispielwerte(eingabe: Pruefeingabe, hinzu: dict[str, list[Zeile]], sammler: _Sammler) -> None:
    werte = {
        g
        for m in _ZITAT.finditer(eingabe.aufgabentext, 0, ZEILENGRENZE)
        for g in m.groups()
        if g is not None and _BEISPIELWERT.fullmatch(g)
    }
    if not werte:
        return
    for datei, zeilen in hinzu.items():
        if ist_testdatei(datei):
            continue
        for z in zeilen:
            text = z.text
            if not _VERGLEICH.search(text, 0, ZEILENGRENZE):
                continue
            for wert in sorted(werte):
                if re.compile(rf"(?<!\w){re.escape(wert)}(?!\w)").search(text, 0, ZEILENGRENZE):
                    sammler.melden(
                        ("logik", "slop"), treffer(datei, z.nummer, z.text, "beispielwert")
                    )
                    break


def pruefen(eingabe: Pruefeingabe) -> Pruefung:
    diff = lesen_diff(eingabe.diff)
    hinzu: dict[str, list[Zeile]] = defaultdict(list)
    for z in diff.zeilen:
        if z.art == "+":
            hinzu[z.datei].append(z)
    sammler = _Sammler()
    suchen = [MAX_SUCHEN]
    _klone(eingabe, hinzu, sammler, suchen)
    _adressen(eingabe, hinzu, sammler, suchen)
    _platzhalter(eingabe, hinzu, sammler)
    _verschluckt(hinzu, sammler)
    _beispielwerte(eingabe, hinzu, sammler)
    return Pruefung(
        "kandidaten",
        "muster",
        False,
        True,
        0,
        zusammenfassung(sammler.fundstellen, leer="keine Kandidaten"),
        tuple(sammler.fundstellen),
        tuple(sammler.werkzeug),
    )
