# SPDX-License-Identifier: EUPL-1.2
"""B4c P2, W2 (plan-b4c-p23 §2.1, E1, E4, E16): `Dienst.rohdaten_planung` liefert die
Quellen der Planungs- und Fehlerschritte aus dem Stand der Aufgabe (A578, A580, A597, A599)."""

import json
from typing import Any

from schwabencode_kern.befund import Befund, BefundSatz, Schwere, Status, als_dict
from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import Aufgabe, Lauf
from schwabencode_kern.kommentar import plan_als_markdown
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand
from tests.hilfen.ausgabe import voll
from tests.hilfen.speicher import MemSpeicher

ANG = LaufZustand.ANGENOMMEN


def _neu(schritt: str, **kw: Any) -> tuple[Dienst, MemSpeicher, Aufgabe]:
    sp = MemSpeicher()
    a = sp.aufgabe_neu(Aufgabe(id=0, schritt=schritt, issue_nr=5, titel="T", **kw))
    return Dienst(sp), sp, a


def _lauf(
    sp: MemSpeicher,
    a: Aufgabe,
    schritt: str,
    zustand: LaufZustand = ANG,
    *,
    art: LaufArt = LaufArt.KI,
    grund: str = "",
    ausgabe: dict[str, Any] | None = None,
    runde: int = 0,
) -> Lauf:
    if ausgabe is None:
        ausgabe = {} if art is LaufArt.UEBERSPRUNGEN else voll(schritt)
    return sp.lauf_anlegen(
        Lauf(0, a.id, schritt, art, zustand, runde=runde, grund=grund, ausgabe=ausgabe)
    )


def _json(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, indent=2)


def _satz(
    a: Aufgabe, abdruck: str, status: Status, *, runde: int = 1, quelle: str = ""
) -> BefundSatz:
    b = Befund(
        "falsche_behauptung", Schwere.WARNUNG, "behauptungen", None, "t", "s", "f", "v", None
    )
    return BefundSatz(a.id, 1, (), abdruck, runde, quelle or "plan-review", b, None, status)


def test_vorgaengerlauf_als_json_des_letzten_angenommenen() -> None:
    d, sp, a = _neu("planentwurf")
    _lauf(sp, a, "erkundung", ausgabe={**voll("erkundung"), "zusammenfassung": "alt"})
    neu = {**voll("erkundung"), "zusammenfassung": "neu"}
    _lauf(sp, a, "erkundung", ausgabe=neu)
    _lauf(sp, a, "erkundung", LaufZustand.ERGEBNIS, ausgabe={**neu, "zusammenfassung": "offen"})
    assert d.rohdaten_planung(a.id)["erkundung"] == _json(neu)


def test_fehlender_vorgaenger_fehlt_als_schluessel() -> None:
    d, sp, a = _neu("planentwurf")
    _lauf(sp, a, "erkundung", LaufZustand.ERGEBNIS)
    _lauf(sp, a, "erkundung", LaufZustand.FEHLGESCHLAGEN, ausgabe={})
    roh = d.rohdaten_planung(a.id)
    for k in ("erkundung", "sammlung", "ursache", "wege", "plan", "fehlerbericht"):
        assert k not in roh


def test_uebersprungener_vorgaenger_ist_leer_mit_grund() -> None:
    """E1, A597: 03 §7 überspringt `erkundung` bei trivial; `planentwurf` braucht sie als
    Pflichtquelle. „Übersprungen“ heißt leer mit Grund, nicht „fehlt“."""
    d, sp, a = _neu("planentwurf")
    _lauf(sp, a, "erkundung", art=LaufArt.UEBERSPRUNGEN, grund="trivial")
    _lauf(sp, a, "entscheidungen", art=LaufArt.UEBERSPRUNGEN, grund="keine offenen")
    roh = d.rohdaten_planung(a.id)
    assert roh["erkundung"] == "(übersprungen: trivial)"
    assert roh["entscheidungen"] == ""


def test_kette_f_quellen_aus_ihren_schritten() -> None:
    d, sp, a = _neu("f-validieren", kette=Kette.FEHLER, beschreibung="Absturz in `main.py`")
    for k in ("f-sammeln", "f-ursache", "f-wege"):
        _lauf(sp, a, k)
    roh = d.rohdaten_planung(a.id)
    assert roh["sammlung"] == _json(voll("f-sammeln"))
    assert roh["ursache"] == _json(voll("f-ursache"))
    assert roh["wege"] == _json(voll("f-wege"))
    assert roh["fehlerbericht"] == "T\n\nAbsturz in `main.py`"


def test_fehlerbericht_nur_in_der_kette_f() -> None:
    d, _, a = _neu("planentwurf", beschreibung="x")
    assert "fehlerbericht" not in d.rohdaten_planung(a.id)


def test_plan_aus_entwurf_vor_plan() -> None:
    entwurf = voll("planentwurf")
    plan = {**entwurf, "ziel": "Freigegeben"}
    d, _, a = _neu("plan-review", plan_entwurf=entwurf, plan=plan)
    assert d.rohdaten_planung(a.id)["plan"] == plan_als_markdown(entwurf)
    d2, _, a2 = _neu("plan-review", plan=plan)
    assert d2.rohdaten_planung(a2.id)["plan"] == plan_als_markdown(plan)


