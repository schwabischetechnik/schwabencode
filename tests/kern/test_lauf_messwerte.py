"""Was der Lauf aus Paket und Ausführer trägt, und wie er beim Anlegen nummeriert wird.

Kernplan A4p-2 (`eingabe_hash`, `gekuerzt`; A268), A4r-2 (`modell`, `beendet_am`, `dauer_ms`,
`token_*`; A270), A4r-1 (`nummer`, `prioritaet`; A272), A4p-3 (1) (Rohantworten beim
Zeitlimit). Fundstellen: 02 Schrittlauf, 05 §4.7."""

import hashlib
import json
from datetime import timedelta

import pytest

from schwabencode_kern.ausfuehrer import ZeitlimitErreicht, eingabe_json
from schwabencode_kern.definition import Budget, LaufGrenzen
from schwabencode_kern.dienst import Akteur, Dienst, Messwerte
from schwabencode_kern.kette import Aufgabe, Lauf, NeuerLauf
from schwabencode_kern.paket import eingabe_kennwerte
from schwabencode_kern.rollen import Rolle
from schwabencode_kern.zustand import LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN, FestUhr
from tests.kern.test_ausfuehrer import GUT, Quelle, Skript, _d, _lauf

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"chat:nachricht", "triage"})

ENDE = BEGINN + timedelta(seconds=7)


def _laeuft(schritt: str = "triage") -> tuple[Dienst, MemSpeicher, Aufgabe, Lauf]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5))
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    dienst._lauf_zu(a.id, NeuerLauf(schritt, LaufArt.KI))
    (lauf,) = sp.laeufe(a.id)
    dienst.lauf_begonnen(a.id, lauf.id, BEGINN)
    return dienst, sp, a, lauf


def _gespeichert(sp: MemSpeicher, a: Aufgabe, lauf: Lauf) -> Lauf:
    return next(x for x in sp.laeufe(a.id) if x.id == lauf.id)


# ------------------------------------------------------------------ A4p-2: Hash und Kürzung


