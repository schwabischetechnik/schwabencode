"""Dienst: Ereignisse, Rechte und die Kette bis zur Umsetzung (03 §5, §6, §8)."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht", "triage"})

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
LESER = Akteur(Rolle.LESER)


def _neu() -> tuple[Dienst, MemSpeicher]:
    sp = MemSpeicher()
    return Dienst(sp, ki_wege=KI_WEGE), sp


def test_aufgabe_anlegen_braucht_recht() -> None:
    d, sp = _neu()
    with pytest.raises(Abgelehnt):
        d.aufgabe_anlegen(LESER, "anna")
    assert not sp.aufgaben
    a = d.aufgabe_anlegen(ENTW, "anna")
    assert a.schritt == "chat"
    assert a.zustand is AufgabeZustand.AKTIV


def test_aus_issue_ueberspringt_chat() -> None:
    d, sp = _neu()
    a = d.aufgabe_aus_issue(ENTW, 7, "anna", "Titel", "")
    assert a.issue_nr == 7
    laeufe = sp.laeufe(a.id)
    assert laeufe[0].art is LaufArt.UEBERSPRUNGEN
    assert sp.aufgaben[a.id].schritt != "chat"


def test_chat_nachricht_nur_im_chat_und_nicht_leer() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    with pytest.raises(Abgelehnt):
        d.chat_nachricht(ENTW, a.id, "  ", nutzer=NUTZER)
    d.chat_nachricht(ENTW, a.id, "Bitte Login bauen", nutzer=NUTZER)
    assert sp.laeufe(a.id)[0].schritt == "chat:nachricht"
    assert not sp.outbox[a.id]


def test_abgelehntes_ereignis_aendert_nichts() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    vorher = (sp.aufgaben[a.id], sp.laeufe(a.id), sp.outbox_zeilen(a.id))
    with pytest.raises(Abgelehnt):
        d.pausieren(LESER, a.id, nutzer="anna")
    with pytest.raises(Abgelehnt):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")  # keine Nachricht
    assert (sp.aufgaben[a.id], sp.laeufe(a.id), sp.outbox_zeilen(a.id)) == vorher


def test_pausieren_und_fortsetzen() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    d.pausieren(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.PAUSIERT
    d.fortsetzen(ENTW, a.id, nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.AKTIV


def test_abbrechen_braucht_grund_und_beendet() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    with pytest.raises(Abgelehnt):
        d.abbrechen(LEITUNG, a.id, " ", nutzer="anna")
    d.abbrechen(LEITUNG, a.id, "überholt", nutzer="anna")
    assert sp.aufgaben[a.id].zustand is AufgabeZustand.ABGEBROCHEN
    with pytest.raises(Abgelehnt):
        d.chat_nachricht(ENTW, a.id, "noch eine", nutzer=NUTZER)


def test_lauf_begonnen_ist_idempotent() -> None:
    d, sp = _neu()
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "x")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    lauf = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN) is True
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN) is False
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.LAEUFT


def test_freigabe_braucht_leitung_und_issue() -> None:
    d, sp = _neu()
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.HAUPT, schritt="plan-freigabe"))
    ausgabe = voll("plan-freigabe")
    with pytest.raises(Abgelehnt):
        d.handergebnis(ENTW, a.id, ausgabe, nutzer="anna")
    with pytest.raises(Abgelehnt):  # ohne Issue wartet die Aufgabe auf Forgejo
        d.handergebnis(LEITUNG, a.id, ausgabe, nutzer="anna")
