# SPDX-License-Identifier: EUPL-1.2
"""K8d Teil 2, Punkt 1: `kommentar.lesbar` stellt chat:entwurf, triage, erkundung und
planentwurf dar (04 §5 Z.116: „Jede Schrittdefinition hat eine Darstellungsfunktion“,
Zusammenfassung in höchstens drei Sätzen, dann die Ergebnisse als Liste; A724).

Die Felder je Kennung: 05 §10.0 Z.339 (chat:entwurf), §10.1 Z.347 (triage), §10.2 Z.356
(erkundung), §10.3 Z.364 mit §8 (planentwurf: der Plan selbst)."""

from typing import Any

import pytest

from schwabencode_kern.kommentar import lesbar, plan_als_markdown
from tests.hilfen.ausgabe import voll

KENNUNGEN = ("chat:entwurf", "triage", "erkundung", "planentwurf", "pruefungen")


@pytest.mark.parametrize("kennung", KENNUNGEN)
def test_jede_kennung_hat_einen_lesbaren_teil(kennung: str) -> None:
    assert lesbar(kennung, voll(kennung)).strip()


@pytest.mark.parametrize("kennung", KENNUNGEN)
def test_leere_ausgabe_ergibt_leeren_teil(kennung: str) -> None:
    """Ein fehlgeschlagener oder abgebrochener Lauf hat oft keine Ausgabe: kein KeyError."""
    assert lesbar(kennung, {}) == ""


def test_entwurf_zeigt_titel_beschreibung_und_listen() -> None:
    ausgabe: dict[str, Any] = {
        "art": "epic",
        "titel": "Begrüßung überarbeiten",
        "beschreibung": "Satz eins. Satz zwei. Satz drei. Satz vier steht nicht mehr da.",
        "unteraufgaben": [
            {"titel": "Name nennen", "beschreibung": "Die Begrüßung nennt den Namen."},
            {"titel": "Uhrzeit", "beschreibung": "Morgens anders grüßen."},
        ],
        "offene_punkte": ["Wer pflegt die Texte?"],
    }
    text = lesbar("chat:entwurf", ausgabe)
    assert "**Epic:** Begrüßung überarbeiten" in text
    assert "Satz drei." in text and "Satz vier" not in text  # höchstens drei Sätze
    assert "- **Name nennen:** Die Begrüßung nennt den Namen." in text
    assert "- **Uhrzeit:** Morgens anders grüßen." in text
    assert "- Wer pflegt die Texte?" in text


def test_entwurf_aufgabe_ohne_listen() -> None:
    text = lesbar("chat:entwurf", voll("chat:entwurf"))
    assert text.startswith("**Aufgabe:** Begrüßung nennt den Namen")
    assert "Unteraufgaben" not in text and "Offene Punkte" not in text


def test_triage_zeigt_klasse_begruendung_sperrliste_unklarheiten() -> None:
    ausgabe = {
        "klasse": "gross",
        "begruendung": "Berührt die Datenbank.",
        "sperrliste": ["datenbank", "deploy"],
        "unklarheiten": ["Welche Tabelle?"],
    }
    text = lesbar("triage", ausgabe)
    assert text.startswith("Berührt die Datenbank.")
    assert "- Klasse: `gross`" in text
    assert "- Sperrliste: `datenbank`, `deploy`" in text
    assert "- Welche Tabelle?" in text
    ohne = lesbar("triage", voll("triage"))
    assert "- Sperrliste: keine" in ohne and "Unklarheiten" not in ohne


def test_erkundung_zeigt_urteil_treffer_und_suchumfang() -> None:
    text = lesbar("erkundung", voll("erkundung"))
    assert "- Urteil: `erweiterbar`" in text
    assert "**Mechanismus heute:** Texte entstehen in einer eigenen Funktion." in text
    assert "- `src/beispiel.py:3` `def begruessung(name)` (genau)" in text
    assert "**Suchumfang:** Begriffe aus der Aufgabe" in text
    assert "**Suchbegriffe:** Begrüßung, greeting, Gruß, hallo" in text


def test_erkundung_ohne_mechanismus_und_ohne_treffer() -> None:
    ausgabe = dict(voll("erkundung"), mechanismus_heute=None, treffer=[], urteil="nichts_gefunden")
    text = lesbar("erkundung", ausgabe)
    assert "Mechanismus heute" not in text
    assert "- Urteil: `nichts_gefunden`" in text
    assert "Treffer: keine" in text


def test_planentwurf_ist_der_plan() -> None:
    plan = voll("planentwurf")
    assert lesbar("planentwurf", plan).strip() == plan_als_markdown(plan).strip()


def test_andere_kennungen_unveraendert() -> None:
    """Die bisherigen Felder bleiben, der Zusatz greift nur bei den vier Kennungen."""
    assert lesbar("plan-review", {"zusammenfassung": "Gut.", "befunde": []}) == (
        "Gut.\n\nKeine Befunde."
    )
    assert lesbar("audit:logik", {"klasse": "gross", "titel": "x"}) == ""


def test_pruefungen_zeigt_ergebnis_je_pruefung_ohne_ausgabe() -> None:
    ausgabe: dict[str, Any] = {
        "commit": "a" * 40,
        "pruefungen": [
            {"name": "test", "art": "befehl", "sperrend": True, "bestanden": False,
             "exit_code": 1, "ausgabe": "GEHEIMER TEXT", "treffer": []},
            {"name": "geheimnisse", "art": "muster", "sperrend": True, "bestanden": True,
             "exit_code": 0, "ausgabe": "", "treffer": []},
        ],
        "sperrliste": ["datenbank"],
        "bestanden": False,
    }  # fmt: skip
    text = lesbar("pruefungen", ausgabe)
    assert "**Prüfungen:** nicht bestanden" in text
    assert "- `test`: gescheitert (sperrend)" in text and "`datenbank`" in text
    assert "GEHEIMER TEXT" not in text