def test_eingabe_hash_ist_der_hash_der_ganzen_kanonischen_liste() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    e = _lauf(_d(), gw)
    eingabe = eingabe_json(e.eingabe)
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"), eingabe=eingabe)
    nachher = _gespeichert(sp, a, lauf)
    kanonisch = json.dumps(eingabe, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert nachher.eingabe_hash == "sha256:" + hashlib.sha256(kanonisch.encode()).hexdigest()
    # über die Liste, nicht über das eine Paket (Nachprüfung 3)
    assert nachher.eingabe_hash != e.eingabe[0].eingabe_hash
    assert nachher.gekuerzt is False


def test_gekuerzt_kommt_aus_den_quellen_der_eingabe() -> None:
    gw = Skript(FestUhr(), json.dumps(GUT))
    e = _lauf(_d(budget=Budget(40, 0), prompt=""), gw, Quelle({"plan": "z" * 2000}))
    assert e.gekuerzt
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"), eingabe=eingabe_json(e.eingabe))
    assert _gespeichert(sp, a, lauf).gekuerzt is True


def test_ohne_paket_eingabe_kein_hash_und_nicht_gekuerzt() -> None:
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    nachher = _gespeichert(sp, a, lauf)
    assert (nachher.eingabe_hash, nachher.gekuerzt) == ("", False)
    assert eingabe_kennwerte({"commit": "abc"}) == ("", False)
    assert eingabe_kennwerte([]) == ("", False)


# ------------------------------------------------------------- A4r-2: Messwerte und Ende


def test_ergebnis_traegt_die_messwerte_des_ausfuehrers_und_das_ende() -> None:
    dienst, sp, a, lauf = _laeuft()
    werte = Messwerte(modell="schein", dauer_ms=1234, token_eingabe=40, token_ausgabe=9)
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"), messwerte=werte, beendet_am=ENDE)
    nachher = _gespeichert(sp, a, lauf)
    assert (nachher.modell, nachher.dauer_ms, nachher.token_eingabe, nachher.token_ausgabe) == (
        "schein",
        1234,
        40,
        9,
    )
    assert nachher.beendet_am == ENDE and nachher.begonnen_am == BEGINN


def test_ohne_angabe_bleiben_die_messwerte_leer() -> None:
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    nachher = _gespeichert(sp, a, lauf)
    assert (nachher.modell, nachher.dauer_ms, nachher.beendet_am) == ("", None, None)
    assert (nachher.token_eingabe, nachher.token_ausgabe) == (None, None)


def test_fehlschlag_traegt_ende_messwerte_und_die_rohantworten_vom_zeitlimit() -> None:
    uhr = FestUhr()
    gw = Skript(uhr, "x", json.dumps(GUT), dauer_s=95)
    with pytest.raises(ZeitlimitErreicht) as fehler:
        _lauf(_d(lauf=LaufGrenzen(100, 1, 2)), gw)
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_fehlgeschlagen(
        a.id,
        lauf.id,
        str(fehler.value),
        fehler.value.rohausgaben,
        messwerte=Messwerte(modell="modell-x", dauer_ms=95000),
        beendet_am=ENDE,
    )
    nachher = _gespeichert(sp, a, lauf)
    assert nachher.zustand is LaufZustand.FEHLGESCHLAGEN
    assert nachher.rohausgaben == ("x",)
    assert (nachher.beendet_am, nachher.modell, nachher.dauer_ms) == (ENDE, "modell-x", 95000)


def test_abgelehntes_ergebnis_aendert_keine_messwerte() -> None:
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_ergebnis(a.id, lauf.id, voll("triage"))
    vorher = _gespeichert(sp, a, lauf)
    with pytest.raises(Exception, match="läuft nicht"):
        dienst.lauf_ergebnis(
            a.id, lauf.id, voll("triage"), messwerte=Messwerte(modell="m"), beendet_am=ENDE
        )
    assert _gespeichert(sp, a, lauf) == vorher


# --------------------------------------------------------------- A4r-1: nummer, prioritaet


def test_nummer_zaehlt_je_aufgabe_ueber_alle_schritte_und_arten() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=5))
    b = sp.aufgabe_neu(Aufgabe(id=0, schritt="triage", issue_nr=6))
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    dienst._lauf_zu(a.id, NeuerLauf("chat", LaufArt.UEBERSPRUNGEN, "Aufgabe aus Issue"))
    dienst._lauf_zu(b.id, NeuerLauf("triage", LaufArt.KI))
    laeufe_a = sp.laeufe(a.id)
    assert [x.nummer for x in laeufe_a] == list(range(1, len(laeufe_a) + 1))
    assert len(laeufe_a) >= 2  # der übersprungene Chat und der Lauf des nächsten Schritts
    assert [x.nummer for x in sp.laeufe(b.id)] == [1]  # die zweite Aufgabe beginnt bei 1
    paare = [(x.aufgabe_id, x.nummer) for x in (*laeufe_a, *sp.laeufe(b.id))]
    assert len(paare) == len(set(paare))


def test_nummer_zaehlt_auch_gescheiterte_laeufe() -> None:
    dienst, sp, a, lauf = _laeuft()
    dienst.lauf_fehlgeschlagen(a.id, lauf.id, "kaputt")
    dienst._lauf_zu(a.id, NeuerLauf("triage", LaufArt.KI))
    assert [x.nummer for x in sp.laeufe(a.id)] == [1, 2]


def test_chat_nachricht_hat_prioritaet_1_alle_anderen_5() -> None:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt="chat", issue_nr=5))
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    dienst.chat_nachricht(Akteur(Rolle.ENTWICKLER), a.id, "Hallo", "nutzer")
    (nachricht,) = [x for x in sp.laeufe(a.id) if x.schritt == "chat:nachricht"]
    assert nachricht.prioritaet == 1
    b = sp.aufgabe_neu(Aufgabe(id=0, schritt="triage", issue_nr=6))
    dienst._lauf_zu(b.id, NeuerLauf("triage", LaufArt.KI))
    assert [x.prioritaet for x in sp.laeufe(b.id)] == [5]
