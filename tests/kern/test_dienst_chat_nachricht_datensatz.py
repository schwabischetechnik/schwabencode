# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4i-2a: Der Befehl `chat_nachricht` legt eine Chatnachricht an (02 Z.228–237, A99).
Der Pflichtparameter `nutzer` darf nicht leer sein, dann entsteht nichts."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Chatnachricht, ChatRolle
from schwabencode_kern.zustand import Rolle
from tests.hilfen.speicher import NUTZER, MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:nachricht"})

ENTW = Akteur(Rolle.ENTWICKLER)


def _neu() -> tuple[Dienst, MemSpeicher]:
    sp = MemSpeicher()
    return Dienst(sp, ki_wege=KI_WEGE), sp


def test_chatnachricht_entsteht_mit_nutzer_und_text() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    d.chat_nachricht(ENTW, a.id, "Bitte Login bauen", nutzer=NUTZER)
    assert sp.chatnachrichten(a.id) == (
        Chatnachricht(
            aufgabe_id=a.id, rolle=ChatRolle.NUTZER, text="Bitte Login bauen", nutzer=NUTZER
        ),
    )
    assert sp.chatnachrichten(a.id)[0].lauf is None


@pytest.mark.parametrize("nutzer", ["", "   "])
def test_leerer_nutzer_wird_abgelehnt_und_nichts_entsteht(nutzer: str) -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    with pytest.raises(Abgelehnt, match="Nutzer"):
        d.chat_nachricht(ENTW, a.id, "Bitte Login bauen", nutzer=nutzer)
    assert sp.chatnachrichten(a.id) == ()
    assert sp.laeufe(a.id) == ()
