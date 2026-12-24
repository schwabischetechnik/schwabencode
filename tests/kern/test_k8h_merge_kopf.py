# SPDX-License-Identifier: EUPL-1.2
"""K8h Punkt 0 (A1002, Codex K8h 1): Ein Merge im Schritt pull-request ist nur regulär, wenn der
gemergte Kopf gleich `kopf_commit` ist. Weicht er ab oder ist er nicht lesbar, gilt 03 Z.167:
`merge_commit`, Pause MERGE_OHNE_PRUEFUNG, P+ benachrichtigt. Die Leitung setzt in
deploy-integration fort oder bricht ab."""

import copy
from collections.abc import Callable
from dataclasses import replace

import pytest

from schwabencode_kern import dienst, schema
from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.forgejo import EreignisReaktion, GelesenerPR
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, PauseGrund, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher
from tests.kern.test_forgejo_abgleich_tabelle import AUFGABE, _reaktionen

LEITUNG = Akteur(Rolle.LEITUNG)
KOPF = "k" * 40
FREMD = "b" * 40
MERGE = "m" * 40


def _aufbau(
    kopf_commit: str = KOPF, zustand: LaufZustand = LaufZustand.ERGEBNIS
) -> tuple[MemSpeicher, Dienst, Aufgabe, Lauf]:
    """pull-request, Durchgang 1, der PR-Lauf hat sein Ergebnis (PR 7 für `kopf_commit`)."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="pull-request", durchgang=1, issue_nr=5, kopf_commit=kopf_commit, pr_nr=7
        )
    )
    lauf = sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pull-request",
            LaufArt.PROGRAMM,
            zustand,
            runde=1,
            ausgabe=voll("pull-request", pr_nr=7) if zustand is LaufZustand.ERGEBNIS else {},
        )
    )
    return sp, Dienst(sp), a, lauf


def _zustand(sp: MemSpeicher, lauf_id: int, aid: int) -> LaufZustand:
    return next(x.zustand for x in sp.laeufe(aid) if x.id == lauf_id)


def _pruefe_pause(
    kopf: str, kopf_commit: str = KOPF, zustand: LaufZustand = LaufZustand.ERGEBNIS
) -> None:
    sp, d, a, lauf = _aufbau(kopf_commit, zustand)
    d.pr_gemergt(a.id, MERGE, 7, kopf=kopf)
    nach = sp.aufgaben[a.id]
    assert (nach.zustand, nach.pause_grund, nach.schritt, nach.merge_commit) == (
        AufgabeZustand.PAUSIERT,
        PauseGrund.MERGE_OHNE_PRUEFUNG,
        "pull-request",
        MERGE,
    )
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ABGEBROCHEN
    meldungen = [(m.art, m.rolle, m.text) for aid, m in sp.meldungen if aid == a.id]
    assert meldungen == [("entscheidung_offen", Rolle.LEITUNG, "Merge ohne abgeschlossene Prüfung")]
    # Die Leitung entscheidet: fortsetzen in deploy-integration (03 Z.167).
    d.fortsetzen_in(LEITUNG, a.id, "von Hand geprüft", "leitung")
    weiter = sp.aufgaben[a.id]
    assert (weiter.zustand, weiter.schritt) == (AufgabeZustand.AKTIV, "deploy-integration")


def test_a_gemergt_mit_anderem_kopf_pausiert() -> None:
    _pruefe_pause(FREMD)


def test_b_gemergt_mit_gleichem_kopf_ist_regulaer() -> None:
    sp, d, a, lauf = _aufbau()
    d.pr_gemergt(a.id, MERGE, 7, kopf=KOPF)
    nach = sp.aufgaben[a.id]
    assert (nach.zustand, nach.schritt, nach.merge_commit) == (
        AufgabeZustand.AKTIV,
        "deploy-integration",
        MERGE,
    )
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ANGENOMMEN
    assert [m for aid, m in sp.meldungen if aid == a.id and m.art == "entscheidung_offen"] == []


def test_c_kopf_nicht_lesbar_pausiert() -> None:
    _pruefe_pause("")


def test_c2_beide_leer_ist_nicht_gleich() -> None:
    """Plan-Review P0: Ein leerer Kopf ist nicht lesbar, auch wenn `kopf_commit` leer ist."""
    _pruefe_pause("", kopf_commit="")


def test_d_pr_lauf_wartet_noch_und_fremder_kopf_pausiert() -> None:
    """VERMERK an A736: Die vorläufige Ablehnung gilt nur dem regulären Merge. Ein Merge mit
    fremdem Kopf pausiert, auch wenn der PR-Lauf des Durchgangs noch kein Ergebnis hat."""
    _pruefe_pause(FREMD, zustand=LaufZustand.WARTEND)


def test_d_pr_lauf_wartet_noch_und_gleicher_kopf_wird_abgelehnt() -> None:
    """A736 bleibt für den regulären Merge: abgelehnt, nichts ändert sich."""
    sp, d, a, lauf = _aufbau(zustand=LaufZustand.WARTEND)
    with pytest.raises(dienst.Abgelehnt, match="Kein Pull-Request-Lauf im Ergebnis"):
        d.pr_gemergt(a.id, MERGE, 7, kopf=KOPF)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.WARTEND


# Unter dem Mutanten nimmt der Dienst an (Prüfung scheitert) oder lehnt nach A736 ab, weil der
# PR-Lauf noch wartet (der Dienst wirft `Abgelehnt`). Beides heißt: Die Probe erkennt den Mutanten.
_PAUSE_PROBEN: list[tuple[Callable[[], None], type[Exception]]] = [
    (test_a_gemergt_mit_anderem_kopf_pausiert, AssertionError),
    (test_c_kopf_nicht_lesbar_pausiert, AssertionError),
    (test_c2_beide_leer_ist_nicht_gleich, AssertionError),
    (test_d_pr_lauf_wartet_noch_und_fremder_kopf_pausiert, dienst.Abgelehnt),
]


@pytest.mark.parametrize(("probe", "fehler"), _PAUSE_PROBEN)
def test_mutant_ohne_kopfvergleich_ist_rot(
    monkeypatch: pytest.MonkeyPatch, probe: Callable[[], None], fehler: type[Exception]
) -> None:
    monkeypatch.setattr(dienst, "_merge_regulaer", lambda a, kopf, *_: a.schritt == "pull-request")
    with pytest.raises(fehler):
        probe()


def test_mutant_ohne_lesbarkeitspruefung_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan-Review P0: Ohne `bool(kopf)` gälten leerer Kopf und leerer `kopf_commit` als gleich."""
    monkeypatch.setattr(
        dienst,
        "_merge_regulaer",
        lambda a, kopf, *_: a.schritt == "pull-request" and kopf == a.kopf_commit,
    )
    with pytest.raises(AssertionError):
        test_c2_beide_leer_ist_nicht_gleich()


