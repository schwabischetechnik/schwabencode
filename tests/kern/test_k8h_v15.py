# SPDX-License-Identifier: EUPL-1.2
"""K8h, letzte Nacharbeit nach Codex c4bb641 (Entscheidung des Eigentümers V-15), im Kern.

Invariante: `Aufgabe.pr_nr` ist die EINE Quelle der beobachteten PR. Jeder Verbraucher vergleicht
streng (`pr_nr_aus`: echte Ganzzahl ≥ 1, kein `bool`; `None` passt zu nichts) und nimmt nur einen
schemagültigen Lauf. Gesetzt wird die Nummer nur aus leer.

- Befund 2: `_pr_lauf` vergleicht streng wie `_nummer_gebunden`. Ein Lauf mit `pr_nr = true`
  verdeckt den gültigen Lauf mit 1 nicht. Bei mehreren gültigen Treffern trägt der jüngste
  (A727, Leitstand V-15: keine Ablehnung bei mehr als einem Treffer).
- Befund 4: Der reguläre Merge prüft die gespeicherte Ausgabe gegen das Schema von
  `pull-request`, wie bis 53866c0.
- Befund 8: Ein zweites Ergebnis mit derselben Nummer setzt nichts und meldet kein zweites
  `merge_offen`.
Befund 5 (Forgejo-Antwort mit anderer Nummer) steht im Webtest `tests/web/test_k8h_v15_web.py`."""

from collections.abc import Callable
from typing import Any

import pytest

from schwabencode_kern import dienst
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, Wirkung, aktuelle_runde
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

KOPF = "k" * 40
MERGE = "m" * 40


def _pr_schritt(pr_nr: int | None) -> tuple[MemSpeicher, Dienst, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(
        Aufgabe(
            id=0, schritt="pull-request", durchgang=1, issue_nr=5, kopf_commit=KOPF, pr_nr=pr_nr
        )
    )
    return sp, Dienst(sp), a


def _im_ergebnis(sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any]) -> Lauf:
    zustand = LaufZustand.ERGEBNIS
    return sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, zustand, runde=1, ausgabe=ausgabe)
    )


def _zustand(sp: MemSpeicher, lauf: Lauf) -> LaufZustand:
    return next(x.zustand for x in sp.laeufe(lauf.aufgabe_id) if x.id == lauf.id)


# --- Befund 2: `_pr_lauf` streng ---------------------------------------------------------------


def _codex_2(ungueltig: object) -> tuple[MemSpeicher, Dienst, Aufgabe, Lauf, Lauf]:
    """Codex c4bb641 2 wörtlich: `Aufgabe.pr_nr = 1`, zwei Ergebnisläufe derselben Runde, zuerst
    `pr_nr = 1`, danach eine Nummer, die `pr_nr_aus` nicht liest."""
    sp, d, a = _pr_schritt(1)
    gueltig = _im_ergebnis(sp, a, voll("pull-request", pr_nr=1, kopf_commit=KOPF))
    falsch = _im_ergebnis(sp, a, {**voll("pull-request", kopf_commit=KOPF), "pr_nr": ungueltig})
    return sp, d, a, gueltig, falsch


_UNGUELTIG = pytest.mark.parametrize("ungueltig", [True, 1.0], ids=["true", "1.0"])


@_UNGUELTIG
def test_b2_ungueltig_nummerierter_lauf_verdeckt_den_merge_nicht(ungueltig: object) -> None:
    sp, d, a, gueltig, falsch = _codex_2(ungueltig)
    d.pr_gemergt(a.id, MERGE, 1, kopf=KOPF)
    assert (_zustand(sp, gueltig), _zustand(sp, falsch)) == (
        LaufZustand.ANGENOMMEN,
        LaufZustand.ABGEBROCHEN,
    )
    assert sp.aufgaben[a.id].merge_commit == MERGE


@_UNGUELTIG
def test_b2_ungueltig_nummerierter_lauf_verdeckt_die_schliessung_nicht(ungueltig: object) -> None:
    sp, d, a, gueltig, falsch = _codex_2(ungueltig)
    d.pr_geschlossen(a.id, 1)
    assert _zustand(sp, gueltig) is LaufZustand.ZURUECKGEWIESEN
    assert _zustand(sp, falsch) is LaufZustand.ABGEBROCHEN


def test_b2_nur_ungueltig_nummerierter_lauf_traegt_keinen_merge() -> None:
    """Ohne gültigen Lauf: abgelehnt, nichts ändert sich (der Abgleich liest den PR wieder)."""
    sp, d, a = _pr_schritt(1)
    falsch = _im_ergebnis(sp, a, {**voll("pull-request", kopf_commit=KOPF), "pr_nr": True})
    with pytest.raises(dienst.Abgelehnt, match="Kein Pull-Request-Lauf im Ergebnis"):
        d.pr_gemergt(a.id, MERGE, 1, kopf=KOPF)
    assert _zustand(sp, falsch) is LaufZustand.ERGEBNIS
    assert sp.aufgaben[a.id].merge_commit == ""


