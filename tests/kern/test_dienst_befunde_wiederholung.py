# SPDX-License-Identifier: EUPL-1.2
"""A4j-2a2a1 „Wiederholter befunde-Lauf überschreibt keine Entscheidung des Menschen“ (A169).

Gerüst und Einträge wie in test_dienst_befunde_grund.py; jeder Fall läuft über beide Wege."""

from schwabencode_kern.befund import Status
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.zustand import LaufArt
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_befunde_grund import BELEG, GRUND, WEGE, _eintrag, _lage, _satz, _setze
from tests.kern.test_dienst_ereignisgrenze import ENTW


@WEGE
def test_zweiter_lauf_aendert_den_entschiedenen_satz_nicht(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    _setze(sp, a, 0, status=Status.GEWOLLT, status_grund=GRUND, entschieden_von="ev")
    ruf([_eintrag(0, "unentschieden", BELEG, urteil="unentschieden")])
    x = _satz(sp, a, 0)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, GRUND, "ev")


@WEGE
def test_echter_zweiter_lauf_aendert_den_entschiedenen_satz_nicht(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    rest = _eintrag(1, "unentschieden", BELEG, urteil="unentschieden")
    ruf([_eintrag(0, "gewollt", BELEG), rest])
    _setze(sp, a, 0, entschieden_von="ev")
    aus = {"befunde": [_eintrag(0, "angenommen", None)], "belegt": 0, "offen": 1}
    d = Dienst(sp)
    if weg == "hand":
        d.handergebnis(ENTW, a.id, aus, kennung="befunde", nutzer="anna")
    else:
        d.lauf_starten(
            ENTW, a.id, LaufArt.PROGRAMM, kennung="befunde", nutzer="anna", modellprofil="schreiber"
        )
        lauf = [x for x in sp.laeufe(a.id) if x.schritt == "befunde"][-1]
        assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
        d.lauf_ergebnis(a.id, lauf.id, aus)
    x = _satz(sp, a, 0)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, GRUND, "ev")


@WEGE
def test_zweiter_lauf_aendert_den_satz_ohne_entscheidung(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    _setze(sp, a, 0, status=Status.GEWOLLT, status_grund=GRUND)
    ruf([_eintrag(0, "unentschieden", BELEG, urteil="unentschieden")])
    x = _satz(sp, a, 0)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.UNENTSCHIEDEN, GRUND, "")
