"""A4q-1a-1: `angelegt_von` und der Pflichtparameter `nutzer` an den zwei Anlegebefehlen (A172).

Je Befehl drei Fälle: die Kennung wird gesetzt (gegen die Vorgabe leer geprüft), ein leerer
Nutzer wird abgelehnt, und bei der Ablehnung ist nichts geschrieben."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import Kette, Rolle
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"triage"})

ENTW = Akteur(Rolle.ENTWICKLER)

_Befehl = Callable[[Dienst, str], Aufgabe]

BEFEHLE: dict[str, _Befehl] = {
    "aufgabe_anlegen": lambda d, nutzer: d.aufgabe_anlegen(ENTW, nutzer),
    "aufgabe_aus_issue": lambda d, nutzer: d.aufgabe_aus_issue(ENTW, 7, nutzer, "Titel", ""),
}


def _geschrieben(sp: MemSpeicher) -> tuple[Any, ...]:
    """Alles, was ein Befehl im Speicher hinterlassen kann, als Vergleichswert."""
    return (
        dict(sp.aufgaben),
        {k: list(v) for k, v in sp.laeufe_je.items()},
        {k: list(v) for k, v in sp.outbox.items()},
        {k: list(v) for k, v in sp.chat.items()},
        {k: list(v) for k, v in sp.notizen_je.items()},
        list(sp.meldungen),
    )


@pytest.mark.parametrize("name", sorted(BEFEHLE))
def test_angelegt_von_traegt_den_nutzer(name: str) -> None:
    sp = MemSpeicher()
    a = BEFEHLE[name](Dienst(sp, ki_wege=KI_WEGE), "anna")
    assert a.angelegt_von == "anna"
    assert sp.aufgaben[a.id].angelegt_von == "anna"


@pytest.mark.parametrize("nutzer", ["", "  "])
@pytest.mark.parametrize("name", sorted(BEFEHLE))
def test_leerer_nutzer_wird_abgelehnt_und_nichts_geschrieben(name: str, nutzer: str) -> None:
    sp = MemSpeicher()
    vorher = _geschrieben(sp)
    with pytest.raises(Abgelehnt, match="Nutzer fehlt"):
        BEFEHLE[name](Dienst(sp, ki_wege=KI_WEGE), nutzer)
    assert not sp.aufgaben
    assert _geschrieben(sp) == vorher


def test_vorgabe_des_felds_ist_leer() -> None:
    assert Aufgabe(id=0, kette=Kette.HAUPT, schritt="chat").angelegt_von == ""
