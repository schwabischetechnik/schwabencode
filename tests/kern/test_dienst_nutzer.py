# SPDX-License-Identifier: EUPL-1.2
"""A4q-1a-2 bis A4q-1e: die Nutzerkennung `nutzer` an den menschlichen Befehlen (A172 bis A177).

Je Befehl ein Aufbau, in dem der Befehl mit „anna“ angenommen wird. Geprüft wird dreierlei: die
Kennung steht dort, wo 02 sie verlangt (`angelegt_von`, `ausgeloest_von`, `ausgefuehrt_von`,
`entschieden_von`, `von` im Hinweis), und nicht der Rollenname. Ein leerer Nutzer ("" und "  ")
wird abgelehnt. Bei der Ablehnung bleibt der Speicher unverändert. Dazu eigene Fälle: die
Epic-Aufgabe erbt `angelegt_von` der Mutter, `folgeaufgabe_anlegen` reicht den Nutzer an die
Fehleraufgabe durch, ein vom Programm ausgelöster Lauf trägt keine Kennung."""

import copy
from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, NeueAufgabe, Wirkung
from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.chat import chat_nachricht_beantwortet
from tests.hilfen.commit import lauf_felder
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset(
    {
        "chat:entwurf",
        "chat:nachricht",
        "erkundung",
        "f-sammeln",
        "f-ursache",
        "planentwurf",
        "plankorrektur",
        "triage",
    }
)

LEITUNG = Akteur(Rolle.LEITUNG)
ENTW = Akteur(Rolle.ENTWICKLER)
KOPF = "k" * 40
MERGE = "m" * 40

# Aufbau: (Speicher, Aufruf mit dem Nutzer, Leser der geschriebenen Kennungen). Die Aufgabe des
# Befehls hat immer die Kennung 1; weitere Schlüsselwörter reicht der Aufruf an den Befehl durch
# (A4q-3, `erwartete_version`, test_dienst_erwartete_version.py).
Aufbau = tuple[MemSpeicher, Callable[..., object], Callable[[], list[Any]]]


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _lauf(
    sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, zustand: LaufZustand, **kw: Any
) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=zustand,
            runde=a.durchgang,
            **lauf_felder(schritt, kw),
        )
    )


def _bild(sp: MemSpeicher) -> dict[str, Any]:
    return copy.deepcopy(dict(vars(sp)))


def _hinweis_von(sp: MemSpeicher, aufgabe_id: int) -> list[Any]:
    return [e.daten["von"] for e in sp.outbox[aufgabe_id] if "hinweis" in e.daten]


def _neue_laeufe(sp: MemSpeicher, aufgabe_id: int, vorher: int, *felder: str) -> list[Any]:
    return [getattr(x, f) for x in sp.laeufe(aufgabe_id)[vorher:] for f in felder]


# --- Aufbauten je Befehl --------------------------------------------------------------------


def _fehler_melden() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    return (
        sp,
        lambda n: d.fehler_melden(LEITUNG, n, "Fehler", ""),
        lambda: [x.angelegt_von for x in sp.aufgaben.values()],
    )


def _folgeaufgabe_anlegen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "deploy-integration", kopf_commit=KOPF)
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.FEHLGESCHLAGEN)
    return (
        sp,
        lambda n, **kw: d.folgeaufgabe_anlegen(LEITUNG, a.id, n, **kw),
        lambda: (
            [x.angelegt_von for x in sp.aufgaben.values() if x.id != a.id] + _hinweis_von(sp, a.id)
        ),
    )


def _lauf_starten() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage")
    return (
        sp,
        lambda n, **kw: d.lauf_starten(ENTW, a.id, LaufArt.KI, n, modellprofil="schreiber", **kw),
        lambda: _neue_laeufe(sp, a.id, 0, "ausgeloest_von"),
    )


def _neu_starten() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage")
    _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.WARTEND)
    return (
        sp,
        lambda n, **kw: d.neu_starten(ENTW, a.id, n, modellprofil="schreiber", **kw),
        lambda: _neue_laeufe(sp, a.id, 1, "ausgeloest_von"),
    )


def _ueberspringen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "erkundung")
    return (
        sp,
        lambda n, **kw: d.ueberspringen(LEITUNG, a.id, "bekannt", n, **kw),
        lambda: [
            v
            for x in sp.laeufe(a.id)
            if x.art is LaufArt.UEBERSPRUNGEN
            for v in (x.ausgeloest_von, x.entschieden_von)
        ],
    )