# --- Abgleich: der Kopf geht mit, ein nicht lesbarer Kopf ist keine Änderung ----------------


def test_abgleich_gibt_den_gemergten_kopf_mit() -> None:
    a = replace(AUFGABE, pr_nr=5, schritt="pull-request", kopf_commit="k1")
    pr = GelesenerPR(nr=5, aufgabe_id=1, offen=False, gemergt=True, merge_commit="abc", kopf="k2")
    assert _reaktionen(aufgaben=(a,), prs=(pr,)) == [
        EreignisReaktion(1, "pr_gemergt", {"merge_commit_sha": "abc", "kopf": "k2", "pr_nr": 5})
    ]


def test_abgleich_nicht_lesbarer_kopf_eines_offenen_pr_ist_keine_aenderung() -> None:
    a = replace(AUFGABE, pr_nr=5, schritt="pull-request", kopf_commit="k1")
    pr = GelesenerPR(nr=5, aufgabe_id=1, offen=True, gemergt=False, merge_commit="", kopf="")
    assert _reaktionen(aufgaben=(a,), prs=(pr,)) == []


# --- 0b-A: Der Merge ist an die beobachtete PR-Nummer gebunden (A1003, Codex K8h 2) -----------


def _aufbau_nr(
    aufgabe_nr: int | None, lauf_nr: int, zustand: LaufZustand = LaufZustand.ERGEBNIS
) -> tuple[MemSpeicher, Dienst, Aufgabe, Lauf]:
    """Wie `_aufbau`, aber mit eigener Nummer an der Aufgabe und im Ergebnis des PR-Laufs."""
    sp, d, a, lauf = _aufbau(zustand=zustand)
    a = replace(a, pr_nr=aufgabe_nr)
    sp.aufgaben[a.id] = a
    if zustand is LaufZustand.ERGEBNIS:
        lauf = replace(lauf, ausgabe=voll("pull-request", pr_nr=lauf_nr))
        sp.lauf_aendern(lauf)
    return sp, d, a, lauf


