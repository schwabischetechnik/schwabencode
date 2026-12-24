# SPDX-License-Identifier: EUPL-1.2
"""B1, W1 OFFEN 1: jeder Lauf `zurueckgewiesen` trägt einen Grund (02 Z.173 „Pflicht bei
`zurueckgewiesen`“, 03 Z.44 „mit Grund“, A183), je Stelle des Kerns ein Fall."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"plankorrektur", "umsetzung:n1"})

ENTW = Akteur(Rolle.ENTWICKLER)
LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40


def _neu(schritt: str, **kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, zustand: LaufZustand) -> Lauf:
    ausgabe = voll(schritt) if zustand is LaufZustand.ERGEBNIS else {}
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=a.durchgang,
            ausgabe=ausgabe,
        )
    )


def _zurueckgewiesen(sp: MemSpeicher, a: Aufgabe) -> list[Lauf]:
    return [x for x in sp.laeufe(a.id) if x.zustand is LaufZustand.ZURUECKGEWIESEN]


def test_gescheiterte_pruefung_nennt_die_pruefung_als_grund() -> None:
    d, sp, a = _neu("pruefungen", kopf_commit=KOPF, durchgang=1)
    lauf = _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.LAEUFT)
    gescheitert = {
        "name": "test",
        "art": "befehl",
        "sperrend": True,
        "bestanden": False,
        "exit_code": 1,
        "ausgabe": "1 failed",
        "treffer": [],
    }
    ausgabe = voll("pruefungen", commit=KOPF, bestanden=False, pruefungen=[gescheitert])
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert [x.grund for x in _zurueckgewiesen(sp, a)] == ["Sperrende Prüfung gescheitert: test"]


def test_geschlossener_pull_request_traegt_einen_grund() -> None:
    d, sp, a = _neu("pull-request", kopf_commit=KOPF, durchgang=1, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufArt.PROGRAMM, LaufZustand.ERGEBNIS)
    d.pr_geschlossen(a.id, 7)
    assert [x.grund for x in _zurueckgewiesen(sp, a)] == ["Pull-Request ohne Merge geschlossen"]


def test_zurueckweisen_eines_laufs_speichert_den_grund() -> None:
    d, sp, a = _neu("triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS)
    d.zurueckweisen(ENTW, a.id, "Klasse zu niedrig", nutzer="anna", lauf_id=lauf.id)
    assert [x.grund for x in _zurueckgewiesen(sp, a)] == ["Klasse zu niedrig"]


def test_zurueckweisen_ohne_lauf_speichert_den_grund() -> None:
    d, sp, a = _neu("plan-freigabe", plan_runde=1)
    d.zurueckweisen(LEITUNG, a.id, "Schritt 2 fehlt", nutzer="anna")
    assert [x.grund for x in _zurueckgewiesen(sp, a)] == ["Schritt 2 fehlt"]


def test_kein_weg_weist_ohne_grund_zurueck() -> None:
    """Die beiden Stellen, die jeden Weg sichern: `_wechsel` und `_lauf_anlegen`."""
    d, sp, a = _neu("triage")
    lauf = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS)
    ohne = Lauf(
        id=0,
        aufgabe_id=a.id,
        schritt="triage",
        art=LaufArt.MENSCH,
        zustand=LaufZustand.ZURUECKGEWIESEN,
    )
    with sp.ereignis():
        with pytest.raises(Abgelehnt, match="Grund ist Pflicht"):
            d._wechsel(lauf, LaufZustand.ZURUECKGEWIESEN)
        with pytest.raises(Abgelehnt, match="Grund ist Pflicht"):
            d._lauf_anlegen(ohne)
    assert not _zurueckgewiesen(sp, a)