def test_entscheidungen_als_json_der_antworten_sonst_leer() -> None:
    d, sp, a = _neu("plankorrektur")
    assert d.rohdaten_planung(a.id)["entscheidungen"] == ""
    _lauf(sp, a, "entscheidungen")
    antworten = voll("entscheidungen")["antworten"]
    assert d.rohdaten_planung(a.id)["entscheidungen"] == _json(antworten)


def test_zurueckweisung_haengt_am_schritt() -> None:
    """E16: plankorrektur ← plan-freigabe, f-wege ← f-freigabe, f-ursache ← f-ursache."""
    for schritt, quelle, kette in (
        ("plankorrektur", "plan-freigabe", Kette.HAUPT),
        ("f-wege", "f-freigabe", Kette.FEHLER),
        ("f-ursache", "f-ursache", Kette.FEHLER),
    ):
        d, sp, a = _neu(schritt, kette=kette)
        assert d.rohdaten_planung(a.id)["zurueckweisung"] == ""
        z = LaufZustand.ZURUECKGEWIESEN
        _lauf(sp, a, quelle, z, art=LaufArt.MENSCH, grund="alt", ausgabe={})
        _lauf(sp, a, quelle, z, art=LaufArt.MENSCH, grund="Schritt 2 fehlt", ausgabe={})
        assert d.rohdaten_planung(a.id)["zurueckweisung"] == "Schritt 2 fehlt", schritt


def test_zurueckweisung_eines_fremden_schritts_zaehlt_nicht() -> None:
    d, sp, a = _neu("plankorrektur")
    z = LaufZustand.ZURUECKGEWIESEN
    _lauf(sp, a, "plan-review", z, art=LaufArt.MENSCH, grund="falsch", ausgabe={})
    assert d.rohdaten_planung(a.id)["zurueckweisung"] == ""


def test_befunde_belegt_nur_sperrende_plan_saetze_der_runde() -> None:
    d, sp, a = _neu("plankorrektur", plan_runde=2)
    belegt = _satz(a, "p1", Status.BELEGT, runde=2)
    sp.befund_anlegen(belegt)
    sp.befund_anlegen(_satz(a, "p2", Status.VERMUTET, runde=2))
    sp.befund_anlegen(_satz(a, "p3", Status.BELEGT, runde=1))
    sp.befund_anlegen(_satz(a, "c1", Status.BELEGT, runde=2, quelle="audit:logik"))
    erwartet = [{"fingerabdruck": "p1", **als_dict(belegt.befund)}]
    assert d.rohdaten_planung(a.id)["befunde_belegt"] == _json(erwartet)


def test_befunde_belegt_leer_nach_zurueckweisung() -> None:
    """05 Z.148: nach einer Zurückweisung der Freigabe ist die Liste leer."""
    d, sp, a = _neu("plankorrektur", plan_runde=1)
    sp.befund_anlegen(_satz(a, "p1", Status.BELEGT))
    z = LaufZustand.ZURUECKGEWIESEN
    _lauf(sp, a, "plan-freigabe", z, art=LaufArt.MENSCH, grund="nein", ausgabe={})
    assert d.rohdaten_planung(a.id)["befunde_belegt"] == "[]"


def test_nur_lesend() -> None:
    d, sp, a = _neu("plankorrektur", plan_runde=1)
    _lauf(sp, a, "entscheidungen")
    d.rohdaten_planung(a.id)
    assert sp.aufgabe_sperren(a.id).version == a.version
    assert sp.outbox_zeilen(a.id) == ()


def test_umfeld_ohne_belegte_nach_zurueckweisung() -> None:
    """E4, A599: Nach einer Zurückweisung sieht Regel 10 dieselbe leere Liste wie die Quelle
    `befunde_belegt`. Eine Plankorrektur, die nur die Zurückweisung behandelt, wird angenommen,
    auch wenn die Runde belegte Plan-Befunde hat (Probe P4)."""
    d, sp, a = _neu("plankorrektur", plan_runde=1, plan_grenze=1, plan_entwurf=voll("planentwurf"))
    sp.befund_anlegen(_satz(a, "p1", Status.BELEGT))
    z = LaufZustand.ZURUECKGEWIESEN
    _lauf(sp, a, "plan-freigabe", z, art=LaufArt.MENSCH, grund="nein", ausgabe={})
    aenderungen = [{"anlass": "zurueckweisung", "was": "Schritt 2 ergänzt."}]
    lauf = _lauf(sp, a, "plankorrektur", LaufZustand.LAEUFT, ausgabe={}, runde=1)
    d.lauf_ergebnis(a.id, lauf.id, voll("plankorrektur", aenderungen=aenderungen))
    nach = {x.id: x for x in sp.laeufe(a.id)}[lauf.id]
    assert nach.zustand is LaufZustand.ANGENOMMEN, nach.fehler
