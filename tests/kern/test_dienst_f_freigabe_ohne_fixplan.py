# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4b2: eine Freigabe, deren `weg` keinen Fixplan aus `f-validieren` hat, wird
abgelehnt, statt still einen anderen Plan zu nehmen (03 §5 Z.146, Annahme A81)."""

import json
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Stand, wirkung
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import fremder_plan
from tests.hilfen.speicher import MemSpeicher

WURZEL = Path(__file__).resolve().parents[2]
LEITUNG = Akteur(Rolle.LEITUNG)
FIX_MINIMAL: dict[str, Any] = {"schritte": ["minimal"]}


def _freigeben(weg: str) -> dict[str, Any]:
    return {"entscheidung": "freigeben", "weg": weg, "grund": None, "plan": None}


def _aufgabe(sp: MemSpeicher, wege: tuple[str, ...]) -> Aufgabe:
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            kette=Kette.FEHLER,
            schritt="f-freigabe",
            issue_nr=5,
            plan_entwurf={"schritte": ["entwurf"]},
        )
    )
    if wege:
        sp.lauf_anlegen(
            Lauf(
                id=0,
                aufgabe_id=a.id,
                schritt="f-validieren",
                art=LaufArt.KI,
                zustand=LaufZustand.ANGENOMMEN,
                runde=a.durchgang,
                ausgabe={
                    "validierungen": [
                        {"art": w, "konsumenten": [], "randfaelle": [], "fixplan": FIX_MINIMAL}
                        for w in wege
                    ]
                },
            )
        )
    return a


def _unveraendert(sp: MemSpeicher, a: Aufgabe, laeufe: int) -> None:
    assert sp.aufgaben[a.id].schritt == "f-freigabe"
    assert sp.aufgaben[a.id].plan != FIX_MINIMAL
    assert len(sp.laeufe(a.id)) == laeufe


@pytest.mark.parametrize("wege", [(), ("minimal",)])
def test_handergebnis_ohne_fixplan_zum_weg_wird_abgelehnt(wege: tuple[str, ...]) -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp, wege)
    with pytest.raises(Abgelehnt):
        Dienst(sp).handergebnis(LEITUNG, a.id, _freigeben("strukturell"), nutzer="anna")
    _unveraendert(sp, a, 1 if wege else 0)


def test_handergebnis_ignoriert_plan_der_ausgabe_ohne_fixplan() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp, ())
    ausgabe = {**_freigeben("minimal"), "plan": fremder_plan(FIX_MINIMAL)}  # gültig, anderer Plan
    with pytest.raises(Abgelehnt):
        Dienst(sp).handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    _unveraendert(sp, a, 0)


def test_annahme_ohne_fixplan_zum_weg_wird_abgelehnt() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp, ("minimal",))
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-freigabe",
            art=LaufArt.MENSCH,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.durchgang,
            ausgabe=_freigeben("strukturell"),
        )
    )
    with pytest.raises(Abgelehnt):
        Dienst(sp).annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-freigabe"
    assert sp.aufgaben[a.id].plan != FIX_MINIMAL


def test_schema_lehnt_unbekannten_weg_ab() -> None:
    s = json.loads((WURZEL / "schritte" / "f-freigabe" / "schema.json").read_text("utf-8"))
    for wert in ("dritter", "Minimal", "", None, 1):
        assert schema.validieren(s, {**_freigeben("minimal"), "weg": wert}) != [], wert
    for wert in ("minimal", "strukturell"):
        assert schema.validieren(s, _freigeben(wert)) == [], wert


@pytest.mark.parametrize("ausgabe", [{}, {"plan": {"neu": 1}}, {"weg": "strukturell"}])
def test_kette_ohne_fixplan_wirft_statt_anderen_plan_zu_nehmen(ausgabe: dict[str, Any]) -> None:
    a = Aufgabe(id=1, kette=Kette.FEHLER, schritt="f-freigabe", issue_nr=5, plan_entwurf={"alt": 1})
    lauf = Lauf(
        id=9,
        aufgabe_id=1,
        schritt="f-freigabe",
        art=LaufArt.MENSCH,
        zustand=LaufZustand.ANGENOMMEN,
        runde=0,
        ausgabe=ausgabe,
    )
    with pytest.raises(ValueError, match="Fixplan"):
        wirkung(a, lauf, Stand(fixplaene={"minimal": FIX_MINIMAL}))
