"""Test des Werkzeugs `werkzeuge/abdeckung.py` (Abdeckungsgrenzen aus 12 Abschnitt 1)."""

import importlib.util
from pathlib import Path

import pytest

_pfad = Path(__file__).resolve().parents[2] / "werkzeuge" / "abdeckung.py"
_spec = importlib.util.spec_from_file_location("abdeckung", _pfad)
assert _spec is not None and _spec.loader is not None
abdeckung = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(abdeckung)


def _datei(stmts: int, gedeckt: int, zweige: int = 0, zweige_gedeckt: int = 0) -> dict:
    return {
        "summary": {
            "num_statements": stmts,
            "covered_lines": gedeckt,
            "num_branches": zweige,
            "covered_branches": zweige_gedeckt,
        }
    }


@pytest.mark.parametrize(
    ("pfad", "streng"),
    [
        ("src/schwabencode_kern/kette.py", True),
        ("src/schwabencode_kern/deploy.py", True),
        ("src/schwabencode_kern/pruefungen/diff.py", True),
        ("src/schwabencode_kern/dienst.py", False),
        ("src/schwabencode_kern/pruefungen.py", False),
    ],
)
def test_ist_streng(pfad: str, streng: bool) -> None:
    assert abdeckung.ist_streng(pfad) is streng


def test_leere_datei_zaehlt_nicht() -> None:
    assert abdeckung.pruefe({"files": {"src/schwabencode_kern/kette.py": _datei(0, 0)}}) == []


def test_strenges_modul_an_der_grenze_besteht() -> None:
    daten = {"files": {"src/schwabencode_kern/kette.py": _datei(100, 95, 10, 9)}}
    assert abdeckung.pruefe(daten) == []


def test_strenges_modul_unter_zeilengrenze_scheitert() -> None:
    daten = {"files": {"src/schwabencode_kern/kette.py": _datei(100, 94, 10, 9)}}
    assert len(abdeckung.pruefe(daten)) == 1


def test_strenges_modul_unter_zweiggrenze_scheitert() -> None:
    daten = {"files": {"src/schwabencode_kern/kette.py": _datei(100, 100, 10, 8)}}
    assert len(abdeckung.pruefe(daten)) == 1


def test_uebriger_kern_hat_nur_zeilengrenze() -> None:
    gut = {"files": {"src/schwabencode_kern/dienst.py": _datei(100, 85, 10, 0)}}
    schlecht = {"files": {"src/schwabencode_kern/dienst.py": _datei(100, 84)}}
    assert abdeckung.pruefe(gut) == []
    assert len(abdeckung.pruefe(schlecht)) == 1
