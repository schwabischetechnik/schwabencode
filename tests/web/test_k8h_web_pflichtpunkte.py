# SPDX-License-Identifier: EUPL-1.2
"""K8h am echten Speicher, gegen PostgreSQL.

- Codex K8g 1 (A1000): Ein erster PR ohne vorgesetzte `pr_nr` wird vom Abgleich gelesen, sein
  Merge wirkt. Der Ergebniskommentar trägt die Nummer im `stand` (10 §1 Z.15)."""

from collections.abc import Callable
from typing import Any, cast

import httpx
import pytest

from schwabencode_kern import dienst
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.forgejo import EreignisReaktion
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo import dienste, uebergabe
from schwabencode_web.forgejo.models import Abgleichstand, Outbox
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_forgejo import Aufbau, aufbauen, repo_pfad

pytestmark = pytest.mark.db

LEITUNG = Akteur(Rolle.LEITUNG)
ANNA = "anna"
KOPF = "k" * 40


@pytest.fixture
def echt(db: None) -> Aufbau:
    fabrik.nutzer(ANNA)
    return aufbauen([])


def _speicher(echt: Aufbau) -> DjangoSpeicher:
    return DjangoSpeicher(echt.projekt, echt.uhr)


def _dienst(sp: DjangoSpeicher) -> Dienst:
    return Dienst(sp, projekt_kurz=sp.projektzeile.kurz, ki_wege=frozenset({"triage"}))


def _stand(schluessel: str) -> dict[str, Any]:
    stand = Outbox.objects.get(nutzlast__kern__schluessel=schluessel).nutzlast["kern"]["stand"]
    assert isinstance(stand, dict)
    return stand


def _pr_mit_ergebnis(sp: DjangoSpeicher) -> tuple[Aufgabe, Lauf]:
    """Aufgabe im Schritt pull-request ohne `pr_nr`, der PR-Lauf meldet PR 7."""
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="pull-request",
            durchgang=1,
            issue_nr=5,
            kopf_commit=KOPF,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
        )
    )
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )
    _dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=7, kopf_commit=KOPF))
    return a, lauf


# --- 1. Der erste PR -------------------------------------------------------------------------


def test_erster_pr_ergebniskommentar_traegt_die_nummer(echt: Aufbau) -> None:
    sp = _speicher(echt)
    a, lauf = _pr_mit_ergebnis(sp)
    assert m.Aufgabe.objects.get(pk=a.id).pr_nr == 7
    assert _stand(f"kommentar:{lauf.id}:ergebnis")["pr_nr"] == 7


def test_abgleich_sieht_den_merge_des_ersten_pr(echt: Aufbau) -> None:
    """Der Fall aus Codex K8g 1: Ohne die Nummer an der Aufgabe las der Abgleich den PR nie."""
    sp = _speicher(echt)
    a, lauf = _pr_mit_ergebnis(sp)
    gemergt = {
        "number": 7,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": "f00d",
        "head": {"sha": KOPF},
    }
    echt.schein.wenn(
        "GET", f"{repo_pfad(echt.projekt)}/pulls/7", lambda r: httpx.Response(200, json=gemergt)
    )

    assert echt.abgleich() == dienste.FERTIG

    zeile = m.Aufgabe.objects.get(pk=a.id)
    assert (zeile.merge_commit, zeile.pr_nr) == ("f00d", 7)
    assert m.Schrittlauf.objects.get(pk=lauf.id).zustand == LaufZustand.ANGENOMMEN


# --- 0. Merge-Kopf (A1002, Codex K8h 1) -------------------------------------------------------


