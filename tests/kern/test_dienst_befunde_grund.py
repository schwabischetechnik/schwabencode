# SPDX-License-Identifier: EUPL-1.2
"""A4j-2a2a-ii „Grund aus dem Beleg bei gewollt und angenommen“ (05 Z.463, Z.469, 02 Z.212).

Jeder Fall läuft über beide Annahmewege, die `befunde` erreichen. Die Einträge sind
schemagültig und tragen den Beleg der Linse `absicht`."""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.befund import BefundSatz, Status, fingerabdruck
from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import Klasse, LaufArt
from tests.hilfen.befunde import befund_fuer, befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import ENTW, _bei, _bild

WEGE = pytest.mark.parametrize("weg", ["hand", "lauf"])
SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schritte" / "befunde" / "schema.json").read_text(
        encoding="utf-8"
    )
)
BELEG = ("src/beispiel_0.py", 7, "# gewollt: Test hält es fest")
GRUND = "src/beispiel_0.py:7 # gewollt: Test hält es fest"


def _eintrag(
    i: int, status: str, beleg: tuple[str, int, str] | None, urteil: str = "gewollt"
) -> dict[str, Any]:
    """Ein Eintrag der Ausgabe: `angenommen` ohne Linsen, sonst die Linse `absicht` mit dem
    Urteil und dem Beleg `(datei, zeile, zitat)` oder `null`."""
    b = None if beleg is None else dict(zip(("datei", "zeile", "zitat"), beleg, strict=True))
    linsen = [] if status == "angenommen" else [{"linse": "absicht", "urteil": urteil, "beleg": b}]
    fp = fingerabdruck(befund_fuer(i), "code")
    return {"fingerabdruck": fp, "status": status, "linsen": linsen, "beleg": None}


def _lage(weg: str) -> tuple[MemSpeicher, Aufgabe, Callable[[list[dict[str, Any]]], None]]:
    """Aufgabe in `befunde` mit drei Sätzen `vermutet` (F1 bis F3); `ruf` meldet die Einträge."""
    sp = MemSpeicher()
    d = Dienst(sp)
    a = _bei(sp, "befunde", klasse=Klasse.NORMAL, durchgang=1)
    befunde_aufbauen(sp, a, befunde_liste(0, 3))

    def ausgabe(eintraege: list[dict[str, Any]]) -> dict[str, Any]:
        aus = {"befunde": eintraege, "belegt": 0, "offen": 1}
        assert schema.validieren(SCHEMA, aus) == []
        return aus

    if weg == "hand":
        return (
            sp,
            a,
            lambda e: d.handergebnis(ENTW, a.id, ausgabe(e), kennung="befunde", nutzer="anna"),
        )
    d.lauf_starten(
        ENTW, a.id, LaufArt.PROGRAMM, kennung="befunde", nutzer="anna", modellprofil="schreiber"
    )
    lauf = [x for x in sp.laeufe(a.id) if x.schritt == "befunde"][-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    return sp, a, lambda e: d.lauf_ergebnis(a.id, lauf.id, ausgabe(e))


def _satz(sp: MemSpeicher, a: Aufgabe, i: int) -> BefundSatz:
    fp = fingerabdruck(befund_fuer(i), "code")
    return next(x for x in sp.befunde(a.id, 1) if x.fingerabdruck == fp)


def _setze(sp: MemSpeicher, a: Aufgabe, i: int, **felder: Any) -> None:
    sp.befund_aendern(replace(_satz(sp, a, i), **felder))


@WEGE
def test_gewollt_nimmt_den_grund_aus_dem_beleg(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    assert _satz(sp, a, 0).status_grund == ""  # Positivkontrolle
    ruf([_eintrag(0, "gewollt", BELEG)])
    x = _satz(sp, a, 0)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, GRUND, "")


@WEGE
def test_gewollt_laesst_den_entschiedenen_satz_stehen(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    _setze(sp, a, 0, entschieden_von="ev")
    ruf([_eintrag(0, "gewollt", BELEG)])
    x = _satz(sp, a, 0)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.VERMUTET, "", "ev")


@WEGE
def test_gewollt_ohne_beleg_braucht_einen_grund_im_satz(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Grund fehlt"):
        ruf([_eintrag(1, "gewollt", None)])
    assert _bild(sp) == vorher
    assert _satz(sp, a, 1).status is Status.VERMUTET
    _setze(sp, a, 1, status_grund="alt")
    ruf([_eintrag(1, "gewollt", None)])
    x = _satz(sp, a, 1)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.GEWOLLT, "alt", "")


@WEGE
def test_angenommen_nimmt_nur_den_grund_aus_dem_satz(weg: str) -> None:
    sp, a, ruf = _lage(weg)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Grund fehlt"):
        ruf([_eintrag(2, "angenommen", None)])
    assert _bild(sp) == vorher
    assert _satz(sp, a, 2).status is Status.VERMUTET
    _setze(sp, a, 2, status_grund="weil")
    ruf([_eintrag(2, "angenommen", None)])
    x = _satz(sp, a, 2)
    assert (x.status, x.status_grund, x.entschieden_von) == (Status.ANGENOMMEN, "weil", "")


@WEGE
@pytest.mark.parametrize(
    "urteil, beleg",
    [("kein_beleg", BELEG), ("gewollt", (*BELEG[:2], " \t"))],
    ids=["K1-urteil", "K2-zitat"],
)
def test_beleg_zaehlt_nur_bei_gewollt_und_nicht_leerem_zitat(
    weg: str, urteil: str, beleg: tuple[str, int, str]
) -> None:
    sp, a, ruf = _lage(weg)
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Grund fehlt"):
        ruf([_eintrag(0, "gewollt", beleg, urteil)])
    assert _bild(sp) == vorher
    _setze(sp, a, 0, status_grund="alt")
    ruf([_eintrag(0, "gewollt", beleg, urteil)])
    assert _satz(sp, a, 0).status_grund == "alt"
