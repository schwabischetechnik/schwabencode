# SPDX-License-Identifier: EUPL-1.2
"""A4j-1 Teil b „Befunde bei der Annahme speichern“ (E1a, E1b, E3a; 02 Z.192–214, 03 Z.117, 126,
127, 05 Z.220–224).

Die Fälle rufen den Dienst nackt, ohne Umschluss im Fall (Muster der Ereignisgrenze)."""

from typing import Any, ClassVar

import pytest

from schwabencode_kern.befund import Befund, BefundSatz, Schwere, Status, fingerabdruck
from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import Klasse, LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemHauptzweig, MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import (
    ENTW,
    _altbestand,
    _audit_mit_wartender_db,
    _bei,
    _bild,
)

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "diff-review:1",
    }
)

_SECHS = ("db", "logik", "effizienz", "redundanz", "security", "slop")


def _b(schwere: str = "warnung", stelle: str = "x = 1", art: str = "logikfehler") -> dict[str, Any]:
    return {
        "art": art,
        "schwere": schwere,
        "datei": "a.py",
        "zeile": 3,
        "titel": "Titel",
        "stelle": stelle,
        "folge": "bricht",
        "vorschlag": "ändern",
        "pruefung": None,
    }


def _ebene(d: Dienst, sp: MemSpeicher, a: Aufgabe, kennung: str, befunde: list[Any]) -> Lauf:
    """Lauf `kennung` (neu oder der wartende) beginnt und meldet `befunde`; der Dienst nimmt an."""
    if not any(x.schritt == kennung and x.zustand is LaufZustand.WARTEND for x in sp.laeufe(a.id)):
        d.lauf_starten(
            ENTW, a.id, LaufArt.KI, kennung=kennung, nutzer="anna", modellprofil="schreiber"
        )
    lauf = [x for x in sp.laeufe(a.id) if x.schritt == kennung][-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, voll(kennung, befunde=befunde))
    return [x for x in sp.laeufe(a.id) if x.id == lauf.id][0]


def _satz(sp: MemSpeicher, a: Aufgabe, runde: int) -> BefundSatz:
    saetze = sp.befunde(a.id, runde)
    assert len(saetze) == 1  # Positivkontrolle: es gibt genau einen Satz
    return saetze[0]


def test_zwei_ebenen_hoehere_schwere_vom_zweiten_lauf_ein_satz() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    erste = _ebene(d, sp, a, "audit:db", [_b("warnung")])
    # (d) Die erste Ebene steht im Speicher, obwohl die letzte Ebene noch fehlt.
    assert sp.aufgabe_sperren(a.id).schritt == "audit"
    assert _satz(sp, a, 1).befund.schwere is Schwere.WARNUNG
    zweite = _ebene(d, sp, a, "audit:logik", [_b("kritisch")])
    satz = _satz(sp, a, 1)
    assert sp.aufgabe_sperren(a.id).schritt == "audit"
    assert satz.befund.schwere is Schwere.KRITISCH
    assert (satz.lauf, satz.weitere_laeufe) == (erste.id, (zweite.id,))
    assert (satz.quelle, satz.status, satz.runde) == ("audit:db", Status.VERMUTET, 1)
    assert satz.mehrfach


def test_plan_review_und_diff_review_legen_an_und_fallen_mit_audit_zusammen() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, hauptzweig=MemHauptzweig(), ki_wege=KI_WEGE)
    p = _bei(sp, "plan-review", plan_runde=2)
    # Weg über das Handergebnis (kein Lauf der Schein-KI).
    d.handergebnis(
        ENTW,
        p.id,
        voll("plan-review", befunde=[_b(stelle="Plan")]),
        kennung="plan-review",
        nutzer="anna",
    )
    satz = _satz(sp, p, 2)
    gleich = Befund(**{**_b(stelle="Plan"), "schwere": Schwere.WARNUNG, "pruefung": None})
    assert satz.fingerabdruck == fingerabdruck(gleich, "plan")
    assert (satz.runde, satz.status, satz.quelle) == (2, Status.VERMUTET, "plan-review")
    assert satz.lauf in {x.id for x in sp.laeufe(p.id)}
    # Audit und Diff-Review derselben Runde: gleicher Fingerabdruck, EIN Satz.
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    erste = _ebene(d, sp, a, "audit:db", [_b()])
    for e in _SECHS[1:]:
        _ebene(d, sp, a, f"audit:{e}", [])
    assert sp.aufgabe_sperren(a.id).schritt == "diff-review"
    review = _ebene(d, sp, a, "diff-review:1", [_b("kritisch")])
    code = _satz(sp, a, 1)
    assert (code.lauf, code.weitere_laeufe, code.quelle) == (erste.id, (review.id,), "audit:db")
    assert code.fingerabdruck == fingerabdruck(
        Befund(**{**_b(), "schwere": Schwere.WARNUNG}), "code"
    )
    assert code.fingerabdruck != satz.fingerabdruck
    assert sp.aufgabe_sperren(a.id).schritt == "befunde"


class Schreibt(MemSpeicher):
    """Zählt `befund_anlegen`; die Liste liegt an der Klasse (die Rücknahme ersetzt `__dict__`)."""

    angelegt: ClassVar[list[str]] = []

    def befund_anlegen(self, satz: BefundSatz) -> None:
        Schreibt.angelegt.append(satz.fingerabdruck)
        super().befund_anlegen(satz)


def test_ablehnung_nach_dem_schreiben_nimmt_die_befunde_zurueck() -> None:
    Schreibt.angelegt.clear()
    sp = Schreibt()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=True)
    # K8f (A732): Der Wiederholungslauf `audit:db` endet beim Verlassen von audit; abgelehnt wird
    # jetzt am Altbestand `diff-review:1` im Folgeschritt, nach dem Schreiben der Befunde.
    _altbestand(sp, a, "diff-review:1")
    slop = next(x for x in sp.laeufe(a.id) if x.schritt == "audit:slop")
    vorher = _bild(sp)
    schon = len(Schreibt.angelegt)  # die Hilfe hat selbst angenommene Ebenen gespeichert
    with pytest.raises(Abgelehnt, match="Es läuft schon ein Lauf"):
        d.lauf_ergebnis(a.id, slop.id, voll("audit:slop", befunde=[_b(stelle="nur slop")]))
    assert len(Schreibt.angelegt) == schon + 1  # Positivkontrolle: erst geschrieben, dann abgelehnt
    assert len(sp.befunde(a.id, 1)) == len(vorher["befund_saetze"])
    assert all(x.befund.stelle != "nur slop" for x in sp.befunde(a.id, 1))
    assert _bild(sp) == vorher


def test_erneuter_lauf_derselben_ebene_ist_ein_weiterer_lauf() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "audit", klasse=Klasse.NORMAL, durchgang=1)
    erster = _ebene(d, sp, a, "audit:db", [_b(stelle="x = 1"), _b(stelle="y = 2")])
    zweiter = _ebene(d, sp, a, "audit:db", [_b(stelle="x = 1")])
    assert zweiter.id != erster.id
    x, y = sp.befunde(a.id, 1)
    assert (x.lauf, x.weitere_laeufe, x.mehrfach) == (erster.id, (zweiter.id,), True)
    # Der erneute Lauf meldet y nicht mehr: y bleibt gespeichert, unverändert.
    assert (y.lauf, y.weitere_laeufe, y.mehrfach) == (erster.id, (), False)
