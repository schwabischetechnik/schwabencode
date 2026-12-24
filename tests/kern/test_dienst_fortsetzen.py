# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, K1-6: `fortsetzen` legt keinen zweiten Pull-Request-Lauf an und setzt Unterläufe
ab dem ersten nicht angenommenen fort (03 §8 Z.166, Z.227; 03 Z.89)."""

from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {"audit:effizienz", "audit:redundanz", "audit:security", "audit:slop", "umsetzung:2"}
)

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40


def _pausiert(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt=schritt,
            issue_nr=5,
            zustand=AufgabeZustand.PAUSIERT,
            pause_grund="nutzer",
            **kw,
        )
    )


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.KI,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def _schritte(sp: MemSpeicher, a: Aufgabe, *zustaende: LaufZustand) -> list[str]:
    return [x.schritt for x in sp.laeufe(a.id) if x.zustand in zustaende]


def test_fortsetzen_legt_im_pull_request_keinen_zweiten_lauf_an() -> None:
    sp = MemSpeicher()
    a = _pausiert(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ANGENOMMEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS)
    Dienst(sp, ki_wege=KI_WEGE).fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert _schritte(sp, a, LaufZustand.WARTEND, LaufZustand.LAEUFT) == []
    assert _schritte(sp, a, LaufZustand.ERGEBNIS) == ["pull-request"]
    assert sp.aufgaben[a.id].pr_nr == 7


def test_fortsetzen_legt_im_pull_request_einen_lauf_an_wenn_keiner_im_ergebnis_steht() -> None:
    sp = MemSpeicher()
    a = _pausiert(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ANGENOMMEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    _lauf(sp, a, "pull-request", LaufZustand.ABGEBROCHEN)
    Dienst(sp, ki_wege=KI_WEGE).fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert _schritte(sp, a, LaufZustand.WARTEND) == ["pull-request"]
    assert sp.aufgaben[a.id].pr_nr == 7


def test_fortsetzen_beginnt_audit_ab_dem_ersten_nicht_angenommenen() -> None:
    sp = MemSpeicher()
    a = _pausiert(sp, "audit")
    _lauf(sp, a, "audit:db", LaufZustand.ANGENOMMEN)
    _lauf(sp, a, "audit:logik", LaufZustand.ANGENOMMEN)
    Dienst(sp, ki_wege=KI_WEGE).fortsetzen(LEITUNG, a.id, nutzer="anna")
    angelegt = _schritte(sp, a, LaufZustand.WARTEND)
    assert "audit:db" not in angelegt
    assert "audit:logik" not in angelegt
    assert "audit:slop" in angelegt


def test_fortsetzen_beginnt_umsetzung_ab_dem_ersten_nicht_angenommenen() -> None:
    sp = MemSpeicher()
    a = _pausiert(sp, "umsetzung", plan={"schritte": [{"nr": 1}, {"nr": 2}, {"nr": 3}]})
    _lauf(sp, a, "umsetzung:1", LaufZustand.ANGENOMMEN)
    _lauf(sp, a, "umsetzung:2", LaufZustand.ABGEBROCHEN)
    Dienst(sp, ki_wege=KI_WEGE).fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert _schritte(sp, a, LaufZustand.WARTEND) == ["umsetzung:2"]
