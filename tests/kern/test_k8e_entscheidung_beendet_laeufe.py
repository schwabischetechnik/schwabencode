# SPDX-License-Identifier: EUPL-1.2
"""K8e (Codex zu K8d, Befunde 1 und 3; A726, A727): Ist die Entscheidung über einen Schritt
gefallen, enden alle übrigen offenen Läufe dieses Schritts (`wartend`, `laeuft`, `ergebnis`) als
`abgebrochen`. 03 Z.28–35 erlaubt `abgebrochen` genau aus diesen Zuständen, Z.50: „Alle
Endzustände sind endgültig.“ Alles über die Dienstmethoden, wie in Codex' Gegenprobe."""

from datetime import UTC, datetime
from typing import Any

import pytest

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
MERGE = "m" * 40
JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
OFFEN = frozenset({LaufZustand.WARTEND, LaufZustand.LAEUFT, LaufZustand.ERGEBNIS})


def _bei(sp: MemSpeicher, schritt: str, **kw: Any) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, **kw))


def _gestartet(d: Dienst, sp: MemSpeicher, aid: int, art: LaufArt, profil: str) -> Lauf:
    d.lauf_starten(LEITUNG, aid, art, "anna", modellprofil=profil)
    return sp.laeufe(aid)[-1]


def _mit_ergebnis(
    d: Dienst, sp: MemSpeicher, aid: int, art: LaufArt, profil: str, ausgabe: dict[str, Any]
) -> Lauf:
    lauf = _gestartet(d, sp, aid, art, profil)
    assert d.lauf_begonnen(aid, lauf.id, JETZT)
    d.lauf_ergebnis(aid, lauf.id, ausgabe)
    return lauf


def _zustand(sp: MemSpeicher, aid: int, lauf: Lauf) -> LaufZustand:
    return next(x.zustand for x in sp.laeufe(aid) if x.id == lauf.id)


def _offen(sp: MemSpeicher, aid: int, schritt: str) -> list[tuple[int, LaufZustand]]:
    return [
        (x.id, x.zustand) for x in sp.laeufe(aid) if x.schritt == schritt and x.zustand in OFFEN
    ]


def _kommentare(sp: MemSpeicher, aid: int, lauf_id: int) -> list[tuple[str, str]]:
    return [
        (z.aktion, z.schluessel)
        for z in sp.outbox_zeilen(aid)
        if z.aktion.startswith("kommentar_") and z.daten.get("lauf") == lauf_id
    ]


# --- Befund 1: annehmen ----------------------------------------------------------------------


