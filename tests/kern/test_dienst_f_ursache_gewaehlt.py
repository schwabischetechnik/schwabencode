# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, Schemafelder von f-ursache: `gewaehlt` ist bei der Annahme Pflicht, `absicht`
kennt nur drei Werte (05 §10.F2). Dazu B1 K3 (Kernplan A4s-1): die Ränge der Kandidaten sind
genau 1, 2, 3 (Programmregel `raenge-eindeutig`, A251)."""

import json
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import schema
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.haken import Skript, ausfuehren_mit, bruecke
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-wege"})

WURZEL = Path(__file__).resolve().parents[2]
ENTWICKLER = Akteur(Rolle.ENTWICKLER)


def _schein(name: str = "antwort.json") -> dict[str, Any]:
    pfad = WURZEL / "tests" / "hilfen" / "schein" / "f-ursache" / name
    return json.loads(pfad.read_text(encoding="utf-8"))


def _schema() -> dict[str, Any]:
    pfad = WURZEL / "schritte" / "f-ursache" / "schema.json"
    return json.loads(pfad.read_text(encoding="utf-8"))


def _ohne(ausgabe: dict[str, Any], feld: str) -> dict[str, Any]:
    return {k: v for k, v in ausgabe.items() if k != feld}


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-ursache", issue_nr=5))


def _ergebnis(sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any]) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-ursache",
            art=LaufArt.KI,
            zustand=LaufZustand.ERGEBNIS,
            runde=a.durchgang,
            ausgabe=ausgabe,
        )
    )


@pytest.mark.parametrize("gewaehlt", [None, "fehlt", True, 0, 4, "1"])
def test_annahme_ohne_gueltigen_kandidaten_wird_abgelehnt(gewaehlt: Any) -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    ausgabe = _schein() if gewaehlt == "fehlt" else {**_schein(), "gewaehlt": gewaehlt}
    if gewaehlt == "fehlt":
        ausgabe = _ohne(ausgabe, "gewaehlt")
    lauf = _ergebnis(sp, a, ausgabe)
    with pytest.raises(Abgelehnt):
        Dienst(sp, ki_wege=KI_WEGE).annehmen(ENTWICKLER, a.id, lauf.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-ursache"
    assert [x.zustand for x in sp.laeufe(a.id)] == [LaufZustand.ERGEBNIS]


@pytest.mark.parametrize("gewaehlt", [None, 5])
def test_handergebnis_ohne_gueltigen_kandidaten_wird_abgelehnt(gewaehlt: Any) -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    with pytest.raises(Abgelehnt):
        Dienst(sp, ki_wege=KI_WEGE).handergebnis(
            ENTWICKLER, a.id, {**_schein(), "gewaehlt": gewaehlt}, nutzer="anna"
        )
    assert sp.aufgaben[a.id].schritt == "f-ursache"
    assert sp.laeufe(a.id) == ()


def test_annahme_mit_gewaehltem_rang_geht_weiter() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _ergebnis(sp, a, {**_schein(), "gewaehlt": 2})
    Dienst(sp, ki_wege=KI_WEGE).annehmen(ENTWICKLER, a.id, lauf.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-wege"


def test_handergebnis_mit_gewaehltem_rang_geht_weiter() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(
        ENTWICKLER, a.id, {**_schein(), "gewaehlt": 1}, nutzer="anna"
    )
    assert sp.aufgaben[a.id].schritt == "f-wege"


# --- Kernplan A4s-1: Ränge der Kandidaten (Programmregel raenge-eindeutig, A251) -------------

RAENGE_REGEL = "raenge-eindeutig"
# Gebrochene Ränge und ein `gewaehlt`, das unter ihnen vorkommt: `_kandidat_gewaehlt` nähme die
# Antwort an, nur die Programmregel lehnt ab (Fehlertext mit dem Regelnamen).
RAENGE_FAELLE = {
    "rang-0": ((0, 2, 3), 2),
    "rang-4": ((1, 2, 4), 1),
    "doppelt": ((1, 1, 3), 1),
}


def _mit_raengen(raenge: tuple[int, ...], gewaehlt: int | None = None) -> dict[str, Any]:
    ausgabe = _schein()
    for kandidat, rang in zip(ausgabe["kandidaten"], raenge, strict=True):
        kandidat["rang"] = rang
    ausgabe["gewaehlt"] = gewaehlt
    assert schema.validieren(_schema(), ausgabe) == []  # schemagültig, gemessen
    return ausgabe


def _laufend(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-ursache",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=a.durchgang,
        )
    )


def test_schein_raenge_sind_eins_bis_drei() -> None:
    for name in ("antwort.json", "antwort.gewollt.json"):
        ausgabe = _schein(name)
        assert [k["rang"] for k in ausgabe["kandidaten"]] == [1, 2, 3], name
        for art in (LaufArt.KI, LaufArt.MENSCH):
            assert schema.programmregeln_pruefen("f-ursache", ausgabe, art) == [], name
    # Die Reihenfolge der Liste ist frei, nur die Menge zählt.
    gedreht = _mit_raengen((3, 1, 2))
    assert schema.programmregeln_pruefen("f-ursache", gedreht, LaufArt.KI) == []


@pytest.mark.parametrize("fall", sorted(RAENGE_FAELLE))
def test_tabellenfall_raenge(fall: str) -> None:
    raenge, _ = RAENGE_FAELLE[fall]
    fehler = schema.programmregeln_pruefen("f-ursache", _mit_raengen(raenge), LaufArt.KI)
    assert len(fehler) == 1 and fehler[0].startswith(f"Programmregel {RAENGE_REGEL}: "), fehler
    assert "kandidaten" in fehler[0]


@pytest.mark.parametrize("fall", sorted(RAENGE_FAELLE))
def test_raenge_ki_weg_lauf_ergebnis_abgelehnt(fall: str) -> None:
    """Die KI meldet `gewaehlt` = `null`: abgelehnt, nicht repariert (A250)."""
    raenge, _ = RAENGE_FAELLE[fall]
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _laufend(sp, a)
    with pytest.raises(Abgelehnt, match=f"Programmregel {RAENGE_REGEL}"):
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, _mit_raengen(raenge))
    assert [(x.zustand, x.ausgabe) for x in sp.laeufe(a.id)] == [(LaufZustand.LAEUFT, {})]


@pytest.mark.parametrize("fall", sorted(RAENGE_FAELLE))
def test_raenge_handweg_und_annahme_abgelehnt(fall: str) -> None:
    raenge, gewaehlt = RAENGE_FAELLE[fall]
    ausgabe = _mit_raengen(raenge, gewaehlt)
    sp = MemSpeicher()
    a = _aufgabe(sp)
    with pytest.raises(Abgelehnt, match=f"Programmregel {RAENGE_REGEL}"):
        Dienst(sp, ki_wege=KI_WEGE).handergebnis(ENTWICKLER, a.id, ausgabe, nutzer="anna")
    assert sp.laeufe(a.id) == ()
    lauf = _ergebnis(sp, a, ausgabe)
    with pytest.raises(Abgelehnt, match=f"Programmregel {RAENGE_REGEL}"):
        Dienst(sp, ki_wege=KI_WEGE).annehmen(ENTWICKLER, a.id, lauf.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-ursache"
    assert [x.zustand for x in sp.laeufe(a.id)] == [LaufZustand.ERGEBNIS]


def test_fehlender_rang_lehnt_das_schema_ab() -> None:
    """Kontrollfall: `rang` steht in `required`; die Ablehnung kommt vom Schema, nicht von der
    Programmregel."""
    ausgabe = _schein()
    del ausgabe["kandidaten"][1]["rang"]
    sp = MemSpeicher()
    a = _aufgabe(sp)
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, _laufend(sp, a).id, ausgabe)
    assert "rang" in str(fehler.value) and RAENGE_REGEL not in str(fehler.value)


def test_raenge_haken_repariert() -> None:
    """Haken-Pfad: dieselbe Regel im Ausführer, die Reparaturrunde nennt sie."""
    richtig = _schein()
    gw = Skript(_mit_raengen((1, 1, 3)), richtig)
    erg = ausfuehren_mit("f-ursache", gw, bruecke("f-ursache"))
    assert erg.ausgabe == richtig
    assert f"Programmregel {RAENGE_REGEL}" in gw.aufrufe[1][-1].inhalt


def test_schema_lehnt_unbekannte_absicht_ab() -> None:
    # `absicht` ist im Schema ein enum: ein unbekannter Wert kommt nie als „defekt“ durch.
    s = _schema()
    for wert in ("kaputt", "Defekt", "", None, 1):
        assert schema.validieren(s, {**_schein(), "absicht": wert}) != [], wert
    for wert in ("defekt", "gewollt", "gewollt_aber_unsichtbar"):
        assert schema.validieren(s, {**_schein(), "absicht": wert}) == [], wert
