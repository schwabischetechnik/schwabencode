# SPDX-License-Identifier: EUPL-1.2
"""Offene Entscheidungen und Freigaben (09 §4, 05 §10.5, §10.7, §10.F5; Masken 14, 15*; W5b-2).

Beide Seiten schicken ein Handergebnis über den Dienst; das Zurückweisen einer Freigabe geht über
`Dienst.zurueckweisen` ohne Lauf, weil das Schema von f-freigabe sonst einen Weg verlangt."""

from typing import Any

import pytest

from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web.aufgaben import models as m
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import (
    ENTSCHEIDUNGEN,
    aufgabe,
    bereit,
    ergebnis,
    lauf,
    name,
    senden,
    text,
    version,
    zeile,
)

pytestmark = pytest.mark.db


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


def _seite(b: Besetzung, aufgabe_id: int, kennung: str) -> str:
    return f"/p/{b.projekt.kurz}/a/{aufgabe_id}/schritt/{kennung}/"


def _letzter(aufgabe_id: int, schritt: str) -> m.Schrittlauf:
    x: m.Schrittlauf = m.Schrittlauf.objects.filter(aufgabe_id=aufgabe_id, schritt=schritt).latest(
        "nummer"
    )
    return x


# --- Entscheidungen -----------------------------------------------------------------------------


def _entscheidungen(b: Besetzung) -> Any:
    entwurf = voll("planentwurf", offene_entscheidungen=ENTSCHEIDUNGEN)
    a = aufgabe(b, "entscheidungen", plan_runde=1, plan_entwurf=entwurf)
    lauf(b, a, "planentwurf", LaufZustand.ANGENOMMEN, ausgabe=entwurf, runde=1)
    lauf(b, a, "plan-review", LaufZustand.ANGENOMMEN, ausgabe=voll("plan-review"), runde=1)
    return a


def _antworten(a: Any, **mehr: Any) -> dict[str, Any]:
    daten = {"erwartete_version": version(a), "wahl_1": "Älteste zuerst", "wahl_2": "eigene"}
    daten["anmerkung_2"] = "Projekte mit offenen oder heute erledigten Freigaben"
    return daten | mehr


def test_entscheidungen_in_fester_form_und_beantworten(b: Besetzung) -> None:
    a = _entscheidungen(b)
    seite = angemeldet(b.nutzer("leitung")).get(_seite(b, a.id, "entscheidungen"))
    assert seite.status_code == 200
    inhalt = text(seite)
    for wort in ("Was", "Warum", "Empfehlung", "Auswahl", "Eigene Antwort"):
        assert wort in inhalt
    assert "Wie sollen die Freigaben sortiert werden?" in inhalt
    assert "Neue Einträge stehen oben." in inhalt and "csrfmiddlewaretoken" in inhalt
    antwort = senden(b, "leitung", _seite(b, a.id, "entscheidungen"), _antworten(a))
    assert antwort.status_code == 302, text(antwort)
    gespeichert = _letzter(a.id, "entscheidungen")
    assert gespeichert.art == LaufArt.MENSCH
    assert ergebnis(gespeichert)["antworten"] == [
        {"nr": 1, "gewaehlt": "Älteste zuerst", "anmerkung": None},
        {"nr": 2, "gewaehlt": "eigene", "anmerkung": _antworten(a)["anmerkung_2"]},
    ]
    assert zeile(a).schritt != "entscheidungen"


def test_eigene_antwort_ohne_anmerkung_ist_fehler_am_feld(b: Besetzung) -> None:
    a = _entscheidungen(b)
    daten = _antworten(a, anmerkung_2="")
    antwort = senden(b, "leitung", _seite(b, a.id, "entscheidungen"), daten)
    assert antwort.status_code == 400
    fehler = text(antwort).split('name="anmerkung_2"', 1)[1]
    assert "errorlist" in fehler and "ist die Anmerkung Pflicht" in fehler
    assert not m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt="entscheidungen").exists()


