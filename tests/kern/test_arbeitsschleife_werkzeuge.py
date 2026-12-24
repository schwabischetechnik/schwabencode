# SPDX-License-Identifier: EUPL-1.2
from collections.abc import Iterator

import pytest

from schwabencode_kern import arbeitsplatz
from schwabencode_kern.arbeitsschleife import lesen, suchen
from schwabencode_kern.pruefungen.typen import Treffer


class Zugriff(arbeitsplatz.LokalArbeitsplatz):
    suche = arbeitsplatz.LokalArbeitsplatz.suchen

    def lies(self, pfad: str) -> str:
        return self.lesen(pfad).decode()


@pytest.fixture
def zugriff() -> Iterator[Zugriff]:
    platz = Zugriff({}, [])
    try:
        platz.schreiben("a", "".join(f"x{i}\n" for i in range(1, 403)).encode())
        yield platz
    finally:
        platz.abbauen()


@pytest.mark.parametrize(("ab", "zahl", "start", "ende"), [(None, 401, 1, 400), (2, None, 2, 201)])
def test_lesen_nummeriert_und_begrenzt(
    zugriff: Zugriff, ab: int | None, zahl: int | None, start: int, ende: int
) -> None:
    text, erfolg = lesen(zugriff, {"pfad": "a", "ab_zeile": ab, "zeilen": zahl})
    assert erfolg
    assert text.splitlines() == [f"Zeilen {start}-{ende} von 402"] + [
        f"{i}: x{i}" for i in range(start, ende + 1)
    ]


def test_suchen_hoechstens_50(zugriff: Zugriff, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(arbeitsplatz, "SUCHE_MAX_ZEILEN", 51)
    assert len(zugriff.suche("x", ".")) == 51
    text, erfolg = suchen(zugriff, {"muster": "x", "pfad": None})
    assert erfolg
    assert text.splitlines() == [f"a:{i}: x{i}" for i in range(1, 51)]


@pytest.mark.parametrize(
    ("muster", "pfad"), [("", "."), ("x\x00", "."), ("x", "a\x00"), ("x" * 131072, ".")]
)
def test_suchen_leer_und_nul_abgelehnt(zugriff: Zugriff, muster: str, pfad: str) -> None:
    grund, erfolg = suchen(zugriff, {"muster": muster, "pfad": pfad})
    assert not erfolg
    assert grund


def test_suchen_mit_dateipfad(zugriff: Zugriff) -> None:
    assert suchen(zugriff, {"muster": "x402", "pfad": "a"}) == ("a:402: x402", True)


class Speicher:
    def __init__(self, text: str = "a\n") -> None:
        self.text = text

    def lies(self, pfad: str) -> str | None:
        return self.text if pfad == "a" else None

    def suche(self, muster: str, pfad: str) -> list[Treffer]:
        return [
            Treffer("a", i, zeile, "")
            for i, zeile in enumerate(self.text.split("\n"), 1)
            if muster in zeile
        ]


@pytest.mark.parametrize("trenner", ["\x0c", "\u2028"])
def test_lesen_wie_grep(trenner: str) -> None:
    speicher = Speicher(f"a{trenner}b\nc\n")
    assert suchen(speicher, {"muster": "c"}) == ("a:2: c", True)
    assert lesen(speicher, {"pfad": "a"}) == (f"Zeilen 1-2 von 2\n1: a{trenner}b\n2: c", True)


@pytest.mark.parametrize("feld,wert", [("ab_zeile", 2.0), ("zeilen", 3.0), ("ab_zeile", True)])
def test_lesen_typen(feld: str, wert: float | bool) -> None:
    assert lesen(Speicher(), {"pfad": "a", feld: wert}) == (
        "ab_zeile und zeilen muessen ganze Zahlen sein",
        False,
    )


def test_lesen_raender() -> None:
    z = Speicher("x1\r\nx2\r\n")
    assert lesen(z, {"pfad": "a"}) == ("Zeilen 1-2 von 2\n1: x1\n2: x2", True)
    assert lesen(z, {"pfad": ""}) == ("Pfad nicht erlaubt: ''", False)
    assert lesen(z, {"pfad": "a", "zeilen": 0}) == (
        "ab_zeile und zeilen muessen positiv sein",
        False,
    )
    assert lesen(z, {"pfad": "b"}) == ("Datei nicht gefunden", False)
    assert lesen(z, {"pfad": "a", "ab_zeile": 3}) == ("Keine Zeilen ab 3 (insgesamt 2)", True)


def test_suchen_ohne_treffer_und_leerer_pfad() -> None:
    assert suchen(Speicher(), {"muster": "x"}) == ("Keine Treffer", True)
    assert suchen(Speicher(), {"muster": "a", "pfad": ""}) == ("Pfad nicht erlaubt: ''", False)
