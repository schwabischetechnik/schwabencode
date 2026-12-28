# SPDX-License-Identifier: EUPL-1.2
"""Lesbare Titel der Unterläufe und Absender im Chat: Kennungen wie `chat:entwurf` oder der
Auswahlwert `ki` erscheinen nicht roh in der Oberfläche."""

import pytest

from schwabencode_web.aufgaben.ansichten import schritt_titel
from schwabencode_web.aufgaben.handlungsformulare import SPERRLISTE
from schwabencode_web.aufgaben.models import Chatnachricht

pytestmark = pytest.mark.db


@pytest.mark.parametrize(
    ("kennung", "titel"),
    [
        ("chat:entwurf", "Planungs-Chat: Entwurf"),
        ("chat:nachricht", "Planungs-Chat: Nachricht"),
        ("umsetzung:hand", "Umsetzung: von Hand"),
        ("audit:logik", "Audit-Ebenen: logik"),  # Ebenen und Arme bleiben Kennungen
        ("triage", "Triage"),
    ],
)
def test_schritt_titel(kennung: str, titel: str) -> None:
    assert schritt_titel(kennung) == titel


@pytest.mark.parametrize(
    ("rolle", "absender"), [("ki", "KI"), ("werkzeug", "Werkzeug"), ("nutzer", "Nutzer")]
)
def test_absender_ohne_nutzer(rolle: str, absender: str) -> None:
    assert str(Chatnachricht(rolle=rolle, text="x").absender) == absender


def test_sperrliste_mit_umlaut_wie_bei_den_klassen() -> None:
    texte = {wert: str(text) for wert, text in SPERRLISTE}
    assert texte["abhaengigkeiten"] == "abhängigkeiten"
    assert texte["datenbank"] == "datenbank"


def test_sperrliste_im_aufgabenkopf_wie_im_formular() -> None:
    from schwabencode_web.aufgaben.handlungsformulare import sperrliste_text

    assert sperrliste_text(["datenbank", "abhaengigkeiten", "unbekannt"]) == (
        "datenbank, abhängigkeiten, unbekannt"
    )
