# SPDX-License-Identifier: EUPL-1.2
"""B6: Schritt 12 im Kern. Linsen und Abwägung (05 §10.12), Übernahme früherer Entscheidungen
(05 Z.453), `behoben` (03 Z.91), Arm 2 (05 §10.11) und die Tatsachen aus Schritt 9 (08 §9)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from schwabencode_kern import schema
from schwabencode_kern.befund import (
    BefundSatz,
    Dateiliste,
    Pruefung,
    Schwere,
    Status,
    abwaegen,
    als_dict,
    belegen,
    braucht_linsen,
    fingerabdruck,
    linse_werten,
)
from schwabencode_kern.dienst import Akteur, Dienst, arm2, arm2_temperatur, pruefausgabe
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.pruefungen.sperrliste import DiffTatsachen
from schwabencode_kern.pruefungen.typen import Pruefbericht
from schwabencode_kern.zustand import Klasse, LaufArt, Rolle
from tests.hilfen.befunde import befund_fuer
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

ENTW = Akteur(Rolle.ENTWICKLER)
PRUEF_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "schritte/pruefungen/schema.json").read_text("utf-8")
)
PAKET = "def teilen(a, b):\n    # gewollt: Rest wird verworfen\n"


def test_linse_zaehlt_ein_urteil_nur_mit_woertlichem_zitat() -> None:
    mit = {"urteil": "gewollt", "beleg": {"datei": "a.py", "zeile": 2, "zitat": "# gewollt"}}
    erfunden = {"urteil": "gewollt", "beleg": {"datei": "a.py", "zeile": 2, "zitat": "erfunden"}}
    ohne = {"urteil": "verhindert", "beleg": None}
    assert linse_werten("absicht", mit, PAKET)["urteil"] == "gewollt"
    assert linse_werten("absicht", erfunden, PAKET)["urteil"] == "kein_beleg"
    assert linse_werten("umgebung", ohne, PAKET) == {
        "linse": "umgebung",
        "urteil": "unklar",
        "beleg": None,
    }
    assert linse_werten("ausfuehrung", {"urteil": "tritt_ein", "beleg": None}, PAKET)["urteil"] == (
        "tritt_ein"
    )


@pytest.mark.parametrize(
    ("urteile", "status"),
    [
        ({"absicht": "gewollt", "umgebung": "verhindert"}, Status.GEWOLLT),
        ({"umgebung": "verhindert", "ausfuehrung": "tritt_ein"}, Status.WIDERLEGT),
        ({"ausfuehrung": "tritt_nicht_ein"}, Status.WIDERLEGT),
        ({"ausfuehrung": "tritt_ein", "absicht": "kein_beleg"}, Status.BELEGT),
        ({"ausfuehrung": "unklar"}, Status.UNENTSCHIEDEN),
    ],
)
def test_abwaegung_in_fester_reihenfolge(urteile: dict[str, str], status: Status) -> None:
    assert abwaegen(urteile) is status


def _satz(i: int, runde: int, status: Status, grund: str = "", von: str = "") -> BefundSatz:
    b = befund_fuer(i)
    fp = fingerabdruck(b, "code")
    return BefundSatz(1, 1, (), fp, runde, "audit:logik", b, None, status, grund, von)


def test_linsen_nur_fuer_vermutete_kritische_oder_mehrfache() -> None:
    warnung = _satz(0, 1, Status.VERMUTET)
    assert not braucht_linsen(Status.VERMUTET, warnung)
    assert braucht_linsen(Status.VERMUTET, replace(warnung, weitere_laeufe=(2,)))
    kritisch = replace(warnung, befund=replace(warnung.befund, schwere=Schwere.KRITISCH))
    assert braucht_linsen(Status.VERMUTET, kritisch)
    assert not braucht_linsen(Status.BELEGT, kritisch)


def _audit_in_durchgang_2(sp: MemSpeicher) -> tuple[Dienst, Aufgabe]:
    d = Dienst(sp, ki_wege=frozenset())
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="audit", issue_nr=5, klasse=Klasse.TRIVIAL, durchgang=2)
    )
    return d, a


def test_spaeterer_durchgang_uebernimmt_angenommen_samt_grund() -> None:
    """05 Z.453: Der Fingerabdruck war in Durchgang 1 `angenommen`; dieselbe Meldung in
    Durchgang 2 übernimmt Status, Grund und `entschieden_von`, sonst lehnte `befunde` ab."""
    sp = MemSpeicher()
    d, a = _audit_in_durchgang_2(sp)
    sp.befund_anlegen(_satz(0, 1, Status.ANGENOMMEN, "bewusst so", "anna"))
    aus = {"befunde": [als_dict(befund_fuer(0))], "nicht_geprueft": []}
    d.handergebnis(ENTW, a.id, aus, kennung="audit:logik", nutzer="anna")
    [neu] = sp.befunde(a.id, 2)
    assert (neu.status, neu.status_grund, neu.entschieden_von) == (
        Status.ANGENOMMEN,
        "bewusst so",
        "anna",
    )


def test_belegt_aus_frueherem_durchgang_wird_behoben() -> None:
    """03 Z.91: Endet `befunde` in Durchgang 2 ohne denselben Fingerabdruck `belegt`, wird der
    Satz aus Durchgang 1 `behoben`."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"umsetzung:n1"}))
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="befunde", issue_nr=5, klasse=Klasse.NORMAL, durchgang=2, pruef_runde=1
        )
    )
    sp.befund_anlegen(_satz(0, 1, Status.BELEGT))
    d.lauf_starten(
        ENTW, a.id, LaufArt.PROGRAMM, kennung="befunde", nutzer="anna", modellprofil="pruefer"
    )
    lauf = [x for x in sp.laeufe(a.id) if x.schritt == "befunde"][-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, {"befunde": [], "belegt": 0, "offen": 0})
    assert [x.status for x in sp.befunde(a.id, 1)] == [Status.BEHOBEN]
    assert sp.aufgabe_sperren(a.id).schritt == "pull-request"


