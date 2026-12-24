# SPDX-License-Identifier: EUPL-1.2
"""T-002 B1 Chat-2: Die KI-Antwort im Chat (03 Z.84, 02 Z.190 und Z.234–237, A157).

Mit der gültigen `antwort` wird der Lauf `chat:nachricht` angenommen und der Dienst legt die
Chatnachricht der Rolle `ki` an (`lauf` = Lauf der Antwort). Eine ungültige Antwort ändert nichts
(R9), ein Fehlschlag hinterlässt keine KI-Nachricht. Die Rohdatenquelle `chat` trägt den Verlauf
mit den KI-Zeilen; sie wird hier nur in eigenen Fällen gelesen, nicht von `ausfuehren`."""

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, ChatRolle
from schwabencode_kern.zustand import LaufZustand, Rolle
from tests.hilfen.chat import chat_antwort, chat_nachricht_beantwortet, wartende_chat_nachricht
from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.hilfen.uhr import BEGINN

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:entwurf", "chat:nachricht"})

ENTW = Akteur(Rolle.ENTWICKLER)
ANTWORT = "Woran erkennst du, dass die Begrüßung jetzt richtig ist?"


def _neu() -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    return d, sp, d.aufgabe_anlegen(ENTW, "anna")


# --- T1: die KI-Nachricht entsteht mit der Annahme ---------------------------------------


def test_annahme_legt_die_ki_nachricht_mit_dem_lauf_an() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a, "Die Suche ist zu langsam")
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_ergebnis(a.id, lauf.id, chat_antwort())
    nutzer, ki = sp.chatnachrichten(a.id)
    assert (nutzer.rolle, nutzer.text, nutzer.nutzer, nutzer.lauf) == (
        ChatRolle.NUTZER,
        "Die Suche ist zu langsam",
        NUTZER,
        None,
    )
    assert (ki.rolle, ki.text, ki.nutzer, ki.lauf) == (ChatRolle.KI, ANTWORT, None, lauf.id)
    assert ki.aufgabe_id == a.id
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.ANGENOMMEN


def test_zweite_runde_haengt_die_naechste_ki_nachricht_hinten_an() -> None:
    d, sp, a = _neu()
    chat_nachricht_beantwortet(d, sp, a, "Erste")
    chat_nachricht_beantwortet(d, sp, a, "Zweite")
    verlauf = sp.chatnachrichten(a.id)
    assert [n.rolle for n in verlauf] == [
        ChatRolle.NUTZER,
        ChatRolle.KI,
        ChatRolle.NUTZER,
        ChatRolle.KI,
    ]
    ki_laeufe = [n.lauf for n in verlauf if n.rolle is ChatRolle.KI]
    assert len(set(ki_laeufe)) == 2
    assert None not in ki_laeufe


def test_ki_nachricht_gehoert_nur_zur_eigenen_aufgabe() -> None:
    d, sp, a = _neu()
    b = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Nur in a")
    assert sp.chatnachrichten(b.id) == ()
    assert len(sp.chatnachrichten(a.id)) == 2


# --- T2: ungültige Antwort ---------------------------------------------------------------


@pytest.mark.parametrize("ausgabe", [{}, {"antwort": 5}, {"text": "falscher Name"}])
def test_ungueltige_antwort_aendert_nichts(ausgabe: dict[str, object]) -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    laeufe = sp.laeufe(a.id)
    verlauf = sp.chatnachrichten(a.id)
    with pytest.raises(Abgelehnt):
        d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert sp.laeufe(a.id) == laeufe
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.LAEUFT
    assert sp.chatnachrichten(a.id) == verlauf


def test_nach_ungueltiger_antwort_bleibt_die_gueltige_moeglich() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    with pytest.raises(Abgelehnt):
        d.lauf_ergebnis(a.id, lauf.id, {})
    d.lauf_ergebnis(a.id, lauf.id, chat_antwort())
    assert [n.rolle for n in sp.chatnachrichten(a.id)] == [ChatRolle.NUTZER, ChatRolle.KI]


# --- T3: zweite Nachricht, solange eine wartet oder läuft ---------------------------------


