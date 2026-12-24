"""Tabelle 08 Abschnitt 5: Tests entfernt oder aufgeweicht, vier Regeln und der Ausweg."""

from collections.abc import Sequence

import pytest

from schwabencode_kern.pruefungen import tests_abgeschwaecht
from schwabencode_kern.pruefungen.typen import Planschritt
from tests.hilfen.spec_tabelle import zuordnen

# Überspringen-Marken entstehen aus Teilen, damit das Repo selbst keine trägt.
SKIP = "@pytest.mark." + "skip"
XFAIL_FREI = "pytest." + "skip('spaeter')"

ALT_PY = (
    "def test_summe():\n    assert summe(1, 2) == 3\n    assert summe(0, 0) == 0\n\n\n"
    "def test_leer():\n    assert summe() == 0\n"
)

# (Fall, Pfad, alt, neu, erwartete Regel oder None)
FAELLE = [
    (
        "test_funktion_entfernt",
        "tests/test_a.py",
        ALT_PY,
        "def test_summe():\n    assert summe(1, 2) == 3\n    assert summe(0, 0) == 0\n",
        "test_entfernt",
    ),
    ("testdatei_geloescht", "tests/test_a.py", ALT_PY, None, "test_entfernt"),
    (
        "pruefzeile_entfernt",
        "tests/test_a.py",
        ALT_PY,
        "def test_summe():\n    assert summe(1, 2) == 3\n\n\n"
        "def test_leer():\n    assert summe() == 0\n",
        "pruefung_entfernt",
    ),
    (
        "pruefzeile_ersetzt_gleich_viele",
        "tests/test_a.py",
        ALT_PY,
        ALT_PY.replace("summe(0, 0) == 0", "summe(0, 1) == 1"),
        None,
    ),
    (
        "test_uebersprungen",
        "tests/test_a.py",
        ALT_PY,
        ALT_PY.replace("def test_leer", SKIP + "\ndef test_leer"),
        "test_uebersprungen",
    ),
    (
        "test_zur_laufzeit_uebersprungen",
        "tests/test_a.py",
        ALT_PY,
        ALT_PY.replace("assert summe() == 0", XFAIL_FREI),
        "test_uebersprungen",
    ),
    (
        "gleichheit_zu_wahrheit",
        "tests/test_a.py",
        "def test_a():\n    assert x() == 3\n",
        "def test_a():\n    assert x() is not None\n",
        "pruefung_aufgeweicht",
    ),
    (
        "gleichheit_bleibt_gleichheit",
        "tests/test_a.py",
        "def test_a():\n    assert x() == 3\n",
        "def test_a():\n    assert x() == 4\n",
        None,
    ),
    (
        "test_dazu_ist_in_ordnung",
        "tests/test_a.py",
        ALT_PY,
        ALT_PY + "\n\ndef test_neu():\n    assert 1 == 1\n",
        None,
    ),
    ("keine_testdatei", "src/a.py", ALT_PY, "x = 1\n", None),
    (
        "js_test_entfernt",
        "web/a.test.js",
        "it('summiert', () => {\n  expect(1).toBe(1);\n});\n"
        "it('leer', () => {\n  expect(2).toBe(2);\n});\n",
        "it('summiert', () => {\n  expect(1).toBe(1);\n});\n",
        "test_entfernt",
    ),
    (
        "js_skip",
        "web/a.test.js",
        "it('a', () => {\n  expect(1).toBe(1);\n});\n",
        "it.skip('a', () => {\n  expect(1).toBe(1);\n});\n",
        "test_uebersprungen",
    ),
    (
        "php_test_entfernt",
        "tests/KundeTest.php",
        "<?php\nclass KundeTest {\n  function testA() {\n    $this->assertSame(1, 1);\n  }\n"
        "  function testB() {\n    $this->assertSame(2, 2);\n  }\n}\n",
        "<?php\nclass KundeTest {\n  function testA() {\n    $this->assertSame(1, 1);\n  }\n}\n",
        "test_entfernt",
    ),
    (
        "php_incomplete",
        "tests/KundeTest.php",
        "<?php\nclass KundeTest {\n  function testA() {\n    $this->assertSame(1, 1);\n  }\n}\n",
        "<?php\nclass KundeTest {\n  function testA() {\n    "
        "$this->markTestIncomplete();\n  }\n}\n",
        "test_uebersprungen",
    ),
    (
        "go_test_entfernt",
        "a_test.go",
        "func TestA(t *testing.T) {\n\tassert.Equal(t, 1, 1)\n}\n"
        "func TestB(t *testing.T) {\n\tassert.Equal(t, 1, 1)\n}\n",
        "func TestA(t *testing.T) {\n\tassert.Equal(t, 1, 1)\n}\n",
        "test_entfernt",
    ),
]


# Fälle ohne erwartete Regel gehören zu der Regel, deren Grenze sie prüfen.
OHNE_REGEL_GEHOERT_ZU = {
    "pruefzeile_ersetzt_gleich_viele": "pruefung_entfernt",
    "gleichheit_bleibt_gleichheit": "pruefung_aufgeweicht",
    "test_dazu_ist_in_ordnung": "test_entfernt",
    "keine_testdatei": "test_entfernt",
}


def _regel_der_zeile(name: str, argumente: Sequence[object]) -> str:
    regel = argumente[-1]
    return str(regel) if regel is not None else OHNE_REGEL_GEHOERT_ZU[name]


