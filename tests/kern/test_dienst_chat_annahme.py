# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 Chat-1a: Der Annahmeweg für die Chat-Antwort (03 Z.84, plan.md Block Chat-1a).

Ein Lauf `chat:nachricht` wird mit schemagültiger `antwort` automatisch angenommen, ohne Wirkung
und ohne Kommentar; der Entwurf `chat:entwurf` wartet weiter auf E+. Der wartende Lauf entsteht
über `chat_nachricht` (Chat-1b), die Testhilfe geht nur den öffentlichen Weg."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import LaufZustand, Rolle
from tests.hilfen.chat import chat_nachricht_beantwortet, wartende_chat_nachricht
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht"})

ENTW = Akteur(Rolle.ENTWICKLER)
SCHEIN = Path(__file__).resolve().parents[1] / "hilfen" / "schein"


def _schein(ordner: str) -> dict[str, Any]:
    roh: dict[str, Any] = json.loads((SCHEIN / ordner / "antwort.json").read_text("utf-8"))
    return roh


def _neu() -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=None))
    return Dienst(sp, ki_wege=KI_WEGE), sp, a


def _beobachtet(sp: MemSpeicher, a: Aufgabe) -> tuple[Any, ...]:
    # Ohne `version`: ein reiner Laufwechsel erhöht sie (A182), das ist keine Wirkung der Kette.
    return (
        replace(sp.aufgaben[a.id], version=0),
        tuple(sp.outbox_zeilen(a.id)),
        list(sp.meldungen),
    )


def test_gueltige_antwort_wird_angenommen_ohne_wirkung() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    vorher = _beobachtet(sp, a)
    ausgabe = _schein("chat-nachricht")
    d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    danach = next(x for x in sp.laeufe(a.id) if x.id == lauf.id)
    assert danach.zustand is LaufZustand.ANGENOMMEN
    assert danach.ausgabe == ausgabe
    assert _beobachtet(sp, a) == vorher
    assert sp.aufgaben[a.id].schritt == "chat"


def test_ungueltige_antwort_wird_abgelehnt_und_nichts_aendert_sich() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    vorher = (_beobachtet(sp, a), sp.laeufe(a.id))
    with pytest.raises(Abgelehnt, match="Ausgabe ungültig"):
        d.lauf_ergebnis(a.id, lauf.id, {"antwort": 5})
    assert (_beobachtet(sp, a), sp.laeufe(a.id)) == vorher
    assert sp.laeufe(a.id)[0].zustand is LaufZustand.LAEUFT


def test_entwurf_mit_ergebnis_wartet_auf_den_menschen() -> None:
    d, sp, a = _neu()
    chat_nachricht_beantwortet(d, sp, a, "Die Begrüßung soll den Namen nennen.")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    entwurf = sp.laeufe(a.id)[-1]
    assert entwurf.schritt == "chat:entwurf"
    assert d.lauf_begonnen(a.id, entwurf.id, BEGINN)
    d.lauf_ergebnis(a.id, entwurf.id, _schein("chat-entwurf"))
    danach = next(x for x in sp.laeufe(a.id) if x.id == entwurf.id)
    assert danach.zustand is LaufZustand.ERGEBNIS
    assert sp.aufgaben[a.id].schritt == "chat"
