# SPDX-License-Identifier: EUPL-1.2
"""A4q-2: `Aufgabe.projekt` kommt aus EINER Quelle, dem Konstruktorparameter `projekt_kurz` des
Dienstes (A178), und die Vorbedingung „Projekt eingerichtet“ (03 Z.213, 04 Z.171) fragt der Dienst
beim Speicher ab."""

from collections.abc import Callable

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, NeueAufgabe, Wirkung
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_dienst_nutzer import _bei, _bild, _lauf

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-sammeln", "triage"})

LEITUNG = Akteur(Rolle.LEITUNG)
NICHT_EINGERICHTET = "Das Projekt ist nicht eingerichtet"

ANLEGEN: dict[str, Callable[[Dienst], Aufgabe]] = {
    "aufgabe_anlegen": lambda d: d.aufgabe_anlegen(LEITUNG, "anna"),
    "aufgabe_aus_issue": lambda d: d.aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", ""),
    "fehler_melden": lambda d: d.fehler_melden(LEITUNG, "anna", "Fehler", ""),
}


@pytest.mark.parametrize("name", sorted(ANLEGEN))
def test_neue_aufgabe_traegt_die_kennung_des_projekts(name: str) -> None:
    sp = MemSpeicher()
    a = ANLEGEN[name](Dienst(sp, projekt_kurz="web", ki_wege=KI_WEGE))
    assert (a.projekt, sp.aufgaben[a.id].projekt) == ("web", "web")
    assert sp.eingerichtet_gefragt == ["web"]


@pytest.mark.parametrize("name", sorted(ANLEGEN))
def test_nicht_eingerichtetes_projekt_lehnt_ab_und_schreibt_nichts(name: str) -> None:
    sp = MemSpeicher()
    sp.eingerichtet = False
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match=NICHT_EINGERICHTET):
        ANLEGEN[name](Dienst(sp, projekt_kurz="web", ki_wege=KI_WEGE))
    assert _bild(sp) == vorher
    assert not sp.aufgaben


def test_folgeaufgabe_traegt_die_kennung_des_projekts() -> None:
    """A178: `folgeaufgabe_anlegen` folgt auf eine bestehende Aufgabe und fragt die Einrichtung
    nicht ab; die Kennung kommt trotzdem aus dem Dienst."""
    sp = MemSpeicher()
    a = _bei(sp, "deploy-integration", kopf_commit="k" * 40)
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.FEHLGESCHLAGEN)
    sp.eingerichtet = False
    neu = Dienst(sp, projekt_kurz="web", ki_wege=KI_WEGE).folgeaufgabe_anlegen(
        LEITUNG, a.id, "anna"
    )
    assert (neu.projekt, sp.eingerichtet_gefragt) == ("web", [])


def test_epic_aufgabe_traegt_die_kennung_des_projekts() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, projekt_kurz="web", ki_wege=KI_WEGE)
    mutter = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=5, projekt="web"))
    d._anwenden(mutter.id, Wirkung(neue_aufgaben=(NeueAufgabe("Titel", "Text", mutter.id),)))
    (kind,) = [x for x in sp.aufgaben.values() if x.id != mutter.id]
    assert kind.projekt == "web"


def test_vorgabe_ohne_kennung_ist_leer() -> None:
    sp = MemSpeicher()
    a = Dienst(sp, ki_wege=KI_WEGE).aufgabe_anlegen(LEITUNG, "anna")
    assert a.projekt == ""
    assert Aufgabe(id=0).projekt == ""
