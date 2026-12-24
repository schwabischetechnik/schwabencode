# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 Chat-1b: Die Nachricht ist ein Lauf `chat:nachricht` (03 Z.84, A150).

`chat_nachricht` legt den Lauf (Art ki, wartend, Ausgabe leer) VOR dem Datensatz Chatnachricht an.
Der Text steht im Datensatz, nicht in der Ausgabe. Solange der Lauf wartet oder läuft, gibt es
keinen zweiten und keinen Entwurf; `ueberspringen` bricht ihn ab (A144, A4k-0f)."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.chat import chat_nachricht_beantwortet, wartende_chat_nachricht
from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "triage"})

ENTW = Akteur(Rolle.ENTWICKLER)


def _neu() -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    return d, sp, d.aufgabe_anlegen(ENTW, "anna")


def _nachrichtenlaeufe(sp: MemSpeicher, a: Aufgabe) -> list[Lauf]:
    return [x for x in sp.laeufe(a.id) if x.schritt == "chat:nachricht"]


def test_wartender_lauf_hat_keinen_text_in_der_ausgabe() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a, "Die Suche ist zu langsam")
    assert lauf.art is LaufArt.KI
    assert lauf.zustand is LaufZustand.WARTEND
    assert "text" not in (lauf.ausgabe or {})
    assert [x.text for x in sp.chatnachrichten(a.id)] == ["Die Suche ist zu langsam"]


def test_entwurf_wird_bei_wartender_nachricht_abgelehnt() -> None:
    d, sp, a = _neu()
    wartende_chat_nachricht(d, sp, a)
    vorher = sp.laeufe(a.id)
    with pytest.raises(
        Abgelehnt, match=r"Es läuft schon ein anderer Lauf dieser Aufgabe \(chat:nachricht\)"
    ):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert sp.laeufe(a.id) == vorher
    assert not [x for x in sp.laeufe(a.id) if x.schritt == "chat:entwurf"]


def test_entwurf_wird_bei_laufender_nachricht_abgelehnt() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    assert _nachrichtenlaeufe(sp, a)[0].zustand is LaufZustand.LAEUFT
    vorher = sp.laeufe(a.id)
    with pytest.raises(
        Abgelehnt, match=r"Es läuft schon ein anderer Lauf dieser Aufgabe \(chat:nachricht\)"
    ):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert sp.laeufe(a.id) == vorher


def test_entwurf_laeuft_nach_der_antwort() -> None:
    d, sp, a = _neu()
    chat_nachricht_beantwortet(d, sp, a)
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    entwurf = [x for x in sp.laeufe(a.id) if x.schritt == "chat:entwurf"]
    assert len(entwurf) == 1
    assert entwurf[0].zustand is LaufZustand.WARTEND


def test_entwurf_ohne_nachricht_wird_abgelehnt() -> None:
    d, sp, a = _neu()
    vorher = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt, match="Keine Nachricht"):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert sp.laeufe(a.id) == vorher


def test_zweite_nachricht_wird_abgelehnt_und_die_zahl_bleibt() -> None:
    d, sp, a = _neu()
    wartende_chat_nachricht(d, sp, a)
    laeufe = sp.laeufe(a.id)
    zahl = len(sp.chatnachrichten(a.id))
    assert zahl == 1
    with pytest.raises(Abgelehnt, match="Es läuft schon ein Lauf"):
        d.chat_nachricht(ENTW, a.id, "Noch eine", nutzer=NUTZER)
    assert len(sp.chatnachrichten(a.id)) == zahl
    assert sp.laeufe(a.id) == laeufe


def test_ueberspringen_bei_wartender_nachricht_bricht_sie_ab() -> None:
    d, sp, a = _neu()
    wartende_chat_nachricht(d, sp, a)
    d.ueberspringen(ENTW, a.id, "Eilt", nutzer="anna")
    assert [x.zustand for x in _nachrichtenlaeufe(sp, a)] == [LaufZustand.ABGEBROCHEN]
