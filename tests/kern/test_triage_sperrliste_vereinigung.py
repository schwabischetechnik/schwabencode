"""T-002 / G-001:AC-07 (A4f): eine weitere `triage` vereinigt die `sperrliste`, sie kürzt sie nie.

Fundstellen: 03 Z.114 (`triage`: „aus der Ausgabe setzen“), Z.125 (`pruefungen`: „um Funde
ergänzen“), Z.203 (niemand darf überspringen, wenn die Sperrliste berührt ist), Z.262 (R6: zwei
`diff-review`-Läufe), docs/annahmen.md A87. Die Spezifikation regelt die zweite Triage nicht;
gewählt ist die strengere Lesart. Reihenfolge: erst die alte Liste, dann neue Einträge in der
Reihenfolge ihres Auftretens (erst die Ausgabe, dann `werkzeug_treffer`), ohne Doppelte.
"""

from typing import Any

from schwabencode_kern.kette import Aufgabe, Lauf, Stand, wirkung
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand


def _triage(
    a: Aufgabe, ausgabe: dict[str, Any], treffer: tuple[str, ...] = ()
) -> tuple[tuple[str, ...], Klasse]:
    lauf = Lauf(
        id=1,
        aufgabe_id=a.id,
        schritt="triage",
        art=LaufArt.KI,
        zustand=LaufZustand.ANGENOMMEN,
        ausgabe=ausgabe,
    )
    w = wirkung(a, lauf, Stand(werkzeug_treffer=treffer))
    return tuple(w.felder["sperrliste"]), w.felder["klasse"]


def _aufgabe(sperrliste: tuple[str, ...], klasse: Klasse) -> Aufgabe:
    return Aufgabe(id=1, schritt="triage", klasse=klasse, sperrliste=sperrliste)


def _ausgabe(klasse: str, sperrliste: list[str]) -> dict[str, Any]:
    return {"klasse": klasse, "begruendung": "b", "sperrliste": sperrliste, "unklarheiten": []}


def test_zweite_triage_mit_leerer_sperrliste_behaelt_die_alte() -> None:
    a = _aufgabe(("datenbank", "auth"), Klasse.GROSS)
    sperr, _ = _triage(a, _ausgabe("gross", []))
    assert sperr == ("datenbank", "auth")


def test_zweite_triage_mit_anderer_kategorie_ergibt_die_vereinigung_der_reihe_nach() -> None:
    a = _aufgabe(("datenbank", "auth"), Klasse.GROSS)
    sperr, _ = _triage(a, _ausgabe("gross", ["deploy", "auth"]))
    assert sperr == ("datenbank", "auth", "deploy")


def test_werkzeugtreffer_kommen_nach_der_ausgabe_ohne_doppelte() -> None:
    a = _aufgabe(("datenbank",), Klasse.GROSS)
    sperr, _ = _triage(a, _ausgabe("gross", ["deploy"]), ("zahlung", "datenbank", "deploy"))
    assert sperr == ("datenbank", "deploy", "zahlung")


def test_zweite_triage_senkt_die_klasse_nicht() -> None:
    a = _aufgabe(("datenbank",), Klasse.GROSS)
    sperr, klasse = _triage(a, _ausgabe("trivial", []))
    assert klasse is Klasse.GROSS
    assert sperr == ("datenbank",)


def test_erste_triage_ohne_alte_liste_bleibt_wie_bisher() -> None:
    a = _aufgabe((), Klasse.UNBESTIMMT)
    sperr, klasse = _triage(a, _ausgabe("normal", ["auth", "auth"]))
    assert sperr == ("auth",)
    assert klasse is Klasse.NORMAL
