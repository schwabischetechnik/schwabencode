# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1: jedes Ereignis ergibt genau einen Hinweis, auch zwei Folgeaufgaben in derselben
Aufgabenversion; dasselbe Ereignis zweimal ergibt keinen zweiten Eintrag (04 §5)."""

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, hinweis
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-sammeln"})

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40


def test_zwei_folgeaufgaben_in_derselben_aufgabenversion_ergeben_zwei_hinweise() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="deploy-integration", issue_nr=5, kopf_commit=KOPF))
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="deploy-integration",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.FEHLGESCHLAGEN,
            runde=a.durchgang,
        )
    )
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    zeilen = [
        z for z in sp.outbox_zeilen(a.id) if z.daten.get("hinweis") == "folgeaufgabe_angelegt"
    ]
    assert len(zeilen) == 2
    assert zeilen[0].daten["grund"] != zeilen[1].daten["grund"]


def test_dasselbe_ereignis_wiederholt_ergibt_keinen_zweiten_eintrag() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="audit", issue_nr=5))
    e1 = hinweis(a, "folgeaufgabe_angelegt", "leitung", "17")
    e2 = hinweis(a, "folgeaufgabe_angelegt", "leitung", "17")
    e3 = hinweis(a, "folgeaufgabe_angelegt", "leitung", "18")
    assert e1.schluessel == e2.schluessel
    assert e1.schluessel != e3.schluessel
