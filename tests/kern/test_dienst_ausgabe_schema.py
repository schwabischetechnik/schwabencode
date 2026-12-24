# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 A4g (G-001:AC-07): der Dienst nimmt nur schemagültige Ergebnisse an.

03 Z.42: `ergebnis` heißt „ein schemagültiges Ergebnis liegt vor“. Jeder Weg, der einem Lauf eine
Ausgabe gibt (`handergebnis`, `lauf_ergebnis`, `annehmen`), prüft sie gegen das aufgelöste Schema
des Schritts (03 Z.223, 05 §5). Eine Ablehnung lässt Lauf und Aufgabe unverändert, und der
Fehlertext nennt das Feld."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"umsetzung:1"})

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
FIX: dict[str, Any] = {"schritte": ["minimal"]}


def _ohne(ausgabe: dict[str, Any], feld: str) -> dict[str, Any]:
    return {k: v for k, v in ausgabe.items() if k != feld}


def _frei_aufgabe(sp: MemSpeicher, schritt: str, kette: Kette = Kette.HAUPT) -> Aufgabe:
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=kette, schritt=schritt, issue_nr=5))
    if schritt == "f-freigabe":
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
                        {"art": "minimal", "konsumenten": [], "randfaelle": [], "fixplan": FIX}
                    ]
                },
            )
        )
    return a


def _unveraendert(sp: MemSpeicher, a: Aufgabe, laeufe_vorher: int) -> None:
    assert sp.aufgaben[a.id] == a
    assert len(sp.laeufe(a.id)) == laeufe_vorher
    assert not any(x.zustand is LaufZustand.ERGEBNIS for x in sp.laeufe(a.id))


FALLE_HAND: list[tuple[str, Kette, dict[str, Any], str]] = [
    ("plan-freigabe", Kette.HAUPT, {}, "entscheidung"),
    # G1: ein fehlendes `entscheidung` wurde als freigeben gelesen
    ("plan-freigabe", Kette.HAUPT, _ohne(voll("plan-freigabe"), "entscheidung"), "entscheidung"),
    ("plan-freigabe", Kette.HAUPT, _ohne(voll("plan-freigabe"), "grund"), "grund"),
    ("f-freigabe", Kette.FEHLER, {}, "entscheidung"),
    # G2: `grund` ist Pflichtfeld (null erlaubt), sein Fehlen ist ungültig
    ("f-freigabe", Kette.FEHLER, _ohne(voll("f-freigabe", weg="minimal"), "grund"), "grund"),
    ("entscheidungen", Kette.HAUPT, {}, "antworten"),
]


@pytest.mark.parametrize(("schritt", "kette", "ausgabe", "feld"), FALLE_HAND)
def test_handergebnis_ungueltig_wird_abgelehnt(
    schritt: str, kette: Kette, ausgabe: dict[str, Any], feld: str
) -> None:
    sp = MemSpeicher()
    a = _frei_aufgabe(sp, schritt, kette)
    vorher = len(sp.laeufe(a.id))
    with pytest.raises(Abgelehnt, match=feld):
        Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
    _unveraendert(sp, a, vorher)


def test_fehlendes_entscheidung_bei_plan_freigabe_gibt_keine_freigabe() -> None:
    sp = MemSpeicher()
    a = _frei_aufgabe(sp, "plan-freigabe")
    with pytest.raises(Abgelehnt, match="entscheidung"):
        Dienst(sp, ki_wege=KI_WEGE).handergebnis(
            LEITUNG, a.id, {"grund": None, "plan": None}, nutzer="anna"
        )
    assert sp.aufgaben[a.id].schritt == "plan-freigabe"
    assert sp.aufgaben[a.id].plan is None


@pytest.mark.parametrize("wert", ["ja", 1])
def test_deploy_bestanden_falscher_typ_wird_abgelehnt(wert: Any) -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="deploy-integration", issue_nr=5, merge_commit=KOPF, kopf_commit=KOPF)
    )
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="deploy-integration",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.LAEUFT,
            runde=a.durchgang,
        )
    )
    ausgabe = {**voll("deploy-integration"), "bestanden": wert}
    with pytest.raises(Abgelehnt, match="bestanden"):
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert sp.aufgaben[a.id] == a
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.LAEUFT
    assert sp.laeufe(a.id)[0].ausgabe == {}


def test_lauf_ergebnis_ohne_pflichtfeld_wird_abgelehnt() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="triage", issue_nr=5))
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="triage",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=a.durchgang,
        )
    )
    with pytest.raises(Abgelehnt, match="klasse"):
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, _ohne(voll("triage"), "klasse"))
    assert sp.aufgaben[a.id] == a
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.LAEUFT


def test_annehmen_eines_ungueltigen_ergebnisses_wird_abgelehnt() -> None:
    sp = MemSpeicher()
    a = _frei_aufgabe(sp, "plan-freigabe")
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="plan-freigabe",
            art=LaufArt.MENSCH,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.durchgang,
            ausgabe={},
        )
    )
    with pytest.raises(Abgelehnt, match="entscheidung"):
        Dienst(sp, ki_wege=KI_WEGE).annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")
    assert sp.aufgaben[a.id] == a
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.ERGEBNIS


def test_gueltige_ausgaben_werden_weiter_angenommen() -> None:
    sp = MemSpeicher()
    a = _frei_aufgabe(sp, "plan-freigabe")
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, voll("plan-freigabe"), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
