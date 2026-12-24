# SPDX-License-Identifier: EUPL-1.2
"""K8f (A730–A732), Eigenschaft über zufällige Ereignisfolgen des Treibers aus
`test_kette_eigenschaften`. Nach jedem gelungenen Ereignis gilt:

S1: Hat das Ereignis den Schritt verlassen (anderer Schritt, Abschluss, Abbruch oder eine Pause
    ohne Rückweg in den Schritt, A731), steht kein Lauf des alten Schritts mehr in `wartend`,
    `laeuft` oder `ergebnis` (03 Z.28–35, Z.50).
S2: Die benannten Ausnahmen gelten nur, solange der Schritt weiterläuft, und sind an diesen
    Übergang gebunden, nicht bloß an einen Zustand (Lehre aus A725): Verlässt ein Ereignis den
    Schritt nicht (auch gewöhnliche Pause und `fortsetzen`), geht kein Lauf des Schritts von
    `ergebnis` nach `abgebrochen` (so bleibt der PR-Lauf nach 03 Z.165), und bleibt die Aufgabe
    aktiv, endet an audit/diff-review höchstens eine Unterlauf-Kennung (A144).

Gegenproben an festen Folgen: Ohne den Abbruch beim Verlassen (Mutant `_schritt_verlassen`
immer falsch) ist S1 rot, mit Abbruch bei jeder Wirkung (immer wahr) ist S2 rot."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from schwabencode_kern import dienst
from schwabencode_kern.kette import OFFEN_LAUF, Aufgabe
from schwabencode_kern.zustand import (
    AufgabeZustand,
    Klasse,
    LaufZustand,
    PauseGrund,
    Rolle,
    grundkennung,
)
from tests.hilfen.speicher import MemSpeicher
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_ereignisgrenze import KI_WEGE, _audit_mit_wartender_db
from tests.kern.test_kette_eigenschaften import FOLGEN, Treiber, _lauf

_NUR_FORTSETZEN_IN = (PauseGrund.PR_GESCHLOSSEN, PauseGrund.MERGE_OHNE_PRUEFUNG)
_ENDE = (AufgabeZustand.ABGESCHLOSSEN, AufgabeZustand.ABGEBROCHEN)
Folge = list[tuple[int, Rolle | None, dict[str, Any], bool, int]]


def _verlassen(alt: Aufgabe, neu: Aufgabe) -> bool:
    if neu.schritt != alt.schritt:
        return True
    if neu.zustand is alt.zustand:
        return False
    return neu.zustand in _ENDE or (
        neu.zustand is AufgabeZustand.PAUSIERT and neu.pause_grund in _NUR_FORTSETZEN_IN
    )


def _pruefe(t: Treiber) -> None:
    for vorher, nachher in t.ereignisse:
        for aid, alt in vorher[0].items():
            neu = nachher[0].get(aid)
            if neu is None:
                continue
            davor = {x.id: x for x in vorher[1].get(aid, ())}
            laeufe = nachher[1].get(aid, ())
            if _verlassen(alt, neu):
                offen = [
                    (x.schritt, x.zustand.value)
                    for x in laeufe
                    if grundkennung(x.schritt) == alt.schritt and x.zustand in OFFEN_LAUF
                ]
                assert offen == [], ("S1", alt.schritt, neu.schritt, neu.zustand.value, offen)
                # K8g (Codex K8f 4): „alle und nur diese“. Von den offenen Läufen des alten
                # Schritts endet höchstens einer anders als `abgebrochen` (der entschiedene), und
                # kein Lauf eines anderen Schritts wird abgebrochen, außer am Ende der Aufgabe.
                anders = [
                    (x.schritt, x.zustand.value)
                    for x in laeufe
                    if x.id in davor
                    and grundkennung(x.schritt) == alt.schritt
                    and davor[x.id].zustand in OFFEN_LAUF
                    and x.zustand is not LaufZustand.ABGEBROCHEN
                ]
                assert len(anders) <= 1, ("S1-endzustand", alt.schritt, anders)
                if neu.zustand not in _ENDE:
                    fremd = [
                        (x.schritt, x.zustand.value)
                        for x in laeufe
                        if x.id in davor
                        and grundkennung(x.schritt) != alt.schritt
                        and x.zustand is not davor[x.id].zustand
                    ]
                    assert fremd == [], ("S1-fremd", alt.schritt, fremd)
                continue
            beendet = [
                x
                for x in laeufe
                if x.zustand is LaufZustand.ABGEBROCHEN
                and x.id in davor
                and davor[x.id].zustand is not LaufZustand.ABGEBROCHEN
            ]
            # K8h (A1000): Ein Lauf mit Ergebnis ist auch einer, der erst im selben Ereignis ins
            # `ergebnis` kam (nachher mit `ausgabe`, die nur der Wechsel aus `wartend`/`laeuft`
            # setzt). Sonst übersieht S2 einen Abbruch durch eine Wirkung desselben Ereignisses,
            # etwa `pr_nr` in `lauf_ergebnis`.
            assert not [
                (x.schritt, x.runde, davor[x.id].zustand.value)
                for x in beendet
                if grundkennung(x.schritt) == alt.schritt
                and (davor[x.id].zustand is LaufZustand.ERGEBNIS or x.ausgabe)
            ], ("S2-ergebnis", alt.schritt, alt.zustand.value, neu.zustand.value)
            if not (alt.zustand is neu.zustand is AufgabeZustand.AKTIV):
                continue
            if alt.schritt in ("audit", "diff-review"):
                assert len({x.schritt for x in beendet}) <= 1, ("S2-A144", beendet)
                # K8g (Codex K8f 5): abgebrochen wird genau der Arm, der im selben Ereignis neu
                # angelegt wird (übersprungen oder, bei `neu_starten`, als neuer Lauf).
                ersetzt = {x.schritt for x in laeufe if x.id not in davor}
                assert {x.schritt for x in beendet} <= ersetzt, (
                    "S2-A144-arm",
                    [x.schritt for x in beendet],
                    sorted(ersetzt),
                )


# Fest, gemessen: Der Vorlauf endet mit einem wartenden PR-Lauf. Index 20 lässt ihn beginnen
# (`lauf_begonnen`), dann ein Ergebnis melden (`lauf_ergebnis`), Index 2 startet einen zweiten
# (`lauf_starten`), Index 17 meldet die Schließung (`pr_geschlossen`): Pause ohne Rückweg (A731),
# der zweite PR-Lauf muss sofort enden.
_PR_ZWEITLAUF: Folge = [
    (0, Rolle.LEITUNG, {}, False, 20),
    (0, Rolle.LEITUNG, {}, False, 20),
    (0, Rolle.LEITUNG, {}, False, 2),
    (0, None, {}, False, 17),
]


@settings(max_examples=60, deadline=None)
@given(
    folge=FOLGEN,
    klasse=st.sampled_from(list(Klasse)),
    ziel=st.sampled_from(["umsetzung", "pull-request", "chat"]),
)
@example(folge=_PR_ZWEITLAUF, klasse=Klasse.NORMAL, ziel="pull-request")
def test_verlassen_beendet_die_offenen_laeufe_des_schritts(
    folge: Folge, klasse: Klasse, ziel: str
) -> None:
    _lauf(_pruefe, folge, klasse, (), ziel)


def test_feste_folge_verlaesst_den_schritt_mit_zweitem_lauf() -> None:
    """Die feste Folge erreicht wirklich den Fall: zwei PR-Läufe, danach die Pause nach der
    Schließung, der erste `zurueckgewiesen`, der zweite `abgebrochen`."""
    t = Treiber(Klasse.NORMAL, (), True)
    t.vorlauf("pull-request", _pruefe)
    for schritt in _PR_ZWEITLAUF:
        t.schritt(*schritt)
        _pruefe(t)
    a = t.sp.aufgaben[t.a.id]
    pr = [x.zustand for x in t.laeufe() if x.schritt == "pull-request"]
    assert (a.schritt, a.zustand, a.pause_grund) == (
        "pull-request",
        AufgabeZustand.PAUSIERT,
        PauseGrund.PR_GESCHLOSSEN,
    )
    assert pr == [LaufZustand.ZURUECKGEWIESEN, LaufZustand.ABGEBROCHEN]


def test_mutant_ohne_abbruch_beim_verlassen_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dienst, "_schritt_verlassen", lambda alt, neu: False)
    with pytest.raises(AssertionError, match="S1"):
        _lauf(_pruefe, _PR_ZWEITLAUF, Klasse.NORMAL, (), "pull-request")


# Fest: PR-Lauf beginnt und meldet sein Ergebnis (Index 20, zweimal), dann `pausieren` (Index 7)
# und `fortsetzen` (Index 8). Der PR-Lauf im `ergebnis` bleibt (03 Z.165, A731).
_PR_PAUSE: Folge = [
    (0, Rolle.LEITUNG, {}, False, 20),
    (0, Rolle.LEITUNG, {}, False, 20),
    (0, Rolle.LEITUNG, {}, False, 7),
    (0, Rolle.LEITUNG, {}, False, 8),
]


def test_pause_und_fortsetzen_lassen_den_pr_lauf_im_ergebnis() -> None:
    t = Treiber(Klasse.NORMAL, (), True)
    t.vorlauf("pull-request", _pruefe)
    for schritt in _PR_PAUSE:
        t.schritt(*schritt)
        _pruefe(t)
    a = t.sp.aufgaben[t.a.id]
    pr = [x.zustand for x in t.laeufe() if x.schritt == "pull-request"]
    assert (a.schritt, a.zustand) == ("pull-request", AufgabeZustand.AKTIV)
    assert pr == [LaufZustand.ERGEBNIS]


def test_mutant_mit_abbruch_bei_jeder_wirkung_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seit A1000 greift der Mutant schon bei `_anwenden(pr_nr)` in `lauf_ergebnis`: Der PR-Lauf
    geht im selben Ereignis von `laeuft` über `ergebnis` nach `abgebrochen`. S2 erkennt ihn an
    seiner `ausgabe`, ohne Fix bei der späteren Pause."""
    monkeypatch.setattr(dienst, "_schritt_verlassen", lambda alt, neu: True)
    with pytest.raises(AssertionError, match="S2"):
        _lauf(_pruefe, _PR_PAUSE, Klasse.NORMAL, (), "pull-request")


