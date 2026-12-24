# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 (A4b3): `befund_entscheiden` baut die Wirkung nicht positional neu und verliert
dabei kein Feld. Über die echte Kette liefert `befunde` keine `neue_aufgaben`; deshalb setzt der
Test die Kettenwirkung an der Stelle des Dienstes (`dienst.wirkung`) auf eine Wirkung mit
`neue_aufgaben` und prüft, dass der Dienst die Aufgabe anlegt."""

from dataclasses import replace

import pytest

from schwabencode_kern import dienst
from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, NeueAufgabe
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"triage", "umsetzung:n1"})


def test_befund_entscheiden_behaelt_neue_aufgaben_der_wirkung(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    echt = dienst.wirkung

    def mit_neuer_aufgabe(*args, **kw):  # type: ignore[no-untyped-def]
        return replace(echt(*args, **kw), neue_aufgaben=(NeueAufgabe("Titel", "Text", 1),))

    monkeypatch.setattr(dienst, "wirkung", mit_neuer_aufgabe)
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="befunde", issue_nr=5, durchgang=1))
    liste = befunde_liste(0, 1)
    (f1,) = befunde_aufbauen(sp, a, liste, mit_stati=True)
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="befunde",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.ANGENOMMEN,
            runde=a.durchgang,
            ausgabe=voll("befunde", belegt=0, offen=1, befunde=liste),
        )
    )
    vorher = len(sp.aufgaben)
    Dienst(sp, ki_wege=KI_WEGE).befund_entscheiden(
        Akteur(Rolle.LEITUNG), a.id, f1, Wahl.BEHEBEN, "", "u"
    )
    assert len(sp.aufgaben) == vorher + 1
