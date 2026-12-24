# SPDX-License-Identifier: EUPL-1.2
"""Das Netz am Ausgang setzt nie allein auf geschwärztem Text an (K9b S2a C2g, A1075, A1083).

Leitstand 15.12.: Das Netz entscheidet über die Fundspannen des ROHEN Texts. Ein Rescan des
geschwärzten Texts darf nie allein freigeben, denn die Schwärzung ändert den Kontext, von dem
die Suche abhängt (Codex C2f 1). Geschwärzt und geprüft wird darum über
`geheimnisse.schwaerzen_und_pruefen`.

Ob ein Text vorher geschwärzt wurde, ist per AST über Module nicht entscheidbar. Deshalb steht
jede Stelle in `src/`, die `ausgang_pruefen` nennt, mit Grund in `ERLAUBT`. Gezählt werden
Name, Attribut und Import (auch mit Alias). Eine neue Stelle ist rot, bis sie mit Grund
eingetragen ist, etwa „gebauter Request, nie geschwärzt“. Ein Eintrag ohne Fund ist ebenfalls
rot.
"""

import ast
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
NAME = "ausgang_pruefen"
GEHEIMNISSE = "src/schwabencode_kern/pruefungen/geheimnisse.py"

ERLAUBT: dict[tuple[str, str], str] = {
    (GEHEIMNISSE, "schwaerzen_und_pruefen"): (
        "das Netz über die Rohspannen, der Rescan der Ausgabe kommt nur hinzu"
    ),
}


def stellen(quelle: str, datei: str) -> list[tuple[str, str]]:
    """Jede Nennung von `ausgang_pruefen` als (Datei, umschließende Funktion oder `<modul>`),
    ohne die Definition selbst."""
    funde: list[tuple[str, str]] = []

    def besuche(knoten: ast.AST, funktion: str) -> None:
        for kind in ast.iter_child_nodes(knoten):
            if isinstance(kind, (ast.FunctionDef, ast.AsyncFunctionDef)):
                besuche(kind, kind.name)
                continue
            if isinstance(kind, ast.Name) and kind.id == NAME:
                funde.append((datei, funktion))
            elif isinstance(kind, ast.Attribute) and kind.attr == NAME:
                funde.append((datei, funktion))
            elif isinstance(kind, (ast.Import, ast.ImportFrom)):
                namen = {a.name.rsplit(".", 1)[-1] for a in kind.names}
                if NAME in namen:
                    funde.append((datei, funktion))
            besuche(kind, funktion)

    besuche(ast.parse(quelle), "<modul>")
    return funde


def _alle() -> list[tuple[str, str]]:
    funde: list[tuple[str, str]] = []
    for pfad in sorted((WURZEL / "src").rglob("*.py")):
        rel = pfad.relative_to(WURZEL).as_posix()
        if "/migrations/" not in rel:
            funde += stellen(pfad.read_text(encoding="utf-8"), rel)
    return funde


def test_ausgang_pruefen_nur_an_erlaubten_stellen() -> None:
    assert sorted({f for f in _alle() if f not in ERLAUBT}) == []


def test_jeder_eintrag_findet_seine_stelle() -> None:
    assert sorted(set(ERLAUBT) - set(_alle())) == []


def test_positivkontrolle_rescan_wird_gemeldet() -> None:
    direkt = "def f(t, b):\n    ausgang_pruefen([schwaerzen(t)], bekannt=b)\n"
    attribut = "def f(t, b):\n    geheimnisse.ausgang_pruefen([schwaerzen(t)], bekannt=b)\n"
    alias = (
        "from schwabencode_kern.pruefungen.geheimnisse import ausgang_pruefen as netz\n"
        "def f(t, b):\n    netz([schwaerzen(t)], bekannt=b)\n"
    )
    assert stellen(direkt, "x.py") == [("x.py", "f")]
    assert stellen(attribut, "x.py") == [("x.py", "f")]
    assert stellen(alias, "x.py") == [("x.py", "<modul>")]
