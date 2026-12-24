"""Schlagbaum der Entschlüsselung im web-Prozess (01 §8, E30, Bau W1).

01 §8 sagt: „Entschlüsselt wird nur im Worker und nur für die Dauer eines Aufrufs.“ Zwei
Ausnahmen gelten in `web`. W1 baut die Ausnahme A1 (`Nutzer.oauth_token` für die
Sichtbarkeitsprüfung). Nach E30 schützt die Regel gespeicherte Geheimnisse vor den Code-Wegen von
`web`, aber nicht vor einem kompromittierten `web`.

Was W1 prüft: die Entschlüsselungsstelle `entschluesseln` mit ihrem Schlagbaum, und die beiden
benannten Funktionen der Ausnahme A1, `oauth_token_lesen` und `nutzer_token`. Der Empfänger des
Klartexts, `client_fabrik().leserecht(repo, token)`, ist die Ausnahme A1 selbst und kein
Prüfgegenstand von W1. Scharf geschaltet wird der Schlagbaum erst mit W8 in `asgi.py`. Bis dahin
setzt ihn hier die Fixture `web_prozess`.
"""

import sys
from typing import Any

import pytest
from django.core.cache import cache

from schwabencode_web import sichtbarkeit
from schwabencode_web.__main__ import HTTP_BEFEHL_VERWEIGERT, befehl
from schwabencode_web.konten import anmeldung
from schwabencode_web.projekte import geheimnisse
from schwabencode_web.projekte.geheimnisse import EntschluesselnInWeb, verschluesseln
from schwabencode_web.projekte.verbindungen import geheimnisse_lesen
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.schlagbaum import Spion, verbotene_versuche, web_prozess  # noqa: F401 (Fixtures)

pytestmark = pytest.mark.db


def _verschluckt(geheim: bytes) -> dict[str, Any] | None:
    """Schluckt jeden Fehler, wie `verbindung_testen` beim Clientaufbau (verbindungen.py)."""
    try:
        return geheimnisse.entschluesseln(geheim)
    except Exception:
        return None


# --- T-A4s Spion am Schlagbaum ------------------------------------------------------------------


def test_spion_zaehlt_den_verschluckten_versuch(
    web_prozess: None,  # noqa: F811 (importierte Fixture)
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """T-A4s (a): Auch ein verschluckter Versuch im web-Prozess zählt."""
    assert _verschluckt(verschluesseln({"probe": "x"})) is None
    assert verbotene_versuche.versuche == 1
    assert verbotene_versuche.klartext == []  # der Schlagbaum steht VOR dem Entschlüsseln


def test_spion_ohne_web_prozess_zaehlt_nichts(
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """T-A4s (c): Im Worker entschlüsselt dieselbe Funktion, und es zählt kein Versuch."""
    assert _verschluckt(verschluesseln({"probe": "x"})) == {"probe": "x"}
    assert verbotene_versuche.versuche == 0


class _FalscherClient:
    def __init__(self) -> None:
        self.token: list[Any] = []

    def leserecht(self, repo: Any, token: Any) -> bool:
        self.token.append(token)
        return True


def test_sichtpruefung_entschluesselt_nur_ueber_die_ausnahme(
    db: None,
    monkeypatch: pytest.MonkeyPatch,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """T-A4s (b): Die Sichtprüfung bei leerem Cache erreicht `_klartext` nur über
    `oauth_token_lesen`, ohne einen verbotenen Versuch. Der Zähler wird zuerst gelesen."""
    cache.clear()
    client = _FalscherClient()
    monkeypatch.setattr(anmeldung, "client_fabrik", lambda: client)
    nutzer = fabrik.nutzer(oauth_token=verschluesseln({"token": "probe-a"}))
    projekt = fabrik.projekt()
    ergebnis: bool | None = None
    fehler: Exception | None = None
    try:
        ergebnis = sichtbarkeit.leserecht(nutzer, projekt)
    except Exception as e:
        fehler = e
    assert verbotene_versuche.versuche == 0
    assert fehler is None
    assert ergebnis is True
    assert client.token == ["probe-a"]
    assert verbotene_versuche.klartext == ["oauth_token_lesen"]


def test_oauth_token_lesen_ohne_zeile_oder_ohne_token(db: None) -> None:
    assert geheimnisse.oauth_token_lesen(10**9) is None
    assert geheimnisse.oauth_token_lesen(fabrik.nutzer().pk) is None


# --- T-A5 Ausnahme wird durchgereicht -----------------------------------------------------------


def test_geheimnisse_lesen_reicht_den_schlagbaum_durch(
    db: None,
    web_prozess: None,  # noqa: F811 (importierte Fixture)
    verbotene_versuche: Spion,  # noqa: F811 (importierte Fixture)
) -> None:
    """T-A5: Im web-Prozess wird aus dem Schlagbaum kein `ValueError`, also kein stilles `{}`."""
    v = fabrik.verbindung("forgejo", geheimnisse=verschluesseln({"probe": "x"}))
    with pytest.raises(EntschluesselnInWeb):
        geheimnisse_lesen(v)
    assert verbotene_versuche.klartext == []


# --- T-A7 HTTP-Einstieg über __main__ -----------------------------------------------------------


@pytest.mark.parametrize("argumente", [["runserver"], ["testserver", "probe"]])
def test_http_befehle_von_django_sind_verweigert(argumente: list[str]) -> None:
    """T-A7: `runserver` und `testserver` wären HTTP-Einstiege ohne den Schlagbaum aus `asgi.py`.
    Der Text ist fest und enthält kein Argument."""
    with pytest.raises(SystemExit) as e:
        befehl(argumente)
    assert str(e.value) == HTTP_BEFEHL_VERWEIGERT


def test_andere_befehle_wie_bisher() -> None:
    django = [sys.executable, "-m", "django"]
    assert befehl(["migrate", "--noinput"]) == [*django, "migrate", "--noinput"]
    assert befehl(["shell"]) == [*django, "shell"]
    assert befehl(["web"])[:2] == ["gunicorn", "schwabencode_web.asgi:application"]
