"""Tabelle 08 Abschnitt 4: Symbolverlust je Sprache und Sonderfall."""

from collections.abc import Sequence

import pytest

from schwabencode_kern.pruefungen import symbolverlust
from schwabencode_kern.pruefungen.symbole import definitionen, pruefbar
from tests.hilfen.spec_tabelle import zuordnen

# (Fall, Pfad, alt, neu, Aufrufer-Datei, Aufrufer-Text, Treffer erwartet)
FAELLE = [
    (
        "py_umbenannt_mit_aufrufer",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x):\n    return x\n",
        "b.py",
        "y = berechne(2)\n",
        True,
    ),
    (
        "py_umbenannt_ohne_aufrufer",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x):\n    return x\n",
        "b.py",
        "y = 2\n",
        False,
    ),
    (
        "py_klasse_mit_aufrufer",
        "a.py",
        "class Rechner:\n    pass\n",
        "class Zaehler:\n    pass\n",
        "b.py",
        "r = Rechner()\n",
        True,
    ),
    (
        "py_nur_im_kommentar",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x):\n    return x\n",
        "b.py",
        "# berechne war frueher hier\n",
        False,
    ),
    (
        "py_teilwort_zaehlt_nicht",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x):\n    return x\n",
        "b.py",
        "berechnet = 3\n",
        False,
    ),
    (
        "py_aufrufer_in_eigener_datei",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x):\n    return berechne(x)\n",
        "a.py",
        "",
        False,
    ),
    (
        "py_kurzer_name_uebersprungen",
        "a.py",
        "def run(x):\n    return x\n",
        "def rennen(x):\n    return x\n",
        "b.py",
        "run(1)\n",
        False,
    ),
    (
        "py_syntaxfehler_faellt_auf_muster",
        "a.py",
        "def berechne(x):\n    return x\n",
        "def rechne(x:\n",
        "b.py",
        "berechne(1)\n",
        True,
    ),
    (
        "php_funktion",
        "a.php",
        "<?php\nfunction holeKunde($id) {\n}\n",
        "<?php\nfunction ladeKunde($id) {\n}\n",
        "b.php",
        "$k = holeKunde(3);\n",
        True,
    ),
    (
        "php_klasse",
        "a.php",
        "<?php\nclass Warenkorb {\n}\n",
        "<?php\nclass Korb {\n}\n",
        "b.php",
        "$w = new Warenkorb();\n",
        True,
    ),
    (
        "php_kommentar_zeile",
        "a.php",
        "<?php\nfunction holeKunde($id) {\n}\n",
        "<?php\nfunction ladeKunde($id) {\n}\n",
        "b.php",
        "// holeKunde\n",
        False,
    ),
    (
        "js_funktion",
        "a.js",
        "function holeDaten() {\n}\n",
        "function ladeDaten() {\n}\n",
        "b.js",
        "holeDaten();\n",
        True,
    ),
    (
        "js_pfeil",
        "a.ts",
        "const holeDaten = () => 1;\n",
        "const ladeDaten = () => 1;\n",
        "b.ts",
        "holeDaten();\n",
        True,
    ),
    (
        "js_hashzeile_ist_kein_kommentar",
        "a.js",
        "function holeDaten() {\n}\n",
        "function ladeDaten() {\n}\n",
        "b.js",
        "#holeDaten\n",
        True,
    ),
    (
        "js_dollar_praefix_ist_anderer_name",
        "a.js",
        "function holeDaten() {\n}\n",
        "function ladeDaten() {\n}\n",
        "b.js",
        "$holeDaten();\n",
        False,
    ),
    (
        "go_funktion",
        "a.go",
        "func HoleDaten() {\n}\n",
        "func LadeDaten() {\n}\n",
        "b.go",
        "HoleDaten()\n",
        True,
    ),
    (
        "go_methode",
        "a.go",
        "func (s *S) HoleDaten() {\n}\n",
        "func (s *S) LadeDaten() {\n}\n",
        "b.go",
        "s.HoleDaten()\n",
        True,
    ),
    (
        "rb_methode",
        "a.rb",
        "def hole_daten\nend\n",
        "def lade_daten\nend\n",
        "b.rb",
        "hole_daten\n",
        True,
    ),
    (
        "rb_hash_ist_kommentar",
        "a.rb",
        "def hole_daten\nend\n",
        "def lade_daten\nend\n",
        "b.rb",
        "# hole_daten\n",
        False,
    ),
    (
        "java_methode",
        "A.java",
        "class A {\n  void holeDaten() {\n  }\n}\n",
        "class A {\n  void ladeDaten() {\n  }\n}\n",
        "B.java",
        "a.holeDaten();\n",
        True,
    ),
    (
        "java_schleife_ist_kein_symbol",
        "A.java",
        "class A {\n  void holeDaten() {\n    while (x) {\n    }\n  }\n}\n",
        "class A {\n  void holeDaten() {\n  }\n}\n",
        "B.java",
        "while (a)\n",
        False,
    ),
    (
        "andere_sprache_wird_uebersprungen",
        "a.lua",
        "function holeDaten() end\n",
        "x = 1\n",
        "b.lua",
        "holeDaten()\n",
        False,
    ),
]


