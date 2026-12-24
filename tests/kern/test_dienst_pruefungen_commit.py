# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4h-2a (G-001:AC-07), Annahme A9 des Teilauftrags: `commit` bei `pruefungen` ist der
geprüfte `kopf_commit` der Aufgabe (05 §10.9, 03 R3). Meldet das Prüfprogramm einen anderen
Commit, lehnt der Dienst das Ergebnis ab (R9: nichts verändert), statt ihn zu überschreiben."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
    }
)

KOPF = "k" * 40
ANDERER = "a" * 40


def _bei_pruefungen() -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="pruefungen", issue_nr=5, kopf_commit=KOPF))
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="pruefungen",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.LAEUFT,
            runde=a.durchgang,
        )
    )
    return Dienst(sp, ki_wege=KI_WEGE), sp, a, lauf


def test_abweichender_commit_wird_abgelehnt_und_nichts_veraendert() -> None:
    d, sp, a, lauf = _bei_pruefungen()
    vorher = (sp.aufgaben[a.id], tuple(sp.laeufe(a.id)), tuple(sp.outbox_zeilen(a.id)))
    with pytest.raises(Abgelehnt, match="kopf_commit"):
        d.lauf_ergebnis(a.id, lauf.id, voll("pruefungen", commit=ANDERER))
    assert (sp.aufgaben[a.id], tuple(sp.laeufe(a.id)), tuple(sp.outbox_zeilen(a.id))) == vorher


def test_gleicher_commit_wird_angenommen_und_steht_in_der_ausgabe() -> None:
    d, sp, a, lauf = _bei_pruefungen()
    d.lauf_ergebnis(a.id, lauf.id, voll("pruefungen", commit=KOPF))
    assert sp.laeufe(a.id)[0].ausgabe["commit"] == KOPF