def test_entscheidungen_veraltete_version(b: Besetzung) -> None:
    a = _entscheidungen(b)
    daten = _antworten(a, erwartete_version=version(a) - 1)
    antwort = senden(b, "leitung", _seite(b, a.id, "entscheidungen"), daten)
    assert antwort.status_code == 400
    assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert zeile(a).schritt == "entscheidungen"


@pytest.mark.parametrize(
    ("wer", "status"), [("leser", 403), ("entwickler", 403), ("fremder", 404), ("leitung", 200)]
)
def test_entscheidungen_rechte(b: Besetzung, wer: str, status: int) -> None:
    a = _entscheidungen(b)
    client = angemeldet(b.nutzer(wer))
    assert client.get(_seite(b, a.id, "entscheidungen")).status_code == status
    antwort = client.post(_seite(b, a.id, "entscheidungen"), _antworten(a))
    assert antwort.status_code == (302 if status == 200 else status)
    if status == 403:
        assert "Nötige Rolle: Leitung" in text(antwort)
        assert zeile(a).schritt == "entscheidungen"


def test_entscheidungen_nur_im_schritt(b: Besetzung) -> None:
    a = aufgabe(b, "plan-freigabe")
    client = angemeldet(b.nutzer("leitung"))
    assert client.get(_seite(b, a.id, "entscheidungen")).status_code == 404
    assert client.get(_seite(b, a.id, "f-freigabe")).status_code == 404


# --- Plan-Freigabe ------------------------------------------------------------------------------


def _freigabe(b: Besetzung, *, von_hand: str = "", runde: int = 1) -> Any:
    entwurf = voll("planentwurf")
    a = aufgabe(b, "plan-freigabe", plan_runde=runde, plan_entwurf=entwurf)
    hand: dict[str, Any] = {}
    if von_hand:
        hand = {"ausgefuehrt_von": von_hand, "ausgeloest_von": von_hand}
    art = LaufArt.MENSCH if von_hand else LaufArt.KI
    lauf(b, a, "planentwurf", LaufZustand.ANGENOMMEN, art, ausgabe=entwurf, runde=runde, **hand)
    lauf(b, a, "plan-review", LaufZustand.ANGENOMMEN, ausgabe=voll("plan-review"), runde=runde)
    return a


def test_plan_freigeben(b: Besetzung) -> None:
    a = _freigabe(b)
    seite = angemeldet(b.nutzer("leitung")).get(_seite(b, a.id, "plan-freigabe"))
    assert seite.status_code == 200
    inhalt = text(seite)
    assert "Warum jetzt" in inhalt and "Runde 1" in inhalt
    assert "Keine belegten Befunde offen." in inhalt
    assert 'value="freigeben"' in inhalt and 'name="grund"' in inhalt
    daten = {"erwartete_version": version(a), "aktion": "freigeben"}
    antwort = senden(b, "leitung", _seite(b, a.id, "plan-freigabe"), daten)
    assert antwort.status_code == 302, text(antwort)
    freigabe = _letzter(a.id, "plan-freigabe")
    assert freigabe.zustand == LaufZustand.ANGENOMMEN and freigabe.art == LaufArt.MENSCH
    assert zeile(a).plan == voll("planentwurf")


def test_plan_zurueckweisen_mit_grund(b: Besetzung) -> None:
    a = _freigabe(b)
    adresse = _seite(b, a.id, "plan-freigabe")
    ohne = {"erwartete_version": version(a), "aktion": "zurueckweisen", "grund": ""}
    assert senden(b, "leitung", adresse, ohne).status_code == 400
    mit = ohne | {"grund": "Schritt 2 ist zu grob"}
    assert senden(b, "leitung", adresse, mit).status_code == 302
    zurueck = _letzter(a.id, "plan-freigabe")
    assert zurueck.zustand == LaufZustand.ZURUECKGEWIESEN
    assert zurueck.grund == "Schritt 2 ist zu grob"


