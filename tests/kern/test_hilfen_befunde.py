# SPDX-License-Identifier: EUPL-1.2
"""Der Testhelfer `tests/hilfen/befunde.py` (T-002 B1 A4j-2a2a0): Liste, Sätze, Aufbauregel."""

from dataclasses import replace

from schwabencode_kern.befund import Schwere, fingerabdruck
from schwabencode_kern.kette import Aufgabe, aktuelle_runde
from tests.hilfen.ausgabe_wirkung import fuer_schritt
from tests.hilfen.befunde import befund_fuer, befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt="befunde", issue_nr=5, durchgang=2))


def test_liste_hat_belegte_und_offene_eintraege_mit_eigenem_fingerabdruck() -> None:
    liste = befunde_liste(2, 3)
    assert [e["status"] for e in liste] == ["belegt"] * 2 + ["unentschieden"] * 3
    fp = [e["fingerabdruck"] for e in liste]
    assert fp == [fingerabdruck(befund_fuer(i), "code") for i in range(5)]
    assert len(set(fp)) == 5 and all(len(x) == 16 for x in fp)
    assert all(befund_fuer(i).schwere is Schwere.WARNUNG for i in range(5))


def test_liste_ist_bei_null_null_leer() -> None:
    assert befunde_liste(0, 0) == []  # keine Schein-Liste


def test_aufbauen_legt_die_saetze_in_die_runde_der_aufgabe_gruppe_code() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    liste = befunde_liste(1, 1)
    fp = befunde_aufbauen(sp, a, liste)
    assert fp == [e["fingerabdruck"] for e in liste]
    runde = aktuelle_runde(a, "befunde")
    assert runde == 2
    assert [x.fingerabdruck for x in sp.befunde(a.id, runde)] == fp
    assert not [x for x in sp.befund_saetze if x.runde != runde]
    assert all(x.quelle.partition(":")[0] != "plan-review" for x in sp.befund_saetze)


def test_aufbauen_zweimal_legt_keine_doppelten_saetze_an_und_laesst_den_satz() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    liste = befunde_liste(1, 1)
    befunde_aufbauen(sp, a, liste)
    erster = sp.befund_saetze[0]
    sp.befund_aendern(replace(erster, status_grund="Grund", entschieden_von="nutzer"))
    befunde_aufbauen(sp, a, liste)
    assert len(sp.befunde(a.id, aktuelle_runde(a, "befunde"))) == len(liste)
    assert sp.befund_saetze[0].status_grund == "Grund"


def test_fuer_schritt_ruft_die_liste_zu_den_zahlen() -> None:
    ausgabe = fuer_schritt("befunde", {"belegt": 2, "offen": 1})
    assert ausgabe["befunde"] == befunde_liste(2, 1)
    assert fuer_schritt("befunde", {"belegt": 0, "offen": 0})["befunde"] == []