@pytest.mark.parametrize(
    "kopf",
    [{"head": {"sha": "b" * 40}}, {}],
    ids=["anderer_kopf", "kopf_fehlt"],
)
def test_abgleich_merge_mit_ungeprueftem_kopf_pausiert(echt: Aufbau, kopf: dict[str, Any]) -> None:
    """Ein Mensch schiebt nach und mergt vor dem nächsten Abgleich: Der gemergte Kopf ist nicht
    der geprüfte `kopf_commit`, oder Forgejo liefert ihn nicht. Dann gilt 03 Z.167."""
    sp = _speicher(echt)
    a, lauf = _pr_mit_ergebnis(sp)
    gemergt = {"number": 7, "state": "closed", "merged": True, "merge_commit_sha": "f00d", **kopf}
    echt.schein.wenn(
        "GET", f"{repo_pfad(echt.projekt)}/pulls/7", lambda r: httpx.Response(200, json=gemergt)
    )

    assert echt.abgleich() == dienste.FERTIG

    zeile = m.Aufgabe.objects.get(pk=a.id)
    assert (zeile.zustand, zeile.pause_grund, zeile.schritt, zeile.merge_commit) == (
        m.AufgabeZustand.PAUSIERT,
        m.PauseGrund.MERGE_OHNE_PRUEFUNG,
        "pull-request",
        "f00d",
    )
    assert m.Schrittlauf.objects.get(pk=lauf.id).zustand == LaufZustand.ABGEBROCHEN


# --- 0b-A. Merge an die beobachtete PR-Nummer gebunden (A1003, Codex K8h 2) -------------------


def test_merge_von_pr_7_nimmt_pr_8_nicht_an(echt: Aufbau) -> None:
    """Codex K8h 2: Ein Merge von PR 7 trifft eine Aufgabe, die PR 8 beobachtet. A1007 (Option
    A): abgelehnt, nichts ändert sich (bis c31bcb8: Pause nach A1003)."""
    sp = _speicher(echt)
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="pull-request",
            durchgang=1,
            issue_nr=5,
            kopf_commit=KOPF,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
        )
    )
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )
    _dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=8, kopf_commit=KOPF))
    daten = {"merge_commit_sha": "f00d", "kopf": KOPF, "pr_nr": 7}

    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "pr_gemergt", daten)) is None

    _unveraendert(a, lauf)