def _handergebnis() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a)
    return (
        sp,
        lambda n, **kw: d.handergebnis(ENTW, a.id, voll("chat"), n, **kw),
        lambda: [
            v
            for x in sp.laeufe(a.id)
            if x.art is LaufArt.MENSCH
            for v in (x.ausgeloest_von, x.ausgefuehrt_von, x.entschieden_von)
        ],
    )


def _annehmen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage")
    erg = _lauf(sp, a, "triage", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    return (
        sp,
        lambda n, **kw: d.annehmen(ENTW, a.id, erg.id, n, **kw),
        lambda: [x.entschieden_von for x in sp.laeufe(a.id) if x.id == erg.id],
    )


def _zurueckweisen_lauf() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "f-ursache", kette=Kette.FEHLER)
    erg = _lauf(sp, a, "f-ursache", LaufArt.KI, LaufZustand.ERGEBNIS, ausgabe=voll("f-ursache"))
    return (
        sp,
        lambda n, **kw: d.zurueckweisen(ENTW, a.id, "falsch", n, lauf_id=erg.id, **kw),
        lambda: [x.entschieden_von for x in sp.laeufe(a.id) if x.id == erg.id],
    )


def _zurueckweisen_ohne_lauf() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "plan-freigabe", plan_entwurf={"schritte": [1]}, plan_runde=1)
    return (
        sp,
        lambda n, **kw: d.zurueckweisen(LEITUNG, a.id, "zu grob", n, **kw),
        lambda: [
            v
            for x in sp.laeufe(a.id)
            if x.zustand is LaufZustand.ZURUECKGEWIESEN
            for v in (x.ausgeloest_von, x.ausgefuehrt_von, x.entschieden_von)
        ],
    )


def _pausieren() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage")
    return sp, lambda n, **kw: d.pausieren(LEITUNG, a.id, n, **kw), lambda: _hinweis_von(sp, a.id)


def _fortsetzen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage", zustand=AufgabeZustand.PAUSIERT, pause_grund="nutzer")
    return sp, lambda n, **kw: d.fortsetzen(LEITUNG, a.id, n, **kw), lambda: _hinweis_von(sp, a.id)


def _abbrechen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "triage")
    return (
        sp,
        lambda n, **kw: d.abbrechen(LEITUNG, a.id, "weg", n, **kw),
        lambda: _hinweis_von(sp, a.id),
    )


def _fortsetzen_in() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "audit", kopf_commit=KOPF, pr_nr=7)
    d.pr_gemergt(
        a.id, MERGE, 7, kopf=sp.aufgaben[a.id].kopf_commit
    )  # Merge ohne abgeschlossene Prüfung
    vorher = len(_hinweis_von(sp, a.id))
    return (
        sp,
        lambda n, **kw: d.fortsetzen_in(LEITUNG, a.id, "gewollt", n, **kw),
        lambda: _hinweis_von(sp, a.id)[vorher:],
    )


def _rundengrenze(wahl: str) -> Callable[[], Aufbau]:
    def aufbau() -> Aufbau:
        sp = MemSpeicher()
        d = Dienst(sp, ki_wege=KI_WEGE)
        a = _bei(sp, "pruefungen", pruef_runde=3, kopf_commit=KOPF)
        _lauf(
            sp,
            a,
            "pruefungen",
            LaufArt.PROGRAMM,
            LaufZustand.ZURUECKGEWIESEN,
            commit=KOPF,
            ausgabe=voll("pruefungen", commit=KOPF),
        )
        return (
            sp,
            lambda n, **kw: d.rundengrenze_entscheiden(LEITUNG, a.id, wahl, n, **kw),
            lambda: _hinweis_von(sp, a.id),
        )

    return aufbau


