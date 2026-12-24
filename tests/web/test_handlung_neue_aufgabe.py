# SPDX-License-Identifier: EUPL-1.2
"""Neue Aufgabe und Aufgabe aus Issue (09 §4 „Neue Aufgabe“, W5b-2), die Verweise der Tafel und
der CSRF-Schutz aller schreibenden Seiten dieses Bausteins.

Forgejo wird nie gefragt: `neue_aufgabe.anschluss.lesen` ist durch einen Schein ersetzt."""

from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import forgejo
from schwabencode_kern.zustand import LaufZustand
from schwabencode_web.aufgaben import models as m
from schwabencode_web.uebersicht import neue_aufgabe
from tests.hilfen.ausgabe import voll
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf, ohne_csrf, senden, text

pytestmark = pytest.mark.db


class ScheinIssue:
    def __init__(self, **roh: Any) -> None:
        self.roh: dict[str, Any] = {
            "title": "Zähler zeigt erledigte Freigaben",
            "body": "Nach dem Erledigen bleibt die Zahl stehen.",
            "state": "open",
            "pull_request": None,
        } | roh
        self.fehler: Exception | None = None
        self.aufrufe: list[int] = []

    def __call__(self, projekt: Any, nr: int) -> dict[str, Any]:
        self.aufrufe.append(nr)
        if self.fehler is not None:
            raise self.fehler
        return self.roh