def test_zweite_nachricht_waehrend_des_laufens_wird_abgelehnt() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    laeufe = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt, match="Es läuft schon ein Lauf"):
        d.chat_nachricht(ENTW, a.id, "Noch eine", nutzer=NUTZER)
    assert sp.laeufe(a.id) == laeufe
    assert [n.text for n in sp.chatnachrichten(a.id)] == ["Die Suche ist zu langsam"]


def test_zweite_nachricht_nach_der_antwort_ist_erlaubt() -> None:
    d, sp, a = _neu()
    chat_nachricht_beantwortet(d, sp, a)
    d.chat_nachricht(ENTW, a.id, "Noch eine", nutzer=NUTZER)
    assert sp.chatnachrichten(a.id)[-1].text == "Noch eine"
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.WARTEND


# --- T4: Fehlschlag ohne KI-Nachricht -----------------------------------------------------


def test_fehlschlag_hinterlaesst_keine_ki_nachricht() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "KI nicht erreichbar", rohausgaben=("kaputt",))
    assert sp.laeufe(a.id)[-1].zustand is LaufZustand.FEHLGESCHLAGEN
    assert [(n.rolle, n.text) for n in sp.chatnachrichten(a.id)] == [
        (ChatRolle.NUTZER, "Die Suche ist zu langsam")
    ]


def test_nach_fehlschlag_ist_eine_neue_nachricht_moeglich() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "KI nicht erreichbar")
    chat_nachricht_beantwortet(d, sp, a, "Zweiter Versuch")
    assert [n.rolle for n in sp.chatnachrichten(a.id)] == [
        ChatRolle.NUTZER,
        ChatRolle.NUTZER,
        ChatRolle.KI,
    ]


# --- T5: Vorbedingung 02 Z.190 auch für den Entwurf ----------------------------------------


def test_entwurf_nach_fehlschlag_ist_nicht_blockiert() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a)
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    d.lauf_fehlgeschlagen(a.id, lauf.id, "KI nicht erreichbar")
    d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert sp.laeufe(a.id)[-1].schritt == "chat:entwurf"


def test_entwurf_wird_bei_wartender_nachricht_mit_dem_lauf_abgelehnt() -> None:
    d, sp, a = _neu()
    wartende_chat_nachricht(d, sp, a)
    verlauf = sp.chatnachrichten(a.id)
    with pytest.raises(Abgelehnt, match=r"\(chat:nachricht\)"):
        d.chat_entwurf(ENTW, a.id, nutzer="anna")
    assert sp.chatnachrichten(a.id) == verlauf


# --- T7: Rohdatenquelle `chat` mit KI-Zeilen (eigene Fälle, kein Aufruf von `ausfuehren`) ----


def test_rohdaten_tragen_nutzer_und_ki_in_anlagereihenfolge() -> None:
    d, sp, a = _neu()
    chat_nachricht_beantwortet(d, sp, a, "Erste")
    chat_nachricht_beantwortet(d, sp, a, "Zweite")
    assert d.chat_rohdaten(a.id) == (
        "nutzer: Erste",
        f"ki: {ANTWORT}",
        "nutzer: Zweite",
        f"ki: {ANTWORT}",
    )


def test_rohdaten_zeigen_eine_wartende_nachricht_ohne_ki_zeile() -> None:
    d, sp, a = _neu()
    wartende_chat_nachricht(d, sp, a, "Nur gefragt")
    assert d.chat_rohdaten(a.id) == ("nutzer: Nur gefragt",)


def test_rohdaten_bleiben_nach_ungueltiger_antwort_unveraendert() -> None:
    d, sp, a = _neu()
    lauf = wartende_chat_nachricht(d, sp, a, "Nur gefragt")
    assert d.lauf_begonnen(a.id, lauf.id, BEGINN)
    with pytest.raises(Abgelehnt):
        d.lauf_ergebnis(a.id, lauf.id, {})
    assert d.chat_rohdaten(a.id) == ("nutzer: Nur gefragt",)


def test_rohdaten_sind_je_aufgabe_getrennt() -> None:
    d, sp, a = _neu()
    b = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a, "Nur in a")
    assert d.chat_rohdaten(b.id) == ()