ENDUNGEN = {".py": 1, ".php": 2, ".go": 4, ".rb": 5}
ENDUNGEN |= {e: 3 for e in (".js", ".ts", ".jsx", ".tsx", ".mjs")}
ENDUNGEN |= {e: 6 for e in (".java", ".kt", ".cs")}


def _zeile_je_endung(_name: str, argumente: Sequence[object]) -> int:
    pfad = str(argumente[0])
    return ENDUNGEN.get(pfad[pfad.rfind(".") :], 7)


@pytest.mark.parametrize(
    ("pfad", "alt", "neu", "aufrufer", "text", "erwartet"),
    zuordnen(
        "08-mechanische-pruefungen.md",
        "## 4. `symbolverlust`",
        [(f[0], f[1:]) for f in FAELLE],
        _zeile_je_endung,
    ),
)
def test_symbolverlust_tabelle(bauen, pfad, alt, neu, aufrufer, text, erwartet):
    repo = {aufrufer: text} if aufrufer != pfad else {}
    eingabe = bauen({pfad: (alt, neu)}, repo=repo)
    ergebnis = symbolverlust.pruefen(eingabe)
    assert (not ergebnis.bestanden) is erwartet, ergebnis.ausgabe
    assert ergebnis.sperrend is True


def test_verschobenes_symbol_ist_kein_verlust(bauen):
    eingabe = bauen(
        {
            "a.py": ("def berechne(x):\n    return x\n", "x = 1\n"),
            "c.py": (None, "def berechne(x):\n    return x\n"),
        },
        repo={"b.py": "berechne(1)\n"},
    )
    assert symbolverlust.pruefen(eingabe).bestanden


def test_geloeschte_datei_zaehlt(bauen):
    eingabe = bauen(
        {"a.py": ("def berechne(x):\n    return x\n", None)}, repo={"b.py": "berechne(1)\n"}
    )
    assert not symbolverlust.pruefen(eingabe).bestanden


def test_ausnahme_in_der_fundzeile(bauen):
    grund = "schwabencode: gewollt symbolverlust — Aufrufer folgt im naechsten Schritt"
    eingabe = bauen(
        {"a.py": ("def berechne(x):\n    return x\n", "x = 1\n")},
        repo={"b.py": f"berechne(1)  # {grund}\n"},
    )
    ergebnis = symbolverlust.pruefen(eingabe)
    assert ergebnis.bestanden
    assert "Begründete Ausnahmen" in ergebnis.ausgabe


def test_ausnahme_in_der_zeile_davor(bauen):
    grund = "# schwabencode: gewollt symbolverlust — Aufrufer folgt im naechsten Schritt\n"
    eingabe = bauen(
        {"a.py": ("def berechne(x):\n    return x\n", "x = 1\n")},
        repo={"b.py": grund + "berechne(1)\n"},
    )
    assert symbolverlust.pruefen(eingabe).bestanden


def test_ausnahme_mit_zu_kurzem_grund_gilt_nicht(bauen):
    eingabe = bauen(
        {"a.py": ("def berechne(x):\n    return x\n", "x = 1\n")},
        repo={"b.py": "berechne(1)  # schwabencode: gewollt symbolverlust — ja\n"},
    )
    assert not symbolverlust.pruefen(eingabe).bestanden


def test_ausnahme_fuer_andere_regel_gilt_nicht(bauen):
    eingabe = bauen(
        {"a.py": ("def berechne(x):\n    return x\n", "x = 1\n")},
        repo={
            "b.py": "berechne(1)  # schwabencode: gewollt geheimnisse — lange Begruendung hier\n"
        },
    )
    assert not symbolverlust.pruefen(eingabe).bestanden


def test_nicht_unterstuetzte_sprache_wird_genannt(bauen):
    eingabe = bauen(
        {"a.lua": ("function holeDaten() end\n", "x = 1\n")}, repo={"b.lua": "holeDaten()\n"}
    )
    ergebnis = symbolverlust.pruefen(eingabe)
    assert ergebnis.bestanden
    assert "Sprache nicht unterstützt: lua" in ergebnis.ausgabe


def test_neue_datei_hat_keinen_verlust(bauen):
    eingabe = bauen({"a.py": (None, "def berechne(x):\n    return x\n")})
    assert symbolverlust.pruefen(eingabe).bestanden


@pytest.mark.parametrize(
    ("name", "erwartet"),
    [
        ("main", False),
        ("init", False),
        ("abc", False),
        ("abcd", True),
        ("setUp", False),
        ("berechne", True),
    ],
)
def test_pruefbar_tabelle(name: str, erwartet: bool) -> None:
    assert pruefbar(name) is erwartet


def test_definitionen_unbekannte_endung_ist_none() -> None:
    assert definitionen("a.xyz", "def f(): pass") is None
