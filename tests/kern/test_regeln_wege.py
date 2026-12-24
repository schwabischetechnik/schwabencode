# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4s-2b, Weg (a) der Entscheidung vom 10.12.2026): die Wege von `f-validieren`
(05 §10.F4, Z.521, Z.524). Das Schema bleibt unverändert; zwei Programmregeln über die Kennung:

- `eintrag-der-frage`: die Antwort auf eine Frage (`minimal`, `strukturell`) hat in
  `validierungen` genau einen Eintrag, dessen `art` die Kennung der Frage ist. Die Frage reicht der
  Haken des Ausführers als `umfeld["frage"]` herein (A253, A255).
- `wege-arten`: die ganze Ausgabe hat genau einen Eintrag `minimal` und einen `strukturell`
  (dieselbe Funktion wie bei `f-wege`, A252). Sie gilt im Dienst (`_ausgabe_pruefen`) und bei der
  Gesamtprüfung des Ausführers (Frage `None`).

Die Schein-Antworten je Frage sind `minimal.json` und `strukturell.json`, die ganze Ausgabe ist
`gesamt.json`. Jeder gebrochene Fall ist schemagültig (gemessen) und verletzt genau eine Regel."""

from typing import Any

import pytest

from schwabencode_kern.dienst import Abgelehnt, Akteur, Dienst
from schwabencode_kern.kette import Aufgabe, Lauf, aktuelle_runde
from schwabencode_kern.schema import PROGRAMMREGELN, programmregeln_pruefen, validieren
from schwabencode_kern.zustand import Kette, LaufArt, LaufZustand, Rolle
from tests.hilfen.ausgabe import _aufgeloest, _schein, voll
from tests.hilfen.haken import Skript, ausfuehren_mit, bruecke
from tests.hilfen.speicher import MemSpeicher

ENTW = Akteur(Rolle.ENTWICKLER)
JE_FRAGE = "eintrag-der-frage"
GESAMT = "wege-arten"


def _gueltig(ausgabe: dict[str, Any]) -> dict[str, Any]:
    assert validieren(_aufgeloest("f-validieren"), ausgabe) == []
    return ausgabe


def _mit(*arten: str) -> dict[str, Any]:
    """Eine schemagültige Ausgabe mit den Einträgen `arten`, je mit dem vollständigen Eintrag aus
    `minimal.json` (der Fixplan erfüllt die Regeln 1, 3, 4, 18, 15, 16)."""
    return _gueltig(
        {
            "validierungen": [
                {**_schein("f-validieren", "minimal.json")["validierungen"][0], "art": art}
                for art in arten
            ]
        }
    )


def _pruefen(ausgabe: dict[str, Any], frage: str | None = None) -> list[str]:
    umfeld = {"frage": frage} if frage is not None else None
    return programmregeln_pruefen("f-validieren", ausgabe, LaufArt.KI, umfeld)


# --- Tabellenfälle, ohne Dienst ---------------------------------------------------------------


def test_bindung() -> None:
    namen = [name for name, _ in PROGRAMMREGELN["f-validieren"]]
    assert namen[5:7] == [JE_FRAGE, GESAMT]
    assert [name for name, _ in PROGRAMMREGELN["f-wege"]] == [GESAMT]


def test_scheine_erfuellen_alle_regeln() -> None:
    """Die ganze Ausgabe ohne Frage, die Antworten je Frage mit ihrer Frage; die Fixplan-Regeln
    (1, 3, 4, 18, 15, 16) gelten für beide Einträge."""
    gesamt = _gueltig(_schein("f-validieren", "gesamt.json"))
    assert [v["art"] for v in gesamt["validierungen"]] == ["minimal", "strukturell"]
    assert gesamt == voll("f-validieren")
    for art in (LaufArt.KI, LaufArt.MENSCH):
        assert programmregeln_pruefen("f-validieren", gesamt, art) == []
    for frage in ("minimal", "strukturell"):
        assert _pruefen(_gueltig(_schein("f-validieren", f"{frage}.json")), frage) == []


@pytest.mark.parametrize(
    "arten",
    [("minimal", "minimal"), ("strukturell", "strukturell"), ("minimal",), ("strukturell",), ()],
)
def test_tabellenfall_ganze_ausgabe(arten: tuple[str, ...]) -> None:
    fehler = _pruefen(_mit(*arten))
    assert len(fehler) == 1 and fehler[0].startswith(f"Programmregel {GESAMT}: "), fehler
    assert "validierungen" in fehler[0]
    assert _pruefen(_mit("strukturell", "minimal")) == []  # die Reihenfolge ist frei


@pytest.mark.parametrize(
    ("frage", "arten"),
    [
        ("minimal", ("strukturell",)),
        ("strukturell", ("minimal",)),
        ("minimal", ("minimal", "strukturell")),
        ("minimal", ("minimal", "minimal")),
        ("strukturell", ()),
    ],
)
def test_tabellenfall_je_frage(frage: str, arten: tuple[str, ...]) -> None:
    """Je Frage greift nur `eintrag-der-frage`; `wege-arten` gilt erst für die ganze Ausgabe."""
    fehler = _pruefen(_mit(*arten), frage)
    assert len(fehler) == 1 and fehler[0].startswith(f"Programmregel {JE_FRAGE}: "), fehler
    assert frage in fehler[0]
    assert _pruefen(_mit(frage), frage) == []


def test_ohne_validierungen_leer_erfuellt() -> None:
    """Das Pflichtfeld prüft das Schema (A212, A255)."""
    assert _pruefen({}) == [] == _pruefen({}, "minimal")


# --- Dienstfälle: `_ausgabe_pruefen` ----------------------------------------------------------


def _aufgabe(sp: MemSpeicher) -> Aufgabe:
    return sp.aufgabe_neu(
        Aufgabe(id=0, kette=Kette.FEHLER, schritt="f-validieren", issue_nr=5, plan_runde=1)
    )


GEBROCHEN = {
    "nur-minimal": ("minimal",),
    "zweimal-minimal": ("minimal", "minimal"),
    "zweimal-strukturell": ("strukturell", "strukturell"),
}


@pytest.mark.parametrize("fall", sorted(GEBROCHEN))
def test_dienstfall_lauf_ergebnis(fall: str) -> None:
    """KI-Weg: abgelehnt, nicht repariert (A250); der Lauf bleibt `laeuft` ohne Ausgabe."""
    sp = MemSpeicher()
    a = _aufgabe(sp)
    lauf = sp.lauf_anlegen(
        Lauf(
            id=0,
            aufgabe_id=a.id,
            schritt="f-validieren",
            art=LaufArt.KI,
            zustand=LaufZustand.LAEUFT,
            runde=aktuelle_runde(a, "f-validieren"),
        )
    )
    vorher = sp.aufgaben[a.id]
    d = Dienst(sp)
    with pytest.raises(Abgelehnt, match=f"Programmregel {GESAMT}"):
        d.lauf_ergebnis(a.id, lauf.id, _mit(*GEBROCHEN[fall]))
    jetzt = next(x for x in sp.laeufe(a.id) if x.id == lauf.id)
    assert (jetzt.zustand, jetzt.ausgabe) == (LaufZustand.LAEUFT, {})
    assert sp.aufgaben[a.id] == vorher
    d.lauf_ergebnis(a.id, lauf.id, voll("f-validieren"))
    assert sp.aufgaben[a.id].schritt == "f-freigabe"


@pytest.mark.parametrize("fall", sorted(GEBROCHEN))
def test_dienstfall_handergebnis(fall: str) -> None:
    sp = MemSpeicher()
    a = _aufgabe(sp)
    d = Dienst(sp)
    with pytest.raises(Abgelehnt, match=f"Programmregel {GESAMT}"):
        d.handergebnis(ENTW, a.id, _mit(*GEBROCHEN[fall]), nutzer="anna")
    assert sp.laeufe(a.id) == ()
    d.handergebnis(ENTW, a.id, voll("f-validieren"), nutzer="anna")
    assert sp.aufgaben[a.id].schritt == "f-freigabe"


# --- Haken-Fall: dieselben Regeln im Ausführer ------------------------------------------------


def test_haken_lehnt_die_falsche_antwort_je_frage_ab_und_repariert() -> None:
    """Die erste Antwort auf `minimal` trägt beide Wege, die erste auf `strukturell` den Weg
    `minimal`: je Frage lehnt `eintrag-der-frage` ab, die Reparatur nennt die Regel; zusammen-
    geführt ergibt sich die ganze Ausgabe, die die Gesamtprüfung (`wege-arten`) besteht."""
    minimal = _schein("f-validieren", "minimal.json")
    strukturell = _schein("f-validieren", "strukturell.json")
    gw = Skript(voll("f-validieren"), minimal, minimal, strukturell)
    erg = ausfuehren_mit("f-validieren", gw, bruecke("f-validieren"))
    assert gw.namen == ["minimal", "minimal", "strukturell", "strukturell"]
    for nr, frage in ((1, "minimal"), (3, "strukturell")):
        reparatur = gw.aufrufe[nr][-1].inhalt
        assert f"Programmregel {JE_FRAGE}" in reparatur and frage in reparatur, reparatur
        assert GESAMT not in reparatur
    assert erg.ausgabe == voll("f-validieren")


def test_haken_gesamtpruefung_ohne_frage() -> None:
    """Die Gesamtprüfung ruft den Haken mit `None` (A232): dann gilt `wege-arten`."""
    haken = bruecke("f-validieren")
    fehler = haken(_mit("minimal", "minimal"), None, {})
    assert len(fehler) == 1 and GESAMT in fehler[0], fehler
    assert haken(voll("f-validieren"), None, {}) == []
    assert haken(_mit("minimal"), "minimal", {}) == []
