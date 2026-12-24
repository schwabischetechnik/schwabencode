# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, K1-8: E+ darf `chat` auch ohne `issue_nr` überspringen (03 §7)."""

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import Rolle
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"triage"})

ENTWICKLER = Akteur(Rolle.ENTWICKLER)


def test_chat_ueberspringen_ohne_issue_legt_das_issue_an_ohne_chatverlauf() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat"))
    Dienst(sp, ki_wege=KI_WEGE).ueberspringen(
        ENTWICKLER, a.id, "direkt aus dem Formular", nutzer="anna"
    )
    assert sp.aufgaben[a.id].schritt == "triage"
    schluessel = [z.schluessel for z in sp.outbox_zeilen(a.id)]
    assert f"issue:{a.id}" in schluessel
    assert f"chatverlauf:{a.id}" not in schluessel


def test_chat_ueberspringen_mit_issue_legt_kein_zweites_issue_an() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=5))
    Dienst(sp, ki_wege=KI_WEGE).ueberspringen(ENTWICKLER, a.id, "Issue besteht", nutzer="anna")
    schluessel = [z.schluessel for z in sp.outbox_zeilen(a.id)]
    assert f"issue:{a.id}" not in schluessel
