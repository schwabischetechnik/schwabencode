# SPDX-License-Identifier: EUPL-1.2
"""A4t-1: Die Prüfung der Anlage (02 Z.190) im Dienst, über beide Handwege und den
automatischen Weg. Die Regel selbst steht in `test_lauf_je_aufgabe_tabelle.py` (ohne Dienst).

Der zweite aktive Lauf entsteht in jedem Fall als Altbestand am Speicher; über den Dienst
entstünde er nicht mehr."""

import re

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"audit:logik", "audit:slop", "erkundung", "planentwurf", "triage"})

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
SCHON = r"^Es läuft schon ein Lauf$"
ANDERER = r"^Es läuft schon ein anderer Lauf dieser Aufgabe \(triage\)$"


def _neu(schritt: str) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _altbestand(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand) -> Lauf:
    """Ein aktiver Lauf, wie ihn der Dienst nicht mehr anlegen würde (am Speicher)."""
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.KI,
            zustand=zustand,
            runde=a.durchgang,
        )
    )


def _bild(sp: MemSpeicher, a: Aufgabe) -> list[tuple[str, LaufZustand]]:
    return [(x.schritt, x.zustand) for x in sp.laeufe(a.id)]


def test_lauf_starten_lehnt_bei_einem_aktiven_lauf_irgendeiner_kennung_ab() -> None:
    d, sp, a = _neu("erkundung")
    _altbestand(sp, a, "triage", LaufZustand.WARTEND)
    vorher = _bild(sp, a)
    with pytest.raises(Abgelehnt, match=ANDERER):
        d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    assert _bild(sp, a) == vorher


def test_lauf_starten_lehnt_denselben_lauf_mit_dem_alten_wortlaut_ab() -> None:
    d, sp, a = _neu("erkundung")
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    vorher = _bild(sp, a)
    with pytest.raises(Abgelehnt, match=SCHON):
        d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    assert _bild(sp, a) == vorher


def test_lauf_starten_laeuft_ohne_aktiven_lauf_und_neben_beendeten() -> None:
    d, sp, a = _neu("erkundung")
    _altbestand(sp, a, "triage", LaufZustand.ANGENOMMEN)
    _altbestand(sp, a, "chat:entwurf", LaufZustand.ERGEBNIS)
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    assert _bild(sp, a)[-1] == ("erkundung", LaufZustand.WARTEND)


def test_neu_starten_lehnt_bei_einem_fremden_aktiven_lauf_ab() -> None:
    d, sp, a = _neu("erkundung")
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    _altbestand(sp, a, "triage", LaufZustand.LAEUFT)
    with pytest.raises(Abgelehnt, match=ANDERER):
        d.neu_starten(LEITUNG, a.id, nutzer="anna", modellprofil="schreiber")


def test_handergebnis_lehnt_den_doppelstart_je_gleicher_kennung_weiter_ab() -> None:
    """Die Sperre von `handergebnis` bleibt (E3a): seine Anlage ist `angenommen` und wird von
    der Prüfung der Anlage nicht gesehen."""
    d, sp, a = _neu("triage")
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, nutzer="anna", modellprofil="schreiber")
    vorher = _bild(sp, a)
    with pytest.raises(Abgelehnt, match=SCHON):
        d.handergebnis(LEITUNG, a.id, voll("triage"), nutzer="anna")
    assert _bild(sp, a) == vorher


def test_der_automatische_weg_wirft_bei_einem_fremden_aktiven_lauf() -> None:
    """Die automatische Annahme in `lauf_ergebnis` legt den Folgelauf über `_lauf_anlegen` an;
    die Prüfung wirft auch dort."""
    d, sp, a = _neu("erkundung")
    lauf = _altbestand(sp, a, "erkundung", LaufZustand.LAEUFT)
    _altbestand(sp, a, "chat:entwurf", LaufZustand.WARTEND)
    with pytest.raises(Abgelehnt, match=r"^Es läuft schon ein anderer Lauf dieser Aufgabe"):
        d.lauf_ergebnis(a.id, lauf.id, voll("erkundung"))


def test_der_automatische_weg_geht_ohne_fremden_aktiven_lauf_durch() -> None:
    """Gegenprobe zum vorigen Fall: ohne den Altbestand geht dieselbe Folge durch."""
    d, sp, a = _neu("erkundung")
    lauf = _altbestand(sp, a, "erkundung", LaufZustand.LAEUFT)
    d.lauf_ergebnis(a.id, lauf.id, voll("erkundung"))
    assert sp.aufgaben[a.id].schritt != "erkundung"


def test_zwei_audit_ebenen_ueber_lauf_starten_bleiben_erlaubt() -> None:
    from schwabencode_kern.zustand import Klasse

    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="audit", klasse=Klasse.NORMAL, durchgang=1, issue_nr=5)
    )
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, kennung="audit:logik", nutzer="anna", modellprofil="schreiber"
    )
    d.lauf_starten(
        ENTW, a.id, LaufArt.KI, kennung="audit:slop", nutzer="anna", modellprofil="schreiber"
    )
    assert [x.schritt for x in sp.laeufe(a.id)] == ["audit:logik", "audit:slop"]
    with pytest.raises(Abgelehnt, match=re.escape("Es läuft schon ein Lauf")):
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, kennung="audit:logik", nutzer="anna", modellprofil="schreiber"
        )


def test_neue_audit_ebene_wird_neben_einem_aktiven_lauf_einer_aelteren_runde_abgelehnt() -> None:
    """A145 (A4t-2): Eine Ebene von `audit` bleibt als Ausnahme nur innerhalb EINES Durchgangs
    erlaubt. Der aktive Lauf einer älteren Runde kommt hier als Altbestand am Speicher (über den
    Dienst entstünde er nicht mehr); die neue Ebene der aktuellen Runde wird abgelehnt."""
    from schwabencode_kern.zustand import Klasse

    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="audit", klasse=Klasse.NORMAL, durchgang=2, issue_nr=5)
    )
    alt = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="audit:logik",
            art=LaufArt.KI,
            zustand=LaufZustand.WARTEND,
            runde=a.durchgang - 1,
        )
    )
    d = Dienst(sp, ki_wege=KI_WEGE)
    vorher = _bild(sp, a)
    with pytest.raises(
        Abgelehnt,
        match=r"^Es läuft schon ein anderer Lauf dieser Aufgabe \(audit:logik\)$",
    ):
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, kennung="audit:slop", nutzer="anna", modellprofil="schreiber"
        )
    assert alt.runde == 1
    assert _bild(sp, a) == vorher