def _pruefe_ablehnung_nr(
    aufgabe_nr: int | None,
    lauf_nr: int,
    beobachtet: int | None,
    zustand: LaufZustand = LaufZustand.ERGEBNIS,
    text: str = "anderen Pull-Request",
) -> None:
    """A1007 (Leitstand 15.12., Option A): Ein Merge mit fremder oder fehlender Nummer wird
    abgelehnt und ändert nichts. Bis c31bcb8 pausierte er (A1003, A1005)."""
    sp, d, a, lauf = _aufbau_nr(aufgabe_nr, lauf_nr, zustand)
    with pytest.raises(dienst.Abgelehnt, match=text):
        d.pr_gemergt(a.id, MERGE, beobachtet, kopf=KOPF)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf.id, a.id) is zustand
    assert [m for aid, m in sp.meldungen if aid == a.id] == []


def test_e1_merge_von_pr_7_nimmt_pr_8_nicht_an() -> None:
    """Codex K8h 2: Merge 7 beobachtet, die Aufgabe beobachtet PR 8."""
    _pruefe_ablehnung_nr(aufgabe_nr=8, lauf_nr=8, beobachtet=7)


def test_e2_ohne_nummer_an_der_aufgabe_wird_abgelehnt() -> None:
    """VERMERK A88 (3), A1007: Ohne `Aufgabe.pr_nr` passt keine Nummer, auch nicht die des Laufs."""
    _pruefe_ablehnung_nr(aufgabe_nr=None, lauf_nr=7, beobachtet=7)


def test_e3_fremde_nummer_bei_wartendem_pr_lauf_wird_abgelehnt() -> None:
    """A1007: Die Nummer wird vor der Laufwahl gebunden, auch bei wartendem PR-Lauf."""
    _pruefe_ablehnung_nr(aufgabe_nr=8, lauf_nr=8, beobachtet=7, zustand=LaufZustand.WARTEND)


def test_e4_gleiche_nummer_ist_regulaer() -> None:
    sp, d, a, lauf = _aufbau_nr(7, 7)
    d.pr_gemergt(a.id, MERGE, 7, kopf=KOPF)
    nach = sp.aufgaben[a.id]
    assert (nach.zustand, nach.schritt, nach.merge_commit, nach.pr_nr) == (
        AufgabeZustand.AKTIV,
        "deploy-integration",
        MERGE,
        7,
    )
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ANGENOMMEN


# M1 und M2 aus 0b-A entfallen mit A1007: Die Bindung hat nur noch EINE Stelle
# (`_nummer_gebunden` in `pr_gemergt`, Mutant M6), `_nummer_passt_zum_lauf` gibt es nicht mehr.


