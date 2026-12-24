# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1, A4i-2c, G-001:AC-07: Der Sammelkommentar `chatverlauf` und die Rohdaten der Quelle
`chat` (Eingabe von `chat:entwurf`) lesen den Verlauf aus den Chatnachrichten (A98, A100)."""

from dataclasses import replace
from typing import Any

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Chatnachricht, ChatRolle, Lauf, Stand, wirkung
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "triage"})

ENTW = Akteur(Rolle.ENTWICKLER)
TEXTE = ["Die Begrüßung soll den Namen nennen.", "Nur auf der Startseite.", "Kein Umbau."]
# Chat-2 (A157): `_chat` beantwortet jede Nachricht, der Verlauf trägt nach jeder Nutzerzeile die
# KI-Antwort aus dem Schein.
KI_ANTWORT = "Woran erkennst du, dass die Begrüßung jetzt richtig ist?"


def _mit_antworten(texte: list[str]) -> list[tuple[str, str]]:
    """(rolle, text) je Zeile: nach jeder Nutzernachricht die KI-Antwort."""
    return [z for t in texte for z in (("nutzer", t), ("ki", KI_ANTWORT))]


def _chat(sp: MemSpeicher, d: Dienst, texte: list[str]) -> Aufgabe:
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat"))
    for t in texte:
        chat_nachricht_beantwortet(d, sp, a, t, "anna")
    return a


def _verlauf_zeile(sp: MemSpeicher, a: Aufgabe) -> dict[str, Any]:
    zeilen = [z for z in sp.outbox_zeilen(a.id) if z.schluessel == f"chatverlauf:{a.id}"]
    assert len(zeilen) == 1
    return dict(zeilen[0].daten)


def _entwurf_annehmen(sp: MemSpeicher, d: Dienst, a: Aufgabe) -> None:
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    lauf = sp.laeufe(a.id)[-1]
    assert lauf.schritt == "chat:entwurf"
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, voll("chat-entwurf"))
    d.annehmen(ENTW, a.id, lauf.id, nutzer="anna")


def test_sammelkommentar_traegt_die_nachrichten_in_anlagereihenfolge() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _chat(sp, d, TEXTE)
    _entwurf_annehmen(sp, d, a)
    daten = _verlauf_zeile(sp, a)
    assert daten["hinweis"] == "chatverlauf"
    assert daten["nachrichten"] == [
        {"rolle": r, "nutzer": "anna" if r == "nutzer" else "", "text": t}
        for r, t in _mit_antworten(TEXTE)
    ]


def test_fremde_aufgabe_ist_getrennt() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _chat(sp, d, TEXTE[:2])
    b = _chat(sp, d, ["Ganz andere Aufgabe."])
    _entwurf_annehmen(sp, d, a)
    nachrichten = _verlauf_zeile(sp, a)["nachrichten"]
    assert [(n["rolle"], n["text"]) for n in nachrichten] == _mit_antworten(TEXTE[:2])
    assert d.chat_rohdaten(b.id) == ("nutzer: Ganz andere Aufgabe.", f"ki: {KI_ANTWORT}")
    assert not [z for z in sp.outbox_zeilen(b.id) if z.schluessel.startswith("chatverlauf")]


def test_rohdaten_der_quelle_chat_tragen_dieselben_nachrichten() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _chat(sp, d, TEXTE)
    assert d.chat_rohdaten(a.id) == tuple(f"{r}: {t}" for r, t in _mit_antworten(TEXTE))
    _entwurf_annehmen(sp, d, a)
    nachrichten = _verlauf_zeile(sp, a)["nachrichten"]
    eintraege = [f"{n['rolle']}: {n['text']}" for n in nachrichten]
    assert eintraege == list(d.chat_rohdaten(a.id))


def test_kern_liest_den_verlauf_aus_dem_stand() -> None:
    a = Aufgabe(id=1, schritt="chat")
    lauf = replace(_lauf_entwurf(a), ausgabe=voll("chat-entwurf"), zustand=LaufZustand.ANGENOMMEN)
    verlauf = (
        Chatnachricht(aufgabe_id=1, rolle=ChatRolle.NUTZER, text="eins", nutzer="anna"),
        Chatnachricht(aufgabe_id=1, rolle=ChatRolle.NUTZER, text="zwei", nutzer="ben"),
    )
    w = wirkung(a, lauf, Stand(chatverlauf=verlauf))
    daten = next(o.daten for o in w.outbox if o.schluessel == "chatverlauf:1")
    assert [n["text"] for n in daten["nachrichten"]] == ["eins", "zwei"]
    assert [n["nutzer"] for n in daten["nachrichten"]] == ["anna", "ben"]


def test_ueberspringen_ohne_chatnachricht_bleibt_wie_heute() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat"))
    Dienst(sp, ki_wege=KI_WEGE).ueberspringen(ENTW, a.id, "direkt aus dem Formular", nutzer="anna")
    schluessel = [z.schluessel for z in sp.outbox_zeilen(a.id)]
    assert f"issue:{a.id}" in schluessel
    assert f"chatverlauf:{a.id}" not in schluessel


def _lauf_entwurf(a: Aufgabe) -> Lauf:
    return Lauf(
        id=9, aufgabe_id=a.id, schritt="chat:entwurf", art=LaufArt.KI, zustand=LaufZustand.ERGEBNIS
    )
