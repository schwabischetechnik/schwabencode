"""Architekturtests nach docs/spec/01-architektur.md Abschnitt 6: ein Test je Zeile der Tabelle.

Die Namen sind die der Tabelle. Dass die Regeln wirklich anschlagen, beweist
`test_regeln_erkennen.py`.
"""

from pathlib import Path

from . import regeln

WURZEL = Path(__file__).resolve().parents[2]


def test_kern_ohne_django() -> None:
    assert regeln.kern_ohne_django(WURZEL) == []


def test_keine_versteckte_ki() -> None:
    assert regeln.keine_versteckte_ki(WURZEL) == []


def test_ein_ausfuehrungsweg() -> None:
    assert regeln.ein_ausfuehrungsweg(WURZEL) == []


def test_keine_infrastruktur() -> None:
    assert regeln.keine_infrastruktur(WURZEL) == []


def test_abhaengigkeiten_abschliessend() -> None:
    assert regeln.abhaengigkeiten_abschliessend(WURZEL) == []


def test_forgejo_nur_ueber_client() -> None:
    assert regeln.forgejo_nur_ueber_client(WURZEL) == []


def test_lizenzkopf() -> None:
    assert regeln.lizenzkopf(WURZEL) == []