@pytest.mark.parametrize(
    ("probe", "ungueltig"),
    [
        (test_b2_ungueltig_nummerierter_lauf_verdeckt_den_merge_nicht, 1.0),
        (test_b2_ungueltig_nummerierter_lauf_verdeckt_die_schliessung_nicht, True),
    ],
    ids=["merge-1.0", "schliessung-true"],
)
def test_mutant_b2_gleichheit_statt_streng_ist_rot(
    monkeypatch: pytest.MonkeyPatch, probe: Callable[[object], None], ungueltig: object
) -> None:
    """Mutant: `_pr_lauf` mit Python-`==` (Stand c4bb641). Der jüngste Treffer ist der ungültig
    nummerierte Lauf und trägt das Ereignis → AssertionError. Der Merge prüft mit `1.0`
    (`1.0 == 1`, schemagültig): `true` lehnte die Schemaprüfung des Merge (Befund 4) vor jeder
    Zusicherung ab. Die Schließung prüft kein Schema, dort trennt `true` (`True == 1`)."""

    def gleichheit(self: Dienst, a: Aufgabe) -> Lauf:
        offen = [
            x
            for x in self.s.laeufe(a.id)
            if x.schritt == "pull-request"
            and x.zustand is LaufZustand.ERGEBNIS
            and x.runde == aktuelle_runde(a, x.schritt)
            and x.ausgabe.get("pr_nr") == a.pr_nr
        ]
        dienst._verlangen(bool(offen), "Kein Pull-Request-Lauf im Ergebnis")
        return offen[-1]

    monkeypatch.setattr(dienst.Dienst, "_pr_lauf", gleichheit)
    with pytest.raises(AssertionError):
        probe(ungueltig)


# --- Befund 4: Schemaprüfung der gespeicherten Ausgabe beim regulären Merge --------------------

_UNVOLLSTAENDIG: dict[str, Callable[[], dict[str, Any]]] = {
    "nur_pr_nr": lambda: {"pr_nr": 8},
    "fremdes_feld": lambda: {**voll("pull-request", pr_nr=8, kopf_commit=KOPF), "x": 1},
    "pr_url_kein_text": lambda: {**voll("pull-request", pr_nr=8, kopf_commit=KOPF), "pr_url": 5},
}


@pytest.mark.parametrize("fall", list(_UNVOLLSTAENDIG))
def test_b4_schemaungueltige_gespeicherte_ausgabe_wird_beim_merge_abgelehnt(fall: str) -> None:
    """Codex c4bb641 4: Aufgabe 8, passender Kopf, Laufausgabe `{"pr_nr": 8}`. 53866c0 lehnte ab,
    c4bb641 nahm an. Die Ablehnung ändert nichts."""
    sp, d, a = _pr_schritt(8)
    lauf = _im_ergebnis(sp, a, _UNVOLLSTAENDIG[fall]())
    with pytest.raises(dienst.Abgelehnt, match="Ausgabe ungültig"):
        d.pr_gemergt(a.id, MERGE, 8, kopf=KOPF)
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS
    neu = sp.aufgaben[a.id]
    assert (neu.schritt, neu.merge_commit, neu.pr_nr) == ("pull-request", "", 8)


def test_b4_schemagueltige_ausgabe_wird_angenommen() -> None:
    """Gegenprobe: dieselbe Lage mit vollständiger Ausgabe nimmt den Merge an."""
    sp, d, a = _pr_schritt(8)
    lauf = _im_ergebnis(sp, a, voll("pull-request", pr_nr=8, kopf_commit=KOPF))
    d.pr_gemergt(a.id, MERGE, 8, kopf=KOPF)
    assert _zustand(sp, lauf) is LaufZustand.ANGENOMMEN
    assert sp.aufgaben[a.id].schritt == "deploy-integration"


def test_mutant_b4_ohne_schemapruefung_ist_rot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutant: `_ausgabe_pruefen` prüft nichts → DID NOT RAISE."""
    monkeypatch.setattr(dienst.Dienst, "_ausgabe_pruefen", lambda self, *a, **k: None)
    with pytest.raises(pytest.fail.Exception, match="DID NOT RAISE"):
        test_b4_schemaungueltige_gespeicherte_ausgabe_wird_beim_merge_abgelehnt("nur_pr_nr")


# --- Befund 8: setzen und melden nur aus leer --------------------------------------------------


def test_b8_zweites_gleiches_ergebnis_setzt_nichts_und_meldet_nichts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex c4bb641 8: zwei reguläre Ergebnisse für Nummer 8. c4bb641: zweimal `pr_nr` gesetzt,
    zwei `merge_offen`. Soll: einmal, beim Setzen aus leer."""
    sp, d, a = _pr_schritt(None)
    gesetzt: list[object] = []
    original = Dienst._anwenden

    def mitschreiben(self: Dienst, aufgabe_id: int, w: Wirkung) -> None:
        if "pr_nr" in w.felder:
            gesetzt.append(w.felder["pr_nr"])
        original(self, aufgabe_id, w)

    monkeypatch.setattr(Dienst, "_anwenden", mitschreiben)
    for nummer in (1, 2):
        lauf = sp.lauf_anlegen(
            Lauf(
                0,
                a.id,
                "pull-request",
                LaufArt.PROGRAMM,
                LaufZustand.LAEUFT,
                runde=1,
                nummer=nummer,
            )
        )
        d.lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=8, kopf_commit=KOPF))
    assert gesetzt == [8]
    assert [(b.art, b.rolle) for _, b in sp.meldungen] == [("merge_offen", Rolle.ENTWICKLER)]
    assert sp.aufgaben[a.id].pr_nr == 8
    assert [x.zustand for x in sp.laeufe(a.id)] == [LaufZustand.ERGEBNIS] * 2


