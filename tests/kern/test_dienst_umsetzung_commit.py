# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4h-2a (G-001:AC-07): der Commit steht nur in der Ausgabe (02 Z.158–190, 05 §10.8).

Das Schema `umsetzung` erlaubt `commit: null` (der Ausführer prüft in B1 die KI-Antwort allein,
Annahme A91). Der Dienst nimmt ein Ergebnis von `umsetzung` darum nur mit einem nicht leeren
Commit an: am Eingang, vor jeder Änderung (R9)."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

KOPF = "k" * 40
NEU = "n" * 40
SCHLECHT: list[Any] = [None, ""]


def _bei_umsetzung() -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    plan = voll("planentwurf")
    plan = {**plan, "schritte": plan["schritte"][:1]}
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="umsetzung", issue_nr=5, plan=plan, durchgang=1, kopf_commit=KOPF)
    )
    return Dienst(sp), sp, a


def _unveraendert(sp: MemSpeicher, a: Aufgabe, laeufe: tuple[Lauf, ...]) -> None:
    assert sp.aufgaben[a.id] == a
    assert tuple(sp.laeufe(a.id)) == laeufe


@pytest.mark.parametrize("commit", SCHLECHT)
def test_lauf_ergebnis_lehnt_leeren_commit_ab(commit: Any) -> None:
    d, sp, a = _bei_umsetzung()
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="umsetzung:1",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=1,
        )
    )
    vorher = tuple(sp.laeufe(a.id))
    with pytest.raises(Abgelehnt):
        d.lauf_ergebnis(a.id, lauf.id, voll("umsetzung", commit=commit))
    _unveraendert(sp, a, vorher)


@pytest.mark.parametrize("commit", SCHLECHT)
def test_handergebnis_lehnt_leeren_commit_ab(commit: Any) -> None:
    d, sp, a = _bei_umsetzung()
    with pytest.raises(Abgelehnt):
        d.handergebnis(
            Akteur(Rolle.LEITUNG),
            a.id,
            voll("umsetzung", commit=commit),
            kennung="umsetzung:hand",
            nutzer="anna",
        )
    _unveraendert(sp, a, ())


def test_lauf_ergebnis_mit_commit_setzt_den_kopf_aus_der_ausgabe() -> None:
    d, sp, a = _bei_umsetzung()
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="umsetzung:1",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=1,
        )
    )
    d.lauf_ergebnis(a.id, lauf.id, voll("umsetzung", commit=NEU))
    assert sp.aufgaben[a.id].kopf_commit == NEU
