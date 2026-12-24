# SPDX-License-Identifier: EUPL-1.2
"""A4j-2a1 „Felder und Stati des Befunds (additiv)“ (02 Z.212–214).

Die Aussage „`sperrt` nur für `belegt`“ steht in test_befund.py::test_nur_belegt_sperrt."""

from dataclasses import replace

from schwabencode_kern.befund import Befund, BefundSatz, Schwere, Status
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.zustand import Klasse, LaufZustand
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_dienst_befund_speichern import _b, _ebene
from tests.kern.test_dienst_ereignisgrenze import _bei

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"audit:db"})


def _satz(
    status: Status = Status.VERMUTET, status_grund: str = "", entschieden_von: str = ""
) -> BefundSatz:
    befund = Befund(
        art="logikfehler",
        schwere=Schwere.WARNUNG,
        datei="a.py",
        zeile=3,
        titel="Titel",
        stelle="x = 1",
        folge="bricht",
        vorschlag="ändern",
        pruefung=None,
    )
    return BefundSatz(
        1,
        1,
        (),
        "abc",
        1,
        "audit:db",
        befund,
        None,
        status,
        status_grund,
        entschieden_von,
    )


def test_sieben_stati_nach_02_z212() -> None:
    assert len(Status) == 7  # Positivkontrolle: nicht mehr und nicht weniger
    assert {s.value for s in Status} == {
        "vermutet",
        "belegt",
        "widerlegt",
        "gewollt",
        "unentschieden",
        "behoben",
        "angenommen",
    }


def test_satz_ohne_angabe_hat_leeren_grund_und_leeren_entscheider() -> None:
    satz = _satz()
    assert (satz.status_grund, satz.entschieden_von) == ("", "")
    assert satz.status is Status.VERMUTET


def test_satz_mit_beiden_feldern_uebersteht_anlegen_und_lesen() -> None:
    sp = MemSpeicher()
    satz = _satz(Status.ANGENOMMEN, "Altlast", "ute")
    sp.befund_anlegen(satz)
    assert sp.befunde(1, 1) == (satz,)  # Positivkontrolle: genau dieser Satz, nicht leer
    assert sp.befunde(1, 1)[0].status_grund == "Altlast"
    assert sp.befunde(1, 1)[0].entschieden_von == "ute"


def test_zusammenfuehren_behaelt_status_grund_und_entscheider() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    erster = _ebene(d, sp, a, "audit:db", [_b()])
    (gespeichert,) = sp.befunde(a.id, 1)
    sp.befund_aendern(
        replace(
            gespeichert,
            status=Status.GEWOLLT,
            status_grund="so gewollt",
            entschieden_von="ute",
        )
    )
    (vorher,) = sp.befunde(a.id, 1)
    assert vorher.weitere_laeufe == ()  # Positivkontrolle: vor dem zweiten Lauf keine weiteren
    zweiter = _ebene(d, sp, a, "audit:db", [_b()])
    assert zweiter.zustand is LaufZustand.ANGENOMMEN  # Positivkontrolle: der zweite Lauf zählt
    (nachher,) = sp.befunde(a.id, 1)
    assert nachher.weitere_laeufe == (zweiter.id,)
    assert nachher.lauf == erster.id
    assert (nachher.status, nachher.status_grund, nachher.entschieden_von) == (
        Status.GEWOLLT,
        "so gewollt",
        "ute",
    )
