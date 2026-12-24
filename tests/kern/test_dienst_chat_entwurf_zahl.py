# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4b2: Zahl der Unteraufgaben bei `chat:entwurf` (05 §10.0): bei `aufgabe` leer, bei
`epic` 2 bis 12 Einträge. Sonst wird die Annahme abgelehnt, nichts verändert (Annahme A83)."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "triage"})

ENTWICKLER = Akteur(Rolle.ENTWICKLER)


def _unter(n: int) -> list[dict[str, str]]:
    return [{"titel": f"Teil {i}", "beschreibung": f"b{i}"} for i in range(n)]


def _entwurf(art: str, n: int) -> dict[str, Any]:
    return {
        "art": art,
        "titel": "Suche beschleunigen",
        "beschreibung": "Die Suche soll schneller antworten.",
        "unteraufgaben": _unter(n),
        "offene_punkte": [],
    }


def _bereit() -> tuple[Dienst, MemSpeicher, int]:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(ENTWICKLER, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Die Suche ist zu langsam")
    return d, sp, a.id


def _mit_ergebnis(ausgabe: dict[str, Any]) -> tuple[Dienst, MemSpeicher, int, int]:
    d, sp, aid = _bereit()
    d.chat_entwurf(ENTWICKLER, aid, nutzer="anna")
    lauf = next(x for x in sp.laeufe(aid) if x.schritt == "chat:entwurf")
    sp.lauf_aendern(
        Lauf(
            id=lauf.id,
            aufgabe_id=aid,
            schritt="chat:entwurf",
            art=LaufArt.KI,
            zustand=LaufZustand.ERGEBNIS,
            ausgabe=ausgabe,
        )
    )
    return d, sp, aid, lauf.id


FALSCH = [("epic", 0), ("epic", 1), ("epic", 13), ("aufgabe", 1), ("aufgabe", 3)]
RICHTIG = [("epic", 2), ("epic", 12), ("aufgabe", 0)]


@pytest.mark.parametrize(("art", "n"), FALSCH)
def test_annahme_mit_falscher_zahl_wird_abgelehnt(art: str, n: int) -> None:
    d, sp, aid, lauf_id = _mit_ergebnis(_entwurf(art, n))
    vorher = sp.laeufe(aid)
    with pytest.raises(Abgelehnt):
        d.annehmen(ENTWICKLER, aid, lauf_id, nutzer="anna")
    assert sp.aufgaben[aid].schritt == "chat"
    assert len(sp.aufgaben) == 1
    assert sp.laeufe(aid) == vorher


@pytest.mark.parametrize(("art", "n"), FALSCH)
def test_handergebnis_mit_falscher_zahl_wird_abgelehnt(art: str, n: int) -> None:
    d, sp, aid = _bereit()
    vorher = sp.laeufe(aid)
    with pytest.raises(Abgelehnt):
        d.handergebnis(ENTWICKLER, aid, _entwurf(art, n), nutzer="anna")
    assert sp.aufgaben[aid].schritt == "chat"
    assert len(sp.aufgaben) == 1
    assert sp.laeufe(aid) == vorher


@pytest.mark.parametrize(("art", "n"), RICHTIG)
def test_annahme_mit_richtiger_zahl_geht_weiter(art: str, n: int) -> None:
    d, sp, aid, lauf_id = _mit_ergebnis(_entwurf(art, n))
    d.annehmen(ENTWICKLER, aid, lauf_id, nutzer="anna")
    assert sp.aufgaben[aid].schritt == "triage"
    assert len(sp.aufgaben) == max(n, 1)


@pytest.mark.parametrize(("art", "n"), RICHTIG)
def test_handergebnis_mit_richtiger_zahl_geht_weiter(art: str, n: int) -> None:
    d, sp, aid = _bereit()
    d.handergebnis(ENTWICKLER, aid, _entwurf(art, n), nutzer="anna")
    assert sp.aufgaben[aid].schritt == "triage"
