"""Rechte der lesenden Seiten aus W5a (09 §4 Kopf, §9 „Je Seite ein Test je Rolle“).

Tafel, Aufgabe, Lauf, Start (Eingangsliste) und Konto. Jede Seite prüft Anmeldung, Sichtbarkeit
und Recht: ohne Anmeldung 302, unsichtbares Projekt 404. 403 kann hier nicht entstehen, weil
`ansehen` jeder Rolle ab Leser zusteht und ein Nutzer ohne Rolle das Projekt nicht sieht (09 §3).
"""

import re

import pytest
from django.core.cache import cache

from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_seiten import (
    Besetzung,
    ScheinAbfrage,
    angemeldet,
    besetzung,
    schein_einsetzen,
)

pytestmark = pytest.mark.db

WER = ("anonym", "inaktiv", "fremder", "leser", "entwickler", "leitung", "admin", "instanz_admin")
SEITEN = ("tafel", "aufgabe", "lauf", "start", "konto")
PROJEKTSEITEN = ("tafel", "aufgabe", "lauf")
ERWARTET = {"anonym": 302, "inaktiv": 302, "fremder": 404}


@pytest.fixture
def abfrage(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinAbfrage:
    cache.clear()
    schein = ScheinAbfrage(ergebnis=True)
    schein_einsetzen(monkeypatch, schein)
    return schein


@pytest.fixture
def b(abfrage: ScheinAbfrage) -> Besetzung:
    return besetzung()


@pytest.fixture
def lauf(b: Besetzung) -> Schrittlauf:
    aufgabe = fabrik.aufgabe(projekt=b.projekt, titel="Sichtbarer Titel", schritt="triage")
    return fabrik.lauf(aufgabe=aufgabe, schritt="triage", nummer=1, zustand="ergebnis")


def _adresse(seite: str, lauf: Schrittlauf) -> str:
    aufgabe: Aufgabe = lauf.aufgabe
    kurz = aufgabe.projekt.kurz
    return {
        "tafel": f"/p/{kurz}/",
        "aufgabe": f"/p/{kurz}/a/{aufgabe.pk}/",
        "lauf": f"/p/{kurz}/a/{aufgabe.pk}/lauf/{lauf.nummer}/",
        "start": "/",
        "konto": "/konto/",
    }[seite]


@pytest.mark.parametrize("wer", WER)
@pytest.mark.parametrize("seite", SEITEN)
def test_seite_je_rolle(b: Besetzung, lauf: Schrittlauf, seite: str, wer: str) -> None:
    client = angemeldet(None if wer == "anonym" else b.nutzer(wer))
    antwort = client.get(_adresse(seite, lauf))
    erwartet = ERWARTET.get(wer, 200)
    if seite in ("start", "konto") and wer == "fremder":
        erwartet = 200  # keine Projektseite: der Fremde sieht nur seine eigene Seite
    assert antwort.status_code == erwartet
    if erwartet == 302:
        assert antwort["Location"].startswith("/anmelden/")


@pytest.mark.parametrize("seite", PROJEKTSEITEN)
def test_ohne_leserecht_404(
    b: Besetzung, lauf: Schrittlauf, abfrage: ScheinAbfrage, seite: str
) -> None:
    abfrage.ergebnis = False
    for wer in ("leser", "admin", "instanz_admin"):
        antwort = angemeldet(b.nutzer(wer)).get(_adresse(seite, lauf))
        assert antwort.status_code == 404, wer
        assert "Sichtbarer Titel" not in antwort.content.decode()


@pytest.mark.parametrize("seite", ("aufgabe", "lauf"))
def test_aufgabe_eines_anderen_projekts_404(b: Besetzung, lauf: Schrittlauf, seite: str) -> None:
    """Die Aufgabe gehört zu einem Projekt, das der Nutzer nicht sieht; unter dem eigenen `kurz`
    angefragt, ergibt sie 404 und verrät ihren Titel nicht."""
    fremd = fabrik.aufgabe(titel="Fremder Titel", schritt="triage")
    fremder_lauf = fabrik.lauf(aufgabe=fremd, schritt="triage", nummer=1)
    adresse = _adresse(seite, fremder_lauf).replace(
        f"/p/{fremd.projekt.kurz}/", f"/p/{b.projekt.kurz}/"
    )
    antwort = angemeldet(b.nutzer("admin")).get(adresse)
    assert antwort.status_code == 404
    assert "Fremder Titel" not in antwort.content.decode()


def test_unbekannter_lauf_404(b: Besetzung, lauf: Schrittlauf) -> None:
    adresse = _adresse("lauf", lauf).replace("/lauf/1/", "/lauf/99/")
    assert angemeldet(b.nutzer("leser")).get(adresse).status_code == 404


@pytest.mark.parametrize("seite", SEITEN)
def test_nur_get(b: Besetzung, lauf: Schrittlauf, seite: str) -> None:
    assert angemeldet(b.nutzer("admin")).post(_adresse(seite, lauf)).status_code == 405


@pytest.mark.parametrize("seite", ("tafel", "aufgabe", "lauf", "konto"))
def test_keine_formulare_ausser_abmelden(b: Besetzung, lauf: Schrittlauf, seite: str) -> None:
    """W5a baut nur Anzeigen; Handlungen haben eigene Seiten (W5b). Im Kopf der Aufgabe steht
    dazu nur die Steuerung (pausieren, abbrechen, …), jede an `…/steuern/<wahl>/`."""
    text = angemeldet(b.nutzer("admin")).get(_adresse(seite, lauf)).content.decode()
    ziele = re.findall(r'<form[^>]*action="([^"]*)"', text)
    assert text.count("<form") == len(ziele)
    assert "/abmelden/" in ziele
    andere = [z for z in ziele if z != "/abmelden/"]
    if seite == "aufgabe":
        assert andere and all("/steuern/" in z for z in andere), andere
    else:
        assert andere == []
