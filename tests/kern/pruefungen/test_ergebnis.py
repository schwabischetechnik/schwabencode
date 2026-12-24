# SPDX-License-Identifier: EUPL-1.2
"""`ergebnis.treffer`: ein Treffer trägt nie den Anfang eines Geheimnisses (08 Abschnitt 3)."""

from schwabencode_kern.pruefungen.diff import ZEILENGRENZE
from schwabencode_kern.pruefungen.ergebnis import treffer
from schwabencode_kern.pruefungen.geheimnisse import GESCHWAERZT

SCHLUESSEL = "AKIAABCDEFGHIJKLMNOP"  # INTENTIONAL-SECRET: Testwert, Freigabe Eigentümer 14.12.2026


def test_geheimnis_ueber_der_zeilengrenze_wird_vor_dem_kuerzen_geschwaerzt() -> None:
    # Der Schlüssel beginnt vor, endet aber hinter der Grenze: nach dem Kürzen passte er auf kein
    # Muster mehr und sein Anfang stünde im Bericht.
    text = "x" * (ZEILENGRENZE - 9) + " " + SCHLUESSEL + " ende"
    t = treffer("a.py", 1, text, "regel")
    assert "AKIA" not in t.text
    assert "ABCDE" not in t.text
    assert len(t.text) <= ZEILENGRENZE


def test_kurzer_text_wird_nur_geschwaerzt() -> None:
    t = treffer("a.py", 3, "  a " + SCHLUESSEL + " b  ", "regel")
    assert (t.datei, t.zeile, t.regel) == ("a.py", 3, "regel")
    assert t.text == f"a {GESCHWAERZT} b"
