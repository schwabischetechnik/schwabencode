# SPDX-License-Identifier: EUPL-1.2
"""Symbolnamen je Sprache (docs/spec/08 Abschnitt 4), gemeinsam für `symbolverlust` und
`tests_abgeschwaecht`.

Python liest der Parser `ast`, alle anderen Sprachen reguläre Ausdrücke. Die Funktionen werfen
bei keinem Text: was sich nicht lesen lässt, fällt auf das Muster-Verfahren zurück.
"""

import ast
import re
from bisect import bisect_right

Definitionen = dict[str, list[int]]  # Name -> Zeilen (ab 1), in denen er definiert wird


def endung(pfad: str) -> str:
    datei = pfad.rsplit("/", 1)[-1]
    return datei.rsplit(".", 1)[-1].lower() if "." in datei else ""


def _m(*muster: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(m) for m in muster)


_PY_MUSTER = _m(r"\b(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(", r"\bclass\s+([A-Za-z_]\w*)")
_PHP = _m(
    r"\bfunction\s+&?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(",
    r"\b(?:class|interface|trait|enum)\s+([A-Za-z_][A-Za-z0-9_]*)",
)
_JS = _m(
    r"\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(",
    r"\bclass\s+([A-Za-z_$][\w$]*)",
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)",
)
_GO = _m(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(", r"\btype\s+([A-Za-z_]\w*)\s+")
_RB = _m(r"\bdef\s+(?:self\.)?([A-Za-z_]\w*[?!=]?)", r"\b(?:class|module)\s+([A-Z]\w*)")
_JAVA = _m(
    r"\b(?:class|interface|enum|record)\s+([A-Za-z_]\w*)",
    r"\b([A-Za-z_]\w*)\s*\([^;{]*\)\s*(?:throws [^{]+)?\{",
)
_JAVA_SCHLUESSELWOERTER = frozenset({"if", "for", "while", "switch", "catch"})

_MUSTER_JE_ENDUNG: dict[str, tuple[re.Pattern[str], ...]] = {
    "py": _PY_MUSTER,
    "php": _PHP,
    **dict.fromkeys(("js", "ts", "jsx", "tsx", "mjs"), _JS),
    "go": _GO,
    "rb": _RB,
    **dict.fromkeys(("java", "kt", "cs"), _JAVA),
}

# Erstes Argument von it( und test( in JS/TS: so heißen dort Testfälle.
_JS_TESTNAME = re.compile(r"\b(?:it|test)\s*\(\s*(['\"`])(.+?)\1")
_JS_ENDUNGEN = frozenset({"js", "ts", "jsx", "tsx", "mjs"})


def unterstuetzt(pfad: str) -> bool:
    return endung(pfad) in _MUSTER_JE_ENDUNG


def _zeilenanfaenge(text: str) -> list[int]:
    return [0, *(i + 1 for i, c in enumerate(text) if c == "\n")]


def _nummer(anfaenge: list[int], position: int) -> int:
    return bisect_right(anfaenge, position)


def _mit_mustern(text: str, muster: tuple[re.Pattern[str], ...]) -> Definitionen:
    anfaenge = _zeilenanfaenge(text)
    ergebnis: Definitionen = {}
    for regex in muster:
        for m in regex.finditer(text):
            name = m.group(1)
            if muster is _JAVA and name in _JAVA_SCHLUESSELWOERTER:
                continue
            ergebnis.setdefault(name, []).append(_nummer(anfaenge, m.start(1)))
    return ergebnis


def _mit_ast(text: str) -> Definitionen | None:
    try:
        baum = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    ergebnis: Definitionen = {}
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            ergebnis.setdefault(knoten.name, []).append(knoten.lineno)
    return ergebnis


def definitionen(pfad: str, text: str) -> Definitionen | None:
    """Definierte Namen mit Zeilen, oder `None`, wenn die Sprache nicht unterstützt ist."""
    art = endung(pfad)
    muster = _MUSTER_JE_ENDUNG.get(art)
    if muster is None:
        return None
    if art == "py" and (gelesen := _mit_ast(text)) is not None:
        return gelesen
    return _mit_mustern(text, muster)


def test_definitionen(pfad: str, text: str) -> Definitionen:
    """Testfunktionen: Namen, die mit `test` beginnen, und in JS/TS die Namen aus it( und test(."""
    alle = definitionen(pfad, text) or {}
    ergebnis = {n: z for n, z in alle.items() if n.lower().startswith("test")}
    if endung(pfad) in _JS_ENDUNGEN:
        anfaenge = _zeilenanfaenge(text)
        for m in _JS_TESTNAME.finditer(text):
            ergebnis.setdefault(m.group(2), []).append(_nummer(anfaenge, m.start()))
    return ergebnis


def _einrueckung(zeile: str) -> int:
    return len(zeile) - len(zeile.lstrip())


def bereich(zeilen: list[str], start: int) -> tuple[int, int]:
    """Zeilen (ab 1, einschließlich) von Beginn bis Ende einer Funktion.

    Der Rumpf reicht, solange Zeilen tiefer eingerückt sind als die Definitionszeile. Das gilt für
    Python wie für Sprachen mit Klammern, solange der Code üblich eingerückt ist.
    """
    index = start - 1
    tiefe = _einrueckung(zeilen[index])
    ende = index
    for j in range(index + 1, len(zeilen)):
        if not zeilen[j].strip():
            continue
        if _einrueckung(zeilen[j]) <= tiefe:
            break
        ende = j
    return start, ende + 1


# Namen, bei denen der Verlust nichts besagt (zu viele zufällige Treffer): 08 Abschnitt 4.
UEBERSPRUNGENE_NAMEN = frozenset(
    {"main", "init", "__init__", "setUp", "tearDown", "test", "run", "get", "set"}
)
MINDESTLAENGE_NAME = 4


def pruefbar(name: str) -> bool:
    return len(name) >= MINDESTLAENGE_NAME and name not in UEBERSPRUNGENE_NAMEN
