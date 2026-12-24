# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, A4l: `Lauf.runde` nach 02 Z.166 und die eine Regel `aktuelle_runde` (A93, A94).

Der Lauf hat nur `runde`. Beim Anlegen und bei jedem Vergleich „ist dieser Lauf aktuell“ gilt
dieselbe Funktion: Schritte 3 bis 7 `plan_runde`, 8 bis 12 `durchgang`, 13 bis 16 `durchgang`
(Abweichung von „sonst 0“, A94, vorläufig), alles andere 0."""

from dataclasses import replace

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, NeuerLauf, aktuelle_runde
from schwabencode_kern.kommentar import soll_etiketten
from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
A = Aufgabe(id=1, plan_runde=2, durchgang=3)


@pytest.mark.parametrize("schritt", ["chat", "chat:nachricht", "triage", "erkundung"])
def test_schritte_0_bis_2_tragen_null(schritt: str) -> None:
    assert aktuelle_runde(A, schritt) == 0


@pytest.mark.parametrize(
    "schritt",
    ["planentwurf", "plan-review", "entscheidungen", "plankorrektur", "plan-freigabe"],
)
def test_schritte_3_bis_7_tragen_die_plan_runde(schritt: str) -> None:
    assert aktuelle_runde(A, schritt) == 2


@pytest.mark.parametrize(
    "schritt",
    ["umsetzung:1", "umsetzung:n1", "pruefungen", "audit:logik", "diff-review:2", "befunde"],
)
def test_schritte_8_bis_12_tragen_den_durchgang(schritt: str) -> None:
    assert aktuelle_runde(A, schritt) == 3


@pytest.mark.parametrize(
    "schritt", ["pull-request", "deploy-integration", "deploy-live", "rueckblick"]
)
def test_schritte_13_bis_16_tragen_den_durchgang_abweichung_a94(schritt: str) -> None:
    assert aktuelle_runde(A, schritt) == 3


@pytest.mark.parametrize(
    "schritt", ["f-sammeln", "f-ursache", "f-wege", "f-validieren", "f-freigabe"]
)
def test_fehlerkette_traegt_null(schritt: str) -> None:
    assert (
        aktuelle_runde(Aufgabe(id=1, kette=Kette.FEHLER, plan_runde=2, durchgang=3), schritt) == 0
    )


def _lauf(a: Aufgabe, schritt: str, zustand: LaufZustand, runde: int) -> Lauf:
    return Lauf(0, a.id, schritt, LaufArt.KI, zustand, runde=runde)


def test_planlauf_nach_der_zweiten_planrunde_ist_nicht_mehr_aktuell() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="plan-review", plan_runde=1, issue_nr=5))
    alt = sp.lauf_anlegen(_lauf(a, "plan-review", LaufZustand.LAEUFT, runde=1))
    sp.aufgaben[a.id] = Aufgabe(id=a.id, schritt="plan-review", plan_runde=2, issue_nr=5)
    with pytest.raises(Abgelehnt, match="nicht aktuell"):
        Dienst(sp).lauf_ergebnis(a.id, alt.id, {})


def test_lauf_der_schritte_8_bis_12_nach_einem_ruecksprung_ist_nicht_mehr_aktuell() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="pruefungen", durchgang=1, issue_nr=5))
    alt = sp.lauf_anlegen(_lauf(a, "pruefungen", LaufZustand.LAEUFT, runde=1))
    sp.aufgaben[a.id] = Aufgabe(id=a.id, schritt="pruefungen", durchgang=2, issue_nr=5)
    with pytest.raises(Abgelehnt, match="nicht aktuell"):
        Dienst(sp).lauf_ergebnis(a.id, alt.id, {})


# Die drei Lesestellen der Abweichung A94 (Schritte 13 bis 16 nach fortsetzen_in, 03 Z.221).


def test_alter_pr_lauf_blockiert_fortsetzen_nicht_dienst_712() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="pull-request",
            durchgang=2,
            issue_nr=5,
            zustand=AufgabeZustand.PAUSIERT,
            pause_grund="nutzer",
            pr_nr=7,
            kopf_commit=KOPF,
        )
    )
    sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pruefungen",
            LaufArt.PROGRAMM,
            LaufZustand.ANGENOMMEN,
            runde=2,
            ausgabe=voll("pruefungen", commit=KOPF),
        )
    )
    sp.lauf_anlegen(_lauf(a, "pull-request", LaufZustand.ERGEBNIS, runde=1))
    Dienst(sp).fortsetzen(LEITUNG, a.id, nutzer="anna")
    neu = [x for x in sp.laeufe(a.id) if x.zustand is LaufZustand.WARTEND]
    assert [(x.schritt, x.runde) for x in neu] == [("pull-request", 2)]


def test_spaetes_ergebnis_des_alten_pr_laufs_wird_abgelehnt_dienst_877() -> None:
    # Beide PR-Läufe entstehen über den Dienst: `runde` kommt aus `aktuelle_runde`, nicht von Hand.
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="pull-request", durchgang=1, issue_nr=5, kopf_commit=KOPF)
    )
    sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pruefungen",
            LaufArt.PROGRAMM,
            LaufZustand.ANGENOMMEN,
            runde=1,
            ausgabe=voll("pruefungen", commit=KOPF),
        )
    )
    dienst = Dienst(sp)
    neuer_pr = NeuerLauf("pull-request", LaufArt.PROGRAMM)
    dienst._lauf_zu(a.id, neuer_pr)
    # A4t-1: Der zweite aktive Lauf derselben Kennung entsteht als Altbestand am Speicher: der
    # erste liegt kurz im `ergebnis` (kein aktiver Lauf), der zweite entsteht über den Dienst,
    # dann wartet der erste wieder.
    erster = [x for x in sp.laeufe(a.id) if x.schritt == "pull-request"][0]
    sp.lauf_aendern(replace(erster, zustand=LaufZustand.ERGEBNIS))
    dienst._lauf_zu(a.id, neuer_pr)
    sp.lauf_aendern(erster)
    alt, aktuell = [x for x in sp.laeufe(a.id) if x.schritt == "pull-request"]
    assert (alt.runde, aktuell.runde) == (1, 1)
    # Der zweite Lauf steht im Ergebnis, der Pull-Request wird geschlossen, dann `fortsetzen_in`.
    dienst.lauf_begonnen(a.id, aktuell.id, BEGINN)
    dienst.lauf_ergebnis(a.id, aktuell.id, voll("pull-request"))
    dienst.lauf_begonnen(a.id, alt.id, BEGINN)
    dienst.pr_geschlossen(a.id, 7)
    # K8e/K8f (A726, A727, A731): Die Schließung bricht den laufenden alten Lauf ab. Damit die
    # zweite Linie (Durchgang) geprüft bleibt, läuft er nach `fortsetzen_in` (das den Schritt
    # verlässt und sonst erneut abbräche, A730) als Altbestand am Speicher weiter.
    abgebrochen = next(x for x in sp.laeufe(a.id) if x.id == alt.id)
    assert abgebrochen.zustand is LaufZustand.ABGEBROCHEN
    dienst.fortsetzen_in(LEITUNG, a.id, "neuer Durchgang", nutzer="anna")
    assert sp.aufgaben[a.id].durchgang == 2
    sp.aufgaben[a.id] = replace(sp.aufgaben[a.id], schritt="pull-request")
    sp.lauf_aendern(replace(abgebrochen, zustand=LaufZustand.LAEUFT))
    # Das späte Ergebnis des alten Laufs (Runde 1) trifft auf den Durchgang 2.
    with pytest.raises(Abgelehnt, match="Durchgang ist nicht aktuell"):
        dienst.lauf_ergebnis(a.id, alt.id, voll("pull-request"))


def test_triage_ergebnis_wartet_auf_den_menschen_mit_durchgang_null() -> None:
    a = Aufgabe(id=1, schritt="triage", durchgang=0)
    assert "wartet-auf-mensch" in soll_etiketten(a, (_lauf(a, "triage", LaufZustand.ERGEBNIS, 0),))


def test_alter_pr_lauf_zaehlt_nicht_fuer_wartet_auf_mensch_kommentar_219() -> None:
    a = Aufgabe(id=1, schritt="pull-request", durchgang=2)
    alt = _lauf(a, "pull-request", LaufZustand.ERGEBNIS, runde=1)
    jetzt = _lauf(a, "pull-request", LaufZustand.ERGEBNIS, runde=2)
    assert "wartet-auf-mensch" not in soll_etiketten(a, (alt,))
    assert "wartet-auf-mensch" in soll_etiketten(a, (alt, jetzt))
