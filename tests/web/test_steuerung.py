# SPDX-License-Identifier: EUPL-1.2
"""Steuerung einer Aufgabe im Kopf ihrer Seite: pausieren, fortsetzen, abbrechen, fortsetzen in,
Rundengrenze (09 §4, 03 §8)."""

from typing import Any

import pytest

from schwabencode_kern.kette import MAX_PRUEF_RUNDE
from schwabencode_web.aufgaben import models as m
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, senden, text, version, zeile

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _seite(b: Besetzung, wer: str, a: Any) -> str:
    return text(angemeldet(b.nutzer(wer)).get(f"/p/{b.projekt.kurz}/a/{a.id}/"))


def _steuern(b: Besetzung, wer: str, a: Any, wahl: str, **daten: Any) -> Any:
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/steuern/{wahl}/"
    return senden(b, wer, adresse, {"erwartete_version": version(a), **daten})


def test_pausieren_und_fortsetzen(b: Besetzung) -> None:
    a = aufgabe(b, "chat")
    assert "Pausieren" in _seite(b, "entwickler", a)
    assert _steuern(b, "entwickler", a, "pausieren").status_code == 302
    assert zeile(a).zustand == m.AufgabeZustand.PAUSIERT
    seite = _seite(b, "entwickler", a)
    assert "Fortsetzen" in seite and "Pausieren" not in seite
    assert _steuern(b, "entwickler", a, "fortsetzen").status_code == 302
    assert zeile(a).zustand == m.AufgabeZustand.AKTIV


def test_abbrechen_verlangt_grund_und_leitung(b: Besetzung) -> None:
    a = aufgabe(b, "chat")
    assert "Aufgabe abbrechen" not in _seite(b, "entwickler", a)
    assert _steuern(b, "entwickler", a, "abbrechen", grund="weg").status_code == 403
    assert "Aufgabe abbrechen" in _seite(b, "leitung", a)
    assert _steuern(b, "leitung", a, "abbrechen").status_code == 400
    assert _steuern(b, "leitung", a, "abbrechen", grund="erledigt sich").status_code == 302
    assert zeile(a).zustand == m.AufgabeZustand.ABGEBROCHEN
    assert "Aufgabe abbrechen" not in _seite(b, "leitung", a)


def test_leser_sieht_keine_steuerung_und_darf_nicht(b: Besetzung) -> None:
    a = aufgabe(b, "chat")
    assert "Pausieren" not in _seite(b, "leser", a)
    assert _steuern(b, "leser", a, "pausieren").status_code == 403
    assert zeile(a).zustand == m.AufgabeZustand.AKTIV


def test_veraltete_version_lehnt_der_dienst_ab(b: Besetzung) -> None:
    a = aufgabe(b, "chat")
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/steuern/pausieren/"
    antwort = senden(b, "entwickler", adresse, {"erwartete_version": version(a) - 1})
    assert antwort.status_code == 409
    assert zeile(a).zustand == m.AufgabeZustand.AKTIV


def test_unbekannte_wahl_ist_404(b: Besetzung) -> None:
    a = aufgabe(b, "chat")
    assert _steuern(b, "leitung", a, "loeschen").status_code == 404


def test_nach_geschlossenem_pr_nur_fortsetzen_in(b: Besetzung) -> None:
    a = aufgabe(b, "pull-request")
    m.Aufgabe.objects.filter(pk=a.id).update(
        zustand=m.AufgabeZustand.PAUSIERT, pause_grund=m.PauseGrund.PR_GESCHLOSSEN
    )
    vorher = zeile(a).durchgang
    seite = _seite(b, "leitung", a)
    assert "Fortsetzen in neuem Durchgang" in seite and ">Fortsetzen<" not in seite
    assert _steuern(b, "leitung", a, "fortsetzen_in").status_code == 400
    assert _steuern(b, "leitung", a, "fortsetzen_in", grund="neuer Anlauf").status_code == 302
    z = zeile(a)
    assert (z.zustand, z.schritt, z.durchgang) == (m.AufgabeZustand.AKTIV, "umsetzung", vorher + 1)


def test_rundengrenze_erscheint_erst_an_der_grenze(b: Besetzung) -> None:
    a = aufgabe(b, "pruefungen")
    assert "An der Rundengrenze abbrechen" not in _seite(b, "leitung", a)
    m.Aufgabe.objects.filter(pk=a.id).update(pruef_runde=MAX_PRUEF_RUNDE)
    seite = _seite(b, "leitung", a)
    assert "Weitere Runde mit KI" in seite and "An der Rundengrenze abbrechen" in seite
    assert _steuern(b, "leitung", a, "runde_abbrechen").status_code == 302
    assert zeile(a).zustand == m.AufgabeZustand.ABGEBROCHEN
