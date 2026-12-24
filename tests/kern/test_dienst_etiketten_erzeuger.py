"""Erzeuger von `etiketten_setzen` (Abgleichzeile Z1, 04 §3 und §9, A285–A287).

Der Dienst legt bei jeder Wirkung, die das Soll der Etiketten nach der Tabelle in 04 §3 ändert,
eine Outbox-Zeile `etiketten_setzen` mit dem neuen Soll an. Je Zeile der Tabelle ein Fall, dazu
die Gegenfälle.
"""

from typing import Any

import pytest

from schwabencode_kern import kommentar
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Kette, Lauf, OutboxEintrag, aktuelle_runde
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "audit:db",
        "audit:effizienz",
        "audit:logik",
        "audit:redundanz",
        "audit:security",
        "audit:slop",
        "erkundung",
        "triage",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    kw.setdefault("issue_nr", 5)
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, **kw))


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.KI if zustand is LaufZustand.LAEUFT else LaufArt.PROGRAMM,
            zustand=zustand,
            runde=aktuelle_runde(a, schritt),
        )
    )


def _etiketten(sp: MemSpeicher, aid: int) -> list[OutboxEintrag]:
    return [z for z in sp.outbox_zeilen(aid) if z.aktion == "etiketten_setzen"]


def _letztes_soll(sp: MemSpeicher, aid: int) -> set[str]:
    zeilen = _etiketten(sp, aid)
    assert zeilen, "keine Zeile etiketten_setzen"
    return set(zeilen[-1].daten["etiketten"])


def _soll_jetzt(sp: MemSpeicher, aid: int) -> set[str]:
    return kommentar.soll_etiketten(sp.aufgaben[aid], sp.laeufe(aid))


# --- Je Zeile der Tabelle 04 §3 ein Fall -------------------------------------------------------


def test_zeile_schwabencode_aufgabe_aus_issue_setzt_die_etiketten_des_issues() -> None:
    """Das Issue kommt von Menschen und trägt keine Etiketten der Tabelle (A286)."""
    sp = MemSpeicher()
    a = Dienst(sp, ki_wege=KI_WEGE).aufgabe_aus_issue(LEITUNG, 9, "anna", "Titel", "Text")
    soll = _letztes_soll(sp, a.id)
    assert "schwabencode" in soll
    assert soll == _soll_jetzt(sp, a.id)


def test_zeile_kette_fehlerkette_traegt_kette_fehler() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "f-sammeln", kette=Kette.FEHLER)
    Dienst(sp, ki_wege=KI_WEGE).pausieren(LEITUNG, a.id, nutzer="anna")
    soll = _letztes_soll(sp, a.id)
    assert "kette/fehler" in soll and "kette/haupt" not in soll


def test_zeile_schritt_wechsel_setzt_das_neue_schritt_etikett() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS)
    Dienst(sp, ki_wege=KI_WEGE).pr_kopf_geaendert(a.id, "n" * 40, 7)
    soll = _letztes_soll(sp, a.id)
    assert "schritt/pruefungen" in soll and "schritt/pull-request" not in soll
    assert soll == _soll_jetzt(sp, a.id)


def test_zeilen_wartet_auf_mensch_und_klasse_aus_der_triage() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "triage")
    lauf = _lauf(sp, a, "triage", LaufZustand.LAEUFT)
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.lauf_ergebnis(a.id, lauf.id, voll("triage", klasse="normal"))
    assert "wartet-auf-mensch" in _letztes_soll(sp, a.id)
    d.annehmen(LEITUNG, a.id, lauf.id, nutzer="anna")
    soll = _letztes_soll(sp, a.id)
    assert "klasse/normal" in soll and "wartet-auf-mensch" not in soll
    assert soll == _soll_jetzt(sp, a.id)


def test_zeile_pausiert_beim_pausieren_und_fortsetzen() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "audit")
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.pausieren(LEITUNG, a.id, nutzer="anna")
    assert "pausiert" in _letztes_soll(sp, a.id)
    d.fortsetzen(LEITUNG, a.id, nutzer="anna")
    assert "pausiert" not in _letztes_soll(sp, a.id)
    zeilen = _etiketten(sp, a.id)
    assert len(zeilen) == 2 and zeilen[0].schluessel != zeilen[1].schluessel


# --- Gegenfälle -------------------------------------------------------------------------------


def test_ohne_wechsel_des_solls_keine_zeile() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "umsetzung")
    vorher = _soll_jetzt(sp, a.id)
    Dienst(sp, ki_wege=KI_WEGE).zweig_vorbereitet(a.id, "a" * 40)
    assert sp.outbox_zeilen(a.id), "das Ereignis schreibt (Hinweis)"
    assert _soll_jetzt(sp, a.id) == vorher
    assert _etiketten(sp, a.id) == []


def test_abgelehntes_ereignis_legt_keine_zeile_an() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "audit", zustand=AufgabeZustand.PAUSIERT, pause_grund="nutzer")
    with pytest.raises(Abgelehnt):
        Dienst(sp, ki_wege=KI_WEGE).pausieren(LEITUNG, a.id, nutzer="anna")
    assert _etiketten(sp, a.id) == []


def test_ohne_issue_und_ohne_issue_anlegen_keine_zeile() -> None:
    """Eine Zeile vor `issue_anlegen` hielte die Outbox der Aufgabe für immer an (04 §6)."""
    sp = MemSpeicher()
    a = _bei(sp, "audit", issue_nr=None)
    Dienst(sp, ki_wege=KI_WEGE).pausieren(LEITUNG, a.id, nutzer="anna")
    assert _etiketten(sp, a.id) == []


def test_mit_offener_zeile_issue_anlegen_entsteht_die_zeile_danach() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "audit", issue_nr=None)
    sp.outbox_anlegen(a.id, OutboxEintrag("issue_anlegen", f"issue:{a.id}", {}))
    Dienst(sp, ki_wege=KI_WEGE).pausieren(LEITUNG, a.id, nutzer="anna")
    aktionen = [z.aktion for z in sp.outbox_zeilen(a.id)]
    assert aktionen[0] == "issue_anlegen" and "etiketten_setzen" in aktionen
    assert "pausiert" in _letztes_soll(sp, a.id)


def test_format_der_zeile_passt_zum_abgleich() -> None:
    """Der Abgleich liest `nutzlast["etiketten"]` (Web `forgejo/dienste.py`, A425)."""
    sp = MemSpeicher()
    a = _bei(sp, "audit")
    Dienst(sp, ki_wege=KI_WEGE).pausieren(LEITUNG, a.id, nutzer="anna")
    (zeile,) = _etiketten(sp, a.id)
    assert set(zeile.daten) == {"etiketten"}
    assert zeile.daten["etiketten"] == sorted(zeile.daten["etiketten"])
    assert zeile.schluessel == f"etiketten:{a.id}:{sp.aufgaben[a.id].version}"