def test_vier_augen_sperrt_freigeben(b: Besetzung) -> None:
    b.projekt.vier_augen = True
    b.projekt.save()
    a = _freigabe(b, von_hand=name(b, "leitung"))
    adresse = _seite(b, a.id, "plan-freigabe")
    inhalt = text(angemeldet(b.nutzer("leitung")).get(adresse))
    assert 'value="freigeben"' not in inhalt
    assert "Eine andere Person mit Leitungsrecht" in inhalt
    andere = text(angemeldet(b.nutzer("admin")).get(adresse))
    assert 'value="freigeben"' in andere
    antwort = senden(
        b, "leitung", adresse, {"erwartete_version": version(a), "aktion": "freigeben"}
    )
    assert antwort.status_code == 400
    assert "Vier Augen" in text(antwort)
    assert zeile(a).schritt == "plan-freigabe"


def test_freigabe_veraltete_version(b: Besetzung) -> None:
    a = _freigabe(b)
    adresse = _seite(b, a.id, "plan-freigabe")
    for daten in (
        {"aktion": "freigeben"},
        {"aktion": "zurueckweisen", "grund": "alt"},
    ):
        antwort = senden(b, "leitung", adresse, daten | {"erwartete_version": version(a) - 1})
        assert antwort.status_code == 400
        assert "Der Stand hat sich geändert, bitte neu laden" in text(antwort)
    assert zeile(a).schritt == "plan-freigabe"


@pytest.mark.parametrize(
    ("wer", "status"), [("leser", 403), ("entwickler", 403), ("fremder", 404), ("admin", 200)]
)
def test_freigabe_rechte(b: Besetzung, wer: str, status: int) -> None:
    a = _freigabe(b)
    client = angemeldet(b.nutzer(wer))
    assert client.get(_seite(b, a.id, "plan-freigabe")).status_code == status
    daten = {"erwartete_version": version(a), "aktion": "freigeben"}
    antwort = client.post(_seite(b, a.id, "plan-freigabe"), daten)
    assert antwort.status_code == (302 if status == 200 else status)
    if status == 403:
        assert "Nötige Rolle: Leitung" in text(antwort)
        assert zeile(a).schritt == "plan-freigabe"


# --- Fixplan-Freigabe (f-freigabe) --------------------------------------------------------------


def _fixfreigabe(b: Besetzung) -> tuple[Any, list[str]]:
    a = aufgabe(b, "f-freigabe", kette="fehler")
    lauf(b, a, "f-ursache", LaufZustand.ANGENOMMEN, ausgabe=voll("f-ursache"))
    lauf(b, a, "f-wege", LaufZustand.ANGENOMMEN, ausgabe=voll("f-wege"))
    validiert = voll("f-validieren")
    lauf(b, a, "f-validieren", LaufZustand.ANGENOMMEN, ausgabe=validiert)
    return a, [v["art"] for v in validiert["validierungen"]]


def test_fixplan_freigeben_mit_weg(b: Besetzung) -> None:
    a, wege = _fixfreigabe(b)
    adresse = _seite(b, a.id, "f-freigabe")
    inhalt = text(angemeldet(b.nutzer("leitung")).get(adresse))
    assert 'name="weg"' in inhalt and "Ursache" in inhalt and "Validierung" in inhalt
    daten = {"erwartete_version": version(a), "aktion": "freigeben", "weg": wege[0]}
    antwort = senden(b, "leitung", adresse, daten)
    assert antwort.status_code == 302, text(antwort)
    freigabe = _letzter(a.id, "f-freigabe")
    assert freigabe.zustand == LaufZustand.ANGENOMMEN
    assert ergebnis(freigabe)["weg"] == wege[0]


def test_fixplan_zurueckweisen_ohne_weg(b: Besetzung) -> None:
    a, _wege = _fixfreigabe(b)
    daten = {"erwartete_version": version(a), "aktion": "zurueckweisen", "grund": "beide zu breit"}
    antwort = senden(b, "leitung", _seite(b, a.id, "f-freigabe"), daten)
    assert antwort.status_code == 302, text(antwort)
    assert _letzter(a.id, "f-freigabe").zustand == LaufZustand.ZURUECKGEWIESEN
