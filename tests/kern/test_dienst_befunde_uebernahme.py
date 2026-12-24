# SPDX-License-Identifier: EUPL-1.2
"""A4j-2a2a-i „Stati der befunde-Annahme in die Sätze“ (05 §10.12 Z.476, 02 Z.212, A167).

Jeder Fall läuft über beide Annahmewege, die `befunde` erreichen: `handergebnis` und
`lauf_ergebnis`."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from schwabencode_kern.befund import BefundSatz, Status, Wahl, fingerabdruck
from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand
from tests.hilfen.befunde import befund_fuer, befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import ENTW, _bei, _bild

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"umsetzung:n1"})

WEGE = pytest.mark.parametrize("weg", ["hand", "lauf"])
Paare = list[tuple[str, str]]


def _lage(
    weg: str, n: int
) -> tuple[MemSpeicher, Dienst, Aufgabe, Callable[[Paare], None], list[str]]:
    """Aufgabe in `befunde` mit `n` Sätzen (`vermutet`, Gruppe code); `ruf` meldet je Paar
    (Fingerabdruck, Status) eine Ausgabe mit `offen` 1 über den Weg."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "befunde", klasse=Klasse.NORMAL, durchgang=1)
    fps = befunde_aufbauen(sp, a, befunde_liste(0, n))

    def ausgabe(paare: Paare) -> dict[str, Any]:
        liste = [{"fingerabdruck": f, "status": s, "linsen": [], "beleg": None} for f, s in paare]
        return {"befunde": liste, "belegt": 0, "offen": 1}

    if weg == "hand":
        return (
            sp,
            d,
            a,
            lambda p: d.handergebnis(ENTW, a.id, ausgabe(p), kennung="befunde", nutzer="anna"),
            fps,
        )
    d.lauf_starten(
        ENTW, a.id, LaufArt.PROGRAMM, kennung="befunde", nutzer="anna", modellprofil="schreiber"
    )
    lauf = [x for x in sp.laeufe(a.id) if x.schritt == "befunde"][-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    return sp, d, a, lambda p: d.lauf_ergebnis(a.id, lauf.id, ausgabe(p)), fps


def _satz(sp: MemSpeicher, a: Aufgabe, fp: str) -> BefundSatz:
    return next(x for x in sp.befunde(a.id, 1) if x.fingerabdruck == fp)


def _setze(sp: MemSpeicher, a: Aufgabe, fp: str, **felder: Any) -> None:
    sp.befund_aendern(replace(_satz(sp, a, fp), **felder))


@WEGE
def test_annahme_uebernimmt_den_status_je_satz(weg: str) -> None:
    sp, _, a, ruf, fps = _lage(weg, 3)
    for i, fp in enumerate(fps):
        assert _satz(sp, a, fp).status is Status.VERMUTET  # Positivkontrolle
        _setze(sp, a, fp, status_grund=f"g{i}")
    stati = ["gewollt", "widerlegt", "unentschieden"]
    ruf(list(zip(fps, stati, strict=True)))
    for i, (fp, s) in enumerate(zip(fps, stati, strict=True)):
        x = _satz(sp, a, fp)
        assert (x.status, x.status_grund, x.entschieden_von) == (Status(s), f"g{i}", "")
    assert sp.aufgabe_sperren(a.id).schritt == "befunde"


@WEGE
def test_annahme_laesst_entschiedene_saetze_stehen(weg: str) -> None:
    sp, _, a, ruf, fps = _lage(weg, 3)
    for i, fp in enumerate(fps):
        _setze(sp, a, fp, status_grund=f"g{i}", entschieden_von=f"ev{i}")
    ruf(list(zip(fps, ["gewollt", "widerlegt", "unentschieden"], strict=True)))
    for i, fp in enumerate(fps):
        x = _satz(sp, a, fp)
        assert (x.status, x.status_grund, x.entschieden_von) == (Status.VERMUTET, f"g{i}", f"ev{i}")


@WEGE
def test_befund_entscheiden_weist_einen_von_hand_gesetzten_satz_ab(weg: str) -> None:
    sp, d, a, ruf, fps = _lage(weg, 1)
    ruf([(fps[0], "unentschieden")])
    assert _satz(sp, a, fps[0]).status is Status.UNENTSCHIEDEN  # die Annahme übernimmt
    _setze(sp, a, fps[0], status=Status.GEWOLLT, status_grund="weil")  # ohne `entschieden_von`
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Befund nicht offen"):  # kein offener Fall (Plan Z.451)
        d.befund_entscheiden(ENTW, a.id, fps[0], Wahl.BEHEBEN, "", "u")
    assert _bild(sp) == vorher
    x = _satz(sp, a, fps[0])
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, "weil", "")