def test_mutant_uebergabe_ohne_nummer_ist_rot(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M3: Reicht die Übergabe die Nummer nicht durch, ist seit A1005 kein Merge mehr regulär:
    Der reguläre Merge des ersten PR wirkt nicht (A1007: abgelehnt, bis c31bcb8 pausiert), darum
    trägt die reguläre Probe den Mutanten."""
    monkeypatch.setitem(
        uebergabe._METHODEN,
        "pr_gemergt",
        lambda d, e: d.pr_gemergt(
            e.aufgabe_id,
            str(e.daten["merge_commit_sha"]),
            None,
            kopf=str(e.daten.get("kopf") or ""),
        ),
    )
    with pytest.raises(AssertionError):
        test_abgleich_sieht_den_merge_des_ersten_pr(echt)


# --- 0b-A2: Jedes PR-Ereignis trägt seine Nummer (A1005, A1006, Codex 4f19f22 2–7, 11) ----------

FREMD = "b" * 40


def _auf_pr(sp: DjangoSpeicher, nr: int) -> tuple[Aufgabe, Lauf]:
    """Aufgabe im Schritt pull-request, der PR-Lauf meldet PR `nr` (`Aufgabe.pr_nr` = `nr`)."""
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0,
            schritt="pull-request",
            durchgang=1,
            issue_nr=5,
            kopf_commit=KOPF,
            angelegt_von=ANNA,
            projekt=sp.projektzeile.kurz,
        )
    )
    lauf = sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )
    _dienst(sp).lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=nr, kopf_commit=KOPF))
    return a, lauf


def _unveraendert(a: Aufgabe, lauf: Lauf) -> None:
    zeile = m.Aufgabe.objects.get(pk=a.id)
    assert (zeile.zustand, zeile.schritt, zeile.kopf_commit, zeile.merge_commit, zeile.pr_nr) == (
        m.AufgabeZustand.AKTIV,
        "pull-request",
        KOPF,
        "",
        8,
    )
    assert m.Schrittlauf.objects.get(pk=lauf.id).zustand == LaufZustand.ERGEBNIS


@pytest.mark.parametrize(
    ("ereignis", "daten"),
    [("pr_geschlossen", {"pr_nr": 7}), ("pr_kopf_geaendert", {"kopf": FREMD, "pr_nr": 7})],
    ids=["F1_schliessung", "F2_kopf"],
)
def test_f1_f2_ereignis_von_pr_7_trifft_pr_8_nicht(
    echt: Aufbau, ereignis: str, daten: dict[str, Any]
) -> None:
    """Codex 4f19f22 3 und 4: Schließung bzw. Kopf von PR 7 werden abgelehnt, PR 8 bleibt."""
    a, lauf = _auf_pr(_speicher(echt), 8)
    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, ereignis, daten)) is None
    _unveraendert(a, lauf)


def test_f6_gespeicherter_merge_ohne_nummer_wird_abgelehnt(echt: Aufbau) -> None:
    """Codex 4f19f22 2: Die Nutzlast im Format 4c06d90 (Kopf, keine Nummer) nimmt PR 8 nicht an.
    A1007: abgelehnt (bis c31bcb8: Pause)."""
    a, lauf = _auf_pr(_speicher(echt), 8)
    daten = {"merge_commit_sha": "f00d", "kopf": KOPF}
    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "pr_gemergt", daten)) is None
    _unveraendert(a, lauf)


def test_f8_merge_mit_nummer_null_aendert_nichts(echt: Aufbau) -> None:
    """Codex 4f19f22 5: Eine Nummer < 1 wird am Eingang abgelehnt (A1006)."""
    a, lauf = _auf_pr(_speicher(echt), 8)
    daten = {"merge_commit_sha": "f00d", "kopf": KOPF, "pr_nr": 0}
    assert uebergabe.ereignis_an_kern(EreignisReaktion(a.id, "pr_gemergt", daten)) is None
    _unveraendert(a, lauf)


def test_t5_merge_von_pr_7_im_lesefenster_bleibt_der_merge_der_aufgabe(echt: Aufbau) -> None:
    """Codex c31bcb8 1/11 (T5, ersetzt F9 aus 0b-A2): Der Job liest den Merge von PR 7; im
    Lesefenster meldet ein zweiter PR-Lauf PR 8. Die Meldung wird abgelehnt (A1007), die
    Aufgabe beobachtet weiter PR 7, und der Job stellt dessen Merge regulär zu."""
    sp = _speicher(echt)
    a, lauf = _pr_mit_ergebnis(sp)
    gemergt = {
        "number": 7,
        "state": "closed",
        "merged": True,
        "merge_commit_sha": "f00d",
        "head": {"sha": KOPF},
    }
    gesehen: list[str] = []

    def lesen(r: httpx.Request) -> httpx.Response:
        zweiter = sp.lauf_anlegen(
            Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1, nummer=2)
        )
        ausgabe = voll("pull-request", pr_nr=8, kopf_commit=KOPF)
        try:
            _dienst(sp).lauf_ergebnis(a.id, zweiter.id, ausgabe)
            gesehen.append("angenommen")
        except Abgelehnt:
            gesehen.append("abgelehnt")
        return httpx.Response(200, json=gemergt)

    echt.schein.wenn("GET", f"{repo_pfad(echt.projekt)}/pulls/7", lesen)

    assert echt.abgleich() == dienste.FERTIG

    assert gesehen == ["abgelehnt"]
    zeile = m.Aufgabe.objects.get(pk=a.id)
    # Das Webprojekt aus `aufbauen([])` hat keine Umgebung `int` und keine `live`
    # (speicher.py:667): beide Deploy-Schritte werden übersprungen (kette.py:466–474), die Kette
    # endet regulär in `rueckblick` (kette.py:792–793).
    assert (zeile.zustand, zeile.schritt, zeile.merge_commit, zeile.pr_nr) == (
        m.AufgabeZustand.AKTIV,
        "rueckblick",
        "f00d",
        7,
    )
    assert m.Schrittlauf.objects.get(pk=lauf.id).zustand == LaufZustand.ANGENOMMEN
    assert Abgleichstand.objects.get(projekt=echt.projekt).offene_ereignisse == []


def _merge_von_7() -> dict[str, Any]:
    return {"merge_commit_sha": "f00d", "kopf": KOPF, "pr_nr": 7}


def test_f10_festgehaltener_merge_von_pr_7_entfaellt_nicht_durch_pr_8(
    echt: Aufbau, caplog: pytest.LogCaptureFixture
) -> None:
    """Codex 4f19f22 7 (W2), über den Job: Ein festgehaltener Merge von PR 7 gilt nicht als
    überholt, weil diese Runde PR 8 gelesen hat. Er wird zugestellt, A1007: abgelehnt und damit
    erledigt (bis c31bcb8: Pause nach A1003). Dass er zugestellt und nicht still verworfen
    wurde, zeigt das Protokoll der Ablehnung."""
    caplog.set_level("INFO", logger=uebergabe.logger.name)
    a, lauf = _auf_pr(_speicher(echt), 8)
    eintrag = {
        "aufgabe_id": a.id,
        "ereignis": "pr_gemergt",
        "daten": _merge_von_7(),
        "versuche": 1,
        "letzter_fehler": "RuntimeError: x",
    }
    Abgleichstand.objects.create(projekt=echt.projekt, offene_ereignisse=[eintrag])
    offen = {"number": 8, "state": "open", "merged": False, "head": {"sha": KOPF}}
    echt.schein.wenn(
        "GET", f"{repo_pfad(echt.projekt)}/pulls/8", lambda r: httpx.Response(200, json=offen)
    )

    assert echt.abgleich() == dienste.FERTIG

    _unveraendert(a, lauf)
    assert Abgleichstand.objects.get(projekt=echt.projekt).offene_ereignisse == []
    abgelehnt = [r.getMessage() for r in caplog.records if r.name == uebergabe.logger.name]
    assert abgelehnt == [
        f"Forgejo-Ereignis pr_gemergt für Aufgabe {a.id} abgelehnt: "
        "Das Ereignis gilt einem anderen Pull-Request"
    ]


def _gespeichert(daten: dict[str, Any]) -> dict[str, Any]:
    return {
        "aufgabe_id": 1,
        "ereignis": "pr_gemergt",
        "daten": daten,
        "versuche": 2,
        "letzter_fehler": "Fehler von 7",
    }


def test_f11_frischer_merge_von_pr_8_erbt_nichts_von_pr_7() -> None:
    """Codex 4f19f22 7: Der Schlüssel trägt die Nummer; Zähler und Fehler bleiben je PR."""
    frisch = EreignisReaktion(1, "pr_gemergt", {**_merge_von_7(), "pr_nr": 8})
    ergebnis = dienste._offene_ereignisse(
        [_gespeichert(_merge_von_7())], [frisch], issue_gelesen=set(), pr_gelesen={1: 8}
    )
    assert [(e["daten"]["pr_nr"], e["versuche"], e["letzter_fehler"]) for e in ergebnis] == [
        (7, 2, "Fehler von 7"),
        (8, 0, ""),
    ]


def test_f12_festgehaltener_merge_ohne_nummer_bleibt() -> None:
    """Codex 4f19f22 2: Ein Ereignis ohne Nummer ist nicht zuordenbar und nie überholt."""
    ohne = {"merge_commit_sha": "f00d", "kopf": KOPF}
    g = _gespeichert(ohne)
    assert dienste._offene_ereignisse([g], [], issue_gelesen=set(), pr_gelesen={1: 8}) == [g]


_UNLESBAR: list[object] = ["8", 8.0, [], {}, True, "x"]


class _Fang:
    """Statt des Dienstes: hält die Nummer fest, die die Übergabe weitergibt."""

    nr: object = "nicht gerufen"

    def pr_geschlossen(self, aufgabe_id: int, pr_nr: int | None) -> None:
        self.nr = pr_nr


@pytest.mark.parametrize("wert", _UNLESBAR, ids=repr)
def test_t4_gespeicherte_nummer_ohne_echte_ganzzahl(wert: object) -> None:
    """Codex c31bcb8 4/5/6: Eine gespeicherte Nummer, die keine echte Ganzzahl ≥ 1 ist, sprengt
    die Runde nicht, erbt keinen Zähler und erreicht den Kern nur als „keine Nummer“."""
    frisch = EreignisReaktion(1, "pr_gemergt", {**_merge_von_7(), "pr_nr": 8})
    g = {**_gespeichert({**_merge_von_7(), "pr_nr": wert}), "versuche": 4}
    ergebnis = dienste._offene_ereignisse([g], [frisch], issue_gelesen=set(), pr_gelesen={1: 8})
    assert [(e["daten"]["pr_nr"], e["versuche"]) for e in ergebnis] == [(wert, 4), (8, 0)]
    fang = _Fang()
    reaktion = EreignisReaktion(1, "pr_geschlossen", {"pr_nr": wert})
    uebergabe._METHODEN["pr_geschlossen"](cast(Dienst, fang), reaktion)
    assert fang.nr is None


def test_mutant_ma_ohne_ablehnung_im_ergebnis_ist_rot(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MA (Webteil): Übernimmt `lauf_ergebnis` jede Nummer, wird im Lesefenster PR 8 die Nummer
    der Aufgabe; T5 sieht „angenommen“."""
    monkeypatch.setattr(dienst, "_quelle_gehalten", lambda a, pr_nr: True)
    with pytest.raises(AssertionError):
        test_t5_merge_von_pr_7_im_lesefenster_bleibt_der_merge_der_aufgabe(echt)


def _alt_int_str(wert: object) -> int | None:
    """Die Lesart bis c31bcb8, ohne deren ValueError: `int(str(wert))`."""
    try:
        return None if wert is None else int(str(wert))
    except ValueError:
        return None


def _ohne_bool_ausschluss(wert: object) -> int | None:
    return wert if isinstance(wert, int) and wert >= 1 else None


@pytest.mark.parametrize(
    ("mutant", "wert"),
    [(_alt_int_str, "8"), (_ohne_bool_ausschluss, True)],
    ids=["int_str", "bool"],
)
def test_mutant_mc_normierung_ist_rot(
    monkeypatch: pytest.MonkeyPatch, mutant: Callable[[object], int | None], wert: object
) -> None:
    """MC (Webteil): `"8"` wird unter `int(str())` zu 8, `True` ohne Ausschluss von `bool` zu
    `True`; beide erreichen den Kern als Nummer (T4 rot)."""
    monkeypatch.setattr(uebergabe, "pr_nr_aus", mutant)
    monkeypatch.setattr(dienste, "pr_nr_aus", mutant)
    with pytest.raises(AssertionError):
        test_t4_gespeicherte_nummer_ohne_echte_ganzzahl(wert)


def test_mutant_ueberholt_je_aufgabe_ist_rot(
    echt: Aufbau, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """M10: „überholt“ wie in 4f19f22, je Aufgabe statt je gelesener Nummer. A1007: F10 erkennt
    ihn am fehlenden Protokoll der Zustellung, der Zustand ist in beiden Fällen gleich."""
    monkeypatch.setattr(
        dienste,
        "_ueberholt",
        lambda g, issue_gelesen, pr_gelesen: (
            (g["ereignis"] in dienste._ISSUE_EREIGNISSE and g["aufgabe_id"] in issue_gelesen)
            or (g["ereignis"] in dienste._PR_EREIGNISSE and g["aufgabe_id"] in pr_gelesen)
        ),
    )
    with pytest.raises(AssertionError):
        test_f12_festgehaltener_merge_ohne_nummer_bleibt()
    with pytest.raises(AssertionError):
        test_f10_festgehaltener_merge_von_pr_7_entfaellt_nicht_durch_pr_8(echt, caplog)


def test_mutant_schluessel_ohne_nummer_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """M11: Ohne Nummer im Schlüssel erbt der Merge von PR 8 den Zähler von PR 7."""
    monkeypatch.setattr(
        dienste, "_schluessel", lambda aufgabe_id, ereignis, daten: (aufgabe_id, ereignis, None)
    )
    with pytest.raises(AssertionError):
        test_f11_frischer_merge_von_pr_8_erbt_nichts_von_pr_7()