# --- 0b-A: Die PR-Nummer ist ≥ 1 (A1004, Codex K8h 10) ---------------------------------------


@pytest.mark.parametrize("nr", [0, -1])
def test_e7_lauf_ergebnis_mit_ungueltiger_nummer_wird_abgelehnt(nr: int) -> None:
    sp, d, a, _ = _aufbau(zustand=LaufZustand.WARTEND)
    a = replace(a, pr_nr=None)
    sp.aufgaben[a.id] = a
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )
    with pytest.raises(dienst.Abgelehnt):
        # Plan-Review C2: `voll` prüft gegen die Schemadatei, die Nummer kommt deshalb danach.
        d.lauf_ergebnis(a.id, lauf.id, {**voll("pull-request", kopf_commit=KOPF), "pr_nr": nr})
    assert sp.aufgaben[a.id].pr_nr is None


def test_e8_merge_mit_nummer_null_wird_abgelehnt() -> None:
    sp, d, a, lauf = _aufbau()
    a = replace(a, pr_nr=None)
    sp.aufgaben[a.id] = a
    ohne = {k: v for k, v in voll("pull-request").items() if k != "pr_nr"}
    sp.lauf_aendern(replace(lauf, ausgabe=ohne))
    with pytest.raises(dienst.Abgelehnt):
        d.pr_gemergt(a.id, MERGE, 0, kopf=KOPF)
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ERGEBNIS


def _probe_schema_null() -> None:
    """Probe zu M4: Das mitgelieferte Schema von `pull-request` selbst lehnt `pr_nr = 0` ab."""
    ausgabe = {**voll("pull-request", kopf_commit=KOPF), "pr_nr": 0}
    assert schema.validieren(dienst._mitgelieferte_schemata()["pull-request"], ausgabe) != []


def test_mutant_schema_ohne_minimum_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """M4: Ohne `minimum` nimmt das Schema die Nummer 0 an. Direkt am Schema geprüft, denn seit
    V-15 (H4) lehnt `lauf_ergebnis` die 0 zusätzlich über `pr_nr_aus` ab (diese zweite Schicht
    belegt `test_k8h_v15.py::test_h4_lehnt_null_auch_ohne_minimum_im_schema_ab`)."""
    _probe_schema_null()
    echt = dienst._mitgelieferte_schemata()
    pr = copy.deepcopy(echt["pull-request"])
    del pr["properties"]["pr_nr"]["minimum"]
    monkeypatch.setattr(dienst, "_mitgelieferte_schemata", lambda: {**echt, "pull-request": pr})
    with pytest.raises(AssertionError):
        _probe_schema_null()


# --- 0b-A2: Jedes PR-Ereignis trägt seine Nummer (A1005, A1006, Codex 4f19f22 2/3/4/5) --------
# Vor dem Fix: F3/F4 TypeError, M6/M8 AttributeError, F5 und F7 fachlich rot. M7 war schon
# vorher grün, denn sein Mutant war das alte Verhalten (Kalt-Diff-Review 0b-A2). M7 entfiel mit
# A1007 (siehe unten).


# A1007, BV-Antwort 1: Fehlt die Nummer, sagt die Ablehnung das (bis c31bcb8 „anderer PR“).
_FREMD_ODER_FEHLT = pytest.mark.parametrize(
    ("beobachtet", "text"),
    [(7, "anderen Pull-Request"), (None, "keine PR-Nummer")],
    ids=["fremd", "fehlt"],
)


@_FREMD_ODER_FEHLT
def test_f3_schliessung_eines_anderen_pr_wird_abgelehnt(beobachtet: int | None, text: str) -> None:
    """Codex 4f19f22 3: Die Schließung von PR 7 weist den Lauf von PR 8 nicht zurück."""
    sp, d, a, lauf = _aufbau_nr(8, 8)
    with pytest.raises(dienst.Abgelehnt, match=text):
        d.pr_geschlossen(a.id, beobachtet)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ERGEBNIS


