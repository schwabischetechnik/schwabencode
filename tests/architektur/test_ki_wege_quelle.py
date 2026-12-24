# SPDX-License-Identifier: EUPL-1.2
"""Wächter K10 (A800): Im Betrieb kommt die Menge der KI-Wege immer aus der Positivliste der
Brücke. Jeder `Dienst(`-Aufruf unter src/ übergibt `ki_wege=platz.KENNUNGEN`, und die Datei
importiert `platz` aus `schwabencode_web.laeufe`. Keine Kopie der Liste, kein zweiter Ort.

Der Wächter schützt vor versehentlicher Umgehung (Import-Alias, Umbenennung über Zuweisung,
Walross oder Tupel, Zuweisung oder Import von `KENNUNGEN`), nicht vor absichtlicher
(`partial(Dienst, …)`, Unterklasse, Tupel mit `*`, ein danach umgebundenes `platz`, Bindungen
über Gültigkeitsbereiche hinweg). Ein solcher Dienst ohne
Menge wirft beim ersten Gebrauch `KiWegeFehlen`. Eine abweichende Menge in `dienst_fuer` fängt der
Laufzeit-Wächter in tests/web/test_ki_wege_web.py."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"


def _bindungen(baum: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """Paare (gebundener Name, Wert) aus Zuweisung, annotierter Zuweisung und Walross; Tupel und
    Listen ohne `*` paarweise, ein Walross als Wert zählt mit seinem Wert. Ein Attribut als Ziel
    zählt mit seinem Namen (`self.f = …` → `f`)."""
    for k in ast.walk(baum):
        if isinstance(k, ast.Assign):
            paare = [(z, k.value) for z in k.targets]
        elif isinstance(k, (ast.AnnAssign, ast.NamedExpr)) and k.value is not None:
            paare = [(k.target, k.value)]
        else:
            continue
        while paare:
            ziel, wert = paare.pop()
            while isinstance(wert, ast.NamedExpr):
                wert = wert.value
            if isinstance(ziel, (ast.Tuple, ast.List)) and isinstance(wert, (ast.Tuple, ast.List)):
                if not any(isinstance(e, ast.Starred) for e in (*ziel.elts, *wert.elts)):
                    paare.extend(zip(ziel.elts, wert.elts, strict=False))
            elif isinstance(ziel, ast.Name):
                yield ziel.id, wert
            elif isinstance(ziel, ast.Attribute):
                yield ziel.attr, wert


def _nennt(ausdruck: ast.expr, namen: set[str]) -> bool:
    """`ausdruck` ist einer der Namen, als Name oder als Attribut (`modul.Dienst`, `self.f`)."""
    return (isinstance(ausdruck, ast.Name) and ausdruck.id in namen) or (
        isinstance(ausdruck, ast.Attribute) and ausdruck.attr in namen
    )


def _dienst_namen(baum: ast.AST) -> set[str]:
    """`Dienst`, jeder Alias eines importierten `Dienst` (aus jedem Modul, auch relativ) und jeder
    Name, an den einer dieser Namen gebunden wird (`_bindungen`), bis nichts mehr dazukommt."""
    namen = {"Dienst"}
    for k in ast.walk(baum):
        if isinstance(k, ast.ImportFrom):
            namen |= {n.asname for n in k.names if n.name == "Dienst" and n.asname}
    bindungen = list(_bindungen(baum))
    while True:
        dazu = {z for z, wert in bindungen if z not in namen and _nennt(wert, namen)}
        if not dazu:
            return namen
        namen |= dazu


def _ist_dienst(k: ast.Call, namen: set[str]) -> bool:
    return _nennt(k.func, namen)


def _platz_importiert(baum: ast.AST) -> bool:
    return any(
        isinstance(k, ast.ImportFrom)
        and k.module == "schwabencode_web.laeufe"
        and any(n.name == "platz" and n.asname is None for n in k.names)
        for k in ast.walk(baum)
    )


def _aufrufe_in(baum: ast.AST) -> list[tuple[int, ast.expr | None]]:
    namen = _dienst_namen(baum)
    return [
        (k.lineno, next((kw.value for kw in k.keywords if kw.arg == "ki_wege"), None))
        for k in ast.walk(baum)
        if isinstance(k, ast.Call) and _ist_dienst(k, namen)
    ]


def _falsche_aufrufe(baum: ast.AST) -> list[int]:
    """Zeilen der `Dienst(`-Aufrufe, die nicht `ki_wege=platz.KENNUNGEN` übergeben."""
    importiert = _platz_importiert(baum)
    return [
        zeile
        for zeile, wert in _aufrufe_in(baum)
        if not (
            importiert
            and isinstance(wert, ast.Attribute)
            and wert.attr == "KENNUNGEN"
            and isinstance(wert.value, ast.Name)
            and wert.value.id == "platz"
        )
    ]


def _kennungen_gebunden(baum: ast.AST) -> bool:
    """`KENNUNGEN` wird zugewiesen (Name oder Attribut im Kontext Store: auch annotiert, `|=`, im
    Tupel, Walross, Attribut eines anderen Moduls) oder unter diesem Namen importiert, außer aus
    platz selbst. Parameter, `except … as` und Definitionen gleichen Namens zählen nicht: Sie sind
    keine Kopie der Liste."""
    return any(
        (isinstance(k, ast.Name) and k.id == "KENNUNGEN" and isinstance(k.ctx, ast.Store))
        or (isinstance(k, ast.Attribute) and k.attr == "KENNUNGEN" and isinstance(k.ctx, ast.Store))
        or _kennungen_importiert(k)
        for k in ast.walk(baum)
    )


def _kennungen_importiert(k: ast.AST) -> bool:
    """Ein Import bindet den Namen `KENNUNGEN`, und es ist nicht `KENNUNGEN` aus platz selbst."""
    if not isinstance(k, (ast.Import, ast.ImportFrom)):
        return False
    aus_platz = isinstance(k, ast.ImportFrom) and (
        k.module == "schwabencode_web.laeufe.platz" or (k.level > 0 and k.module == "platz")
    )
    return any(
        (n.asname or n.name) == "KENNUNGEN" and not (aus_platz and n.name == "KENNUNGEN")
        for n in k.names
    )


def _baeume() -> list[tuple[str, ast.AST]]:
    return [
        (str(datei.relative_to(SRC)), ast.parse(datei.read_text(encoding="utf-8")))
        for datei in sorted(SRC.rglob("*.py"))
    ]


def test_jeder_dienst_in_src_bekommt_die_positivliste() -> None:
    baeume = _baeume()
    # Positivkontrolle der Suche
    assert any(_aufrufe_in(baum) for _, baum in baeume), "kein Dienst-Aufruf unter src/"
    falsch = [f"{rel}:{zeile}" for rel, baum in baeume for zeile in _falsche_aufrufe(baum)]
    assert falsch == []


def test_die_positivliste_steht_nur_in_platz() -> None:
    """Kein zweiter Ort: Außerhalb von platz.py wird `KENNUNGEN` nicht gebunden."""
    orte = [rel for rel, baum in _baeume() if _kennungen_gebunden(baum)]
    assert orte == ["schwabencode_web/laeufe/platz.py"]


# --- Gegenproben (Review C2 B2, Plan-Review C2): Quellen, die der Wächter finden muss -------------


@pytest.mark.parametrize(
    "quelle",
    [
        "from schwabencode_kern.dienst import Dienst as KernDienst\nKernDienst(speicher)\n",
        "from schwabencode_kern.dienst import Dienst\nAndererDienst = Dienst\nAndererDienst(s)\n",
        "from .dienst import Dienst as D\nD(s)\n",
        "from schwabencode_web.aufgaben.speicher import Dienst as D\nD(s)\n",
        "X: type = Dienst\nX(s)\n",
        "(X := Dienst)\nX(s)\n",
        "X, Y = Dienst, 1\nX(s)\n",
        "from schwabencode_kern import dienst\nX = dienst.Dienst\nX(s)\n",
        "self.f = Dienst\nself.f(s)\n",
    ],
)
def test_waechter_findet_umbenannten_dienst_ohne_menge(quelle: str) -> None:
    assert _falsche_aufrufe(ast.parse(quelle)) == [len(quelle.splitlines())]


def test_waechter_laesst_umbenannten_dienst_mit_positivliste_durch() -> None:
    quelle = (
        "from schwabencode_web.laeufe import platz\n"
        "from schwabencode_kern.dienst import Dienst as KernDienst\n"
        "KernDienst(speicher, ki_wege=platz.KENNUNGEN)\n"
    )
    assert _aufrufe_in(ast.parse(quelle)) != []
    assert _falsche_aufrufe(ast.parse(quelle)) == []


def test_waechter_findet_dienst_hinter_walross_als_wert() -> None:
    assert _falsche_aufrufe(ast.parse("X = (Y := Dienst)\nX(s)\n")) == [2]


def test_waechter_paart_tupel_mit_stern_nicht() -> None:
    """Mit `*` ist die Zuordnung nach Position falsch; keine Paarung, also kein Fehlalarm."""
    assert _falsche_aufrufe(ast.parse("*_, X = 1, Dienst, 2\nX(s)\n")) == []


@pytest.mark.parametrize(
    "quelle",
    [
        "KENNUNGEN = frozenset()\n",
        "KENNUNGEN: frozenset[str] = frozenset()\n",
        "platz.KENNUNGEN = frozenset()\n",
        "KENNUNGEN, rest = frozenset(), 1\n",
        "KENNUNGEN |= {'triage'}\n",
        "(KENNUNGEN := frozenset())\n",
        "from andere import MENGE as KENNUNGEN\n",
        "from schwabencode_web.laeufe.platz import ANDERE as KENNUNGEN\n",
    ],
)
def test_waechter_findet_zuweisung_und_import_von_kennungen(quelle: str) -> None:
    assert _kennungen_gebunden(ast.parse(quelle))


def test_waechter_lesen_ist_keine_bindung() -> None:
    quelle = (
        "from schwabencode_web.laeufe.platz import KENNUNGEN\nf(platz.KENNUNGEN)\nx = KENNUNGEN\n"
    )
    assert not _kennungen_gebunden(ast.parse(quelle))
    assert not _kennungen_gebunden(ast.parse("from .platz import KENNUNGEN\n"))