@WEGE
def test_befund_entscheiden_nimmt_den_lauf_nicht_neu_auf_andere_saetze_an(weg: str) -> None:
    """Rotprobe (6), S1: der Schalter `uebernehmen=False` an `befund_entscheiden`."""
    sp, d, a, ruf, (f1, f2) = _lage(weg, 2)
    ruf([(f1, "unentschieden"), (f2, "widerlegt")])
    # von Hand gesetzt, ohne `entschieden_von`
    _setze(sp, a, f2, status=Status.GEWOLLT, status_grund="weil")
    d.befund_entscheiden(ENTW, a.id, f1, Wahl.BEHEBEN, "", "nutzer")
    x = _satz(sp, a, f1)
    assert (x.status, x.entschieden_von) == (Status.BELEGT, "nutzer")
    x = _satz(sp, a, f2)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, "weil", "")
    assert sp.aufgabe_sperren(a.id).schritt == "umsetzung"


@WEGE
def test_unbekannter_fingerabdruck_wird_abgelehnt(weg: str) -> None:
    sp, _, a, ruf, fps = _lage(weg, 1)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Unbekannter Fingerabdruck"):
        ruf([(fps[0], "unentschieden"), ("0" * 16, "unentschieden")])
    assert _bild(sp) == vorher
    assert _satz(sp, a, fps[0]).status is Status.VERMUTET


@WEGE
def test_satz_der_gruppe_plan_ist_kein_ziel_der_uebernahme(weg: str) -> None:
    sp, _, a, ruf, fps = _lage(weg, 1)
    b = befund_fuer(7)
    plan = fingerabdruck(b, "plan")
    sp.befund_anlegen(BefundSatz(a.id, 0, (), plan, 1, "plan-review", b))
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Unbekannter Fingerabdruck"):
        ruf([(fps[0], "unentschieden"), (plan, "unentschieden")])
    assert _bild(sp) == vorher


@WEGE
@pytest.mark.parametrize("status", ["gewollt", "angenommen"])
def test_gewollt_und_angenommen_brauchen_einen_grund_im_satz(weg: str, status: str) -> None:
    """Rotprobe (11), N1: ohne Grund im Satz scheitert die Annahme, mit Grund bleibt er."""
    sp, _, a, ruf, (f1, f2) = _lage(weg, 2)
    _setze(sp, a, f2, status=Status.UNENTSCHIEDEN, status_grund="x")
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Grund fehlt"):
        ruf([(f1, status)])
    assert _bild(sp) == vorher
    x = _satz(sp, a, f1)
    assert (x.status, x.status_grund) == (Status.VERMUTET, "")
    assert not any(y.zustand is LaufZustand.ANGENOMMEN for y in sp.laeufe(a.id))
    assert sp.aufgabe_sperren(a.id).schritt == "befunde"
    ruf([(f2, "angenommen")])
    x = _satz(sp, a, f2)
    assert (x.status, x.status_grund) == (Status.ANGENOMMEN, "x")
    assert any(y.zustand is LaufZustand.ANGENOMMEN for y in sp.laeufe(a.id))
