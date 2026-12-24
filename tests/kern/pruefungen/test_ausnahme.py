# SPDX-License-Identifier: EUPL-1.2
"""Der Ausweg `schwabencode: gewollt` (08 Abschnitt 1): Erkennung und Kategorie `ausnahme`."""

import pytest

from schwabencode_kern.pruefungen import sperrliste
from schwabencode_kern.pruefungen.ausnahme import im_umfeld
from schwabencode_kern.pruefungen.diff import lesen_diff

GRUND = "symbolverlust — langer Grund hier"


@pytest.mark.parametrize("trenner", [": ", ":", ":  ", ":\t"])
def test_kategorie_ausnahme_erkennt_den_ausweg_wie_die_pruefungen(bauen, trenner):
    zeile = f"x = 1  # schwabencode{trenner}gewollt {GRUND}"
    eingabe = bauen({"src/a.py": (None, zeile + "\n")})
    assert "ausnahme" in sperrliste.aus_diff(["src/a.py"], eingabe.diff)


def test_stichwort_ohne_regel_und_grund_ist_keine_ausnahme(bauen):
    eingabe = bauen({"src/a.py": (None, "x = 1  # schwabencode: gewollt\n")})
    assert "ausnahme" not in sperrliste.aus_diff(["src/a.py"], eingabe.diff)


def test_ausweg_in_unveraenderter_kontextzeile_gilt_nicht(bauen):
    alt = f"alt = 1\n# schwabencode: gewollt symbolverlust — {GRUND}\n"
    eingabe = bauen({"src/a.py": (alt, alt + "neu = 2\n")})
    zeilen = lesen_diff(eingabe.diff).zeilen
    index = next(i for i, z in enumerate(zeilen) if z.art == "+")
    assert not im_umfeld(zeilen, index, {"symbolverlust"})


def test_ausweg_in_hinzugefuegter_zeile_davor_gilt(bauen):
    neu = f"# schwabencode: gewollt symbolverlust — {GRUND}\nneu = 2\n"
    eingabe = bauen({"src/a.py": (None, neu)})
    zeilen = lesen_diff(eingabe.diff).zeilen
    assert im_umfeld(zeilen, 1, {"symbolverlust"})
