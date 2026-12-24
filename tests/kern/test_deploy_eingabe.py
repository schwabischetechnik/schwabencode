# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, A4n-1: Die `eingabe` eines Deploy-Laufs trägt den Commit (02 Z.178, 03 R4, A96).

Ein Deploy-Lauf hat kein KI-Paket, seine `eingabe` ist `{"commit": merge_commit}` vom Anlegen an.
Ein Deploy mit `bestanden` nicht wahr ist fehlgeschlagen und speichert seine Ausgabe samt
`commit` (A4k-3b, A191); R4 liest den Commit aus der `eingabe`."""

import pytest

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, NeuerLauf
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

MERGE = "m" * 40


@pytest.mark.parametrize("schritt", ["deploy-integration", "deploy-live"])
def test_wartender_deploy_lauf_traegt_den_commit_in_der_eingabe(schritt: str) -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, merge_commit=MERGE))
    Dienst(sp)._lauf_zu(a.id, NeuerLauf(schritt, LaufArt.PROGRAMM))
    (lauf,) = sp.laeufe(a.id)
    assert lauf.zustand is LaufZustand.WARTEND
    assert lauf.eingabe == {"commit": MERGE}


@pytest.mark.parametrize("schritt", ["deploy-integration", "deploy-live"])
def test_fehlgeschlagener_deploy_lauf_traegt_den_commit_in_der_eingabe(schritt: str) -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, merge_commit=MERGE))
    dienst = Dienst(sp)
    dienst._lauf_zu(a.id, NeuerLauf(schritt, LaufArt.PROGRAMM))
    (lauf,) = sp.laeufe(a.id)
    dienst.lauf_begonnen(a.id, lauf.id, BEGINN)
    dienst.lauf_ergebnis(a.id, lauf.id, {**voll(schritt), "bestanden": False})
    (nachher,) = sp.laeufe(a.id)
    assert nachher.zustand is LaufZustand.FEHLGESCHLAGEN
    assert nachher.ausgabe == {**voll(schritt), "bestanden": False, "commit": MERGE}
    assert nachher.eingabe == {"commit": MERGE}


def test_angenommener_deploy_lauf_behaelt_seine_eingabe() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="deploy-integration", issue_nr=5, merge_commit=MERGE))
    dienst = Dienst(sp)
    dienst._lauf_zu(a.id, NeuerLauf("deploy-integration", LaufArt.PROGRAMM))
    (lauf,) = sp.laeufe(a.id)
    dienst.lauf_begonnen(a.id, lauf.id, BEGINN)
    dienst.lauf_ergebnis(a.id, lauf.id, voll("deploy-integration"))
    angenommen = [x for x in sp.laeufe(a.id) if x.schritt == "deploy-integration"][0]
    assert angenommen.eingabe == {"commit": MERGE}
    assert angenommen.ausgabe["commit"] == MERGE
