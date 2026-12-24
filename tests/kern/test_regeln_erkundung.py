# SPDX-License-Identifier: EUPL-1.2
"""B4d T1b (05 Z.357, A772): die Programmregel `treffer-in-suche` des Schritts `erkundung`. Jeder
`treffer` nennt eine Datei, die in `treffer_suche` vorkam. Die Regel gilt nur für den Eingang `ki`
und nur, wenn der Haken `treffer_suche` ins Umfeld reicht; im Dienst fehlt sie dort (leer erfüllt).
Die Lesart der Suchzeilen (`paket.treffer_dateien`) prüft `test_paket_quellen.py`."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

REGEL = "Programmregel treffer-in-suche"


def _ausgabe(*dateien: str) -> dict[str, Any]:
    """Die Schein-Ausgabe von `erkundung` (schemagültig) mit einem Treffer je Datei."""
    treffer = [{**voll("erkundung")["treffer"][0], "datei": d} for d in dateien]
    return voll("erkundung", treffer=treffer)


def _pruefen(
    ausgabe: dict[str, Any], suche: str | list[str] | None, art: LaufArt = LaufArt.KI
) -> list[str]:
    umfeld = None if suche is None else {"treffer_suche": suche}
    return programmregeln_pruefen("erkundung", ausgabe, art, umfeld)


def test_bindung() -> None:
    assert [n for n, _ in PROGRAMMREGELN["erkundung"]] == ["treffer-in-suche"]


def test_treffer_ausserhalb_der_suche_wird_abgelehnt() -> None:
    fehler = _pruefen(_ausgabe("a.py", "b.py", "b.py"), ["a.py:3: x"])
    assert fehler == [f"{REGEL}: datei 'b.py' steht nicht in treffer_suche"]


def test_treffer_aus_der_suche_ist_gueltig() -> None:
    assert _pruefen(_ausgabe("a.py"), ["a.py:3: x", "b.py:1: y"]) == []


def test_leere_trefferliste_ist_gueltig() -> None:
    assert _pruefen(_ausgabe(), ["a.py:3: x"]) == _pruefen(_ausgabe(), []) == []


def test_vergleich_ist_exakt() -> None:
    assert len(_pruefen(_ausgabe("a.py"), ["a.pyx:1: x"])) == 1
    assert len(_pruefen(_ausgabe("a.py"), ["xa.py:1: x"])) == 1


def test_doppelpunkt_im_pfad() -> None:
    assert _pruefen(_ausgabe("x:y.py"), ["x:y.py:12: t"]) == []


def test_mensch_wird_nicht_geprueft() -> None:
    assert _pruefen(_ausgabe("b.py"), ["a.py:3: x"], LaufArt.MENSCH) == []


def test_ohne_treffer_suche_im_umfeld_leer_erfuellt() -> None:
    assert _pruefen(_ausgabe("b.py"), None) == []
    assert programmregeln_pruefen("erkundung", _ausgabe("b.py"), LaufArt.KI, {"frage": "x"}) == []


def test_dienst_ki_ohne_umfeld_leer_erfuellt() -> None:
    """A772: Der Dienst (`lauf_ergebnis`) bildet kein `treffer_suche`, die Regel gilt dort nicht."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="erkundung", issue_nr=5))
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="erkundung",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=aktuelle_runde(a, "erkundung"),
        )
    )
    Dienst(sp, ki_wege=frozenset({"planentwurf"})).lauf_ergebnis(
        a.id, lauf.id, _ausgabe("nirgends.py")
    )
    assert sp.aufgaben[a.id].schritt == "planentwurf"


@pytest.mark.parametrize("suche", ["a.py:3: x\nb.py:1: y", ["a.py:3: x", "b.py:1: y"]])
def test_suche_als_text_oder_liste(suche: str | list[str]) -> None:
    """Der Haken reicht `treffer_suche` als Text oder Liste (`Rohdaten`); beide gelten gleich."""
    assert _pruefen(_ausgabe("b.py"), suche) == []
    assert len(_pruefen(_ausgabe("c.py"), suche)) == 1
