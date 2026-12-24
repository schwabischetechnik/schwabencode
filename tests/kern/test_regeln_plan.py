# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-1): die Programmregeln für jeden Plan (05 §8: 1 `lueckenlos`, 3
`pfade-ohne-ausbruch`, 4 `empfehlung-ist-optionstitel`, 18 `rot-nur-nachstelltest`) und die
Zusatzregel 6 `sperrliste-braucht-beweis` von `planentwurf` (05 Z.365); A210–A214.

Bindung: `planentwurf` = 1, 3, 4, 6, 18 (Plan an der Wurzel), `plankorrektur` = 1, 3, 4, 18 (Plan
unter `plan`), `f-validieren` = 1, 3, 4, 18 je Fixplan unter `validierungen[].fixplan`.
In `_planregeln` folgt jeweils nach Regel 18 noch `befehl-bekannt` (A1461). Die Basis
jedes Falls ist schemagültig und verletzt nur die eine Regel des Falls."""

import copy
import re
from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen, validieren
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, _schein, voll
from tests.hilfen.speicher import MemSpeicher

# K10 (A800): die Laufkennungen mit KI-Weg, über die die Tests dieser Datei entscheiden.
KI_WEGE = frozenset({"plan-review"})

ENTW = Akteur(Rolle.ENTWICKLER)
PLANREGELN = [
    "lueckenlos",
    "pfade-ohne-ausbruch",
    "empfehlung-ist-optionstitel",
    "rot-nur-nachstelltest",
    "befehl-bekannt",
]
UMFELD = {"befehle": frozenset({"test", "lint"})}  # die Befehle der Schein-Pläne


def _gueltig(ordner: str, ausgabe: dict[str, Any]) -> dict[str, Any]:
    """Prüfaussage jedes Falls: die Ausgabe ist schemagültig (gemessen mit dem Schemaprüfer)."""
    assert validieren(_aufgeloest(ordner), ausgabe) == [], ordner
    return ausgabe


def _plan() -> dict[str, Any]:
    """Der berichtigte Schein von `planentwurf`: zwei Schritte, Schritt 1 `nachstelltest` rot."""
    return _gueltig("planentwurf", voll("planentwurf"))


def _mit_entscheidung() -> dict[str, Any]:
    return _gueltig("planentwurf", _schein("planentwurf", "antwort.offene-entscheidung.json"))


# Je Regel: (Name, gültige Ausgabe, gebrochene Ausgabe) für `planentwurf`.
def _p01(plan: dict[str, Any]) -> None:
    plan["schritte"][1]["nr"] = 3  # Schritte 1 und 3: Lücke


def _p03_hoch(plan: dict[str, Any]) -> None:
    plan["schritte"][1]["dateien"] = ["../x.py"]


def _p03_wurzel(plan: dict[str, Any]) -> None:
    plan["schritte"][1]["dateien"] = ["/etc/x"]


def _p18(plan: dict[str, Any]) -> None:
    plan["schritte"][1]["beweis"]["erwartet"] = "rot"  # Schritt `aenderung` mit `rot`


def _p06(plan: dict[str, Any]) -> None:
    plan["sperrliste"] = ["datenbank"]
    for k in plan["akzeptanzkriterien"]:
        k["beweis"] = None


def _gebrochen(aendern: Any, basis: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = copy.deepcopy(basis if basis is not None else _plan())
    aendern(plan)
    return _gueltig("planentwurf", plan)


def _p04() -> dict[str, Any]:
    plan = _mit_entscheidung()
    e = plan["offene_entscheidungen"][0]
    e["optionen"] = [{"titel": "A", "folge": "a"}, {"titel": "B", "folge": "b"}]
    e["empfehlung"] = "C"
    return _gueltig("planentwurf", plan)


FAELLE = {
    "P01": ("lueckenlos", lambda: _gebrochen(_p01)),
    "P03-hoch": ("pfade-ohne-ausbruch", lambda: _gebrochen(_p03_hoch)),
    "P03-wurzel": ("pfade-ohne-ausbruch", lambda: _gebrochen(_p03_wurzel)),
    "P04": ("empfehlung-ist-optionstitel", _p04),
    "P06": ("sperrliste-braucht-beweis", lambda: _gebrochen(_p06)),
    "P18": ("rot-nur-nachstelltest", lambda: _gebrochen(_p18)),
}


# --- Tabellenfälle, ohne Dienst ---------------------------------------------------------------


def test_bindung_je_schritt() -> None:
    def namen(kennung: str) -> list[str]:
        return [name for name, _ in PROGRAMMREGELN[kennung]]

    assert namen("planentwurf") == [*PLANREGELN[:3], "sperrliste-braucht-beweis", *PLANREGELN[3:]]
    assert namen("plankorrektur")[:5] == PLANREGELN
    # Dahinter die Fixplan-Regeln 15 und 16 (A4o-3, tests/kern/test_regeln_fixplan.py).
    assert namen("f-validieren")[:5] == PLANREGELN
    # `plan-freigabe` trägt den Plan nur (A213).
    assert "plan-freigabe" not in PROGRAMMREGELN


def test_berichtigte_scheine_erfuellen_alle_regeln() -> None:
    for kennung, ausgabe in (
        ("planentwurf", _plan()),
        ("planentwurf", _mit_entscheidung()),
        ("plankorrektur", voll("plankorrektur")),
        ("f-validieren", voll("f-validieren")),
    ):
        for art in (LaufArt.KI, LaufArt.MENSCH):
            assert programmregeln_pruefen(kennung, ausgabe, art) == [], kennung


@pytest.mark.parametrize("fall", sorted(FAELLE))
def test_tabellenfall_planentwurf(fall: str) -> None:
    name, bauen = FAELLE[fall]
    fehler = programmregeln_pruefen("planentwurf", bauen(), LaufArt.KI)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith(f"Programmregel {name}: "), fehler


def test_pfad_mit_punkten_im_namen_ist_kein_ausbruch() -> None:
    """A211: `..` ist das Pfadsegment, nicht die Zeichenfolge."""
    plan = _plan()
    plan["schritte"][1]["dateien"] = ["src/a..b.py", "src/..versteckt/x.py"]
    assert programmregeln_pruefen("planentwurf", _gueltig("planentwurf", plan), LaufArt.KI) == []


def test_empfehlung_gleich_optionstitel_ist_gueltig() -> None:
    plan = _p04()
    plan["offene_entscheidungen"][0]["empfehlung"] = "B"
    assert programmregeln_pruefen("planentwurf", plan, LaufArt.KI) == []


def test_sperrliste_mit_einem_beweis_ist_gueltig() -> None:
    plan = _gebrochen(_p06)
    plan["akzeptanzkriterien"][1]["beweis"] = {
        "befehl": "lint",
        "argumente": [],
        "erwartet": "gruen",
    }
    assert programmregeln_pruefen("planentwurf", _gueltig("planentwurf", plan), LaufArt.KI) == []


@pytest.mark.parametrize("fall", ["P01", "P03-hoch", "P04", "P18"])
def test_tabellenfall_plankorrektur_plan_unter_plan(fall: str) -> None:
    name, bauen = FAELLE[fall]
    ausgabe = _gueltig("plankorrektur", {**voll("plankorrektur"), "plan": bauen()})
    fehler = programmregeln_pruefen("plankorrektur", ausgabe, LaufArt.KI)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith(f"Programmregel {name}: plan: "), fehler


def test_tabellenfall_fixplan_und_fehlendes_feld() -> None:
    ausgabe = _fixplan_mit_mittlerem_schritt("rot")
    fehler = programmregeln_pruefen("f-validieren", ausgabe, LaufArt.KI)
    assert len(fehler) == 1 and "rot-nur-nachstelltest" in fehler[0], fehler
    assert "validierungen[0].fixplan" in fehler[0]
    assert (
        programmregeln_pruefen("f-validieren", _fixplan_mit_mittlerem_schritt("gruen"), LaufArt.KI)
        == []
    )
    # Antwort je Frage des Ausführers ohne `validierungen`: leer erfüllt (A212).
    assert programmregeln_pruefen("f-validieren", {}, LaufArt.KI) == []


# --- `befehl-bekannt` (A1315, A775, A776), Tabellenfälle mit Umfeld ----------------------------


def _fehler(kennung: str, ausgabe: dict[str, Any], umfeld: dict[str, Any] | None) -> list[str]:
    return programmregeln_pruefen(kennung, _gueltig(kennung, ausgabe), LaufArt.KI, umfeld)


@pytest.mark.parametrize("wo", ["schritte", "akzeptanzkriterien"])
def test_befehl_nicht_in_projekt_toml(wo: str) -> None:
    plan = _plan()
    plan[wo][1]["beweis"]["befehl"] = "deploy"
    fehler = _fehler("planentwurf", plan, UMFELD)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith("Programmregel befehl-bekannt: "), fehler
    assert re.search(r"'deploy'", fehler[0]), fehler


@pytest.mark.parametrize(
    ("wo", "was"), [("schritte", "Schritt"), ("akzeptanzkriterien", "Akzeptanzkriterium")]
)
def test_befehl_im_ersten_eintrag_abgelehnt(wo: str, was: str) -> None:
    plan = _plan()
    plan[wo][0]["beweis"]["befehl"] = "deploy"
    fehler = _fehler("planentwurf", plan, UMFELD)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith("Programmregel befehl-bekannt: "), fehler
    assert re.search(rf"{was} 1: 'deploy'", fehler[0]), fehler


def test_zweiter_fixplan_geprueft() -> None:
    ausgabe = voll("f-validieren")
    ausgabe["validierungen"][1]["fixplan"]["akzeptanzkriterien"][1]["beweis"]["befehl"] = "deploy"
    fehler = _fehler("f-validieren", ausgabe, UMFELD)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith("Programmregel befehl-bekannt: validierungen[1].fixplan: "), fehler
    assert re.search(r"Akzeptanzkriterium 2: 'deploy'", fehler[0]), fehler


def test_erster_verletzter_fixplan_wird_gemeldet() -> None:
    """A1462: gemeldet wird der erste Plan mit einem Verstoß."""
    ausgabe = voll("f-validieren")
    for v in ausgabe["validierungen"]:
        v["fixplan"]["akzeptanzkriterien"][1]["beweis"]["befehl"] = "deploy"
    fehler = _fehler("f-validieren", ausgabe, UMFELD)
    assert len(fehler) == 1, fehler
    assert fehler[0].startswith("Programmregel befehl-bekannt: validierungen[0].fixplan: "), fehler
    assert "validierungen[1]" not in fehler[0], fehler


def test_alle_verstoesse_gemeinsam() -> None:
    plan = _plan()
    plan["schritte"][1]["beweis"]["befehl"] = "deploy"
    plan["akzeptanzkriterien"][1]["beweis"]["befehl"] = "deploy"
    fehler = _fehler("planentwurf", plan, UMFELD)
    erwartet = "Programmregel befehl-bekannt: Befehl ohne Eintrag in [befehle]: "
    erwartet += "Schritt 2: 'deploy', Akzeptanzkriterium 2: 'deploy'"
    assert fehler == [erwartet], fehler


def test_befehl_am_arbeitsort_nicht_erlaubt() -> None:
    """Nicht leere Menge `befehle`, der Befehl steht nicht darin: die Regel fällt auf keine feste
    Liste zurück (etwa die Pflichtnamen, 05 Z.308)."""
    fehler = _fehler("planentwurf", _plan(), {"befehle": frozenset({"test"})})
    assert len(fehler) == 1 and re.search(r"'lint'", fehler[0]), fehler


def test_bekannter_befehl_ist_gueltig() -> None:
    """Gegenfall zu jeder Ablehnung; ein Kriterium ohne Beweis zählt nicht (A775)."""
    plan = _plan()
    plan["akzeptanzkriterien"][0]["beweis"] = None
    assert _fehler("planentwurf", plan, UMFELD) == []


def test_leere_menge_lehnt_jeden_befehl_ab() -> None:
    """A1457: die leere Menge `befehle` lehnt jeden Befehl ab, kein `befehle` ist leer erfüllt."""
    fehler = _fehler("planentwurf", _plan(), {"befehle": frozenset()})
    assert len(fehler) == 1 and re.search(r"'test'", fehler[0]), fehler


@pytest.mark.parametrize("umfeld", [None, {}, {"frage": "minimal"}])
def test_ohne_befehle_im_umfeld_leer_erfuellt(umfeld: dict[str, Any] | None) -> None:
    plan = _plan()
    plan["schritte"][1]["beweis"]["befehl"] = "deploy"
    assert _fehler("planentwurf", plan, umfeld) == []


def test_plankorrektur_und_fixplan_pruefen_befehle() -> None:
    korrektur, fixplan = voll("plankorrektur"), voll("f-validieren")
    korrektur["plan"]["akzeptanzkriterien"][1]["beweis"]["befehl"] = "deploy"
    fixplan["validierungen"][0]["fixplan"]["akzeptanzkriterien"][1]["beweis"]["befehl"] = "deploy"
    for kennung, ausgabe, wo in (
        ("plankorrektur", korrektur, "plan: "),
        ("f-validieren", fixplan, "validierungen[0].fixplan: "),
    ):
        fehler = _fehler(kennung, ausgabe, UMFELD)
        assert len(fehler) == 1, fehler
        assert fehler[0].startswith(f"Programmregel befehl-bekannt: {wo}"), fehler


# --- Dienstfälle ------------------------------------------------------------------------------


def _aufgabe(sp: MemSpeicher, schritt: str, kette: Kette = Kette.HAUPT) -> Aufgabe:
    return sp.aufgabe_neu(Aufgabe(id=0, kette=kette, schritt=schritt, issue_nr=5, plan_runde=1))


def _ki_lauf(sp: MemSpeicher, a: Aufgabe) -> Lauf:
    return sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt=a.schritt,
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=aktuelle_runde(a, a.schritt),
        )
    )


def _jetzt(sp: MemSpeicher, lauf: Lauf) -> Lauf:
    return next(x for x in sp.laeufe(lauf.aufgabe_id) if x.id == lauf.id)


def _ki_abgelehnt(schritt: str, ausgabe: dict[str, Any], name: str) -> None:
    """Dienstfall über `lauf_ergebnis` (KI): abgelehnt, der Lauf bleibt `laeuft`, die Aufgabe ist
    unverändert, der Fehlertext nennt „Programmregel“ und den Regelnamen."""
    sp = MemSpeicher()
    a = _aufgabe(sp, schritt)
    lauf = _ki_lauf(sp, a)
    vorher = sp.aufgaben[a.id]
    with pytest.raises(Abgelehnt) as fehler:
        Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, ausgabe)
    text = str(fehler.value)
    assert "Programmregel" in text and name in text, text
    assert _jetzt(sp, lauf).zustand is LaufZustand.LAEUFT
    assert _jetzt(sp, lauf).ausgabe == {}
    assert sp.aufgaben[a.id] == vorher


def _ki_angenommen(schritt: str, ausgabe: dict[str, Any]) -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp, schritt)
    lauf = _ki_lauf(sp, a)
    Dienst(sp, ki_wege=KI_WEGE).lauf_ergebnis(a.id, lauf.id, ausgabe)
    assert _jetzt(sp, lauf).zustand is LaufZustand.ANGENOMMEN
    assert sp.aufgaben[a.id].schritt != schritt


@pytest.mark.parametrize("fall", sorted(FAELLE))
def test_dienstfall_planentwurf_ki(fall: str) -> None:
    name, bauen = FAELLE[fall]
    _ki_abgelehnt("planentwurf", bauen(), name)


def test_basis_planentwurf_wird_angenommen() -> None:
    _ki_angenommen("planentwurf", _plan())
    _ki_angenommen("planentwurf", _mit_entscheidung())


def test_leere_sperrliste_bei_planentwurf_nicht_abgelehnt() -> None:
    """Gegenfall Regel 6: leere `sperrliste`, beide Kriterien ohne Beweis."""
    plan = _gebrochen(_p06)
    plan["sperrliste"] = []
    _ki_angenommen("planentwurf", _gueltig("planentwurf", plan))


def test_p06_bei_plankorrektur_angenommen() -> None:
    """Gegenfall Regel 6: derselbe Plan wie P06 wird bei `plankorrektur` angenommen (05 Z.393)."""
    ausgabe = _gueltig("plankorrektur", {**voll("plankorrektur"), "plan": _gebrochen(_p06)})
    _ki_angenommen("plankorrektur", ausgabe)


def test_regel_1_bei_plankorrektur_ki() -> None:
    ausgabe = _gueltig("plankorrektur", {**voll("plankorrektur"), "plan": _gebrochen(_p01)})
    _ki_abgelehnt("plankorrektur", ausgabe, "lueckenlos")


def test_regel_1_ueber_handergebnis() -> None:
    """Menschenweg: abgelehnt, kein Lauf angelegt, Aufgabe unverändert."""
    sp = MemSpeicher()
    a = _aufgabe(sp, "planentwurf")
    vorher = sp.aufgaben[a.id]
    d = Dienst(sp, ki_wege=KI_WEGE)
    with pytest.raises(Abgelehnt) as fehler:
        d.handergebnis(ENTW, a.id, _gebrochen(_p01), nutzer="anna")
    text = str(fehler.value)
    assert "Programmregel" in text and "lueckenlos" in text, text
    assert sp.laeufe(a.id) == ()
    assert sp.aufgaben[a.id] == vorher
    d.handergebnis(ENTW, a.id, _plan(), nutzer="anna")  # die Basis wird angenommen
    assert sp.aufgaben[a.id].schritt != "planentwurf"


def _fixplan_mit_mittlerem_schritt(erwartet: str) -> dict[str, Any]:
    """`f-validieren` (Schein gesamt.json, A255) mit drei Schritten im ersten Weg: der MITTLERE ist
    `aenderung` mit `erwartet`; der letzte bleibt `gruen` mit demselben Befehl (Regel 16 bleibt
    unberührt)."""
    ausgabe = voll("f-validieren")
    schritte = ausgabe["validierungen"][0]["fixplan"]["schritte"]
    assert len(schritte) == 2 and schritte[1]["beweis"]["erwartet"] == "gruen"
    mitte = {**copy.deepcopy(schritte[1]), "nr": 2, "ziel": "Zwischenschritt"}
    mitte["beweis"]["erwartet"] = erwartet
    letzter = {**copy.deepcopy(schritte[1]), "nr": 3}
    ausgabe["validierungen"][0]["fixplan"]["schritte"] = [schritte[0], mitte, letzter]
    return _gueltig("f-validieren", ausgabe)


def test_regel_18_am_fixplan_ueber_handergebnis() -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp, "f-validieren", Kette.FEHLER)
    vorher = sp.aufgaben[a.id]
    d = Dienst(sp, ki_wege=KI_WEGE)
    with pytest.raises(Abgelehnt) as fehler:
        d.handergebnis(ENTW, a.id, _fixplan_mit_mittlerem_schritt("rot"), nutzer="anna")
    text = str(fehler.value)
    assert "Programmregel" in text and "rot-nur-nachstelltest" in text, text
    assert sp.laeufe(a.id) == ()
    assert sp.aufgaben[a.id] == vorher
    d.handergebnis(ENTW, a.id, _fixplan_mit_mittlerem_schritt("gruen"), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-freigabe"
