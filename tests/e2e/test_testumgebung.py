"""Rauchtest der Testumgebung (12 §3): eingerichtet, wiederholbar, anna meldet sich über OAuth an.

Voraussetzung: `bash werkzeuge/testumgebung.sh hoch`. Das richtet Forgejo zweimal ein (A691), der
Test prüft beide Läufe an der Testwerte-Datei und den Stand im Test-Forgejo. Kein S-Name: Die
Auswahl `-k` einer Baustufe trifft diesen Test nicht, `make e2e` führt ihn aus.
"""

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from tests.hilfen.e2e import forgejo_url, leser, versteckte_felder, werte_der_testumgebung

pytestmark = pytest.mark.e2e

# anna ist Besitzerin von werkstatt (Team Owners, S01 Org-Etikett): Forgejo meldet dann `owner`.
MITARBEIT = {"anna": "owner", "bert": "write", "lea": "read", "sc-bot": "write"}
# Ohne Rolle in der Organisation: Sie prüfen das Verhalten für Nicht-Besitzer und Nicht-Admins.
OHNE_ORGANISATION = ("bert", "lea", "fremd", "sc-bot")


@pytest.fixture(scope="module")
def werte() -> dict[str, Any]:
    return werte_der_testumgebung()


def test_zweiter_lauf_legt_nichts_an(werte: dict[str, Any]) -> None:
    laeufe = werte["laeufe"]
    assert len(laeufe) >= 2, "testumgebung.sh hoch richtet zweimal ein"
    vorletzter, letzter = laeufe[-2], laeufe[-1]
    assert letzter["angelegt"] == []
    assert letzter["ids"] == vorletzter["ids"]
    assert set(letzter["ids"]["nutzer"]) == {"anna", "bert", "lea", "fremd", "sc-bot"}
    assert set(letzter["ids"]["repos"]) == {"testprojekt", "leer"}
    assert set(letzter["ids"]["tokens"]) == {"kommentar", "code", "leser"}


def test_nutzer_repos_und_rechte_nach_12_3(werte: dict[str, Any]) -> None:
    with leser(werte) as f:
        for name, eintrag in werte["nutzer"].items():
            assert f.get(f"/users/{name}").json()["id"] == eintrag["id"]
        projekt = f.get("/repos/werkstatt/testprojekt").json()
        assert projekt["default_branch"] == "main" and not projekt["empty"]
        toml = f.get("/repos/werkstatt/testprojekt/contents/.schwabencode/projekt.toml")
        assert toml.status_code == 200
        assert "sc-test-python:lokal" in base64.b64decode(toml.json()["content"]).decode()
        leer = f.get("/repos/werkstatt/leer").json()
        assert leer["default_branch"] == "main" and not leer["empty"]
        assert f.get("/repos/werkstatt/leer/contents/.schwabencode").status_code == 404
        for repo in ("testprojekt", "leer"):
            for nutzer, recht in MITARBEIT.items():
                antwort = f.get(f"/repos/werkstatt/{repo}/collaborators/{nutzer}/permission")
                assert antwort.json()["permission"] == recht, (repo, nutzer)
            assert f.get(f"/repos/werkstatt/{repo}/collaborators/fremd").status_code == 404
            # Das gemeldete `owner` verdeckt annas eigenen Eintrag: Er besteht trotzdem.
            assert f.get(f"/repos/werkstatt/{repo}/collaborators/anna").status_code == 204
        # Nur anna ist Mitglied der Organisation (Owners); alle anderen haben dort keine Rolle.
        assert f.get("/orgs/werkstatt/members/anna").status_code == 204
        for nutzer in OHNE_ORGANISATION:
            assert f.get(f"/orgs/werkstatt/members/{nutzer}").status_code == 404, nutzer


@pytest.mark.parametrize("name", ["kommentar", "code"])
def test_bot_schluessel_gehoeren_sc_bot(werte: dict[str, Any], name: str) -> None:
    token = werte["tokens"][name]["wert"]
    antwort = httpx.get(
        f"{forgejo_url()}/api/v1/user", headers={"Authorization": f"token {token}"}, timeout=30
    )
    assert antwort.json()["login"] == "sc-bot"


def test_anna_meldet_sich_ueber_die_oauth_anwendung_an(werte: dict[str, Any]) -> None:
    """Der Weg von S01 (A643): Login-Formular, authorize mit PKCE, grant, Token gegen Code."""
    oauth, passwort = werte["oauth"], werte["nutzer"]["anna"]["passwort"]
    rueckkehr = oauth["rueckkehr"][0]
    pruefer = secrets.token_urlsafe(48)
    herausforderung = (
        base64.urlsafe_b64encode(hashlib.sha256(pruefer.encode()).digest()).decode().rstrip("=")
    )
    zustand = secrets.token_urlsafe(16)
    with httpx.Client(base_url=forgejo_url(), timeout=30) as browser:
        # Forgejo 15 schützt Formulare über die Herkunft der Anfrage; ein `_csrf`-Feld gibt es
        # nur in älteren Fassungen und geht dann mit.
        login = versteckte_felder(browser.get("/user/login").text)
        antwort = browser.post(
            "/user/login", data=login | {"user_name": "anna", "password": passwort}
        )
        assert antwort.status_code in (302, 303), antwort.text[:300]
        frage = {
            "client_id": oauth["client_id"],
            "redirect_uri": rueckkehr,
            "response_type": "code",
            "state": zustand,
            "code_challenge": herausforderung,
            "code_challenge_method": "S256",
        }
        antwort = browser.get(f"/login/oauth/authorize?{urlencode(frage)}")
        if antwort.status_code == 200:  # Seite „Zugriff gewähren“
            felder = versteckte_felder(antwort.text) | {"granted": "true"}
            antwort = browser.post("/login/oauth/grant", data=felder)
        assert antwort.status_code in (302, 303), antwort.text[:300]
        ziel = urlsplit(antwort.headers["location"])
        assert f"{ziel.scheme}://{ziel.netloc}{ziel.path}" == rueckkehr
        rueck = parse_qs(ziel.query)
        assert rueck["state"] == [zustand]
        tausch = browser.post(
            "/login/oauth/access_token",
            data={
                "grant_type": "authorization_code",
                "code": rueck["code"][0],
                "redirect_uri": rueckkehr,
                "client_id": oauth["client_id"],
                "client_secret": oauth["client_secret"],
                "code_verifier": pruefer,
            },
        )
        assert tausch.status_code == 200, tausch.text[:300]
        zugang = tausch.json()["access_token"]
    ich = httpx.get(
        f"{forgejo_url()}/api/v1/user", headers={"Authorization": f"Bearer {zugang}"}, timeout=30
    )
    assert ich.json()["login"] == "anna"