# --- K8g: Gegenproben der geschärften Aussagen (Codex K8f 4, 5) ------------------------------


def test_mutant_falscher_endzustand_beim_verlassen_ist_rot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S1 ohne die Schärfung prüfte nur `offen == []`: Ein Abbruch, der die übrigen Läufe
    `zurueckgewiesen` statt `abgebrochen` setzt, bestand ihn."""
    original = dienst.Dienst._lauf_aendern

    def falsch(self: dienst.Dienst, lauf: Any) -> None:
        if lauf.zustand is LaufZustand.ABGEBROCHEN:
            lauf = replace(lauf, zustand=LaufZustand.ZURUECKGEWIESEN, grund="Mutant")
        original(self, lauf)

    monkeypatch.setattr(dienst.Dienst, "_lauf_aendern", falsch)
    with pytest.raises(AssertionError, match="S1-endzustand"):
        _lauf(_pruefe, _PR_ZWEITLAUF, Klasse.NORMAL, (), "pull-request")


def _ereignis(sp: MemSpeicher, aid: int) -> tuple[dict[int, Aufgabe], dict[int, tuple[Any, ...]]]:
    return {aid: sp.aufgaben[aid]}, {aid: tuple(sp.laeufe(aid))}


def _ueberspringen_pruefen(sp: MemSpeicher, d: dienst.Dienst, aid: int) -> None:
    vorher = _ereignis(sp, aid)
    d.ueberspringen(dienst.Akteur(Rolle.LEITUNG), aid, "nicht nötig", "anna", kennung="audit:db")
    _pruefe(SimpleNamespace(ereignisse=[(vorher, _ereignis(sp, aid))]))  # type: ignore[arg-type]


def _audit_laeuft_db_und_slop() -> tuple[MemSpeicher, dienst.Dienst, int]:
    sp = MemSpeicher()
    d = dienst.Dienst(sp, ki_wege=KI_WEGE)
    a = _audit_mit_wartender_db(d, sp, slop_laeuft=True)
    assert d.lauf_begonnen(a.id, sp.laeufe(a.id)[-1].id, BEGINN)
    return sp, d, a.id


def test_ueberspringen_einer_ebene_bricht_genau_ihren_arm_ab() -> None:
    sp, d, aid = _audit_laeuft_db_und_slop()
    _ueberspringen_pruefen(sp, d, aid)
    assert [x.zustand for x in sp.laeufe(aid) if x.schritt == "audit:slop"] == [LaufZustand.LAEUFT]


def test_mutant_falscher_arm_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """S2-A144 ohne die Schärfung prüfte nur „höchstens eine Kennung“: Bricht das Überspringen
    von `audit:db` stattdessen `audit:slop` ab, bestand es."""
    original = dienst.Dienst._abbrechen_laeufe

    def falscher_arm(
        self: dienst.Dienst, aufgabe_id: int, kennung: Any = None, *a: Any, **k: Any
    ) -> None:
        if kennung == "audit:db":
            kennung = "audit:slop"
        original(self, aufgabe_id, kennung, *a, **k)

    monkeypatch.setattr(dienst.Dienst, "_abbrechen_laeufe", falscher_arm)
    sp, d, aid = _audit_laeuft_db_und_slop()
    with pytest.raises(AssertionError, match="S2-A144-arm"):
        _ueberspringen_pruefen(sp, d, aid)
