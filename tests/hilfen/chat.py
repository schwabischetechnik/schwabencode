# SPDX-License-Identifier: EUPL-1.2
"""Testhilfen für den Chat (Chat-1a/1b, G-001:B1).

`chat_nachricht` legt den Lauf `chat:nachricht` an: Art `ki`, Zustand `wartend`, Ausgabe leer (03
Z.84), über die eine Anlegestelle des Dienstes (`_lauf_zu`, A4t-0). Die Hilfen gehen nur den
öffentlichen Weg: `chat_nachricht`, dann `lauf_begonnen` und `lauf_ergebnis` mit der gültigen
`antwort` aus dem Schein."""

import json
from pathlib import Path
from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufZustand, Rolle
from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.hilfen.uhr import BEGINN

ENTW = Akteur(Rolle.ENTWICKLER)
SCHEIN = Path(__file__).resolve().parent / "schein"


def wartende_chat_nachricht(
    d: Dienst,
    sp: MemSpeicher,
    a: Aufgabe,
    text: str = "Die Suche ist zu langsam",
    nutzer: str = NUTZER,
) -> Lauf:
    """Sendet eine Nachricht über `chat_nachricht` und gibt den neuen wartenden Lauf zurück."""
    vorher = len(sp.laeufe(a.id))
    d.chat_nachricht(ENTW, a.id, text, nutzer=nutzer)
    neu = sp.laeufe(a.id)[vorher:]
    assert [x.schritt for x in neu] == ["chat:nachricht"]
    assert neu[0].zustand is LaufZustand.WARTEND
    return neu[0]


def chat_antwort() -> dict[str, Any]:
    """Die gültige Ausgabe `antwort` eines Laufs `chat:nachricht` (Schein)."""
    roh: dict[str, Any] = json.loads(
        (SCHEIN / "chat-nachricht" / "antwort.json").read_text("utf-8")
    )
    return roh


def chat_nachricht_beantwortet(
    d: Dienst,
    sp: MemSpeicher,
    a: Aufgabe,
    text: str = "Die Suche ist zu langsam",
    nutzer: str = NUTZER,
) -> None:
    """Sendet eine Nachricht und beantwortet sie: `chat_nachricht`, `lauf_begonnen`,
    `lauf_ergebnis` mit gültiger `antwort`. Danach ist der Lauf angenommen."""
    lauf = wartende_chat_nachricht(d, sp, a, text, nutzer)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, chat_antwort())