def test_f3_schliessung_desselben_pr_weist_zurueck() -> None:
    """Schutz: Die Schließung von PR 8 weist dessen Lauf zurück wie bisher."""
    sp, d, a, lauf = _aufbau_nr(8, 8)
    d.pr_geschlossen(a.id, 8)
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ZURUECKGEWIESEN


@_FREMD_ODER_FEHLT
def test_f4_kopf_eines_anderen_pr_wird_abgelehnt(beobachtet: int | None, text: str) -> None:
    """Codex 4f19f22 4: Der Kopf von PR 7 ersetzt den Kopf der Aufgabe für PR 8 nicht."""
    sp, d, a, lauf = _aufbau_nr(8, 8)
    with pytest.raises(dienst.Abgelehnt, match=text):
        d.pr_kopf_geaendert(a.id, FREMD, beobachtet)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ERGEBNIS


def test_f4_kopf_desselben_pr_wechselt_nach_pruefungen() -> None:
    sp, d, a, _ = _aufbau_nr(8, 8)
    d.pr_kopf_geaendert(a.id, FREMD, 8)
    nach = sp.aufgaben[a.id]
    assert (nach.kopf_commit, nach.schritt) == (FREMD, "pruefungen")


def test_f5_merge_ohne_nummer_wird_abgelehnt() -> None:
    """Codex 4f19f22 2: Ein Merge ohne Nummer (Format 4c06d90) ist nicht zuordenbar. A1007: Er
    wird abgelehnt (bis c31bcb8 pausierte er), statt PR 8 anzunehmen."""
    _pruefe_ablehnung_nr(aufgabe_nr=8, lauf_nr=8, beobachtet=None, text="keine PR-Nummer")


@pytest.mark.parametrize("nr", [0, -1])
def test_f7_merge_mit_ungueltiger_nummer_wird_abgelehnt(nr: int) -> None:
    """Codex 4f19f22 5: Eine Nummer < 1 wird am Eingang abgelehnt, vor jeder Wirkung (A1006)."""
    sp, d, a, lauf = _aufbau_nr(8, 8)
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer"):
        d.pr_gemergt(a.id, MERGE, nr, kopf=KOPF)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf.id, a.id) is LaufZustand.ERGEBNIS


def test_mutant_ohne_nummernbindung_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """M6: Ohne `_nummer_gebunden` trifft die Schließung von PR 7 den Lauf von PR 8, der Kopf von
    PR 7 ersetzt den von PR 8, und der Merge von PR 7 nimmt PR 8 an. (A1007: Ein Merge ohne
    Nummer scheitert schon an `_pr_nr_gueltig`, F5 trägt den Mutanten nicht mehr.)"""
    monkeypatch.setattr(dienst, "_nummer_gebunden", lambda a, pr_nr: True)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_f3_schliessung_eines_anderen_pr_wird_abgelehnt(7, "anderen Pull-Request")
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_f4_kopf_eines_anderen_pr_wird_abgelehnt(7, "anderen Pull-Request")
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_e1_merge_von_pr_7_nimmt_pr_8_nicht_an()


# M7 entfällt mit A1007: Sein Mutant (`pr_nr is None` passt im regulären Merge) setzt die Nummer
# in `_merge_regulaer` voraus; dort steht sie nicht mehr.


def test_mutant_ohne_gueltigkeitspruefung_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """M8: Ohne Prüfung am Eingang lehnt der Dienst die Nummer 0 aus einem anderen Grund ab
    (A1007: die Bindung). Über alle drei Ereignisse: `test_k8h_pr_identitaet.py` M8."""
    monkeypatch.setattr(dienst, "_pr_nr_gueltig", lambda pr_nr: None)
    with pytest.raises(AssertionError, match="Regex pattern did not match"):
        test_f7_merge_mit_ungueltiger_nummer_wird_abgelehnt(0)
