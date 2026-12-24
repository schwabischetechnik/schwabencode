# SPDX-License-Identifier: EUPL-1.2
"""K8h PR-Identität (A1007): `Aufgabe.pr_nr` ist die einzige Quelle der beobachteten PR.

Invariante I: Die Nummer wechselt nie von n auf m ≠ n. Gesetzt wird sie nur aus leer (Ergebnis
des PR-Laufs, 10 §1 Z.15), geleert nur von `fortsetzen_in` nach `pr_geschlossen` (03 Z.221).
Ein PR-Ereignis wirkt nur mit einer echten Ganzzahl ≥ 1 (`pr_nr_aus`), die gleich `Aufgabe.pr_nr`
ist. Ein Laufergebnis braucht eine echte Ganzzahl ≥ 1 (Schema und `pr_nr_aus`, kein `8.0`), und
wird bei gesetzter `Aufgabe.pr_nr` nur mit derselben angenommen. Fremde oder fehlende Nummer:
abgelehnt, auch beim Merge (Leitstand 15.12., Option A). Verlustfrei, denn der Abgleich liest
den PR von `Aufgabe.pr_nr` in jeder Runde, solange `merge_commit` leer ist (04 §9 Z.181)."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from schwabencode_kern import dienst
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, PauseGrund
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

KOPF = "k" * 40
FREMD = "b" * 40
MERGE = "m" * 40


def _pr_schritt(pr_nr: int | None = None) -> tuple[MemSpeicher, Dienst, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="pull-request", durchgang=1, issue_nr=5, kopf_commit=KOPF, pr_nr=pr_nr
        )
    )
    return sp, Dienst(sp), a


def _lauf(sp: MemSpeicher, a: Aufgabe, nummer: int = 1) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1, nummer=nummer)
    )


def _ergebnis(d: Dienst, a: Aufgabe, lauf: Lauf, nr: int) -> None:
    d.lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=nr, kopf_commit=KOPF))


def _zustand(sp: MemSpeicher, lauf: Lauf) -> LaufZustand:
    return next(x.zustand for x in sp.laeufe(lauf.aufgabe_id) if x.id == lauf.id)


# --- Die Quelle wird gehalten (T1, T2) ------------------------------------------------------


def test_t1_zweites_ergebnis_mit_anderer_nummer_wird_abgelehnt() -> None:
    """Ergebnis 7 setzt die Nummer; ein zweiter PR-Lauf meldet 8 und wird abgelehnt, nicht
    übernommen (Vorbild A9, `pruefungen` gegen `kopf_commit`)."""
    sp, d, a = _pr_schritt()
    _ergebnis(d, a, _lauf(sp, a), 7)
    zweiter = _lauf(sp, a, 2)
    with pytest.raises(dienst.Abgelehnt, match="anderen Pull-Request"):
        _ergebnis(d, a, zweiter, 8)
    assert sp.aufgaben[a.id].pr_nr == 7
    assert _zustand(sp, zweiter) is LaufZustand.LAEUFT


def test_t1_gleiche_nummer_nach_dem_setzen_bleibt_zulaessig() -> None:
    """Schutz: Der PR wird weiterverwendet (10 §1 Z.11), ein zweites Ergebnis mit derselben
    Nummer ändert sie nicht."""
    sp, d, a = _pr_schritt()
    _ergebnis(d, a, _lauf(sp, a), 7)
    _ergebnis(d, a, _lauf(sp, a, 2), 7)
    assert sp.aufgaben[a.id].pr_nr == 7


def test_t2_schliessung_trifft_nur_den_lauf_der_aufgabe() -> None:
    """Codex c31bcb8 2: Läufe in Anlegereihenfolge 7, 8, Meldungen 8, dann 7. Die zweite Meldung
    wird abgelehnt; die Schließung von PR 8 weist nur dessen Lauf zurück."""
    sp, d, a = _pr_schritt()
    lauf7, lauf8 = _lauf(sp, a), _lauf(sp, a, 2)
    _ergebnis(d, a, lauf8, 8)
    with pytest.raises(dienst.Abgelehnt, match="anderen Pull-Request"):
        _ergebnis(d, a, lauf7, 7)
    d.pr_geschlossen(a.id, 8)
    assert _zustand(sp, lauf8) is LaufZustand.ZURUECKGEWIESEN
    assert _zustand(sp, lauf7) is not LaufZustand.ZURUECKGEWIESEN


# --- Ohne Nummer an der Aufgabe passt nichts (T3) -------------------------------------------

_EREIGNISSE: dict[str, Callable[[Dienst, int, int | None], None]] = {
    "schliessung": lambda d, aid, nr: d.pr_geschlossen(aid, nr),
    "kopf": lambda d, aid, nr: d.pr_kopf_geaendert(aid, FREMD, nr),
    "merge": lambda d, aid, nr: d.pr_gemergt(aid, MERGE, nr, kopf=KOPF),
}


def _ohne_nummer_mit_ergebnislauf_8() -> tuple[MemSpeicher, Dienst, Aufgabe, Lauf]:
    """Altdaten vor A1000: Ergebnislauf 8, `Aufgabe.pr_nr` leer."""
    sp, d, a = _pr_schritt(None)
    lauf = sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pull-request",
            LaufArt.PROGRAMM,
            LaufZustand.ERGEBNIS,
            runde=1,
            ausgabe=voll("pull-request", pr_nr=8, kopf_commit=KOPF),
        )
    )
    return sp, d, a, lauf


@pytest.mark.parametrize("nr", [7, 8])
@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_t3_ohne_nummer_an_der_aufgabe_wirkt_kein_ereignis(ereignis: str, nr: int) -> None:
    """Codex c31bcb8 3/8: `None` an der Aufgabe ist kein Joker."""
    sp, d, a, lauf = _ohne_nummer_mit_ergebnislauf_8()
    with pytest.raises(dienst.Abgelehnt, match="anderen Pull-Request"):
        _EREIGNISSE[ereignis](d, a.id, nr)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS


# --- Nur echte Ganzzahlen (T4b) -------------------------------------------------------------


@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_t4b_wahrheitswert_ist_keine_nummer(ereignis: str) -> None:
    """Codex c31bcb8 6: `True == 1` in Python, aber `True` ist keine PR-Nummer."""
    sp, d, a = _pr_schritt()
    lauf = _lauf(sp, a)
    _ergebnis(d, a, lauf, 1)
    vorher = sp.aufgaben[a.id]
    wert: int = True  # bewusst: der Typ erlaubt es, der Wert ist keine Nummer
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer"):
        _EREIGNISSE[ereignis](d, a.id, wert)
    assert sp.aufgaben[a.id] == vorher
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS


# --- 0b-A2-Rest: Gültigkeit als Erstes (W1, BV-Antwort 2), eigener Text (W2, BV-Antwort 1) ---


@pytest.mark.parametrize("nr", [0, -1])
@pytest.mark.parametrize("pausiert", [False, True], ids=["aktiv", "pausiert"])
@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_r1_ungueltige_nummer_wird_vor_allem_anderen_abgelehnt(
    ereignis: str, pausiert: bool, nr: int
) -> None:
    """W1 (F7 über alle drei, `a.pr_nr` leer, Lauf 7) und BV-Antwort 2: A1006 gilt wörtlich,
    auch eine pausierte Aufgabe bekommt die Ablehnung wegen der Nummer."""
    sp, d, a = _pr_schritt(None)
    lauf = sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pull-request",
            LaufArt.PROGRAMM,
            LaufZustand.ERGEBNIS,
            runde=1,
            ausgabe=voll("pull-request", pr_nr=7, kopf_commit=KOPF),
        )
    )
    if pausiert:
        a = replace(a, zustand=AufgabeZustand.PAUSIERT, pause_grund=PauseGrund.NUTZER)
        sp.aufgaben[a.id] = a
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer"):
        _EREIGNISSE[ereignis](d, a.id, nr)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS


@pytest.mark.parametrize("aufgabe_nr", [None, 8], ids=["aufgabe_leer", "aufgabe_8"])
@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_r2_ereignis_ohne_nummer_hat_einen_eigenen_text(
    ereignis: str, aufgabe_nr: int | None
) -> None:
    """W2 (F3/F4 „fehlt“ mit `a.pr_nr` leer) und BV-Antwort 1: Fehlt die Nummer, sagt die
    Ablehnung das, statt „anderer Pull-Request“."""
    sp, d, a = _pr_schritt(aufgabe_nr)
    lauf = sp.lauf_anlegen(
        Lauf(
            0,
            a.id,
            "pull-request",
            LaufArt.PROGRAMM,
            LaufZustand.ERGEBNIS,
            runde=1,
            ausgabe=voll("pull-request", pr_nr=8, kopf_commit=KOPF),
        )
    )
    with pytest.raises(dienst.Abgelehnt, match="Das Ereignis trägt keine PR-Nummer"):
        _EREIGNISSE[ereignis](d, a.id, None)
    assert sp.aufgaben[a.id] == a
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS


# --- Mutanten (Erwartung je Probe vorher genannt, Beleg K8/k8h-pr-identitaet-beleg.md) -------


def _ohne_ablehnung(monkeypatch: pytest.MonkeyPatch) -> None:
    """MA: `lauf_ergebnis` übernimmt jede Nummer (Stand c31bcb8, A1000 „ersetzt“)."""
    monkeypatch.setattr(dienst, "_quelle_gehalten", lambda a, pr_nr: True)


def test_mutant_ma_ohne_ablehnung_im_ergebnis_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """MA → T1 und T2 DID NOT RAISE (T5 im Webtest)."""
    _ohne_ablehnung(monkeypatch)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_t1_zweites_ergebnis_mit_anderer_nummer_wird_abgelehnt()
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_t2_schliessung_trifft_nur_den_lauf_der_aufgabe()


# MB → T3: Alle drei Ereignisse wirken ohne Nummer an der Aufgabe (DID NOT RAISE). Seit V-15 (2):
# strenger Filter in _pr_lauf. Er bindet über `_nummer_gebunden`, der Joker wirkt dort mit, und
# Schließung und Merge finden den Lauf (vorher: kein Lauf, Ablehnung mit anderem Text).
_MB_ERWARTET: dict[str, type[BaseException]] = {
    "schliessung": pytest.fail.Exception,
    "kopf": pytest.fail.Exception,
    "merge": pytest.fail.Exception,
}


@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_mutant_mb_joker_zurueck_ist_rot(monkeypatch: pytest.MonkeyPatch, ereignis: str) -> None:
    monkeypatch.setattr(
        dienst,
        "_nummer_gebunden",
        lambda a, pr_nr: pr_nr is not None and (a.pr_nr is None or pr_nr == a.pr_nr),
    )
    for nr in (7, 8):
        with pytest.raises(_MB_ERWARTET[ereignis]):
            test_t3_ohne_nummer_an_der_aufgabe_wirkt_kein_ereignis(ereignis, nr)


@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_mutant_mc_wahrheitswert_als_nummer_ist_rot(
    monkeypatch: pytest.MonkeyPatch, ereignis: str
) -> None:
    """MC (Kernteil): `pr_nr_aus` ohne Ausschluss von `bool` → T4b DID NOT RAISE bei allen drei
    (`True == 1` bindet an PR 1). Der Webteil (T4 mit `"8"` und `True`) steht im Webtest."""
    monkeypatch.setattr(dienst, "pr_nr_aus", lambda w: w if isinstance(w, int) and w >= 1 else None)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_t4b_wahrheitswert_ist_keine_nummer(ereignis)


def _probe_laufwahl() -> None:
    """Probe zu MD: `Aufgabe.pr_nr = 8`, zwei Ergebnisläufe direkt angelegt, zuerst mit 8, danach
    mit 7. Die Schließung von PR 8 trifft nur den Lauf mit 8, nicht den jüngeren mit 7."""
    sp, d, a = _pr_schritt(8)
    lauf8, lauf7 = (
        sp.lauf_anlegen(
            Lauf(
                0,
                a.id,
                "pull-request",
                LaufArt.PROGRAMM,
                LaufZustand.ERGEBNIS,
                runde=1,
                nummer=nummer,
                ausgabe=voll("pull-request", pr_nr=nr, kopf_commit=KOPF),
            )
        )
        for nummer, nr in ((1, 8), (2, 7))
    )
    d.pr_geschlossen(a.id, 8)
    assert _zustand(sp, lauf8) is LaufZustand.ZURUECKGEWIESEN
    assert _zustand(sp, lauf7) is not LaufZustand.ZURUECKGEWIESEN


def test_mutant_md_paar_ma_md_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """MD (`_pr_lauf` ohne Nummernfilter, der Rundenfilter bleibt, `offen[-1]`): Ohne MD ist die
    Probe grün (der Filter wählt Lauf 8), unter MD rot (der jüngste Lauf 7). Seit V-15 (8) setzt
    ein Ergebnis die Nummer nur aus leer, die frühere Kopplung an MA ist darum entfallen; die
    Probe legt die Läufe direkt an."""
    _probe_laufwahl()

    def ohne_filter(self: Dienst, a: Aufgabe) -> Lauf:
        offen = [
            x
            for x in self.s.laeufe(a.id)
            if x.schritt == "pull-request"
            and x.zustand is LaufZustand.ERGEBNIS
            and x.runde == aktuelle_runde(a, x.schritt)
        ]
        dienst._verlangen(bool(offen), "Kein Pull-Request-Lauf im Ergebnis")
        return offen[-1]

    monkeypatch.setattr(dienst.Dienst, "_pr_lauf", ohne_filter)
    with pytest.raises(AssertionError):
        _probe_laufwahl()


@pytest.mark.parametrize("pausiert", [False, True], ids=["aktiv", "pausiert"])
@pytest.mark.parametrize("ereignis", list(_EREIGNISSE))
def test_mutant_m8_ohne_gueltigkeitspruefung_ueber_alle_drei_ist_rot(
    monkeypatch: pytest.MonkeyPatch, ereignis: str, pausiert: bool
) -> None:
    """M8 (W1): Ohne `_pr_nr_gueltig` lehnt der Dienst die Nummer 0 aus einem anderen Grund ab
    (Bindung, „nicht aktiv“, „Nichts zu tun“): der Text passt nicht."""
    monkeypatch.setattr(dienst, "_pr_nr_gueltig", lambda pr_nr: None)
    with pytest.raises(AssertionError, match="Regex pattern did not match"):
        test_r1_ungueltige_nummer_wird_vor_allem_anderen_abgelehnt(ereignis, pausiert, 0)
