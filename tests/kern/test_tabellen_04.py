# SPDX-License-Identifier: EUPL-1.2
"""Tabelle 04 §3 Etiketten als Testfälle: je Zeile der Spezifikation ein Fall `zNN-…`.

Die Namen der Etiketten werden aus der Zeile gelesen (`schritt/<kennung>` wird über den Katalog
ausgefaltet). Die Farben der Tabelle prüft hier nichts: `soll_etiketten` liefert nur Namen, das
Anlegen mit Farbe gehört zum Client (`forgejo.py`, noch nicht gebaut). 04 §1 (Verbindung) und §9
(Abgleich) sind ebenfalls noch nicht gebaut: kein `forgejo.py`, kein Abgleich im Kern."""

import re
from dataclasses import replace

import pytest

from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.kommentar import soll_etiketten
from schwabencode_kern.zustand import SCHRITTE, AufgabeZustand, Kette, Klasse
from tests.hilfen.spec_tabelle import Zeile, faelle, zeilen

DATEI = "04-forgejo.md"
UEBERSCHRIFT = "## 3. Etiketten"
BASIS = Aufgabe(id=1, schritt="umsetzung", klasse=Klasse.GROSS)


def _namen(z: Zeile) -> list[str]:
    """Etiketten der Zeile (erste Zelle), `schritt/<kennung>` je Schritt des Katalogs."""
    roh = re.findall(r"`([^`]+)`", z.zellen[0])
    namen: list[str] = []
    for n in roh:
        if n == "schritt/<kennung>":
            namen += [f"schritt/{s.kennung}" for s in SCHRITTE]
        else:
            namen.append(n)
    return namen


TABELLE = {n for z in zeilen(DATEI, UEBERSCHRIFT) for n in _namen(z)}


def _nur_tabellenetiketten(e: set[str]) -> None:
    """Etiketten außerhalb der Tabelle gehören den Menschen, die Funktion erzeugt keine."""
    assert e <= TABELLE, e - TABELLE


def test_tabelle_hat_sechs_zeilen() -> None:
    assert [z.name for z in zeilen(DATEI, UEBERSCHRIFT)][0] == "schwabencode"
    assert len(zeilen(DATEI, UEBERSCHRIFT)) == 6


@pytest.mark.parametrize("zeile", faelle(DATEI, UEBERSCHRIFT))
def test_etiketten(zeile: Zeile) -> None:
    namen = _namen(zeile)
    nr = zeile.nr
    if nr == 1:  # schwabencode: jedes geführte Issue, in beiden Ketten
        assert namen == ["schwabencode"]
        for a in (BASIS, replace(BASIS, kette=Kette.FEHLER, schritt="f-sammeln")):
            assert "schwabencode" in soll_etiketten(a)
    elif nr == 2:  # kette/haupt, kette/fehler
        assert namen == ["kette/haupt", "kette/fehler"]
        assert "kette/haupt" in soll_etiketten(BASIS)
        assert "kette/fehler" in soll_etiketten(replace(BASIS, kette=Kette.FEHLER))
        for kette in Kette:  # genau eines der beiden
            e = soll_etiketten(replace(BASIS, kette=kette))
            assert len(e & {"kette/haupt", "kette/fehler"}) == 1
    elif nr == 3:  # schritt/<kennung>: alle 22 Schritte, genau eines je Issue
        zahl = re.search(r"alle (\d+) Schritte", zeile.zellen[0])
        assert zahl is not None and int(zahl.group(1)) == len(SCHRITTE) == len(namen)
        for s in SCHRITTE:
            for kennung in (s.kennung, f"{s.kennung}:1"):  # auch mit Unterlauf-Zusatz
                e = soll_etiketten(replace(BASIS, kette=s.kette, schritt=kennung))
                assert {x for x in e if x.startswith("schritt/")} == {f"schritt/{s.kennung}"}
    elif nr == 4:  # klasse/trivial, klasse/normal, klasse/gross
        gesetzt = [k for k in Klasse if k is not Klasse.UNBESTIMMT]
        assert namen == [f"klasse/{k.value}" for k in gesetzt]
        for k in gesetzt:
            e = soll_etiketten(replace(BASIS, klasse=k))
            assert {x for x in e if x.startswith("klasse/")} == {f"klasse/{k.value}"}
        # `unbestimmt` ist kein Etikett der Tabelle (A85).
        e = soll_etiketten(replace(BASIS, klasse=Klasse.UNBESTIMMT))
        assert not any(x.startswith("klasse/") for x in e)
        # „nach der Triage“: davor gibt es kein Klassenetikett.
        assert not any(
            x.startswith("klasse/") for x in soll_etiketten(replace(BASIS, schritt="triage"))
        )
    elif nr == 5:  # wartet-auf-mensch: offene Annahme, Freigabe oder Entscheidung
        assert namen == ["wartet-auf-mensch"]
        assert "wartet-auf-mensch" in soll_etiketten(replace(BASIS, schritt="plan-freigabe"))
        assert "wartet-auf-mensch" not in soll_etiketten(BASIS)
    elif nr == 6:  # pausiert
        assert namen == ["pausiert"]
        assert "pausiert" in soll_etiketten(replace(BASIS, zustand=AufgabeZustand.PAUSIERT))
        assert "pausiert" not in soll_etiketten(BASIS)
    else:
        pytest.fail(f"Zeile {nr} ({zeile.name}) hat keinen Fall")
    _nur_tabellenetiketten(soll_etiketten(BASIS))
    _nur_tabellenetiketten(soll_etiketten(replace(BASIS, schritt="plan-freigabe")))
    _nur_tabellenetiketten(soll_etiketten(replace(BASIS, zustand=AufgabeZustand.PAUSIERT)))
