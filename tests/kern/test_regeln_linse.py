# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-4): Regel 14 `urteil-passt-zur-linse` für `befund-linse` (05 §7 Schritt 3,
Tabelle Z.457–461; A232, A233). Die Linse steht nicht in der Ausgabe, sie ist die Frage der
Definition; der Haken des Ausführers bekommt die Fragekennung als zweites Argument und reicht sie
als `umfeld["frage"]` an die Regel (A253).

Kein Dienstfall: `befund-linse` ist kein Schritt der Kette (Kernplan A4o-4, review5 Befund 10)."""

from typing import Any

import pytest

from schwabencode_kern.ausfuehrer import AusgabeUngueltig
from schwabencode_kern.definition import laden
from schwabencode_kern.schema import (
    LINSEN_URTEILE,
    PROGRAMMREGELN,
    programmregeln_pruefen,
    validieren,
)
from schwabencode_kern.zustand import LaufArt
from tests.hilfen.ausgabe import _aufgeloest, _schein
from tests.hilfen.haken import SCHRITTE, Skript, ausfuehren_mit, bruecke

REGEL = "urteil-passt-zur-linse"
ALLE = (
    "tritt_ein",
    "tritt_nicht_ein",
    "unklar",
    "gewollt",
    "kein_beleg",
    "verhindert",
    "nicht_verhindert",
)


def _ausgabe(urteil: str) -> dict[str, Any]:
    """Die Schein-Antwort der Linse `absicht` mit `urteil` (schemagültig, gemessen)."""
    ausgabe = {**_schein("befund-linse", "absicht.json"), "urteil": urteil}
    assert validieren(_aufgeloest("befund-linse"), ausgabe) == []
    return ausgabe


def _pruefen(urteil: str, linse: str | None) -> list[str]:
    umfeld = {"frage": linse} if linse is not None else None
    return programmregeln_pruefen("befund-linse", _ausgabe(urteil), LaufArt.KI, umfeld)


# --- Tabellenfälle, ohne Dienst ---------------------------------------------------------------


def test_tabelle_deckt_die_fragen_der_definition() -> None:
    assert [name for name, _ in PROGRAMMREGELN["befund-linse"]] == [REGEL]
    fragen = [f.kennung for f in laden(SCHRITTE, "befund-linse").fragen]
    assert sorted(LINSEN_URTEILE) == sorted(fragen) == ["absicht", "ausfuehrung", "umgebung"]
    # Das Schema lässt jedes der sieben Urteile für jede Linse zu: erst die Regel trennt.
    assert sorted(set().union(*LINSEN_URTEILE.values())) == sorted(ALLE)


@pytest.mark.parametrize("linse", sorted(LINSEN_URTEILE))
@pytest.mark.parametrize("urteil", ALLE)
def test_tabellenfall_je_linse(linse: str, urteil: str) -> None:
    fehler = _pruefen(urteil, linse)
    if urteil in LINSEN_URTEILE[linse]:
        assert fehler == []
    else:
        assert len(fehler) == 1, fehler
        assert fehler[0].startswith(f"Programmregel {REGEL}: "), fehler
        assert repr(urteil) in fehler[0] and linse in fehler[0]


def test_p14_gewollt_bei_ausfuehrung_abgelehnt_bei_absicht_erfuellt() -> None:
    """Fall R und Gegenfall G aus dem Kernplan."""
    r = _pruefen("gewollt", "ausfuehrung")
    assert len(r) == 1 and REGEL in r[0], r
    assert _pruefen("gewollt", "absicht") == []


@pytest.mark.parametrize("linse", [None, "andere"])
def test_ohne_bekannte_linse_leer_erfuellt(linse: str | None) -> None:
    """A233, A253: ohne `umfeld["frage"]` (Gesamtprüfung, Dienst) oder mit unbekannter Linse."""
    assert _pruefen("gewollt", linse) == []


def test_schein_antworten_passen_zu_ihrer_linse() -> None:
    for linse in LINSEN_URTEILE:
        ausgabe = _schein("befund-linse", f"{linse}.json")
        assert programmregeln_pruefen("befund-linse", ausgabe, LaufArt.KI, {"frage": linse}) == []


# --- Haken-Fall je Frage ----------------------------------------------------------------------


def test_haken_prueft_je_frage_mit_ihrer_linse() -> None:
    """Der Schein antwortet je Frage zuerst mit `gewollt`: bei `ausfuehrung` und `umgebung` lehnt
    die Regel ab und die Reparaturrunde nennt sie, bei `absicht` wird `gewollt` angenommen."""
    gewollt = _ausgabe("gewollt")
    ausfuehrung = _schein("befund-linse", "ausfuehrung.json")
    umgebung = _schein("befund-linse", "umgebung.json")
    gw = Skript(gewollt, ausfuehrung, gewollt, gewollt, umgebung)
    erg = ausfuehren_mit("befund-linse", gw, bruecke("befund-linse"))
    assert gw.namen == ["ausfuehrung", "ausfuehrung", "absicht", "umgebung", "umgebung"]
    for nr, linse in ((1, "ausfuehrung"), (4, "umgebung")):
        reparatur = gw.aufrufe[nr][-1].inhalt
        assert "Programmregel" in reparatur and REGEL in reparatur, reparatur
        assert linse in reparatur
    # Die Gesamtprüfung bekommt `None` und prüft die Linse nicht (erstes Urteil gewinnt).
    assert erg.ausgabe["urteil"] == ausfuehrung["urteil"]
    assert len(erg.rohausgaben) == 5


def test_haken_bricht_ab_wenn_die_linse_nie_passt() -> None:
    """`reparaturversuche` = 2: dreimal `gewollt` bei `ausfuehrung` beendet den Lauf."""
    assert laden(SCHRITTE, "befund-linse").lauf.reparaturversuche == 2
    gewollt = _ausgabe("gewollt")
    gw = Skript(gewollt, gewollt, gewollt)
    with pytest.raises(AusgabeUngueltig, match="nach 3 Versuchen"):
        ausfuehren_mit("befund-linse", gw, bruecke("befund-linse"))
    assert REGEL in gw.aufrufe[2][-1].inhalt
