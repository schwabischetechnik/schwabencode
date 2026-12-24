"""Abschnitt 11 (Reihenfolge, Gesamtbericht), Diff-Leser, kein Prüfer wirft bei Text."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from schwabencode_kern.pruefungen import (
    abhaengigkeiten,
    ausnahme,
    geheimnisse,
    kandidaten,
    migration,
    plan_abdeckung,
    sperrliste,
    symbolverlust,
    tests_abgeschwaecht,
)
from schwabencode_kern.pruefungen.diff import ZEILENGRENZE, lesen_diff
from schwabencode_kern.pruefungen.lauf import alle_ausfuehren
from schwabencode_kern.pruefungen.typen import Befehlsergebnis, Dateiaenderung, Pruefeingabe

REIHENFOLGE = [
    "geheimnisse",
    "symbolverlust",
    "tests_abgeschwaecht",
    "migration",
    "abhaengigkeiten",
    "sperrliste",
    "plan_abdeckung",
    "kandidaten",
]


def test_lauf_reihenfolge_und_alle_laufen(bauen):
    bericht = alle_ausfuehren(
        bauen(
            {"src/a.py": (None, "x = 1\n")},
            befehlsergebnisse={"lint": Befehlsergebnis(0, "ok", 1, False)},
            sperrend=("lint",),
            zusatz=("typen",),
        )
    )
    assert [p.name for p in bericht.pruefungen] == [*REIHENFOLGE, "lint", "typen"]
    assert bericht.bestanden


def test_lauf_sperrender_befehl_der_scheitert_sperrt(bauen):
    bericht = alle_ausfuehren(
        bauen(
            befehlsergebnisse={"lint": Befehlsergebnis(2, "fehler", 1, False)}, sperrend=("lint",)
        )
    )
    assert not bericht.bestanden
    # Die übrigen Prüfungen liefen trotzdem.
    assert len(bericht.pruefungen) == len(REIHENFOLGE) + 1


def test_lauf_zusatzbefehl_sperrt_nicht(bauen):
    bericht = alle_ausfuehren(
        bauen(befehlsergebnisse={"x": Befehlsergebnis(2, "f", 1, False)}, zusatz=("x",))
    )
    assert bericht.bestanden


def test_lauf_geheimnis_sperrt(bauen):
    geheimnis = "-----BEGIN PRIVATE KEY-----"
    bericht = alle_ausfuehren(bauen({"src/a.txt": (None, geheimnis + "\n")}))
    assert not bericht.bestanden


def test_lauf_sperrliste_kategorien_und_werkzeug_treffer(bauen):
    bericht = alle_ausfuehren(
        bauen({"pyproject.toml": ("a\n", "b\n"), "src/a.py": (None, 'q = "DROP TABLE a"\n')})
    )
    assert bericht.sperrliste == ("datenbank", "abhaengigkeiten")
    assert set(bericht.werkzeug_treffer["db"]) and set(bericht.werkzeug_treffer["security"])


def test_lauf_ohne_befunde(bauen):
    bericht = alle_ausfuehren(bauen())
    assert bericht.bestanden and bericht.sperrliste == () and not bericht.werkzeug_treffer


# ---- Diff-Leser ------------------------------------------------------------------------

DIFF = (
    "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n"
    "@@ -1,3 +1,3 @@\n eins\n-zwei\n+drei\n vier\n"
)


def test_diff_nummern_und_bloecke():
    gelesen = lesen_diff(DIFF)
    assert [(z.art, z.nummer, z.text) for z in gelesen.zeilen] == [
        (" ", 1, "eins"),
        ("-", 2, "zwei"),
        ("+", 2, "drei"),
        (" ", 3, "vier"),
    ]
    assert [z.block for z in gelesen.zeilen] == [0, 1, 1, 0]
    assert gelesen.pfade == ("a.py",)
    assert [z.text for _, z in gelesen.hinzugefuegt()] == ["drei"]


def test_diff_hinzugefuegte_zeile_die_wie_kopf_aussieht():
    diff = "--- a/a.txt\n+++ b/a.txt\n@@ -1 +1,2 @@\n x\n+++ y\n"
    assert [z.text for z in lesen_diff(diff).zeilen if z.art == "+"] == ["++ y"]


def test_diff_neue_und_geloeschte_datei():
    neu = "--- /dev/null\n+++ b/n.txt\n@@ -0,0 +1 @@\n+hallo\n"
    weg = "--- a/w.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-tschuess\n"
    assert lesen_diff(neu).zeilen[0].datei == "n.txt"
    assert lesen_diff(weg).zeilen[0].datei == "w.txt"
    assert lesen_diff(weg).pfade == ("w.txt",)


def test_diff_pfad_in_c_anfuehrung_wird_entquotet():
    # So schreibt git den Pfad `prüfung.py` mit `core.quotePath=true` (UTF-8 als Oktalfolgen).
    neu = '--- /dev/null\n+++ "b/pr\\303\\274fung.py"\n@@ -0,0 +1 @@\n+x\n'
    weg = '--- "a/t\\303\\244b\\t.py"\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n'
    assert lesen_diff(neu).zeilen[0].datei == "prüfung.py"
    assert lesen_diff(neu).pfade == ("prüfung.py",)
    assert lesen_diff(weg).zeilen[0].datei == "täb\t.py"
    # Mit `core.quotePath=false` bleibt der Umlaut roh, nur das Tab wird maskiert.
    roh = '--- "a/täb\\t.py"\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n'
    assert lesen_diff(roh).zeilen[0].datei == "täb\t.py"
    # Ohne Anführung gilt weiter: alles nach dem Tab ist ein Zeitstempel.
    stempel = "--- a/a.py\t2026-01-01\n+++ b/a.py\t2026-01-02\n@@ -1 +1 @@\n-x\n+y\n"
    assert lesen_diff(stempel).zeilen[0].datei == "a.py"


def test_diff_ohne_zeilenende_vermerk():
    diff = "--- a/a\n+++ b/a\n@@ -1 +1 @@\n-x\n\\ No newline at end of file\n+y\n"
    assert [z.art for z in lesen_diff(diff).zeilen] == ["-", "+"]


def test_diff_unpassende_zahlen_verlassen_den_hunk():
    diff = "--- a/a\n+++ b/a\n@@ -1,5 +1,5 @@\n x\nfremd\n"
    assert [z.art for z in lesen_diff(diff).zeilen] == [" "]


def test_mustersuche_endet_an_der_zeilengrenze():
    """A823: Mustersuchen schneiden nicht, sie suchen bis ZEILENGRENZE (`endpos`). Was dahinter
    steht, findet keine Prüfung, wie vorher beim Schnitt."""
    davor = "x" * (ZEILENGRENZE - 5) + " TODO"
    dahinter = "x" * ZEILENGRENZE + " TODO"
    assert migration.SQL.search("DROP TABLE t", 0, ZEILENGRENZE) is not None
    assert ausnahme.ist_ausweg("x" * ZEILENGRENZE + " schwabencode: gewollt weil") is False
    assert kandidaten._PLATZHALTER_GROSS.search(davor, 0, ZEILENGRENZE) is not None
    assert kandidaten._PLATZHALTER_GROSS.search(dahinter, 0, ZEILENGRENZE) is None


def test_adresse_am_suchende_faellt_weg():
    """A823: Eine Adresse, die genau an der Grenze endet, kann halbiert sein."""
    adresse = "https://forgejo.example.org/werk"
    am_ende = "x" * (ZEILENGRENZE - len(adresse) - 1) + " " + adresse + "/weiter"
    ganz_davor = "x " + adresse + " " + "y" * ZEILENGRENZE
    kurz_genug = "siehe " + adresse
    assert kandidaten._adressen_der_zeile(am_ende) == []
    assert kandidaten._adressen_der_zeile(ganz_davor) == [adresse]
    assert kandidaten._adressen_der_zeile(kurz_genug) == [adresse]


# ---- Kein Prüfer wirft bei beliebigem Text -------------------------------------------------

PRUEFER = [
    geheimnisse.pruefen,
    symbolverlust.pruefen,
    tests_abgeschwaecht.pruefen,
    migration.pruefen,
    abhaengigkeiten.pruefen,
    sperrliste.pruefen,
    plan_abdeckung.pruefen,
    kandidaten.pruefen,
    alle_ausfuehren,
]

TEXT = st.text(max_size=400)
PFAD = st.sampled_from(["a.py", "tests/test_a.py", "a.php", "a.js", "x/y.go", "requirements.txt"])


@pytest.mark.parametrize("pruefer", PRUEFER, ids=lambda p: p.__module__.rsplit(".", 1)[-1])
@settings(max_examples=60, deadline=None)
@given(diff=TEXT, alt=TEXT, neu=TEXT, pfad=PFAD, aufgabe=TEXT)
def test_kein_pruefer_wirft(pruefer, diff, alt, neu, pfad, aufgabe):
    eingabe = Pruefeingabe(
        plan=(),
        aufgabentext=aufgabe,
        diff=diff,
        dateien=(Dateiaenderung(pfad, alt, neu), Dateiaenderung(pfad + "x", None, neu)),
        commit_nachrichten=(alt,),
        befehlsergebnisse={},
        sperrend=(),
        zusatz=(),
        sperrliste_pfade=(),
        suche=lambda wort: [],
        lesen=lambda p: None,
    )
    pruefer(eingabe)
