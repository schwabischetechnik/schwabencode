# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-2): Programmregeln 9 `genau-eine-antwort` (05 Z.386, `entscheidungen`),
10 `anlass-deckt-befunde-und-antworten` und 11 `beantwortete-nummern-entfernt` (05 Z.393,
`plankorrektur`) mit dem Umfeld aus dem Stand der Aufgabe (A215–A219).

Das Umfeld bildet der Dienst an `handergebnis`, `annehmen` und `lauf_ergebnis` aus dem Stand:
`offene` (Nummern des aktuellen Plans), `antworten` (beantwortete Nummern), `belegt`
(Fingerabdrücke der belegten Plan-Befunde der Runde), `zurueckgewiesen`."""

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern.befund import (
    BefundSatz,
    Dateiliste,
    Status,
    aus_dict,
    befunde_aus_behauptungen,
    behauptungen_pruefen,
    belegen,
    fingerabdruck,
)
from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen, validieren
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, _schein, voll
from tests.hilfen.befunde import befund_fuer
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"plan-review", "plankorrektur"})

LEITUNG = Akteur(Rolle.LEITUNG)
FP = fingerabdruck(befund_fuer(0), "plan")


def _gueltig(ordner: str, ausgabe: dict[str, Any]) -> dict[str, Any]:
    assert validieren(_aufgeloest(ordner), ausgabe) == [], ordner
    return ausgabe


def _antworten(*nummern: int, gewaehlt: str = "auf 40 Zeichen kürzen") -> dict[str, Any]:
    return _gueltig(
        "entscheidungen",
        {"antworten": [{"nr": n, "gewaehlt": gewaehlt, "anmerkung": None} for n in nummern]},
    )


def _plan_mit(*nummern: int) -> dict[str, Any]:
    """Der Schein mit offener Entscheidung, die Nummern der offenen Entscheidungen gesetzt."""
    plan = _schein("planentwurf", "antwort.offene-entscheidung.json")
    eintrag = plan["offene_entscheidungen"][0]
    plan["offene_entscheidungen"] = [{**copy.deepcopy(eintrag), "nr": n} for n in nummern]
    return _gueltig("planentwurf", plan)


def _korrektur(*anlaesse: str, offen: tuple[int, ...] = ()) -> dict[str, Any]:
    ausgabe = voll("plankorrektur")
    ausgabe["aenderungen"] = [{"anlass": x, "was": "eingearbeitet"} for x in anlaesse]
    ausgabe["plan"]["offene_entscheidungen"] = _plan_mit(*offen)["offene_entscheidungen"]
    return _gueltig("plankorrektur", ausgabe)


def _umfeld(**kw: Any) -> dict[str, Any]:
    return {"offene": (), "antworten": (), "belegt": (), "zurueckgewiesen": False, **kw}


# --- Tabellenfälle, ohne Dienst ---------------------------------------------------------------


def test_bindung() -> None:
    assert [n for n, _ in PROGRAMMREGELN["entscheidungen"]] == ["genau-eine-antwort"]
    assert [n for n, _ in PROGRAMMREGELN["plankorrektur"]][5:] == [
        "anlass-deckt-befunde-und-antworten",
        "beantwortete-nummern-entfernt",
    ]


def _regel9(ausgabe: dict[str, Any], umfeld: dict[str, Any] | None) -> list[str]:
    return programmregeln_pruefen("entscheidungen", ausgabe, LaufArt.MENSCH, umfeld)


def test_regel_9_tabelle() -> None:
    u = _umfeld(offene=(1, 2))
    assert _regel9(_antworten(1, 2), u) == []
    # P09: doppelte `nr`.
    p09 = _regel9(_antworten(1, 1, 2), u)
    assert len(p09) == 1 and "genau-eine-antwort" in p09[0] and "mehr als eine" in p09[0], p09
    # Eine offene Entscheidung ohne Antwort (auch: leere `antworten`).
    fehlt = _regel9(_antworten(1), u)
    assert len(fehlt) == 1 and "genau-eine-antwort" in fehlt[0] and "[2]" in fehlt[0], fehlt
    assert _regel9(_antworten(), u) != []
    # Ohne Umfeld (kein Stand) ist die Vollständigkeit leer erfüllt (A217), die Doppelung nicht.
    assert _regel9(_antworten(1), None) == []
    assert _regel9(_antworten(1, 1), None) != []


def test_regel_9b_eigene_verlangt_anmerkung() -> None:
    """Fall 9b: genau eine Antwort mit `gewaehlt` = `eigene` OHNE `anmerkung` (schemagültig)."""
    u = _umfeld(offene=(1,))
    ohne = _antworten(1, gewaehlt="eigene")
    fehler = _regel9(ohne, u)
    assert len(fehler) == 1, fehler
    assert "genau-eine-antwort" in fehler[0] and "anmerkung" in fehler[0], fehler
    leer = copy.deepcopy(ohne)
    leer["antworten"][0]["anmerkung"] = "  "
    assert _regel9(leer, u) != []
    mit = copy.deepcopy(ohne)
    mit["antworten"][0]["anmerkung"] = "Wir kürzen auf 30 Zeichen."
    assert _regel9(mit, u) == []


def test_regel_9c_gewaehlt_ist_option() -> None:
    u = _umfeld(offene=(1, 2), optionen={1: ["a"], 2: ["x"]})
    fehler = _regel9(_antworten(1, 2, gewaehlt="x"), u)
    assert len(fehler) == 1, fehler
    assert re.search(r"gewaehlt 'x' ist keine Option der Entscheidung 1$", fehler[0])


def test_regel_9c_optionstitel() -> None:
    u = _umfeld(offene=(1,), optionen={1: ["a", "x"]})
    assert _regel9(_antworten(1, gewaehlt="x"), u) == []


def test_regel_9c_eigene_mit_anmerkung() -> None:
    u = _umfeld(offene=(1,), optionen={1: ["a"]})
    mit = _antworten(1, gewaehlt="eigene")
    mit["antworten"][0]["anmerkung"] = "Auf 30 Zeichen begrenzen."
    assert _regel9(mit, u) == []


def test_regel_9c_ohne_optionen() -> None:
    assert _regel9(_antworten(1, gewaehlt="x"), _umfeld(offene=(1,))) == []


def test_regel_9c_leere_optionen_sind_nicht_fehlend() -> None:
    """A1481: Ein Plan ohne offene Entscheidungen liefert `{}`; das ist nicht das fehlende Feld."""
    fehler = _regel9(_antworten(1, gewaehlt="a"), _umfeld(offene=(), optionen={}))
    assert len(fehler) == 1 and "keine Option der Entscheidung 1" in fehler[0], fehler


def test_regel_9c_nummer_ohne_eintrag_hat_keine_option() -> None:
    """A1482: Eine Nummer ohne Eintrag in `optionen`: kein Titel passt."""
    u = _umfeld(offene=(1,), optionen={1: ["a"]})
    fehler = _regel9(_antworten(1, 2, gewaehlt="a"), u)
    assert len(fehler) == 1 and "Entscheidung 2" in fehler[0], fehler


def _regeln_pk(ausgabe: dict[str, Any], umfeld: dict[str, Any] | None) -> list[str]:
    return programmregeln_pruefen("plankorrektur", ausgabe, LaufArt.KI, umfeld)


def test_regel_10_tabelle() -> None:
    beide = _umfeld(antworten=(1,), belegt=(FP,))
    # Fall 10 (P10): `aenderungen` leer bei einem belegten Befund und einer Antwort.
    p10 = _regeln_pk(_korrektur(), beide)
    assert len(p10) == 1 and "anlass-deckt-befunde-und-antworten" in p10[0], p10
    assert FP in p10[0] and "entscheidung:1" in p10[0]
    # Fall 10a: nur die Antwort; Fall 10b: nur der belegte Befund.
    assert "entscheidung:1" in _regeln_pk(_korrektur(), _umfeld(antworten=(1,)))[0]
    assert FP in _regeln_pk(_korrektur(), _umfeld(belegt=(FP,)))[0]
    assert _regeln_pk(_korrektur(FP, "entscheidung:1"), beide) == []
    # Nach einer Zurückweisung zusätzlich `zurueckweisung`.
    zurueck = _umfeld(zurueckgewiesen=True)
    assert "zurueckweisung" in _regeln_pk(_korrektur(), zurueck)[0]
    assert _regeln_pk(_korrektur("zurueckweisung"), zurueck) == []
    # Ohne Mengen im Umfeld: leer erfüllt (A217).
    assert _regeln_pk(_korrektur(), None) == []


def test_regel_11_tabelle() -> None:
    """P11: Nr. 1 bleibt offen, obwohl beantwortet."""
    u = _umfeld(antworten=(1,))
    p11 = _regeln_pk(_korrektur("entscheidung:1", offen=(1,)), u)
    assert len(p11) == 1 and "beantwortete-nummern-entfernt" in p11[0] and "[1]" in p11[0], p11
    assert _regeln_pk(_korrektur("entscheidung:1", offen=(2,)), u) == []


# --- Dienstfälle ------------------------------------------------------------------------------


def _lauf(
    sp: MemSpeicher, a: Aufgabe, schritt: str, art: LaufArt, z: LaufZustand, **kw: Any
) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=schritt,
            art=art,
            zustand=z,
            runde=aktuelle_runde(a, schritt),
            **kw,
        )
    )


def _aufgabe(
    schritt: str,
    *,
    offene: tuple[int, ...] = (1,),
    antworten: tuple[int, ...] = (),
    belegt: bool = False,
    zurueckgewiesen: bool = False,
) -> tuple[MemSpeicher, Aufgabe]:
    """Eine Aufgabe in `schritt` mit angenommenem Plan (offene Nummern `offene`), auf Wunsch mit
    angenommenen Antworten, einem belegten Plan-Befund der Runde und einer zurückgewiesenen
    Freigabe."""
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, kette=Kette.HAUPT, schritt=schritt, issue_nr=5, plan_runde=1))
    angenommen = LaufZustand.ANGENOMMEN
    _lauf(sp, a, "planentwurf", LaufArt.KI, angenommen, ausgabe=_plan_mit(*offene))
    if antworten:
        _lauf(sp, a, "entscheidungen", LaufArt.MENSCH, angenommen, ausgabe=_antworten(*antworten))
    if belegt:
        satz = BefundSatz(a.id, 0, (), FP, 1, "plan-review", befund_fuer(0), None, Status.BELEGT)
        sp.befund_anlegen(satz)
    if zurueckgewiesen:
        _lauf(sp, a, "plan-freigabe", LaufArt.MENSCH, LaufZustand.ZURUECKGEWIESEN, grund="Nein")
    return sp, a


def test_stand_traegt_das_umfeld() -> None:
    sp, a = _aufgabe("plankorrektur", offene=(1, 2), antworten=(1, 2), belegt=True)
    s = Dienst(sp, ki_wege=KI_WEGE)._stand(a)
    assert s.offene_nummern == (1, 2)
    assert s.beantwortete_nummern == (1, 2) and s.beantwortete_entscheidungen == 2
    assert s.belegte_fingerabdruecke == (FP,) and s.belegt == 1
    assert s.plan_zurueckgewiesen is False
    ohne_plan = MemSpeicher()
    a2 = ohne_plan.aufgabe_neu(Aufgabe(id=0, kette=Kette.HAUPT, schritt="entscheidungen"))
    s2 = Dienst(ohne_plan, ki_wege=KI_WEGE)._stand(a2)
    assert (s2.offene_nummern, s2.beantwortete_nummern, s2.belegte_fingerabdruecke) == ((), (), ())


# B4d T4a (A1314, A1456–A1459): das Umfeld der Planschritte trägt `befehle` aus `planbefehle`
# (A1457: fehlt oder `None` heißt kein Eintrag, leer ist eine Menge; A1458: je Umfeld gelesen).
PLANSCHRITTE = ("planentwurf", "plankorrektur", "f-validieren")


@pytest.mark.parametrize("schritt", PLANSCHRITTE)
def test_umfeld_traegt_befehle(schritt: str) -> None:
    sp, a = _aufgabe("plankorrektur")
    d = Dienst(sp, ki_wege=KI_WEGE, planbefehle=lambda: frozenset({"test"}))
    umfeld = d._umfeld(a, schritt)
    assert umfeld is not None and umfeld["befehle"] == frozenset({"test"})


def test_umfeld_ohne_befehlsquelle_hat_keine_befehle() -> None:
    sp, a = _aufgabe("plankorrektur")
    for schritt in PLANSCHRITTE:
        for quelle in (None, lambda: None):
            umfeld = Dienst(sp, ki_wege=KI_WEGE, planbefehle=quelle)._umfeld(a, schritt)
            assert umfeld is not None and "befehle" not in umfeld
        leer = Dienst(sp, ki_wege=KI_WEGE, planbefehle=lambda: frozenset())._umfeld(a, schritt)
        assert leer is not None and leer["befehle"] == frozenset()


def test_umfeld_befehle_nur_fuer_die_planschritte() -> None:
    sp, a = _aufgabe("plankorrektur")
    gelesen: list[int] = []

    def quelle() -> frozenset[str]:
        gelesen.append(1)
        return frozenset({"test"})

    d = Dienst(sp, ki_wege=KI_WEGE, planbefehle=quelle)
    umfeld = d._umfeld(a, "entscheidungen")
    assert umfeld is not None and "befehle" not in umfeld
    assert d._umfeld(a, "triage") is None
    assert gelesen == []


def test_planbefehle_wird_je_umfeld_gelesen() -> None:
    sp, a = _aufgabe("plankorrektur")
    mengen = iter([frozenset({"test"}), frozenset({"lint"})])
    d = Dienst(sp, ki_wege=KI_WEGE, planbefehle=lambda: next(mengen))
    erstes, zweites = d._umfeld(a, "planentwurf"), d._umfeld(a, "planentwurf")
    assert erstes is not None and zweites is not None
    assert (erstes["befehle"], zweites["befehle"]) == (frozenset({"test"}), frozenset({"lint"}))


def test_stand_zurueckgewiesen_bis_zur_naechsten_plankorrektur() -> None:
    sp, a = _aufgabe("plankorrektur", zurueckgewiesen=True)
    assert Dienst(sp, ki_wege=KI_WEGE)._stand(a).plan_zurueckgewiesen is True
    _lauf(sp, a, "plankorrektur", LaufArt.KI, LaufZustand.ANGENOMMEN, ausgabe=_korrektur())
    assert Dienst(sp, ki_wege=KI_WEGE)._stand(a).plan_zurueckgewiesen is False


def _hand_abgelehnt(sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any], *stichworte: str) -> None:
    vorher = sp.aufgaben[a.id]
    laeufe = sp.laeufe(a.id)
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, ausgabe, nutzer="lena")
    text = str(fehler.value)
    assert "Programmregel" in text and all(s in text for s in stichworte), text
    assert sp.laeufe(a.id) == laeufe  # kein Lauf angelegt
    assert sp.aufgaben[a.id] == vorher


def test_regel_9c_ueber_handergebnis() -> None:
    sp, a = _aufgabe("entscheidungen")
    dienst = Dienst(sp, ki_wege=KI_WEGE)
    with pytest.raises(Abgelehnt, match="keine Option der Entscheidung"):
        dienst.handergebnis(LEITUNG, a.id, _antworten(1, gewaehlt="x"), nutzer="lena")


def test_regel_9_ueber_handergebnis() -> None:
    sp, a = _aufgabe("entscheidungen")
    _hand_abgelehnt(sp, a, _antworten(1, 1), "genau-eine-antwort")  # P09
    _hand_abgelehnt(sp, a, _antworten(), "genau-eine-antwort")  # keine Antwort
    _hand_abgelehnt(sp, a, _antworten(1, gewaehlt="eigene"), "genau-eine-antwort", "anmerkung")
    Dienst(sp, ki_wege=KI_WEGE).handergebnis(LEITUNG, a.id, _antworten(1), nutzer="lena")
    assert sp.aufgaben[a.id].schritt == "plankorrektur"


def test_regel_9_ueber_annehmen() -> None:
    """Lauf der Art `mensch` im Zustand `ergebnis` über die Testhilfe (im Betrieb legt ihn nur
    `handergebnis` an, und der nimmt sofort an)."""
    sp, a = _aufgabe("entscheidungen", offene=(1, 2))
    lauf = _lauf(
        sp, a, "entscheidungen", LaufArt.MENSCH, LaufZustand.ERGEBNIS, ausgabe=_antworten(1)
    )
    vorher = sp.aufgaben[a.id]
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).annehmen(LEITUNG, a.id, lauf.id, nutzer="lena")
    text = str(fehler.value)
    assert "Programmregel" in text and "genau-eine-antwort" in text, text
    assert next(x for x in sp.laeufe(a.id) if x.id == lauf.id).zustand is LaufZustand.ERGEBNIS
    assert sp.aufgaben[a.id] == vorher
    # Gegenprobe: dieselbe Antwort bei nur einer offenen Entscheidung wird angenommen.
    sp, a = _aufgabe("entscheidungen", offene=(1,))
    lauf = _lauf(
        sp, a, "entscheidungen", LaufArt.MENSCH, LaufZustand.ERGEBNIS, ausgabe=_antworten(1)
    )
    Dienst(sp, ki_wege=KI_WEGE).annehmen(LEITUNG, a.id, lauf.id, nutzer="lena")
    assert sp.aufgaben[a.id].schritt == "plankorrektur"


def _ki(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    """Der laufende KI-Lauf `plankorrektur` (nach einer Ablehnung derselbe), sonst ein neuer."""
    for x in sp.laeufe(a.id):
        if x.schritt == "plankorrektur" and x.zustand is LaufZustand.LAEUFT:
            return x
    return _lauf(sp, a, "plankorrektur", LaufArt.KI, LaufZustand.LAEUFT)


def _ki_abgelehnt(sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any], name: str) -> None:
    lauf = _ki(sp, a)
    vorher = sp.aufgaben[a.id]
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, ausgabe)
    text = str(fehler.value)
    assert "Programmregel" in text and name in text, text
    jetzt = next(x for x in sp.laeufe(a.id) if x.id == lauf.id)
    assert jetzt.zustand is LaufZustand.LAEUFT and jetzt.ausgabe == {}
    assert sp.aufgaben[a.id] == vorher


def _ki_angenommen(sp: MemSpeicher, a: Aufgabe, ausgabe: dict[str, Any]) -> None:
    lauf = _ki(sp, a)
    Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert next(x for x in sp.laeufe(a.id) if x.id == lauf.id).zustand is LaufZustand.ANGENOMMEN
    assert sp.aufgaben[a.id].schritt != "plankorrektur"


REGEL_10 = "anlass-deckt-befunde-und-antworten"


def test_regel_10_ueber_lauf_ergebnis() -> None:
    # Fall 10: beide Quellen, `aenderungen` leer.
    sp, a = _aufgabe("plankorrektur", antworten=(1,), belegt=True)
    _ki_abgelehnt(sp, a, _korrektur(), REGEL_10)
    _ki_angenommen(sp, a, _korrektur(FP, "entscheidung:1"))


def test_regel_10a_nur_antwort() -> None:
    sp, a = _aufgabe("plankorrektur", antworten=(1,))
    _ki_abgelehnt(sp, a, _korrektur(FP), REGEL_10)
    _ki_angenommen(sp, a, _korrektur("entscheidung:1"))


def test_regel_10b_nur_belegter_befund() -> None:
    sp, a = _aufgabe("plankorrektur", belegt=True)
    _ki_abgelehnt(sp, a, _korrektur("entscheidung:1"), REGEL_10)
    _ki_angenommen(sp, a, _korrektur(FP))


def test_regel_10_nach_zurueckweisung() -> None:
    sp, a = _aufgabe("plankorrektur", zurueckgewiesen=True)
    _ki_abgelehnt(sp, a, _korrektur(), REGEL_10)
    _ki_angenommen(sp, a, _korrektur("zurueckweisung"))


def test_regel_11_ueber_lauf_ergebnis() -> None:
    """P11: Nr. 1 bleibt offen, obwohl beantwortet (`gewaehlt` = `extern`)."""
    sp, a = _aufgabe("plankorrektur")
    _lauf(
        sp,
        a,
        "entscheidungen",
        LaufArt.MENSCH,
        LaufZustand.ANGENOMMEN,
        ausgabe=_antworten(1, gewaehlt="extern"),
    )
    _ki_abgelehnt(sp, a, _korrektur("entscheidung:1", offen=(1,)), "beantwortete-nummern-entfernt")
    _ki_angenommen(sp, a, _korrektur("entscheidung:1", offen=(2,)))


# --- Schein-Kette gegen das e2e-Testprojekt (A812) ---------------------------------------------

WURZEL = Path(__file__).resolve().parents[2]
TESTPROJEKT = WURZEL / "tests" / "hilfen" / "testprojekt"
SCHEIN = WURZEL / "tests" / "hilfen" / "schein"


def _testprojekt() -> Dateiliste:
    """Der Hauptzweig von `werkstatt/testprojekt`: dieselben Dateien wie
    `werkzeuge/forgejo_einrichten.py` `_testprojekt_dateien` (rglob, ohne `__pycache__`)."""
    pfade = {
        p.relative_to(TESTPROJEKT).as_posix(): p
        for p in TESTPROJEKT.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    return Dateiliste(pfade, lambda pfad: pfade[pfad].read_text(encoding="utf-8"))


def _belegt_je_runde() -> dict[str, set[str]]:
    """Die Fingerabdrücke, die Regel 10 im e2e auf dem KI-Weg je Runde verlangt, gebildet wie das
    Umfeld des Dienstes: die sperrenden Befunde aus den Behauptungen des Plans der Runde (Vorarbeit,
    `Dienst._vorarbeit` über `a.plan_entwurf`: Runde 1 der Schein-planentwurf, ab Runde 2 der Plan
    der Schein-plankorrektur) und die sperrenden Befunde der Schein-Antworten von plan-review nach
    der Belegprüfung (`belegen`)."""
    dateien = _testprojekt()
    gemeldet = [
        belegen(aus_dict(d), dateien)
        for datei in sorted((SCHEIN / "plan-review").glob("*.json"))
        for d in json.loads(datei.read_text(encoding="utf-8")).get("befunde", ())
    ]
    plaene = {"runde 1": voll("planentwurf"), "ab runde 2": voll("plankorrektur")["plan"]}
    return {
        runde: {
            fingerabdruck(b.befund, "plan")
            for b in [*befunde_aus_behauptungen(behauptungen_pruefen(plan, dateien)), *gemeldet]
            if b.status.sperrt
        }
        for runde, plan in plaene.items()
    }


def test_regel_10_schein_gegen_das_testprojekt() -> None:
    """A812: Die Schein-KI liest `befunde_belegt` nicht. Ihre plankorrektur nennt darum die
    Fingerabdrücke, die die Schein-Pläne gegen das e2e-Testprojekt erzeugen (dort fehlt README.md),
    und nur diese. Jede Runde hat einen sperrenden Befund, sonst ginge die Kette ohne plankorrektur
    zur plan-freigabe. Ändert sich die Menge der sperrenden Fingerabdrücke einer Runde, wird dieser
    Test rot, nicht erst S06a im e2e, und kein Fingerabdruck bleibt verwaist stehen."""
    je_runde = _belegt_je_runde()
    for runde, belegt in je_runde.items():
        assert belegt, f"{runde}: kein sperrender Befund gegen das Testprojekt"
    antwort = voll("plankorrektur")
    befund_anlaesse = {
        x["anlass"]
        for x in antwort["aenderungen"]
        if not x["anlass"].startswith("entscheidung:") and x["anlass"] != "zurueckweisung"
    }
    assert befund_anlaesse == set().union(*je_runde.values())
    for runde, belegt in je_runde.items():
        umfeld = _umfeld(belegt=tuple(sorted(belegt)))
        for art in (LaufArt.KI, LaufArt.MENSCH):
            assert programmregeln_pruefen("plankorrektur", antwort, art, umfeld) == [], (runde, art)