def _deploy_ausloesen() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = _bei(sp, "deploy-integration", kopf_commit=KOPF, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=KOPF)
    _lauf(sp, a, "pull-request", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    return (
        sp,
        lambda n, **kw: d.deploy_ausloesen(LEITUNG, a.id, n, **kw),
        lambda: _neue_laeufe(sp, a.id, 2, "ausgeloest_von"),
    )


def _chat_entwurf() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    chat_nachricht_beantwortet(d, sp, a)
    vorher = len(sp.laeufe(a.id))
    return (
        sp,
        lambda n, **kw: d.chat_entwurf(ENTW, a.id, n, **kw),
        lambda: _neue_laeufe(sp, a.id, vorher, "ausgeloest_von"),
    )


def _chat_nachricht() -> Aufbau:
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    a = d.aufgabe_anlegen(ENTW, "anna")
    vorher = len(sp.laeufe(a.id))
    return (
        sp,
        lambda n, **kw: d.chat_nachricht(ENTW, a.id, "Text", n, **kw),
        lambda: _neue_laeufe(sp, a.id, vorher, "ausgeloest_von"),
    )


BEFEHLE: dict[str, Callable[[], Aufbau]] = {
    "fehler_melden": _fehler_melden,
    "folgeaufgabe_anlegen": _folgeaufgabe_anlegen,
    "lauf_starten": _lauf_starten,
    "neu_starten": _neu_starten,
    "ueberspringen": _ueberspringen,
    "handergebnis": _handergebnis,
    "annehmen": _annehmen,
    "zurueckweisen-lauf": _zurueckweisen_lauf,
    "zurueckweisen-ohne-lauf": _zurueckweisen_ohne_lauf,
    "pausieren": _pausieren,
    "fortsetzen": _fortsetzen,
    "abbrechen": _abbrechen,
    "fortsetzen_in": _fortsetzen_in,
    "rundengrenze-hand": _rundengrenze("hand"),
    "rundengrenze-abbrechen": _rundengrenze("abbrechen"),
    "deploy_ausloesen": _deploy_ausloesen,
    "chat_entwurf": _chat_entwurf,
    "chat_nachricht": _chat_nachricht,
}


@pytest.mark.parametrize("name", sorted(BEFEHLE))
def test_die_kennung_des_nutzers_wird_geschrieben(name: str) -> None:
    sp, aufruf, gelesen = BEFEHLE[name]()
    assert "anna" not in gelesen()
    aufruf("anna")
    werte = gelesen()
    assert werte  # Positivkontrolle: der Befehl hat geschrieben
    assert set(werte) == {"anna"}, werte  # nicht der Rollenname, nicht leer


@pytest.mark.parametrize("nutzer", ["", "  "])
@pytest.mark.parametrize("name", sorted(BEFEHLE))
def test_leerer_nutzer_wird_abgelehnt_und_nichts_geschrieben(name: str, nutzer: str) -> None:
    sp, aufruf, _ = BEFEHLE[name]()
    vorher = _bild(sp)
    with pytest.raises(Abgelehnt, match="Nutzer fehlt"):
        aufruf(nutzer)
    assert _bild(sp) == vorher


# --- Eigene Fälle ---------------------------------------------------------------------------


def test_epic_aufgabe_erbt_angelegt_von_der_mutter() -> None:
    """A173: ein Programmereignis hat keinen Nutzer, die Epic-Aufgabe erbt die Kennung der Mutter.
    Die Mutter trägt „anna“, nicht die Vorgabe leer, sonst trennt der Fall nicht."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=KI_WEGE)
    mutter = _bei(sp, "chat", angelegt_von="anna")
    d._anwenden(mutter.id, Wirkung(neue_aufgaben=(NeueAufgabe("Titel", "Text", mutter.id),)))
    (kind,) = [x for x in sp.aufgaben.values() if x.id != mutter.id]
    assert (kind.titel, kind.angelegt_von) == ("Titel", "anna")


def test_folgeaufgabe_reicht_den_nutzer_an_die_fehleraufgabe() -> None:
    sp, aufruf, _ = _folgeaufgabe_anlegen()
    neu = aufruf("anna")
    assert isinstance(neu, Aufgabe)
    assert (neu.kette, neu.angelegt_von) == (Kette.FEHLER, "anna")
    assert sp.aufgaben[neu.id].angelegt_von == "anna"


def test_vom_programm_ausgeloester_lauf_traegt_keine_kennung() -> None:
    """Kernplan A4q-1b (E3b, Befund 8): leer heißt `None`, nicht „“."""
    sp = MemSpeicher()
    a = Dienst(sp, ki_wege=KI_WEGE).aufgabe_aus_issue(LEITUNG, 7, "anna", "Titel", "")
    triage = [x for x in sp.laeufe(a.id) if x.schritt == "triage"]
    assert triage
    assert {(x.ausgeloest_von, x.ausgefuehrt_von, x.entschieden_von) for x in triage} == {
        (None, None, None)
    }


def test_vorgabe_von_ausgefuehrt_von_ist_leer() -> None:
    lauf = Lauf(id=0, aufgabe_id=1, schritt="triage", art=LaufArt.KI, zustand=LaufZustand.WARTEND)
    assert lauf.ausgefuehrt_von is None