def test_juengster_durchgang_gewinnt_vor_dem_filter() -> None:
    """Durchgang 1 `gewollt`, Durchgang 2 `belegt`: Durchgang 3 übernimmt nichts mehr."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset())
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="audit", issue_nr=5, klasse=Klasse.TRIVIAL, durchgang=3)
    )
    sp.befund_anlegen(_satz(0, 1, Status.GEWOLLT, "t.py:3 # gewollt"))
    sp.befund_anlegen(_satz(0, 2, Status.BELEGT))
    aus = {"befunde": [als_dict(befund_fuer(0))], "nicht_geprueft": []}
    d.handergebnis(ENTW, a.id, aus, kennung="audit:logik", nutzer="anna")
    [neu] = sp.befunde(a.id, 3)
    assert (neu.status, neu.status_grund) == (Status.VERMUTET, "")


def test_behoben_erst_wenn_kein_fall_mehr_offen_ist() -> None:
    """03 Z.91: Ist derselbe Befund in Durchgang 2 noch unentschieden, bleibt Durchgang 1
    `belegt`, bis der Schritt endet."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"umsetzung:n1"}))
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="befunde", issue_nr=5, klasse=Klasse.NORMAL, durchgang=2, pruef_runde=1
        )
    )
    sp.befund_anlegen(_satz(0, 1, Status.BELEGT))
    jetzt = _satz(0, 2, Status.VERMUTET)
    sp.befund_anlegen(jetzt)
    d.lauf_starten(
        ENTW, a.id, LaufArt.PROGRAMM, kennung="befunde", nutzer="anna", modellprofil="pruefer"
    )
    lauf = [x for x in sp.laeufe(a.id) if x.schritt == "befunde"][-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    offen = {"fingerabdruck": jetzt.fingerabdruck, "status": "unentschieden", "linsen": []}
    d.lauf_ergebnis(a.id, lauf.id, {"befunde": [offen | {"beleg": None}], "belegt": 0, "offen": 1})
    assert [x.status for x in sp.befunde(a.id, 1)] == [Status.BELEGT]
    assert sp.aufgabe_sperren(a.id).schritt == "befunde"


def test_arm2_temperatur_am_modell_das_laeuft() -> None:
    """R6: gleiches Modell wie Arm 1 heißt Temperatur 0.4, auch wenn das Profil `schreiber` ist."""
    gleich = {"pruefer": "m1", "schreiber": "m1"}
    assert arm2_temperatur("schreiber", "pruefer", gleich) == 0.4
    assert arm2_temperatur("pruefer", "pruefer", {"pruefer": "m1"}) == 0.4
    assert arm2_temperatur("schreiber", "pruefer", {"pruefer": "m1", "schreiber": "m2"}) is None


def test_beleg_schwaerzt_bekannte_werte_des_projekts() -> None:
    """Die Trefferzeilen der Belegprüfung tragen keinen bekannten Wert des Projekts."""
    wert = "wert-9f8e7d6c5b4a"
    dateien = Dateiliste(["config/zugang.ini"], lambda _p: f"passwort = {wert}\n")
    b = replace(befund_fuer(0), pruefung=Pruefung("muster_vorhanden", "config/*.ini", "=", None))
    beleg = belegen(b, dateien, bekannt=(wert,)).beleg
    assert beleg is not None and beleg["treffer"] and wert not in json.dumps(beleg)


def test_arm2_waehlt_schreiber_nur_mit_anderem_modell() -> None:
    assert arm2("pruefer", {"pruefer": "m1", "schreiber": "m2"}) == ("schreiber", None)
    assert arm2("pruefer", {"pruefer": "m1", "schreiber": "m1"}) == ("pruefer", 0.4)
    assert arm2("pruefer", {"pruefer": "m1"}) == ("pruefer", 0.4)


def test_pruefausgabe_traegt_die_tatsachen_des_diffs() -> None:
    """08 §9: `diff_zeilen` und `db_bezug` aus Schritt 9; ohne Tatsachen `null` (Vorgabe gilt)."""
    bericht = Pruefbericht((), (), True, {})
    aus = pruefausgabe("c" * 40, bericht, tatsachen=DiffTatsachen(False, 12))
    assert (aus["diff_zeilen"], aus["db_bezug"]) == (12, False)
    assert schema.validieren(PRUEF_SCHEMA, aus) == []
    leer = pruefausgabe("c" * 40, bericht)
    assert (leer["diff_zeilen"], leer["db_bezug"]) == (None, None)
