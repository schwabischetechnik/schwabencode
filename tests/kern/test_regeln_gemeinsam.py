# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-0a): die gemeinsame Regelfunktion `programmregeln_pruefen` (05 §5 Schritt 3,
09 Z.91) mit ihrer ersten Zeile `ki-gewaehlt-null` (05 Z.508) und `art` vom Eingang (A197–A201).

Eingang 1 ist der Dienst (`_ausgabe_pruefen`: `lauf_ergebnis` als KI, `annehmen` und `handergebnis`
als Mensch), Eingang 2 der Haken `programmregeln` des Ausführers mit derselben Funktion."""

from typing import Any

import pytest

from schwabencode_kern.definition import laden
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen, validieren
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, voll
from tests.hilfen.haken import SCHRITTE, Skript, ausfuehren_mit, bruecke
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"f-wege"})

ENTW = Akteur(Rolle.ENTWICKLER)


def _basis(**aender: Any) -> dict[str, Any]:
    """Die KI-Ausgabe von `f-ursache` mit `gewaehlt` = `null`, schemagültig (gemessen)."""
    ausgabe = {**voll("f-ursache", gewaehlt=None), **aender}
    assert validieren(_aufgeloest("f-ursache"), ausgabe) == []
    return ausgabe


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-ursache", issue_nr=5))


def _lauf(sp: MemSpeicher, a: Aufgabe, zustand: LaufZustand, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-ursache",
            art=LaufArt.KI,
            zustand=zustand,
            runde=aktuelle_runde(a, "f-ursache"),
            **kw,
        )
    )


def _jetzt(sp: MemSpeicher, a: Aufgabe, lauf: Lauf) -> Lauf:
    return next(x for x in sp.laeufe(a.id) if x.id == lauf.id)


# --- Tabellenfall, ohne Dienst --------------------------------------------------------------


def test_tabelle_erste_zeile_ist_ki_gewaehlt_null() -> None:
    # Dahinter die Ränge der Kandidaten (A4s-1, tests/kern/test_dienst_f_ursache_gewaehlt.py).
    assert [name for name, _ in PROGRAMMREGELN["f-ursache"]] == [
        "ki-gewaehlt-null",
        "raenge-eindeutig",
    ]
    assert programmregeln_pruefen("f-ursache", _basis(), LaufArt.KI) == []
    fehler = programmregeln_pruefen("f-ursache", _basis(gewaehlt=2), LaufArt.KI)
    assert len(fehler) == 1
    assert "Programmregel" in fehler[0] and "ki-gewaehlt-null" in fehler[0], fehler
    # Der Mensch wählt mit demselben Schema: die Regel greift für ihn nicht.
    assert programmregeln_pruefen("f-ursache", _basis(gewaehlt=2), LaufArt.MENSCH) == []
    # `umfeld` liest in 0a keine Regel.
    assert programmregeln_pruefen("f-ursache", _basis(gewaehlt=2), LaufArt.KI, {"x": 1}) == fehler


@pytest.mark.parametrize("kennung", ["befunde", "pull-request", "triage", "audit:logik"])
@pytest.mark.parametrize("art", [LaufArt.KI, LaufArt.MENSCH, LaufArt.PROGRAMM])
def test_kennung_ohne_regel_liefert_nichts(kennung: str, art: LaufArt) -> None:
    """`befund_entscheiden` (heute ohne Schemaprüfung) ruft die Funktion wirkungslos auf: für
    seinen Schritt bindet keine Regel."""
    assert programmregeln_pruefen(kennung, {"gewaehlt": 2}, art) == []


# --- Eingang 1: der Dienst ------------------------------------------------------------------


def test_p0_ki_meldet_null_und_wird_angenommen() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _lauf(sp, a, LaufZustand.LAEUFT)
    Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, _basis())
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ERGEBNIS


def test_k0_ki_meldet_einen_gewaehlten_kandidaten_und_wird_abgelehnt() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _lauf(sp, a, LaufZustand.LAEUFT)
    vorher = sp.aufgaben[a.id]
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, _basis(gewaehlt=2))
    text = str(fehler.value)
    assert "Programmregel" in text and "ki-gewaehlt-null" in text, text
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.LAEUFT
    assert _jetzt(sp, a, lauf).ausgabe == {}
    assert sp.aufgaben[a.id] == vorher


def test_g_mensch_nimmt_an_mit_gewaehltem_kandidaten() -> None:
    """Gegenfall G über `annehmen`: ein Ergebnis mit `gewaehlt` = 2 im Speicher (Bestandsfall
    test_dienst_f_ursache_gewaehlt.py) wird als Mensch geprüft und angenommen."""
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _lauf(sp, a, LaufZustand.ERGEBNIS, ausgabe=_basis(gewaehlt=2))
    Dienst(sp, ki_wege=KI_WEGE).annehmen(ENTW, a.id, lauf.id, nutzer="anna")
    assert _jetzt(sp, a, lauf).zustand is LaufZustand.ANGENOMMEN
    assert sp.aufgaben[a.id].schritt == "f-wege"


def test_g_handergebnis_mit_gewaehltem_kandidaten() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(ENTW, a.id, _basis(gewaehlt=2), nutzer="anna")
    hand = sp.laeufe(a.id)[0]
    assert (hand.art, hand.zustand) == (LaufArt.MENSCH, LaufZustand.ANGENOMMEN)
    assert hand.ausgabe["gewaehlt"] == 2
    assert sp.aufgaben[a.id].schritt == "f-wege"


def test_g2_ki_meldet_null_mensch_setzt_den_wert_bei_der_annahme() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _lauf(sp, a, LaufZustand.LAEUFT)
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.lauf_ergebnis(a.id, lauf.id, _basis())
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna", geaenderte_felder={"gewaehlt": 2})
    danach = _jetzt(sp, a, lauf)
    assert danach.art is LaufArt.KI  # der gespeicherte Lauf bleibt KI, der Eingang ist der Mensch
    assert danach.zustand is LaufZustand.ANGENOMMEN
    assert danach.ausgabe["gewaehlt"] == 2
    assert sp.aufgaben[a.id].schritt == "f-wege"


# --- Eingang 2: der Haken des Ausführers ----------------------------------------------------


def test_haken_liefert_denselben_fehlertext_wie_der_dienst() -> None:
    """Der Haken bekommt seit A4o-4 die Fragekennung als zweites Argument (A232); `f-ursache`
    hat keine Zerlegung je Frage, er bekommt `None`."""
    falsch, richtig = _basis(gewaehlt=2), _basis()
    direkt = programmregeln_pruefen("f-ursache", falsch, LaufArt.KI)
    haken = bruecke("f-ursache")
    assert direkt and haken(falsch, None, {}) == direkt
    assert laden(SCHRITTE, "f-ursache").lauf.reparaturversuche >= 1
    gw = Skript(falsch, richtig)
    erg = ausfuehren_mit("f-ursache", gw, haken)
    assert erg.ausgabe == richtig
    reparatur = gw.aufrufe[1][-1].inhalt
    assert all(text in reparatur for text in direkt), reparatur
    # Derselbe Text steht in der Ablehnung des Dienstes (Eingang 1).
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = _lauf(sp, a, LaufZustand.LAEUFT)
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, falsch)
    assert str(fehler.value) == "Ausgabe ungültig: " + "; ".join(direkt)