# --- H4 (Leitstand V-15): `lauf_ergebnis` liest die Nummer streng -------------------------------


def _laufend(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(0, a.id, "pull-request", LaufArt.PROGRAMM, LaufZustand.LAEUFT, runde=1)
    )


@pytest.mark.parametrize("wert", [8.0, True, "8", 0, -1], ids=repr)
def test_h4_ergebnis_ohne_echte_ganzzahl_wird_abgelehnt(wert: object) -> None:
    """Das Schema nimmt `8.0` als integer an, `pr_nr_aus` nicht. Abgelehnt, nichts ändert sich:
    keine Nummer an der Aufgabe, kein `merge_offen`, der Lauf läuft weiter (R9). `True`, `"8"`,
    `0` und `-1` lehnt schon das Schema ab (Schutz)."""
    sp, d, a = _pr_schritt(None)
    lauf = _laufend(sp, a)
    ausgabe = {**voll("pull-request", kopf_commit=KOPF), "pr_nr": wert}
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer|Ausgabe ungültig"):
        d.lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert sp.aufgaben[a.id].pr_nr is None
    assert sp.meldungen == []
    assert _zustand(sp, lauf) is LaufZustand.LAEUFT


def test_h4_lehnt_null_auch_ohne_minimum_im_schema_ab(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zweite Schicht (Leitstand V-15, M4): Ohne `minimum` nimmt das Schema die 0 an, H4 lehnt
    sie trotzdem ab. Die erste Schicht (das Schema selbst) belegt der Mutant M4 in
    `test_k8h_merge_kopf.py`."""
    echt = dienst._mitgelieferte_schemata()
    pr = echt["pull-request"]
    ohne_minimum = {**pr, "properties": {**pr["properties"], "pr_nr": {"type": "integer"}}}
    monkeypatch.setattr(
        dienst, "_mitgelieferte_schemata", lambda: {**echt, "pull-request": ohne_minimum}
    )
    sp, d, a = _pr_schritt(None)
    lauf = _laufend(sp, a)
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer"):
        d.lauf_ergebnis(a.id, lauf.id, {**voll("pull-request", kopf_commit=KOPF), "pr_nr": 0})
    assert sp.aufgaben[a.id].pr_nr is None
    assert _zustand(sp, lauf) is LaufZustand.LAEUFT


def test_h4_gegenprobe_ganzzahl_wird_angenommen() -> None:
    sp, d, a = _pr_schritt(None)
    lauf = _laufend(sp, a)
    d.lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=8, kopf_commit=KOPF))
    assert sp.aufgaben[a.id].pr_nr == 8
    assert _zustand(sp, lauf) is LaufZustand.ERGEBNIS


def test_h4_haenger_ende_zu_ende_merge_8_wird_angenommen() -> None:
    """Ohne H4 nähme `lauf_ergebnis` 8.0 an, der strenge `_pr_lauf` fände den Lauf nicht, und
    der Merge von PR 8 würde in jeder Runde abgelehnt. Mit H4 entsteht kein Lauf mit 8.0, das
    Ergebnis 8 desselben Laufs wird angenommen und der Merge regulär."""
    sp, d, a = _pr_schritt(None)
    lauf = _laufend(sp, a)
    with pytest.raises(dienst.Abgelehnt, match="Ungültige Pull-Request-Nummer"):
        d.lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=8.0, kopf_commit=KOPF))
    assert all("pr_nr" not in x.ausgabe for x in sp.laeufe(a.id))
    d.lauf_ergebnis(a.id, lauf.id, voll("pull-request", pr_nr=8, kopf_commit=KOPF))
    d.pr_gemergt(a.id, MERGE, 8, kopf=KOPF)
    assert _zustand(sp, lauf) is LaufZustand.ANGENOMMEN
    neu = sp.aufgaben[a.id]
    assert (neu.schritt, neu.merge_commit, neu.pr_nr) == ("deploy-integration", MERGE, 8)
