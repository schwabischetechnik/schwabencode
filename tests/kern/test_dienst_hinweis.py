"""Hinweis-Kommentare mit `stand` nach 04 §5: je Ereignis ohne Lauf-Ende ein Fall."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern import kommentar
from schwabencode_kern.befund import Wahl
from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, OutboxEintrag
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.befunde import befunde_aufbauen, befunde_liste
from tests.hilfen.commit import lauf_felder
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
        "f-sammeln",
        "umsetzung:n1",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
STAND_FELDER = {
    "klasse",
    "sperrliste",
    "plan_runde",
    "plan_grenze",
    "pruef_runde",
    "durchgang",
    "basis_commit",
    "kopf_commit",
    "pr_nr",
    "pause_grund",
}


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _lauf(sp: MemSpeicher, a: Aufgabe, schritt: str, zustand: LaufZustand, **kw: Any) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=LaufArt.PROGRAMM,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def _pausieren(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "audit", pruef_runde=2)
    d.pausieren(LEITUNG, a.id, nutzer="anna")
    return a.id, "pausiert"


def _fortsetzen(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "audit", zustand=AufgabeZustand.PAUSIERT, pause_grund="nutzer")
    d.fortsetzen(LEITUNG, a.id, nutzer="anna")
    return a.id, "fortgesetzt"


def _fortsetzen_in_pr_geschlossen(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "pull-request", kopf_commit=KOPF, durchgang=2, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, ausgabe=voll("pull-request"))
    d.pr_geschlossen(a.id, 7)
    d.fortsetzen_in(LEITUNG, a.id, "nochmal", nutzer="anna")
    return a.id, "fortgesetzt_in"


def _fortsetzen_in_merge(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(a.id, "m" * 40, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    d.fortsetzen_in(LEITUNG, a.id, "Merge ist gewollt", nutzer="anna")
    return a.id, "fortgesetzt_in"


def _rundengrenze_ki(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "befunde", pruef_runde=3, durchgang=1)
    liste = befunde_liste(2, 0)
    befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=2, offen=0, befunde=liste)
    _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.rundengrenze_entscheiden(LEITUNG, a.id, "ki", nutzer="anna")
    return a.id, "rundengrenze"


def _rundengrenze_hand(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=KOPF)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ZURUECKGEWIESEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    d.rundengrenze_entscheiden(LEITUNG, a.id, "hand", nutzer="anna")
    return a.id, "rundengrenze"


def _befund_entscheiden(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "befunde", durchgang=1)
    liste = befunde_liste(0, 2)
    f1, f2 = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=2, befunde=liste)
    _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")
    d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g", "u")
    return a.id, "befund_entschieden"


def _zweig_vorbereitet(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "umsetzung")
    d.zweig_vorbereitet(a.id, "a" * 40)
    return a.id, "zweig_vorbereitet"


def _abgleich_issue_geschlossen(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "erkundung")
    d.issue_geschlossen(a.id)
    return a.id, "pausiert"


def _abgleich_merge_ohne_pruefung(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(a.id, "m" * 40, 7, kopf=sp.aufgaben[a.id].kopf_commit)
    return a.id, "pausiert"


def _abgleich_kopf_geaendert(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "pull-request", kopf_commit=KOPF, pr_nr=7)
    _lauf(sp, a, "pull-request", LaufZustand.ERGEBNIS, ausgabe=voll("pull-request"))
    d.pr_kopf_geaendert(a.id, "n" * 40, 7)
    return a.id, "kopf_geaendert"


def _abbrechen(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "audit")
    d.abbrechen(LEITUNG, a.id, "nicht mehr nötig", nutzer="anna")
    return a.id, "abgebrochen"


def _rundengrenze_abbrechen(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=KOPF)
    _lauf(
        sp,
        a,
        "pruefungen",
        LaufZustand.ZURUECKGEWIESEN,
        commit=KOPF,
        ausgabe=voll("pruefungen", commit=KOPF),
    )
    d.rundengrenze_entscheiden(LEITUNG, a.id, "abbrechen", nutzer="anna")
    return a.id, "abgebrochen"


def _folgeaufgabe(d: Dienst, sp: MemSpeicher) -> tuple[int, str]:
    a = _bei(sp, "deploy-integration", kopf_commit=KOPF)
    _lauf(sp, a, "deploy-integration", LaufZustand.FEHLGESCHLAGEN)
    d.folgeaufgabe_anlegen(LEITUNG, a.id, nutzer="anna")
    return a.id, "folgeaufgabe_angelegt"


FAELLE: list[Callable[[Dienst, MemSpeicher], tuple[int, str]]] = [
    _pausieren,
    _fortsetzen,
    _fortsetzen_in_pr_geschlossen,
    _fortsetzen_in_merge,
    _rundengrenze_ki,
    _rundengrenze_hand,
    _befund_entscheiden,
    _zweig_vorbereitet,
    _abgleich_issue_geschlossen,
    _abgleich_merge_ohne_pruefung,
    _abgleich_kopf_geaendert,
    _abbrechen,
    _rundengrenze_abbrechen,
    _folgeaufgabe,
]


@pytest.mark.parametrize("fall", FAELLE, ids=lambda f: f.__name__.lstrip("_"))
def test_ereignis_ohne_lauf_ende_schreibt_hinweise_mit_stand(
    fall: Callable[[Dienst, MemSpeicher], tuple[int, str]],
) -> None:
    sp = MemSpeicher()
    aid, art = fall(Dienst(sp, ki_wege=KI_WEGE), sp)
    hinweise = [z for z in sp.outbox_zeilen(aid) if z.daten.get("hinweis") == art]
    assert hinweise, "kein Hinweis der erwarteten Art"
    z = hinweise[-1]
    assert z.aktion == "kommentar_anlegen"
    a = sp.aufgaben[aid]
    assert set(z.daten["stand"]) == STAND_FELDER
    assert z.daten["stand"] == {
        "klasse": a.klasse.value,
        "sperrliste": list(a.sperrliste),
        "plan_runde": a.plan_runde,
        "plan_grenze": a.plan_grenze,
        "pruef_runde": a.pruef_runde,
        "durchgang": a.durchgang,
        "basis_commit": a.basis_commit,
        "kopf_commit": a.kopf_commit,
        "pr_nr": a.pr_nr,
        "pause_grund": a.pause_grund,
    }
    # Der Block lässt sich als Maschinenblock erzeugen und zurücklesen (04 §5).
    block = kommentar.lesen(kommentar.maschinenblock(dict(z.daten)))
    assert block is not None
    assert block.daten["hinweis"] == art


def _drei_offene(sp: MemSpeicher, **kw: Any) -> tuple[Aufgabe, list[str]]:
    a = _bei(sp, "befunde", durchgang=1, **kw)
    liste = befunde_liste(0, 3)
    fps = befunde_aufbauen(sp, a, liste, mit_stati=True)
    ausgabe = voll("befunde", belegt=0, offen=3, befunde=liste)
    _lauf(sp, a, "befunde", LaufZustand.ANGENOMMEN, ausgabe=ausgabe)
    return a, fps


def _entschieden(sp: MemSpeicher, aid: int) -> list[OutboxEintrag]:
    return [z for z in sp.outbox_zeilen(aid) if z.daten.get("hinweis") == "befund_entschieden"]


def test_teilentscheidung_schreibt_einen_hinweis() -> None:
    sp = MemSpeicher()
    a, (f1, *_) = _drei_offene(sp)
    Dienst(sp, ki_wege=KI_WEGE).befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "u")
    zeilen = _entschieden(sp, a.id)
    assert len(zeilen) == 1
    assert zeilen[0].daten["von"] == "u"
    assert zeilen[0].daten["wahl"] == "beheben"
    assert zeilen[0].daten["fingerabdruck"] == f1


def test_drei_entscheidungen_schreiben_drei_hinweise() -> None:
    sp = MemSpeicher()
    # Kettenregel kette.py `_befunde`: mit BEHEBEN ist `belegt` = 1; bei `pruef_runde` <
    # MAX_PRUEF_RUNDE führt die letzte Entscheidung nach `umsetzung`, darum steht sie hier.
    a, (f1, f2, f3) = _drei_offene(sp, pruef_runde=0)
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.BEHEBEN, "", "anna")
    d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g1", "berta")
    d.befund_entscheiden(LEITUNG, a.id, f3, Wahl.ANNEHMEN, "g2", "carla")
    zeilen = _entschieden(sp, a.id)
    assert [(z.daten["von"], z.daten["wahl"], z.daten["grund"]) for z in zeilen] == [
        ("anna", "beheben", ""),
        ("berta", "gewollt", "g1"),
        ("carla", "annehmen", "g2"),
    ]
    assert [z.daten["fingerabdruck"] for z in zeilen] == [f1, f2, f3]
    assert all(set(z.daten["stand"]) == STAND_FELDER for z in zeilen)
    assert sp.aufgaben[a.id].schritt == "umsetzung"


def test_zwei_entscheidungen_mit_gleichem_grund_ergeben_zwei_hinweise() -> None:
    sp = MemSpeicher()
    a, (f1, f2, _) = _drei_offene(sp)
    d = Dienst(sp, ki_wege=KI_WEGE)
    d.befund_entscheiden(LEITUNG, a.id, f1, Wahl.GEWOLLT, "g", "u")
    d.befund_entscheiden(LEITUNG, a.id, f2, Wahl.GEWOLLT, "g", "u")
    zeilen = _entschieden(sp, a.id)
    assert len(zeilen) == 2
    assert len({z.schluessel for z in zeilen}) == 2
    assert zeilen[0].schluessel.endswith(f":{f1}")
    assert zeilen[1].schluessel.endswith(f":{f2}")
