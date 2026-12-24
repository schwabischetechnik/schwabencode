# SPDX-License-Identifier: EUPL-1.2
"""Sperrliste, Pfadwörter: Mehrzahl-s zählt wie Einzahl, auf beiden Seiten (08 Abschnitt 9)."""

import pytest

from schwabencode_kern.pruefungen import sperrliste


@pytest.mark.parametrize(
    "pfad",
    [
        "config/secrets.yml",
        "config/secret.yml",
        "app/credentials.json",
        "app/credential.json",
        "app/secret_manager.py",
        "app/SecretStore.py",
    ],
)
def test_einzahl_und_mehrzahl_setzen_die_kategorie_geheimnisse(bauen, pfad):
    eingabe = bauen({pfad: (None, "x = 1\n")})
    assert "geheimnisse" in sperrliste.aus_diff([pfad], eingabe.diff)


def test_fremdes_wort_setzt_die_kategorie_nicht(bauen):
    eingabe = bauen({"app/secretary.py": (None, "x = 1\n")})
    assert "geheimnisse" not in sperrliste.aus_diff(["app/secretary.py"], eingabe.diff)