@pytest.mark.parametrize("begonnen", [False, True], ids=["wartend", "laeuft"])
def test_annahme_bricht_den_offenen_zweitlauf_ab(begonnen: bool) -> None:
    """(a) Triage-Ergebnis, zweite Triage über `lauf_starten`, das erste Ergebnis annehmen:
    In erkundung steht kein triage-Lauf mehr offen, der zweite ist `abgebrochen`."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"triage"}))
    a = _bei(sp, "triage")
    erst = _mit_ergebnis(d, sp, a.id, LaufArt.KI, "klein", voll("triage"))
    zweit = _gestartet(d, sp, a.id, LaufArt.KI, "klein")
    if begonnen:
        assert d.lauf_begonnen(a.id, zweit.id, JETZT)
    d.annehmen(LEITUNG, a.id, erst.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "erkundung"
    assert _offen(sp, a.id, "triage") == []
    assert _zustand(sp, a.id, zweit) is LaufZustand.ABGEBROCHEN
    assert _kommentare(sp, a.id, zweit.id) == [
        ("kommentar_anlegen", f"kommentar:{zweit.id}:abgebrochen")
    ]


def test_annahme_mit_ki_weg_fuer_erkundung_gelingt() -> None:
    """(a') Dasselbe mit KI-Weg für erkundung: Die Annahme gelingt, und der Folgeschritt legt
    seinen wartenden Lauf an (vorher: „Es läuft schon ein anderer Lauf dieser Aufgabe (triage)“)."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"triage", "erkundung"}))
    a = _bei(sp, "triage")
    erst = _mit_ergebnis(d, sp, a.id, LaufArt.KI, "klein", voll("triage"))
    zweit = _gestartet(d, sp, a.id, LaufArt.KI, "klein")
    d.annehmen(LEITUNG, a.id, erst.id, nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "erkundung"
    assert _zustand(sp, a.id, zweit) is LaufZustand.ABGEBROCHEN
    assert [x.zustand for x in sp.laeufe(a.id) if x.schritt == "erkundung"] == [LaufZustand.WARTEND]


def test_annahme_laesst_einen_fehlgeschlagenen_lauf_stehen() -> None:
    """Endzustände sind endgültig (03 Z.50, A725): Ein fehlgeschlagener Lauf des Schritts bleibt."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset({"triage"}))
    a = _bei(sp, "triage")
    kaputt = _gestartet(d, sp, a.id, LaufArt.KI, "klein")
    assert d.lauf_begonnen(a.id, kaputt.id, JETZT)
    d.lauf_fehlgeschlagen(a.id, kaputt.id, "Zeitgrenze")
    erst = _mit_ergebnis(d, sp, a.id, LaufArt.KI, "klein", voll("triage"))
    d.annehmen(LEITUNG, a.id, erst.id, nutzer="anna")
    assert _zustand(sp, a.id, kaputt) is LaufZustand.FEHLGESCHLAGEN


# --- Befund 3: pr_gemergt, pr_geschlossen ----------------------------------------------------


def _pr_aufgabe(
    d: Dienst, sp: MemSpeicher, dritter_wartend: bool
) -> tuple[int, Lauf, Lauf, Lauf | None]:
    """Aufgabe in pull-request, Prüfung für den Kopf angenommen, zwei PR-Läufe im Ergebnis
    (über `lauf_starten`, `lauf_begonnen`, `lauf_ergebnis`), wahlweise ein dritter wartend."""
    a = _bei(sp, "pull-request", kopf_commit=KOPF)
    sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="pruefungen",
            art=LaufArt.PROGRAMM,
            zustand=LaufZustand.ANGENOMMEN,
            runde=aktuelle_runde(a, "pruefungen"),
            ausgabe=voll("pruefungen", commit=KOPF),
        )
    )
    pr = voll("pull-request", pr_nr=4, kopf_commit=KOPF)
    alt = _mit_ergebnis(d, sp, a.id, LaufArt.PROGRAMM, "", pr)
    jung = _mit_ergebnis(d, sp, a.id, LaufArt.PROGRAMM, "", pr)
    dritter = _gestartet(d, sp, a.id, LaufArt.PROGRAMM, "") if dritter_wartend else None
    return a.id, alt, jung, dritter


@pytest.mark.parametrize("dritter_wartend", [False, True], ids=["zwei", "mit-wartendem"])
def test_pr_gemergt_beendet_alle_pr_laeufe(dritter_wartend: bool) -> None:
    """(b) Zwei PR-Ergebnisse, dann `pr_gemergt`: Keines bleibt offen (03 Z.165, A727)."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset())
    aid, alt, jung, dritter = _pr_aufgabe(d, sp, dritter_wartend)
    d.pr_gemergt(aid, MERGE, 4, kopf=sp.aufgaben[aid].kopf_commit)
    assert sp.aufgaben[aid].schritt == "deploy-integration"
    assert _offen(sp, aid, "pull-request") == []
    assert _zustand(sp, aid, jung) is LaufZustand.ANGENOMMEN
    assert _zustand(sp, aid, alt) is LaufZustand.ABGEBROCHEN
    assert _kommentare(sp, aid, alt.id) == [
        ("kommentar_anlegen", f"kommentar:{alt.id}:ergebnis"),
        ("kommentar_aendern", f"kommentar:{alt.id}:abgebrochen"),
    ]
    if dritter is not None:
        assert _zustand(sp, aid, dritter) is LaufZustand.ABGEBROCHEN


@pytest.mark.parametrize("dritter_wartend", [False, True], ids=["zwei", "mit-wartendem"])
def test_pr_geschlossen_und_fortsetzen_in_beenden_alle_pr_laeufe(dritter_wartend: bool) -> None:
    """(c) Zwei PR-Ergebnisse, dann `pr_geschlossen` und `fortsetzen_in`: Keines bleibt offen."""
    sp = MemSpeicher()
    d = Dienst(sp, ki_wege=frozenset())
    aid, alt, jung, dritter = _pr_aufgabe(d, sp, dritter_wartend)
    d.pr_geschlossen(aid, 4)
    # Codex K8e 6, A731: schon die Schließung (Pause ohne Rückweg) beendet die übrigen PR-Läufe.
    assert sp.aufgaben[aid].schritt == "pull-request"
    assert _offen(sp, aid, "pull-request") == []
    assert _zustand(sp, aid, alt) is LaufZustand.ABGEBROCHEN
    if dritter is not None:
        assert _zustand(sp, aid, dritter) is LaufZustand.ABGEBROCHEN
    d.fortsetzen_in(LEITUNG, aid, "noch einmal umsetzen", "anna")
    assert sp.aufgaben[aid].schritt == "umsetzung"
    assert _offen(sp, aid, "pull-request") == []
    assert _zustand(sp, aid, jung) is LaufZustand.ZURUECKGEWIESEN
    assert _zustand(sp, aid, alt) is LaufZustand.ABGEBROCHEN
    assert _kommentare(sp, aid, alt.id) == [
        ("kommentar_anlegen", f"kommentar:{alt.id}:ergebnis"),
        ("kommentar_aendern", f"kommentar:{alt.id}:abgebrochen"),
    ]
    if dritter is not None:
        assert _zustand(sp, aid, dritter) is LaufZustand.ABGEBROCHEN
