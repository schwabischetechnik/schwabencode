# SPDX-License-Identifier: EUPL-1.2
"""Verweise im Kopf der Aufgabe und auf der Laufseite (09 §2/§3/§4, A627; W5d).

Jeder Verweis erscheint nur, wenn Zustand und Rolle die Handlung erlauben: je Verweis ein Fall
„sichtbar“ und einer „nicht sichtbar“."""

from typing import Any

import pytest

from schwabencode_kern.zustand import AufgabeZustand, Kette, LaufArt, LaufZustand, PauseGrund
from schwabencode_web.aufgaben import models as m
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, lauf_zeile, text, zeile

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _seite(b: Besetzung, wer: str, a: Any, zusatz: str = "", htmx: bool = False) -> str:
    kopf = {"HX-Request": "true"} if htmx else {}
    adresse = f"/p/{b.projekt.kurz}/a/{a.id}/{zusatz}"
    antwort = angemeldet(b.nutzer(wer)).get(adresse, headers=kopf)
    assert antwort.status_code == 200
    return text(antwort)


def _a(b: Besetzung, a: Any, zusatz: str) -> str:
    return f'href="/p/{b.projekt.kurz}/a/{a.id}/{zusatz}"'


def befunde_lage(b: Besetzung, *, angenommen: bool = True, issue_nr: int = 42) -> Any:
    """Aufgabe im Schritt `befunde`, Durchgang 1, ein offener Fall der Gruppe code."""
    a = aufgabe(b, "befunde", durchgang=1, issue_nr=issue_nr)
    zustand = LaufZustand.ANGENOMMEN if angenommen else LaufZustand.WARTEND
    x = lauf(b, a, "befunde", zustand, art=LaufArt.PROGRAMM, runde=1)
    m.Befund.objects.create(
        aufgabe=zeile(a),
        lauf=lauf_zeile(x),
        fingerabdruck="fa-offen",
        runde=1,
        quelle="diff-review:a",
        art="logik",
        schwere="warnung",
        titel="Zähler enthält erledigte Einträge",
        stelle="Zähler",
        folge="Die Zahl ist höher als die Liste.",
        vorschlag="Nur unerledigte Einträge zählen.",
        status="unentschieden",
    )
    return a


# --- Annahme ----------------------------------------------------------------------------------


def test_annahme_verweis_sichtbar_im_kopf_und_auf_der_laufseite(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    lauf(b, a, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    ziel = _a(b, a, "lauf/1/annahme/")
    assert ziel in _seite(b, "entwickler", a)
    assert ziel in _seite(b, "entwickler", a, htmx=True)
    assert ziel in _seite(b, "entwickler", a, "lauf/1/")


def test_annahme_verweis_nicht_sichtbar_fuer_leser(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    lauf(b, a, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    assert "annahme/" not in _seite(b, "leser", a)
    assert "annahme/" not in _seite(b, "leser", a, "lauf/1/")


def test_annahme_verweis_nicht_sichtbar_ohne_ergebnis_oder_pausiert(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    lauf(b, a, "triage", LaufZustand.ANGENOMMEN, ausgabe=voll("triage"))
    assert "annahme/" not in _seite(b, "entwickler", a)
    assert "annahme/" not in _seite(b, "entwickler", a, "lauf/1/")
    p = aufgabe(
        b, "triage", issue_nr=43, zustand=AufgabeZustand.PAUSIERT, pause_grund=PauseGrund.NUTZER
    )
    lauf(b, p, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    assert "annahme/" not in _seite(b, "admin", p)
    assert "annahme/" not in _seite(b, "admin", p, "lauf/1/")


def test_annahme_verweis_nicht_sichtbar_wenn_schritt_weiter(b: Besetzung) -> None:
    a = aufgabe(b, "erkundung")
    lauf(b, a, "triage", LaufZustand.ERGEBNIS, ausgabe=voll("triage"))
    assert "annahme/" not in _seite(b, "admin", a, "lauf/1/")


# --- Entscheidungen und Freigabe --------------------------------------------------------------


def test_entscheidungen_verweis_sichtbar_fuer_leitung(b: Besetzung) -> None:
    a = aufgabe(b, "entscheidungen")
    assert _a(b, a, "schritt/entscheidungen/") in _seite(b, "leitung", a)


def test_entscheidungen_verweis_nicht_sichtbar(b: Besetzung) -> None:
    a = aufgabe(b, "entscheidungen")
    assert "schritt/entscheidungen/" not in _seite(b, "entwickler", a)
    andere = aufgabe(b, "planentwurf", issue_nr=43)
    assert "schritt/entscheidungen/" not in _seite(b, "leitung", andere)


def test_freigabe_verweise_sichtbar_fuer_leitung(b: Besetzung) -> None:
    a = aufgabe(b, "plan-freigabe")
    assert _a(b, a, "schritt/plan-freigabe/") in _seite(b, "leitung", a)
    f = aufgabe(b, "f-freigabe", issue_nr=43, kette=Kette.FEHLER)
    assert _a(b, f, "schritt/f-freigabe/") in _seite(b, "admin", f)


def test_freigabe_verweis_nicht_sichtbar(b: Besetzung) -> None:
    a = aufgabe(b, "plan-freigabe")
    assert "schritt/plan-freigabe/" not in _seite(b, "entwickler", a)
    fertig = aufgabe(b, "plan-freigabe", issue_nr=43, zustand=AufgabeZustand.ABGEBROCHEN)
    assert "schritt/plan-freigabe/" not in _seite(b, "leitung", fertig)


# --- Befunde ----------------------------------------------------------------------------------


def test_befunde_ansehen_immer_sichtbar(b: Besetzung) -> None:
    a = aufgabe(b, "triage")
    assert _a(b, a, "befunde/") in _seite(b, "leser", a)


def test_befunde_entscheiden_sichtbar_fuer_entwickler(b: Besetzung) -> None:
    a = befunde_lage(b)
    assert "Befunde entscheiden" in _seite(b, "entwickler", a)


def test_befunde_entscheiden_bei_vermutet_kritisch(b: Besetzung) -> None:
    """Der einzige offene Fall ist `vermutet` + `kritisch` (03 §6): der Verweis steht da."""
    a = befunde_lage(b)
    m.Befund.objects.filter(aufgabe_id=a.id, fingerabdruck="fa-offen").update(
        status="vermutet", schwere="kritisch"
    )
    assert "Befunde entscheiden" in _seite(b, "entwickler", a)
    m.Befund.objects.filter(aufgabe_id=a.id, fingerabdruck="fa-offen").update(schwere="warnung")
    assert "Befunde entscheiden" not in _seite(b, "entwickler", a)


def test_befunde_entscheiden_nicht_sichtbar(b: Besetzung) -> None:
    a = befunde_lage(b)
    assert "Befunde entscheiden" not in _seite(b, "leser", a)
    # Ohne angenommenen `befunde`-Lauf lehnt der Dienst ab (dienst.py `befund_entscheiden`).
    ohne = befunde_lage(b, angenommen=False, issue_nr=43)
    assert "Befunde entscheiden" not in _seite(b, "admin", ohne)