@pytest.fixture
def b(db: None, monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    return bereit(monkeypatch)


@pytest.fixture
def issue(monkeypatch: pytest.MonkeyPatch) -> ScheinIssue:
    schein = ScheinIssue()
    monkeypatch.setattr(neue_aufgabe.anschluss, "lesen", schein)
    return schein


def _neu(b: Besetzung) -> str:
    return f"/p/{b.projekt.kurz}/neu/"


def _aus(b: Besetzung) -> str:
    return f"/p/{b.projekt.kurz}/aus-issue/"


# --- Neue Aufgabe -------------------------------------------------------------------------------


def test_neue_aufgabe_legt_aufgabe_und_erste_nachricht_an(b: Besetzung) -> None:
    seite = angemeldet(b.nutzer("entwickler")).get(_neu(b))
    assert seite.status_code == 200
    assert 'name="nachricht"' in text(seite) and "csrfmiddlewaretoken" in text(seite)
    antwort = senden(b, "entwickler", _neu(b), {"nachricht": "Bitte bündle die Freigaben."})
    assert antwort.status_code == 302
    neu = m.Aufgabe.objects.get(projekt=b.projekt)
    assert antwort["Location"] == f"/p/{b.projekt.kurz}/a/{neu.pk}/chat/"
    assert neu.schritt == "chat" and neu.angelegt_von == b.nutzer("entwickler")
    assert m.Chatnachricht.objects.get(aufgabe=neu).text == "Bitte bündle die Freigaben."


def test_neue_aufgabe_ohne_nachricht_ist_fehler(b: Besetzung) -> None:
    assert senden(b, "entwickler", _neu(b), {"nachricht": " "}).status_code == 400
    assert not m.Aufgabe.objects.filter(projekt=b.projekt).exists()


def test_nicht_eingerichtet_lehnt_der_dienst_ab(b: Besetzung) -> None:
    b.projekt.eingerichtet_am = None
    b.projekt.save()
    antwort = senden(b, "entwickler", _neu(b), {"nachricht": "Hallo"})
    assert antwort.status_code == 400
    assert "Das Projekt ist nicht eingerichtet" in text(antwort)
    assert not m.Aufgabe.objects.filter(projekt=b.projekt).exists()


@pytest.mark.parametrize("adresse", [_neu, _aus])
@pytest.mark.parametrize(("wer", "status"), [("leser", 403), ("fremder", 404)])
def test_rechte(b: Besetzung, issue: ScheinIssue, adresse: Any, wer: str, status: int) -> None:
    client = angemeldet(b.nutzer(wer))
    assert client.get(adresse(b)).status_code == status
    daten = {"nachricht": "x", "nr": 5, "aktion": "uebernehmen"}
    antwort = client.post(adresse(b), daten)
    assert antwort.status_code == status
    if status == 403:
        assert "Nötige Rolle: Entwickler" in text(antwort)
    assert not m.Aufgabe.objects.filter(projekt=b.projekt).exists()
    assert issue.aufrufe == []


# --- Aufgabe aus Issue --------------------------------------------------------------------------


def test_issue_lesen_bestaetigen_und_uebernehmen(b: Besetzung, issue: ScheinIssue) -> None:
    lesen = senden(b, "entwickler", _aus(b), {"nr": 12, "aktion": "lesen"})
    assert lesen.status_code == 200
    inhalt = text(lesen)
    assert "Zähler zeigt erledigte Freigaben" in inhalt and "bleibt die Zahl stehen" in inhalt
    assert 'value="uebernehmen"' in inhalt
    assert not m.Aufgabe.objects.filter(projekt=b.projekt).exists()
    # Der Titel kommt nie aus dem Formular: beim Übernehmen wird das Issue neu gelesen.
    daten = {"nr": 12, "aktion": "uebernehmen", "titel": "untergeschoben"}
    antwort = senden(b, "entwickler", _aus(b), daten)
    assert antwort.status_code == 302
    neu = m.Aufgabe.objects.get(projekt=b.projekt)
    assert antwort["Location"] == f"/p/{b.projekt.kurz}/a/{neu.pk}/"
    assert neu.issue_nr == 12 and neu.titel == "Zähler zeigt erledigte Freigaben"
    assert issue.aufrufe == [12, 12]


def test_zweites_uebernehmen_desselben_issues(b: Besetzung, issue: ScheinIssue) -> None:
    daten = {"nr": 12, "aktion": "uebernehmen"}
    assert senden(b, "entwickler", _aus(b), daten).status_code == 302
    antwort = senden(b, "leitung", _aus(b), daten)
    assert antwort.status_code == 400
    assert "Zu diesem Issue gibt es schon eine Aufgabe" in text(antwort)
    assert m.Aufgabe.objects.filter(projekt=b.projekt).count() == 1


@pytest.mark.parametrize(
    ("roh", "meldung"),
    [
        ({"pull_request": {"merged": False}}, "Pull Request"),
        ({"state": "closed"}, "geschlossen"),
    ],
)
def test_pr_und_geschlossenes_issue_abgewiesen(
    b: Besetzung, issue: ScheinIssue, roh: dict[str, Any], meldung: str
) -> None:
    issue.roh |= roh
    for aktion in ("lesen", "uebernehmen"):
        antwort = senden(b, "entwickler", _aus(b), {"nr": 3, "aktion": aktion})
        assert antwort.status_code == 400
        assert meldung in text(antwort)
    assert not m.Aufgabe.objects.filter(projekt=b.projekt).exists()


def test_forgejo_fehler_steht_am_formular(b: Besetzung, issue: ScheinIssue) -> None:
    issue.fehler = forgejo.Voruebergehend("Zeitüberschreitung")
    antwort = senden(b, "entwickler", _aus(b), {"nr": 3, "aktion": "lesen"})
    assert antwort.status_code == 400
    assert "Das Issue ließ sich nicht lesen" in text(antwort)


def test_issue_nummer_ist_pflicht(b: Besetzung, issue: ScheinIssue) -> None:
    antwort = senden(b, "entwickler", _aus(b), {"nr": "", "aktion": "lesen"})
    assert antwort.status_code == 400
    assert issue.aufrufe == []


# --- Tafel --------------------------------------------------------------------------------------


def test_tafel_verweist_fuer_entwickler_auf_die_formulare(b: Besetzung) -> None:
    tafel = f"/p/{b.projekt.kurz}/"
    inhalt = text(angemeldet(b.nutzer("entwickler")).get(tafel))
    assert f'href="{_neu(b)}"' in inhalt and f'href="{_aus(b)}"' in inhalt
    leser = text(angemeldet(b.nutzer("leser")).get(tafel))
    assert _neu(b) not in leser and _aus(b) not in leser


def test_aufgabenseite_verweist_auf_den_chat(b: Besetzung) -> None:
    a = aufgabe(b, "chat", issue_nr=None, titel="")
    inhalt = text(angemeldet(b.nutzer("leser")).get(f"/p/{b.projekt.kurz}/a/{a.id}/"))
    assert f'href="/p/{b.projekt.kurz}/a/{a.id}/chat/"' in inhalt


# --- CSRF ---------------------------------------------------------------------------------------


def _alle_posts(b: Besetzung) -> list[str]:
    chat = aufgabe(b, "chat", issue_nr=None, titel="")
    lauf(b, chat, "chat:entwurf", LaufZustand.ERGEBNIS, ausgabe=voll("chat-entwurf"))
    e = aufgabe(b, "entscheidungen", issue_nr=50)
    f = aufgabe(b, "plan-freigabe", issue_nr=51)
    g = aufgabe(b, "f-freigabe", issue_nr=52, kette="fehler")
    p = f"/p/{b.projekt.kurz}"
    return [
        f"{p}/neu/",
        f"{p}/aus-issue/",
        f"{p}/a/{chat.id}/chat/",
        f"{p}/a/{chat.id}/lauf/1/annahme/",
        f"{p}/a/{chat.id}/lauf/1/annahme/zurueckweisen/",
        f"{p}/a/{e.id}/schritt/entscheidungen/",
        f"{p}/a/{f.id}/schritt/plan-freigabe/",
        f"{p}/a/{g.id}/schritt/f-freigabe/",
    ]


def test_ohne_csrf_token_wird_jedes_absenden_abgewiesen(b: Besetzung, issue: ScheinIssue) -> None:
    client = ohne_csrf(b, "admin")
    for adresse in _alle_posts(b):
        antwort = client.post(adresse, {"aktion": "freigeben", "nachricht": "x", "nr": 1})
        assert antwort.status_code == 403, adresse
    assert issue.aufrufe == []
    assert m.Aufgabe.objects.filter(projekt=b.projekt).count() == 4


def test_kein_csrf_exempt_in_den_neuen_ansichten() -> None:
    for pfad in (
        "src/schwabencode_web/aufgaben/handlungsansichten.py",
        "src/schwabencode_web/uebersicht/neue_aufgabe.py",
    ):
        assert "csrf_exempt" not in Path(pfad).read_text()
