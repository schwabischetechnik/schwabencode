"""Nachtrag W4c zu K6: alle fünf Pausengründe aus 02 Z.136 mit je einem Schreibweg im Dienst
(Auflage des Leitstands, A288), `issue_oeffnen` beim Fortsetzen nach geschlossenem Issue (04 §9,
A289) und der Kommentar eines fehlgeschlagenen Laufs (04 §5, A290)."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, OutboxEintrag, aktuelle_runde
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, PauseGrund, Rolle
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
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    kw.setdefault("issue_nr", 5)
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, **kw))


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.KI,
            zustand=zustand,
            runde=aktuelle_runde(a, schritt),
            **kw,
        )
    )


# --- Je Pausengrund der Schreibweg, der genau ihn setzt -----------------------------------------


def _nutzer(d: Dienst, sp: MemSpeicher) -> int:
    a = _bei(sp, "audit")
    d.pausieren(LEITUNG, a.id, nutzer="anna")
    return a.id


def _issue_geschlossen(d: Dienst, sp: MemSpeicher) -> int:
    a = _bei(sp, "erkundung")
    d.issue_geschlossen(a.id)
    return a.id


def _pr_geschlossen(d: Dienst, sp: MemSpeicher) -> int:
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, ausgabe=voll("pull-request"))
    d.pr_geschlossen(a.id, 7)
    return a.id


def _merge_ohne_pruefung(d: Dienst, sp: MemSpeicher) -> int:
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(a.id, "m" * 40, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    return a.id


def _issue_anlegen_gescheitert(d: Dienst, sp: MemSpeicher) -> int:
    a = _bei(sp, "erkundung", issue_nr=None)
    d.issue_anlegen_gescheitert(a.id)
    return a.id


WEGE: dict[PauseGrund, Callable[[Dienst, MemSpeicher], int]] = {
    PauseGrund.NUTZER: _nutzer,
    PauseGrund.ISSUE_GESCHLOSSEN: _issue_geschlossen,
    PauseGrund.PR_GESCHLOSSEN: _pr_geschlossen,
    PauseGrund.MERGE_OHNE_PRUEFUNG: _merge_ohne_pruefung,
    PauseGrund.ISSUE_ANLEGEN_GESCHEITERT: _issue_anlegen_gescheitert,
}


def test_jeder_pausengrund_hat_einen_schreibweg() -> None:
    assert set(WEGE) == set(PauseGrund) - {PauseGrund.LEER}


@pytest.mark.parametrize("grund", list(WEGE), ids=[g.value for g in WEGE])
def test_schreibweg_setzt_genau_diesen_grund(grund: PauseGrund) -> None:
    sp = MemSpeicher()
    aid = WEGE[grund](Dienst(sp, ki_wege=KI_WEGE), sp)
    a = sp.aufgaben[aid]
    assert (a.zustand, a.pause_grund) == (AufgabeZustand.PAUSIERT, grund)


def test_issue_anlegen_gescheitert_bricht_laeufe_ab_und_hinterlaesst_hinweis() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung", issue_nr=None)
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    Dienst(sp, ki_wege=KI_WEGE).issue_anlegen_gescheitert(a.id)
    assert next(x for x in sp.laeufe(a.id) if x.id == lauf.id).zustand is LaufZustand.ABGEBROCHEN
    hinweise = [z.daten for z in sp.outbox_zeilen(a.id) if z.daten.get("hinweis") == "pausiert"]
    assert len(hinweise) == 1
    assert hinweise[0]["grund"] == "issue_anlegen_gescheitert"
    assert hinweise[0]["von"] == "outbox"


def test_issue_anlegen_gescheitert_nur_fuer_aktive_aufgaben() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung", zustand=AufgabeZustand.PAUSIERT, pause_grund="nutzer")
    with pytest.raises(Abgelehnt):
        Dienst(sp, ki_wege=KI_WEGE).issue_anlegen_gescheitert(a.id)
    assert sp.aufgaben[a.id].pause_grund == "nutzer"


# --- 04 §9: Fortsetzen öffnet ein geschlossenes Issue wieder ----------------------------------


def test_fortsetzen_nach_issue_geschlossen_legt_issue_oeffnen_an() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    aid = _issue_geschlossen(d, sp)
    d.fortsetzen(LEITUNG, aid, nutzer="anna")
    oeffnen = [z for z in sp.outbox_zeilen(aid) if z.aktion == "issue_oeffnen"]
    assert len(oeffnen) == 1
    # Ein zweites Schließen und Fortsetzen öffnet erneut: der Schlüssel ist je Ereignis neu.
    d.issue_geschlossen(aid)
    d.fortsetzen(LEITUNG, aid, nutzer="anna")
    oeffnen = [z for z in sp.outbox_zeilen(aid) if z.aktion == "issue_oeffnen"]
    assert len(oeffnen) == 2 and oeffnen[0].schluessel != oeffnen[1].schluessel


def test_fortsetzen_aus_anderem_grund_oeffnet_kein_issue() -> None:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    aid = _nutzer(d, sp)
    d.fortsetzen(LEITUNG, aid, nutzer="anna")
    assert not [z for z in sp.outbox_zeilen(aid) if z.aktion == "issue_oeffnen"]


# --- 04 §5: Jeder Lauf mit Endzustand `fehlgeschlagen` erzeugt einen Kommentar ----------------


def _kommentare(sp: MemSpeicher, aid: int, lauf_id: int) -> list[str]:
    return [
        z.aktion
        for z in sp.outbox_zeilen(aid)
        if z.aktion.startswith("kommentar_") and z.daten.get("lauf") == lauf_id
    ]


def test_fehlgeschlagener_lauf_legt_einen_kommentar_an() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "erkundung")
    lauf = _lauf(sp, a, "erkundung", LaufZustand.LAEUFT)
    Dienst(sp, ki_wege=KI_WEGE).lauf_fehlgeschlagen(a.id, lauf.id, "Zeitlimit")
    assert _kommentare(sp, a.id, lauf.id) == ["kommentar_anlegen"]


def test_fehlgeschlagen_nach_ergebnis_aendert_den_kommentar() -> None:
    """Ein Lauf im Ergebnis hat schon einen Kommentar; er wird geändert, nicht verdoppelt."""
    sp = MemSpeicher()
    a = _bei(sp, "pull-request", kopf_commit=KOPF)
    lauf = _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS)
    sp.outbox_anlegen(
        a.id, OutboxEintrag("kommentar_anlegen", f"kommentar:{lauf.id}:ergebnis", {"lauf": lauf.id})
    )
    Dienst(sp, ki_wege=KI_WEGE).lauf_fehlgeschlagen(a.id, lauf.id, "Forgejo antwortet nicht")
    assert _kommentare(sp, a.id, lauf.id) == ["kommentar_anlegen", "kommentar_aendern"]


def test_chat_nachricht_fehlgeschlagen_ohne_kommentar() -> None:
    sp = MemSpeicher()
    a = _bei(sp, "chat")
    lauf = _lauf(sp, a, "chat:nachricht", LaufZustand.LAEUFT)
    Dienst(sp, ki_wege=KI_WEGE).lauf_fehlgeschlagen(a.id, lauf.id, "Zeitlimit")
    assert _kommentare(sp, a.id, lauf.id) == []
