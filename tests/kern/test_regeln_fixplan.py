# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-3): die zwei Formregeln des Fixplans von `f-validieren` (05 §10.F4,
Z.525): Regel 15 `fixplan-beginnt-mit-nachstelltest`, Regel 16 `fixplan-endet-gleich-gruen`
(A230, A231). Der Fixplan liegt je Weg unter `validierungen[].fixplan` (A212).

Basis jedes Falls ist die ganze Ausgabe `tests/hilfen/schein/f-validieren/gesamt.json` (beide
Wege, schemagültig, erfüllt beide Regeln; A255); jeder gebrochene Fall ist schemagültig und
verletzt genau eine Regel. `minimal.json` und `strukturell.json` sind die Antworten je Frage."""

import copy
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen, validieren
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, _schein, voll
from tests.hilfen.haken import Skript, ausfuehren_mit, bruecke
from tests.hilfen.speicher import MemSpeicher

ENTW = Akteur(Rolle.ENTWICKLER)
R15 = "fixplan-beginnt-mit-nachstelltest"
R16 = "fixplan-endet-gleich-gruen"


def _gueltig(ausgabe: dict[str, Any]) -> dict[str, Any]:
    """Prüfaussage jedes Falls: die Ausgabe ist schemagültig (gemessen mit dem Schemaprüfer)."""
    assert validieren(_aufgeloest("f-validieren"), ausgabe) == []
    return ausgabe


def _basis() -> dict[str, Any]:
    return _gueltig(voll("f-validieren"))


def _schritte(ausgabe: dict[str, Any], weg: int = 0) -> list[dict[str, Any]]:
    schritte: list[dict[str, Any]] = ausgabe["validierungen"][weg]["fixplan"]["schritte"]
    return schritte


def _p15() -> dict[str, Any]:
    """Schritt 1 `aenderung` mit `erwartet = gruen` (nur diese zwei Felder gebrochen)."""
    ausgabe = _basis()
    erster = _schritte(ausgabe)[0]
    erster["art"], erster["beweis"]["erwartet"] = "aenderung", "gruen"
    return _gueltig(ausgabe)


def _p16() -> dict[str, Any]:
    """Die `argumente` des letzten Schritts sind `anderes.py` statt `tests/test_beispiel.py`."""
    ausgabe = _basis()
    _schritte(ausgabe)[-1]["beweis"]["argumente"] = ["anderes.py"]
    return _gueltig(ausgabe)


def _p16_befehl() -> dict[str, Any]:
    ausgabe = _basis()
    _schritte(ausgabe)[-1]["beweis"]["befehl"] = "lint"
    return _gueltig(ausgabe)


FAELLE = {"P15": (R15, _p15), "P16": (R16, _p16), "P16-befehl": (R16, _p16_befehl)}


# --- Tabellenfälle, ohne Dienst ---------------------------------------------------------------


def test_bindung_an_f_validieren() -> None:
    assert [name for name, _ in PROGRAMMREGELN["f-validieren"]][-2:] == [R15, R16]
    for kennung, regeln in PROGRAMMREGELN.items():
        if kennung != "f-validieren":
            assert {R15, R16}.isdisjoint(name for name, _ in regeln), kennung


def test_schein_fixplaene_erfuellen_beide_regeln() -> None:
    """Die Antworten je Frage werden mit ihrer Frage geprüft (A255: ohne Frage gilt für die ganze
    Ausgabe zusätzlich `wege-arten`), die ganze Ausgabe ohne Frage."""
    for datei, umfeld in (
        ("minimal.json", {"frage": "minimal"}),
        ("strukturell.json", {"frage": "strukturell"}),
        ("gesamt.json", None),
    ):
        ausgabe = _gueltig(_schein("f-validieren", datei))
        for art in (LaufArt.KI, LaufArt.MENSCH):
            assert programmregeln_pruefen("f-validieren", ausgabe, art, umfeld) == [], datei


@pytest.mark.parametrize("fall", sorted(FAELLE))
def test_tabellenfall(fall: str) -> None:
    name, bauen = FAELLE[fall]
    fehler = programmregeln_pruefen("f-validieren", bauen(), LaufArt.KI)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith(f"Programmregel {name}: validierungen[0].fixplan: "), fehler


def test_zweiter_weg_wird_ebenso_geprueft() -> None:
    ausgabe = _basis()
    assert ausgabe["validierungen"][1]["art"] == "strukturell"  # die Basis trägt beide Wege
    zweiter = copy.deepcopy(_schein("f-validieren", "strukturell.json")["validierungen"][0])
    zweiter["fixplan"]["schritte"][0]["art"] = "test"
    zweiter["fixplan"]["schritte"][0]["beweis"]["erwartet"] = "gruen"
    ausgabe["validierungen"][1] = zweiter
    fehler = programmregeln_pruefen("f-validieren", _gueltig(ausgabe), LaufArt.KI)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith(f"Programmregel {R15}: validierungen[1].fixplan: "), fehler


def test_ein_schritt_verletzt_genau_eine_regel() -> None:
    """A231: ein einziger Schritt ist erster und letzter zugleich; `rot` bricht Regel 16, `gruen`
    bricht Regel 15 (ein `nachstelltest` mit `gruen` ist schemagültig)."""
    for erwartet, name in (("rot", R16), ("gruen", R15)):
        ausgabe = _basis()
        fixplan = ausgabe["validierungen"][0]["fixplan"]
        fixplan["schritte"] = fixplan["schritte"][:1]
        fixplan["schritte"][0]["beweis"]["erwartet"] = erwartet
        fehler = programmregeln_pruefen("f-validieren", _gueltig(ausgabe), LaufArt.KI)
        assert len(fehler) == 1 and fehler[0].startswith(f"Programmregel {name}: "), fehler


def test_gleicher_befehl_mit_drei_schritten_ist_gueltig() -> None:
    ausgabe = _basis()
    schritte = _schritte(ausgabe)
    mitte = copy.deepcopy(schritte[1])
    mitte["beweis"] = {"befehl": "lint", "argumente": [], "erwartet": "gruen"}
    schritte.insert(1, mitte)
    for i, s in enumerate(schritte, 1):
        s["nr"] = i
    assert programmregeln_pruefen("f-validieren", _gueltig(ausgabe), LaufArt.KI) == []


def test_ohne_validierungen_leer_erfuellt() -> None:
    """Antwort je Frage des Ausführers ohne das Feld (A212)."""
    assert programmregeln_pruefen("f-validieren", {}, LaufArt.KI) == []


# --- Dienstfälle ------------------------------------------------------------------------------


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    return sp.aufgabe_neu(
        Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-validieren", issue_nr=5, plan_runde=1)
    )


def _jetzt(sp: MemSpeicher, lauf: Lauf) -> Lauf:
    return next(x for x in sp.laeufe(lauf.aufgabe_id) if x.id == lauf.id)


@pytest.mark.parametrize("fall", sorted(FAELLE))
def test_dienstfall_handergebnis(fall: str) -> None:
    """Menschenweg: abgelehnt, kein Lauf angelegt, Aufgabe unverändert; die Basis geht durch."""
    name, bauen = FAELLE[fall]
    sp = MemSpeicher()
    a = _aufgabe(sp)
    vorher = sp.aufgaben[a.id]
    d = Dienst(sp)
    with pytest.raises(Abgelehnt) as fehler:
        d.handergebnis(ENTW, a.id, bauen(), nutzer="anna")
    text = str(fehler.value)
    assert "Programmregel" in text and name in text, text
    assert sp.laeufe(a.id) == ()
    assert sp.aufgaben[a.id] == vorher
    d.handergebnis(ENTW, a.id, _basis(), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-freigabe"


@pytest.mark.parametrize("fall", sorted(FAELLE))
def test_dienstfall_lauf_ergebnis(fall: str) -> None:
    """KI-Weg: abgelehnt, der Lauf bleibt `laeuft` ohne Ausgabe, die Aufgabe ist unverändert."""
    name, bauen = FAELLE[fall]
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-validieren",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=aktuelle_runde(a, "f-validieren"),
        )
    )
    vorher = sp.aufgaben[a.id]
    d = Dienst(sp)
    with pytest.raises(Abgelehnt) as fehler:
        d.lauf_ergebnis(a.id, lauf.id, bauen())
    text = str(fehler.value)
    assert "Programmregel" in text and name in text, text
    assert _jetzt(sp, lauf).zustand is LaufZustand.LAEUFT
    assert _jetzt(sp, lauf).ausgabe == {}
    assert sp.aufgaben[a.id] == vorher
    d.lauf_ergebnis(a.id, lauf.id, _basis())
    assert _jetzt(sp, lauf).zustand is not LaufZustand.LAEUFT


# --- Haken-Fall: dieselbe Funktion im Ausführer -----------------------------------------------


def test_haken_lehnt_den_gebrochenen_fixplan_ab_und_repariert() -> None:
    """`f-validieren` läuft je Frage (`minimal`, `strukturell`, ohne `felder`): die erste Antwort
    bricht Regel 15, die Reparaturrunde nennt den Regelnamen, danach gelten beide Scheine. Die
    Antwort je Frage trägt nur den Weg der Frage (`eintrag-der-frage`, A255)."""
    falsch = {"validierungen": _p15()["validierungen"][:1]}
    minimal = _schein("f-validieren", "minimal.json")
    strukturell = _schein("f-validieren", "strukturell.json")
    gw = Skript(falsch, minimal, strukturell)
    erg = ausfuehren_mit("f-validieren", gw, bruecke("f-validieren"))
    assert gw.namen == ["minimal", "minimal", "strukturell"]
    reparatur = gw.aufrufe[1][-1].inhalt
    assert "Programmregel" in reparatur and R15 in reparatur, reparatur
    assert erg.ausgabe["validierungen"] == [
        *minimal["validierungen"],
        *strukturell["validierungen"],
    ]
