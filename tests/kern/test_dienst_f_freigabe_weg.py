# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, Schemafeld `weg` von f-freigabe: der Plan ist der Fixplan des gewählten Wegs
(03 §5 Fehlerkette, 05 §10.F5)."""

from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import fremder_plan
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"umsetzung:1"})

LEITUNG = Akteur(Rolle.LEITUNG)

FIX_MINIMAL: dict[str, Any] = {"schritte": ["minimal"]}
FIX_STRUKTURELL: dict[str, Any] = {"schritte": ["strukturell"]}


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-freigabe", issue_nr=5))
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
                    {"art": "minimal", "konsumenten": [], "randfaelle": [], "fixplan": FIX_MINIMAL},
                    {
                        "art": "strukturell",
                        "konsumenten": [],
                        "randfaelle": [],
                        "fixplan": FIX_STRUKTURELL,
                    },
                ]
            },
        )
    )
    return a


def _freigeben(weg: str) -> dict[str, Any]:
    return {"entscheidung": "freigeben", "weg": weg, "grund": None, "plan": None}


def test_freigabe_nimmt_den_fixplan_des_gewaehlten_wegs_strukturell() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(
        LEITUNG, a.id, _freigeben("strukturell"), nutzer="anna"
    )
    assert sp.aufgaben[a.id].plan == FIX_STRUKTURELL


def test_freigabe_nimmt_den_fixplan_des_gewaehlten_wegs_minimal() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, _freigeben("minimal"), nutzer="anna")
    assert sp.aufgaben[a.id].plan == FIX_MINIMAL


def test_freigabe_plan_im_ergebnis_ersetzt_den_fixplan_nicht() -> None:
    # 05 §10.F5: „`plan` trägt das Programm ein“, ein mitgelieferter `plan` zählt nicht.
    sp = MemSpeicher()
    a = _aufgabe(sp)
    ausgabe = {**_freigeben("minimal"), "plan": fremder_plan(FIX_MINIMAL)}  # gültig, anderer Plan
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    assert sp.aufgaben[a.id].plan == FIX_MINIMAL
