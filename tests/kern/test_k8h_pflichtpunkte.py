# SPDX-License-Identifier: EUPL-1.2
"""K8h: Pflichtpunkte nach K8g, im Kern.

- Codex K8g 1 (A1000): Das Ergebnis des PR-Laufs setzt `Aufgabe.pr_nr` (10 §1 Z.15). Sonst
  wählt der Abgleich die Aufgabe nicht (04 §9 Z.181), und Merge oder Schließung des ersten PR
  bleiben unbemerkt.
  Dazu die Benachrichtigung `merge_offen` an E+ aus demselben Satz."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

KOPF = "k" * 40


# --- 1. Der erste PR -------------------------------------------------------------------------


def test_erstes_pr_ergebnis_setzt_die_nummer_an_der_aufgabe() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="pull-request", durchgang=1, issue_nr=5, kopf_commit=KOPF)
    )
    assert a.pr_nr is None
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )

    Dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=7, kopf_commit=KOPF))

    assert sp.aufgaben[a.id].pr_nr == 7
    assert [(b.art, b.rolle) for _, b in sp.meldungen] == [("merge_offen", Rolle.ENTWICKLER)]
    (x,) = sp.laeufe(a.id)
    assert x.zustand is LaufZustand.ERGEBNIS  # der Lauf wartet auf den Merge (10 §1 Z.15)
    # Der Ergebniskommentar entsteht nach dem Setzen, sein `stand` trägt die Nummer (der Speicher
    # im Web liest ihn beim Anlegen der Zeile, siehe tests/web/test_k8h_web_pflichtpunkte.py).
    kommentare = [z.schluessel for z in sp.outbox[a.id] if z.aktion.startswith("kommentar_")]
    assert kommentare == [f"kommentar:{lauf.id}:ergebnis"]


def _zweiter_durchgang(pr_nr: int | None) -> tuple[MemSpeicher, Aufgabe, Lauf]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="pull-request", durchgang=2, issue_nr=5, kopf_commit=KOPF, pr_nr=pr_nr
        )
    )
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=2)
    )
    return sp, a, lauf


def test_neues_pr_ergebnis_nach_dem_leeren_setzt_die_nummer() -> None:
    """Nach dem Leeren durch `fortsetzen_in` (03 Z.221) gilt die Nummer aus dem neuen Ergebnis."""
    sp, a, lauf = _zweiter_durchgang(None)
    Dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=9, kopf_commit=KOPF))
    assert sp.aufgaben[a.id].pr_nr == 9


def test_neues_pr_ergebnis_ersetzt_eine_gesetzte_nummer_nicht() -> None:
    """A1007 (VERMERK A1000): Eine gesetzte Nummer wird nicht ersetzt, die Aufgabe hat EINEN PR
    (10 §1 Z.11, 03 Z.166). Bis c31bcb8 ersetzte das Ergebnis 9 die Nummer 3."""
    sp, a, lauf = _zweiter_durchgang(3)
    with pytest.raises(Abgelehnt, match="anderen Pull-Request"):
        Dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=9, kopf_commit=KOPF))
    assert sp.aufgaben[a.id].pr_nr == 3
