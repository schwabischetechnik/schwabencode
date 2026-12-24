# SPDX-License-Identifier: EUPL-1.2
"""K8d C8 Punkt 7 (plan.md 7 mit R9, A717): `Dienst.programmregel_umfeld` liefert der Brücke
das Umfeld der Programmregeln 9, 10, 11 (A216, A524), rein lesend."""

from typing import Any

import pytest

from schwabencode_kern.befund import Befund, BefundSatz, Schwere, Status
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher


def _satz(a: Aufgabe, abdruck: str) -> BefundSatz:
    b = Befund(
        "falsche_behauptung", Schwere.WARNUNG, "behauptungen", None, "t", "s", "f", "v", None
    )
    return BefundSatz(a.id, 1, (), abdruck, 2, "plan-review", b, None, Status.BELEGT)


def _plankorrektur() -> tuple[Dienst, MemSpeicher, Aufgabe]:
    """Plankorrektur mit beantworteten Entscheidungen und einem belegten Plan-Befund."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="plankorrektur", issue_nr=5, titel="T", plan_runde=2))
    sp.befund_anlegen(_satz(a, "p1"))
    sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "entscheidungen",
            LaufArt.KI,
            LaufZustand.ANGENOMMEN,
            ausgabe=voll("entscheidungen"),
        )
    )
    return Dienst(sp), sp, a


def _schnappschuss(sp: MemSpeicher, a: Aufgabe) -> tuple[Any, ...]:
    return (sp.aufgaben[a.id], tuple(sp.laeufe(a.id)), sp.outbox_zeilen(a.id))


def test_plankorrektur_bekommt_das_umfeld_wie_die_annahme() -> None:
    d, sp, a = _plankorrektur()
    u = d.programmregel_umfeld(a.id, "plankorrektur")
    assert u is not None
    assert set(u) == {"offene", "antworten", "belegt", "zurueckgewiesen"}
    assert list(u["belegt"]) == ["p1"] and u["zurueckgewiesen"] is False
    # die beantworteten Nummern aus dem angenommenen Lauf `entscheidungen` (Review K8d C8:
    # unabhängig von `_umfeld` hergeleitet, nicht mit der Implementierung selbst verglichen)
    assert list(u["antworten"]) == [x["nr"] for x in voll("entscheidungen")["antworten"]]


def test_schritt_ohne_umfeld_ist_none() -> None:
    d, _, a = _plankorrektur()
    assert d.programmregel_umfeld(a.id, "audit:logik") is None


def test_unbekannte_aufgabe_ist_keyerror() -> None:
    d, _, _ = _plankorrektur()
    with pytest.raises(KeyError):
        d.programmregel_umfeld(999, "plankorrektur")


def test_nur_lesend() -> None:
    """Version, Läufe und Outbox bleiben unverändert (kein `_beruehren`, A717)."""
    d, sp, a = _plankorrektur()
    vorher = _schnappschuss(sp, a)
    d.programmregel_umfeld(a.id, "plankorrektur")
    d.programmregel_umfeld(a.id, "audit:logik")
    assert _schnappschuss(sp, a) == vorher