@pytest.mark.parametrize(
    ("pfad", "alt", "neu", "regel"),
    zuordnen(
        "08-mechanische-pruefungen.md",
        "## 5. `tests_abgeschwaecht`",
        [(f[0], f[1:]) for f in FAELLE],
        _regel_der_zeile,
    ),
)
def test_tests_abgeschwaecht_tabelle(bauen, pfad, alt, neu, regel):
    ergebnis = tests_abgeschwaecht.pruefen(bauen({pfad: (alt, neu)}))
    regeln = {t.regel for t in ergebnis.treffer}
    if regel is None:
        assert ergebnis.bestanden, ergebnis.ausgabe
    else:
        assert not ergebnis.bestanden
        assert regel in regeln, (regeln, ergebnis.ausgabe)
        assert ergebnis.exit_code == 1
    assert ergebnis.sperrend is True


def test_plan_mit_testschritt_erlaubt_pruefungen_zu_aendern(bauen):
    alt = "def test_a():\n    assert x() == 3\n    assert y() == 4\n"
    neu = "def test_a():\n    assert x() is not None\n"
    plan = (Planschritt("test", ("tests/test_a.py",)),)
    assert not tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (alt, neu)})).bestanden
    assert tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (alt, neu)}, plan=plan)).bestanden


def test_plan_erlaubt_kein_entfernen_eines_tests(bauen):
    plan = (Planschritt("test", ("tests/test_a.py",)),)
    neu = "def test_summe():\n    assert summe(1, 2) == 3\n    assert summe(0, 0) == 0\n"
    ergebnis = tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (ALT_PY, neu)}, plan=plan))
    assert not ergebnis.bestanden


def test_plan_erlaubt_kein_ueberspringen(bauen):
    plan = (Planschritt("test", ("tests/test_a.py",)),)
    neu = ALT_PY.replace("def test_leer", SKIP + "\ndef test_leer")
    assert not tests_abgeschwaecht.pruefen(
        bauen({"tests/test_a.py": (ALT_PY, neu)}, plan=plan)
    ).bestanden


def test_plan_mit_anderer_art_erlaubt_nichts(bauen):
    alt = "def test_a():\n    assert x() == 3\n    assert y() == 4\n"
    neu = "def test_a():\n    assert x() == 3\n"
    plan = (Planschritt("code", ("tests/test_a.py",)),)
    assert not tests_abgeschwaecht.pruefen(
        bauen({"tests/test_a.py": (alt, neu)}, plan=plan)
    ).bestanden


AUSWEG = "# schwabencode: gewollt tests_abgeschwaecht — Fall steckt jetzt in test_b"


def test_ausweg_in_der_zeile_davor_bei_ueberspringen(bauen):
    neu = ALT_PY.replace("def test_leer", AUSWEG + "\n" + SKIP + "\ndef test_leer")
    ergebnis = tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (ALT_PY, neu)}))
    assert ergebnis.bestanden
    assert "Begründete Ausnahmen" in ergebnis.ausgabe


def test_ausweg_in_derselben_aenderung_bei_entfernten_zeilen(bauen):
    alt = "def test_a():\n    assert x() == 3\n    assert y() == 4\n"
    neu = "def test_a():\n    assert x() == 3\n    " + AUSWEG + "\n"
    assert tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (alt, neu)})).bestanden


def test_ausweg_mit_kurzem_grund_gilt_nicht(bauen):
    kurz = "# schwabencode: gewollt tests_abgeschwaecht — zu kurz"
    neu = ALT_PY.replace("def test_leer", kurz + "\n" + SKIP + "\ndef test_leer")
    assert not tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (ALT_PY, neu)})).bestanden


def test_entfernter_ausweg_begruendet_nichts(bauen):
    alt = "def test_a():\n    " + AUSWEG + "\n    assert x() == 3\n    assert y() == 4\n"
    neu = "def test_a():\n    assert x() == 3\n"
    assert not tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (alt, neu)})).bestanden


def test_neue_testdatei_ist_unauffaellig(bauen):
    assert tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (None, ALT_PY)})).bestanden


def _verschieben(bauen, neu):
    return tests_abgeschwaecht.pruefen(
        bauen({"tests/test_a.py": (ALT_PY, None), "tests/einheit/test_a.py": (None, neu)})
    )


def test_unveraendertes_verschieben_ist_kein_loeschen(bauen):
    ergebnis = _verschieben(bauen, ALT_PY)
    assert ergebnis.bestanden, ergebnis.ausgabe


def test_verschieben_mit_verlorenem_test_bleibt_ein_verstoss(bauen):
    ergebnis = _verschieben(bauen, ALT_PY.split("\n\n\n")[0] + "\n")
    assert not ergebnis.bestanden
    assert {t.regel for t in ergebnis.treffer} == {"test_entfernt"}


def test_verschieben_mit_weniger_pruefzeilen_bleibt_ein_verstoss(bauen):
    weniger = "def test_summe():\n    assert summe(1, 2) == 3\n\n\n"
    weniger += "def test_leer():\n    assert summe() == 0\n"
    assert not _verschieben(bauen, weniger).bestanden


def test_loeschen_ohne_neue_testdatei_bleibt_ein_verstoss(bauen):
    ergebnis = tests_abgeschwaecht.pruefen(bauen({"tests/test_a.py": (ALT_PY, None)}))
    assert not ergebnis.bestanden
    assert {t.regel for t in ergebnis.treffer} == {"test_entfernt"}


@pytest.mark.parametrize(
    ("pfad", "erwartet"),
    [
        ("tests/test_a.py", True),
        ("test_a.py", True),
        ("src/a_test.go", True),
        ("web/a.spec.ts", True),
        ("app/Foo" + "Test.php", True),
        ("src/latest_a.py", False),
        ("src/attest.py", False),
        ("src/a.py", False),
    ],
)
def test_ist_testdatei_tabelle(pfad, erwartet):
    assert tests_abgeschwaecht.ist_testdatei(pfad) is erwartet
