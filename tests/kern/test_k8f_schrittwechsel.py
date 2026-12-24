# SPDX-License-Identifier: EUPL-1.2
"""K8f (A730–A732; Codex K8e Befunde 2, 3, 4): Wer den Schritt verlässt, beendet dessen offene
Läufe (`wartend`, `laeuft`, `ergebnis`) als `abgebrochen`, gleich über welchen Weg. 03 Z.28–35
erlaubt `abgebrochen` genau aus diesen Zuständen, Z.50: „Alle Endzustände sind endgültig.“ Die
drei Wege, die das vor K8f nicht taten: die letzte Befundentscheidung, die automatische Annahme
(und das Überspringen) der letzten audit-Ebene, Merge ohne Prüfung mit `fortsetzen_in`."""

import pytest

from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, grundkennung
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import (
    ENTW,
    KI_WEGE,
    LEITUNG,
    MERGE,
    _audit_mit_wartender_db,
    _bei,
    _lauf,
)

OFFEN = frozenset({LaufZustand.WARTEND, LaufZustand.LAEUFT, LaufZustand.ERGEBNIS})


def _offen(sp: MemSpeicher, aid: int, schritt: str) -> list[str]:
    return [
        x.schritt
        for x in sp.laeufe(aid)
        if grundkennung(x.schritt) == schritt and x.zustand in OFFEN
    ]


def _abgebrochen_mit_kommentar(sp: MemSpeicher, aid: int, lauf: Lauf) -> None:
    jetzt = next(x for x in sp.laeufe(aid) if x.id == lauf.id)
    assert jetzt.zustand is LaufZustand.ABGEBROCHEN
    schluessel = [z.schluessel for z in sp.outbox_zeilen(aid)]
    assert f"kommentar:{lauf.id}:abgebrochen" in schluessel


def _befunde_mit_zweitem_lauf(wege: frozenset[str]) -> tuple[Dienst, MemSpeicher, Aufgabe, str]:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=wege)
    a = _bei(sp, "befunde")
    liste = befunde_liste(0, 1)
    (f1,) = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=1, befunde=liste)
    _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.lauf_starten(ENTW, a.id, LaufArt.PROGRAMM, nutzer="anna", modellprofil="schreiber")
    return d, sp, a, f1


@pytest.mark.parametrize("mit_ki", [False, True], ids=["handarbeit", "ki-umsetzung"])
def test_befund_entscheiden_beendet_den_zweiten_befunde_lauf(mit_ki: bool) -> None:
    """Weg 1 (Codex K8e 2): Die letzte Befundentscheidung führt nach umsetzung. Der zweite
    befunde-Lauf endet; mit KI-Weg legt umsetzung seinen Lauf an, statt abgelehnt zu werden."""
    wege = frozenset({"umsetzung:n1"}) if mit_ki else frozenset()
    d, sp, a, f1 = _befunde_mit_zweitem_lauf(wege)
    zweit = sp.laeufe(a.id)[-1]
    assert zweit.zustand is LaufZustand.WARTEND
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")
    assert sp.aufgaben[a.id].schritt == "umsetzung"
    assert _offen(sp, a.id, "befunde") == []
    _abgebrochen_mit_kommentar(sp, a.id, zweit)
    if mit_ki:
        assert _offen(sp, a.id, "umsetzung") == ["umsetzung:n1"]


def _audit() -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=True)
    db = sp.laeufe(a.id)[-1]
    assert (db.schritt, db.zustand) == ("audit:db", LaufZustand.WARTEND)
    return d, sp, a, db


def test_automatische_annahme_der_letzten_ebene_beendet_den_wiederholungslauf() -> None:
    """Weg 2 (Codex K8e 3): Die letzte Ebene `audit:slop` wird automatisch angenommen, audit ist
    fertig (`_fertig`). Der wartende Wiederholungslauf `audit:db` endet, diff-review beginnt."""
    d, sp, a, db = _audit()
    slop = next(x for x in sp.laeufe(a.id) if x.schritt == "audit:slop")
    d.lauf_ergebnis(a.id, slop.id, voll("audit:slop"))
    assert sp.aufgaben[a.id].schritt == "diff-review"
    assert _offen(sp, a.id, "audit") == []
    _abgebrochen_mit_kommentar(sp, a.id, db)
    assert _offen(sp, a.id, "diff-review") != []


def test_ueberspringen_der_letzten_ebene_beendet_den_wiederholungslauf() -> None:
    """Weg 2' (Codex K8e 3): Überspringen der letzten Ebene beendet audit ebenso."""
    d, sp, a, db = _audit()
    d.ueberspringen(LEITUNG, a.id, "bekannt", nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "diff-review"
    assert _offen(sp, a.id, "audit") == []
    _abgebrochen_mit_kommentar(sp, a.id, db)


def test_annahme_einer_nicht_letzten_ebene_bricht_nichts_ab() -> None:
    """A144 gilt, solange der Schritt weiterläuft: Die Annahme einer Ebene, nach der audit noch
    nicht fertig ist, lässt den wartenden Wiederholungslauf `audit:db` stehen."""
    d, sp, a, db = _audit()
    slop = next(x for x in sp.laeufe(a.id) if x.schritt == "audit:slop")
    assert slop.zustand is LaufZustand.LAEUFT
    assert d.lauf_begonnen(a.id, db.id, BEGINN)
    d.lauf_ergebnis(a.id, db.id, voll("audit:db"))
    assert sp.aufgaben[a.id].schritt == "audit"
    assert next(x for x in sp.laeufe(a.id) if x.id == slop.id).zustand is LaufZustand.LAEUFT


def test_merge_ohne_pruefung_beendet_das_ergebnis_sofort_und_fortsetzen_in_gelingt() -> None:
    """Weg 3 (Codex K8e 4, A731): Merge an der Anwendung vorbei pausiert die Aufgabe ohne Rückweg
    in den Schritt. Der triage-Lauf im `ergebnis` endet sofort, nicht erst bei `fortsetzen_in`."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset())
    a = _bei(sp, "triage", pr_nr=4)
    erg = _lauf(sp, a, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    d.pr_gemergt(a.id, MERGE, 4, kopf=sp.aufgaben[a.id].kopf_commit)
    assert sp.aufgaben[a.id].schritt == "triage"
    assert _offen(sp, a.id, "triage") == []
    _abgebrochen_mit_kommentar(sp, a.id, erg)
    d.fortsetzen_in(LEITUNG, a.id, "Merge ist gut", "anna")
    assert sp.aufgaben[a.id].schritt == "deploy-integration"
    assert _offen(sp, a.id, "triage") == []
