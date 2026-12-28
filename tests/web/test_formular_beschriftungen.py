# SPDX-License-Identifier: EUPL-1.2
"""Beschriftungen der Formulare in Einrichtung und Verwaltung: Django bildet sie sonst aus dem
Feldnamen („repo_besitzer“ wird „Repo besitzer“), das ist kein richtiges Deutsch."""

import pytest

from schwabencode_web.projekte import formulare as f

pytestmark = pytest.mark.db

ERWARTET = {
    f.ProjektAnlegenFormular: {
        "kurz": "Kurzname",
        "repo_besitzer": "Repo-Besitzer",
        "repo_name": "Repo-Name",
        "sandbox_laufzeit": "Sandbox-Laufzeit",
    },
    f.StammdatenFormular: {
        "repo_besitzer": "Repo-Besitzer",
        "repo_name": "Repo-Name",
        "vier_augen": "Vier-Augen-Prinzip",
    },
    f.ArbeitsortFormular: {"sandbox_laufzeit": "Sandbox-Laufzeit"},
    f.UmgebungFormular: {"ssh": "SSH-Verbindung"},
    f.ProfilFormular: {
        "eingabe_budget": "Eingabebudget",
        "ausgabe_budget": "Ausgabebudget",
        "zeichen_je_token": "Zeichen je Token",
    },
}


@pytest.mark.parametrize("formular", list(ERWARTET), ids=lambda k: k.__name__)
def test_beschriftung_ist_deutsch(formular: type) -> None:
    felder = formular().fields
    for name, text in ERWARTET[formular].items():
        assert str(felder[name].label) == text, name
