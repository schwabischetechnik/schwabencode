# SPDX-License-Identifier: EUPL-1.2
"""B1, A4k-1b und A4q-4: der Annahmeweg (`ergebnis` → `angenommen`, 03 Z.48), der Plan in der
Ausgabe der Freigabe (05 Z.399, Z.531, A184), die Vier-Augen-Regel auf beiden Freigabewegen
(05 Z.401, A185) und die Zurückweisung von Hand ohne Issue (03 Z.154, A186)."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Projekt
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"planentwurf", "plankorrektur", "umsetzung:1"})

LEITUNG = Akteur(Rolle.LEITUNG)
PLAN = voll("planentwurf")
FIX: dict[str, Any] = {"schritte": ["minimal"]}


class Mitschrift(MemSpeicher):
    """Merkt sich jeden Zustand, in dem ein Lauf angelegt oder gespeichert wird."""

    def __init__(self, projekt: Projekt | None = None) -> None:
        super().__init__(projekt)
        self.zustaende: list[LaufZustand] = []

    def lauf_anlegen(self, lauf: Lauf) -> Lauf:
        self.zustaende.append(lauf.zustand)
        return super().lauf_anlegen(lauf)

    def lauf_aendern(self, lauf: Lauf) -> None:
        self.zustaende.append(lauf.zustand)
        super().lauf_aendern(lauf)


def _freigabe(sp: MemSpeicher, **kw: Any) -> Aufgabe:
    felder: dict[str, Any] = {"schritt": "plan-freigabe", "issue_nr": 5, "plan_entwurf": PLAN}
    return sp.aufgabe_neu(Aufgabe(id=0, plan_runde=1, **{**felder, **kw}))


def _plan_lauf(sp: MemSpeicher, a: Aufgabe, art: LaufArt, von: str | None) -> None:
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="planentwurf",
            art=art,
            zustand=LaufZustand.ANGENOMMEN,
            runde=a.plan_runde,
            ausgefuehrt_von=von,
            ausgabe=PLAN,
        )
    )


def _letzter(sp: MemSpeicher, a: Aufgabe, schritt: str) -> Lauf:
    return [x for x in sp.laeufe(a.id) if x.schritt == schritt][-1]


def _freigeben() -> dict[str, Any]:
    return {"entscheidung": "freigeben", "grund": None, "plan": None}


def test_handergebnis_bucht_ergebnis_dann_angenommen() -> None:
    sp = Mitschrift()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="erkundung", issue_nr=5))
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, voll("erkundung"), nutzer="anna")
    # Anlage im `ergebnis`, dann der Wechsel nach `angenommen`; danach der Lauf von `planentwurf`.
    assert sp.zustaende[:2] == [LaufZustand.ERGEBNIS, LaufZustand.ANGENOMMEN]
    lauf = _letzter(sp, a, "erkundung")
    assert (lauf.zustand, lauf.entschieden_von, lauf.ausgefuehrt_von) == (
        LaufZustand.ANGENOMMEN,
        "anna",
        "anna",
    )
    assert sp.aufgaben[a.id].schritt == "planentwurf"


def test_freigabe_von_hand_traegt_den_freigegebenen_plan_in_der_ausgabe() -> None:
    sp = MemSpeicher()
    a = _freigabe(sp)
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, _freigeben(), nutzer="anna")
    lauf = _letzter(sp, a, "plan-freigabe")
    assert lauf.ausgabe["plan"] == PLAN == sp.aufgaben[a.id].plan


def test_f_freigabe_traegt_den_fixplan_des_wegs_in_der_ausgabe() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-freigabe", issue_nr=5))
    validierung = {"art": "minimal", "konsumenten": [], "randfaelle": [], "fixplan": FIX}
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-validieren",
            art=LaufArt.KI,
            zustand=LaufZustand.ANGENOMMEN,
            ausgabe={"validierungen": [validierung]},
        )
    )
    ausgabe = {**_freigeben(), "weg": "minimal"}
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    assert _letzter(sp, a, "f-freigabe").ausgabe["plan"] == FIX


def test_zurueckweisung_von_hand_laesst_plan_leer_und_braucht_kein_issue() -> None:
    sp = MemSpeicher()
    a = _freigabe(sp, issue_nr=None)
    d = Dienst(sp, ki_wege=KI_WEGE)
    with pytest.raises(Abgelehnt, match="wartet auf Forgejo"):  # Freigeben braucht das Issue
        d.handergebnis(LEITUNG, a.id, _freigeben(), nutzer="anna")
    ausgabe = {"entscheidung": "zurueckweisen", "grund": "Schritt 2 fehlt", "plan": None}
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    lauf = _letzter(sp, a, "plan-freigabe")
    assert (lauf.zustand, lauf.grund, lauf.ausgabe.get("plan")) == (
        LaufZustand.ZURUECKGEWIESEN,
        "Schritt 2 fehlt",
        None,
    )
    assert sp.aufgaben[a.id].schritt == "plankorrektur"


# --- Vier Augen (A4q-4) --------------------------------------------------------------------


def _vier_augen(art: LaufArt, vier_augen: bool = True) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher(Projekt(vier_augen=vier_augen))
    a = _freigabe(sp)
    _plan_lauf(sp, a, art, "anna" if art is LaufArt.MENSCH else None)
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _mensch_im_ergebnis(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    """Weg 1: ein Freigabe-Lauf der Art `mensch` im `ergebnis` (nur über die Testhilfe)."""
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="plan-freigabe",
            art=LaufArt.MENSCH,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.plan_runde,
            ausgefuehrt_von="bert",
            ausgabe=_freigeben(),
        )
    )


def test_vier_augen_sperrt_die_freigabe_von_hand_durch_den_planautor() -> None:
    d, sp, a = _vier_augen(LaufArt.MENSCH)
    with pytest.raises(Abgelehnt, match="Vier Augen"):
        d.handergebnis(LEITUNG, a.id, _freigeben(), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "plan-freigabe"
    d.handergebnis(LEITUNG, a.id, _freigeben(), nutzer="bert")
    assert sp.aufgaben[a.id].schritt == "umsetzung"


def test_vier_augen_sperrt_die_annahme_durch_den_planautor() -> None:
    d, sp, a = _vier_augen(LaufArt.MENSCH)
    lauf = _mensch_im_ergebnis(sp, a)
    with pytest.raises(Abgelehnt, match="Vier Augen"):
        d.annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")
    d.annehmen(LEITUNG, a.id, lauf.id, nutzer="bert")
    assert sp.aufgaben[a.id].schritt == "umsetzung"


@pytest.mark.parametrize("weg", ["handergebnis", "annehmen"])
def test_vier_augen_greift_nicht_ohne_schalter_und_nicht_nach_ki_plan(weg: str) -> None:
    for art, schalter in ((LaufArt.MENSCH, False), (LaufArt.KI, True)):
        d, sp, a = _vier_augen(art, schalter)
        if weg == "handergebnis":
            d.handergebnis(LEITUNG, a.id, _freigeben(), nutzer="anna")
        else:
            d.annehmen(LEITUNG, a.id, _mensch_im_ergebnis(sp, a).id, nutzer="anna")
        assert sp.aufgaben[a.id].schritt == "umsetzung"


def test_vier_augen_laesst_die_zurueckweisung_durch_den_planautor_zu() -> None:
    d, sp, a = _vier_augen(LaufArt.MENSCH)
    ausgabe = {"entscheidung": "zurueckweisen", "grund": "Schritt 2 fehlt", "plan": None}
    d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "plankorrektur"
