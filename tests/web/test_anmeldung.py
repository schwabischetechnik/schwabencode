# SPDX-License-Identifier: EUPL-1.2
"""Anmeldung über Forgejo (E24, 09 §1, 04 §1, §7) und die Sichtbarkeit am Client (09 §2, E27).

Forgejo ist ein Schein-Transport (`anmeldung.client_fabrik`); keine Anfrage verlässt den Prozess.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from schwabencode_kern import forgejo
from schwabencode_web import sichtbarkeit
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.forgejo.models import Ratenstand
from schwabencode_web.konten import anmeldung, bremse
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.geheimnisse import entschluesseln, verschluesseln
from schwabencode_web.projekte.models import Rolle
from schwabencode_web.uebersicht.models import Benachrichtigung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.forgejo_schein import ScheinForgejo
from tests.hilfen.kuerzstellen import (  # noqa: F401 (Fixtures)
    DICHT,
    _rest,
    harmlos_bekannt,
    mutante_liesse_rest,
)
from tests.hilfen.uhr import FestUhr
from tests.hilfen.web_seiten import angemeldet

pytestmark = pytest.mark.db

TOKEN = "nutzer-wert-zum-test"
FORGEJO_NUTZER = {"id": 41, "login": "anna", "full_name": "Anna Beispiel", "email": "a@example.org"}


@pytest.fixture
def schein(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinForgejo:
    s = ScheinForgejo()
    s.wenn(
        "POST",
        "/login/oauth/access_token",
        lambda r: httpx.Response(200, json={"access_token": TOKEN, "expires_in": 3600}),
    )
    s.wenn("GET", "/user", lambda r: httpx.Response(200, json=FORGEJO_NUTZER))
    uhr = FestUhr()
    uhr.zeit = timezone.now()
    monkeypatch.setattr(
        anmeldung,
        "client_fabrik",
        lambda: forgejo_dienste.anmeldung_fuer(uhr, transport=s.transport()),
    )
    return s


def _starten(client: Client, weiter: str = "/konto/") -> dict[str, list[str]]:
    antwort = client.post("/anmelden/", {"next": weiter})
    assert antwort.status_code == 302
    return parse_qs(urlsplit(antwort["Location"]).query)


def _zurueck(client: Client, **abfrage: str) -> Any:
    return client.get("/anmelden/rueckkehr/", abfrage)


# --- /anmelden/ --------------------------------------------------------------------------------


def test_anmeldeseite_zeigt_die_schaltflaeche(schein: ScheinForgejo) -> None:
    antwort = Client().get("/anmelden/?next=/konto/")
    text = antwort.content.decode()
    assert antwort.status_code == 200
    assert "Mit Forgejo anmelden" in text and 'value="/konto/"' in text
    assert schein.anfragen == []


def test_absenden_leitet_mit_state_und_pkce_weiter(schein: ScheinForgejo) -> None:
    client = Client()
    abfrage = _starten(client)
    gemerkt = client.session["sc_oauth"]
    assert abfrage["state"] == [gemerkt["state"]]
    assert abfrage["code_challenge"] == [forgejo.pruefwert(gemerkt["quelle"])]
    assert abfrage["code_challenge_method"] == ["S256"]
    assert abfrage["redirect_uri"] == ["http://localhost:8000/anmelden/rueckkehr/"]
    assert gemerkt["weiter"] == "/konto/"
    assert schein.anfragen == []


def test_fremdes_next_wird_zur_startseite(schein: ScheinForgejo) -> None:
    client = Client()
    _starten(client, "https://boese.example.org/")
    assert client.session["sc_oauth"]["weiter"] == "/"


def test_gesperrte_anmeldung_sendet_nichts(schein: ScheinForgejo) -> None:
    Ratenstand.objects.filter(verbindung__isnull=True).update(
        gesperrt_bis=timezone.now() + timedelta(minutes=10)
    )
    client = Client()
    seite = client.get("/anmelden/")
    assert "Anmeldung vorübergehend gesperrt" in seite.content.decode()
    assert "Mit Forgejo anmelden" not in seite.content.decode()
    antwort = client.post("/anmelden/", {"next": "/"})
    assert antwort.status_code == 503 and "sc_oauth" not in client.session
    assert schein.anfragen == []


# --- /anmelden/rueckkehr/ ----------------------------------------------------------------------


def test_erster_nutzer_wird_instanz_admin_und_kehrt_zu_next_zurueck(
    schein: ScheinForgejo,
) -> None:
    client = Client()
    state = _starten(client)["state"][0]
    quelle = client.session["sc_oauth"]["quelle"]
    antwort = _zurueck(client, code="code-1", state=state)
    assert antwort.status_code == 302 and antwort["Location"] == "/konto/"
    nutzer = Nutzer.objects.get(forgejo_id=41)
    assert (nutzer.username, nutzer.anzeigename, nutzer.email) == (
        "anna",
        "Anna Beispiel",
        "a@example.org",
    )
    assert nutzer.ist_instanz_admin
    assert entschluesseln(nutzer.oauth_token) == {"token": TOKEN}
    assert TOKEN.encode() not in bytes(nutzer.oauth_token)
    assert nutzer.oauth_token_ablauf is not None
    assert int(client.session["_auth_user_id"]) == nutzer.pk
    tausch = schein.anfragen[0]
    assert parse_qs(tausch.content.decode())["code_verifier"] == [quelle]
    assert schein.anfragen[1].headers["authorization"] == f"token {TOKEN}"


def test_weiterer_nutzer_wird_nicht_admin_und_vorhandener_wird_aktualisiert(
    schein: ScheinForgejo,
) -> None:
    fabrik.nutzer("bestand")
    vorhanden = fabrik.nutzer("alt", forgejo_id=41)
    client = Client()
    state = _starten(client)["state"][0]
    assert _zurueck(client, code="c", state=state).status_code == 302
    vorhanden.refresh_from_db()
    assert vorhanden.username == "anna" and not vorhanden.ist_instanz_admin
    assert Nutzer.objects.filter(forgejo_id=41).count() == 1


def test_falscher_state_wird_abgelehnt_ohne_anfrage(schein: ScheinForgejo) -> None:
    client = Client()
    _starten(client)
    antwort = _zurueck(client, code="c", state="falsch")
    assert antwort.status_code == 400
    assert schein.anfragen == [] and not Nutzer.objects.exists()


def test_rueckkehr_ohne_begonnene_anmeldung(schein: ScheinForgejo) -> None:
    assert _zurueck(Client(), code="c", state="x").status_code == 400
    assert schein.anfragen == []


def test_state_gilt_nur_einmal(schein: ScheinForgejo) -> None:
    client = Client()
    state = _starten(client)["state"][0]
    assert _zurueck(client, code="c", state=state).status_code == 302
    client.logout()
    assert _zurueck(client, code="c", state=state).status_code == 400


def test_fehler_vom_anbieter(schein: ScheinForgejo) -> None:
    client = Client()
    state = _starten(client)["state"][0]
    antwort = _zurueck(client, error="access_denied", state=state)
    assert antwort.status_code == 400
    assert "access_denied" in antwort.content.decode()
    assert schein.anfragen == []


@pytest.mark.usefixtures("harmlos_bekannt")
def test_fehler_vom_anbieter_wird_vor_dem_schnitt_geschwaerzt(schein: ScheinForgejo) -> None:
    """K9b S2 (A821): Der gespiegelte Fehlertext, erst geschwärzt, dann auf 100 Zeichen."""
    client = Client()
    state = _starten(client)["state"][0]
    antwort = _zurueck(client, error=DICHT, state=state)
    assert antwort.status_code == 400
    assert mutante_liesse_rest(DICHT, 100) and not _rest(antwort.content.decode())


def test_inaktiver_nutzer_wird_nicht_angemeldet(schein: ScheinForgejo) -> None:
    fabrik.nutzer("anna", forgejo_id=41, is_active=False)
    client = Client()
    state = _starten(client)["state"][0]
    antwort = _zurueck(client, code="c", state=state)
    assert antwort.status_code == 403
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    ("antwort", "status"),
    [
        (lambda r: httpx.Response(503, json={}), 502),
        (lambda r: httpx.Response(400, json={"error": "invalid_grant"}), 502),
        (lambda r: httpx.Response(200, json={}), 502),
    ],
)
def test_fehler_beim_tausch_zeigt_die_anmeldeseite(
    schein: ScheinForgejo,
    antwort: Callable[[httpx.Request], httpx.Response],
    status: int,
) -> None:
    schein.regeln.insert(0, lambda r: antwort(r) if r.url.path.endswith("access_token") else None)
    client = Client()
    state = _starten(client)["state"][0]
    seite = _zurueck(client, code="c", state=state)
    assert seite.status_code == status
    assert "Mit Forgejo anmelden" in seite.content.decode()
    assert "_auth_user_id" not in client.session


def test_sperre_wird_den_instanz_admins_gemeldet(
    schein: ScheinForgejo, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Geprüft wird der Schutzschalter selbst; die Bremse davor (A490) hat eigene Tests und
    # würde die dritte Ablehnung in einem Zeitraum verhindern.
    monkeypatch.setattr(bremse, "GRENZE_JE_ADRESSE", 10)
    monkeypatch.setattr(bremse, "GRENZE_GESAMT", 10)
    admin = fabrik.nutzer("chefin", ist_instanz_admin=True)
    schein.regeln.insert(0, lambda r: httpx.Response(403, json={}))
    for _ in range(3):
        client = Client()
        state = _starten(client)["state"][0]
        _zurueck(client, code="c", state=state)
    zeile = Ratenstand.objects.get(verbindung__isnull=True)
    assert zeile.gesperrt_bis is not None
    meldung = Benachrichtigung.objects.get(nutzer=admin)
    assert meldung.text.startswith("Anmeldung über Forgejo gesperrt bis ")


def test_anmeldesperre_aufheben(schein: ScheinForgejo) -> None:
    Ratenstand.objects.filter(verbindung__isnull=True).update(
        gesperrt_bis=timezone.now() + timedelta(hours=1), ablehnungen_in_folge=3
    )
    call_command("anmeldesperre_aufheben")
    zeile = Ratenstand.objects.get(verbindung__isnull=True)
    assert zeile.gesperrt_bis is None and zeile.ablehnungen_in_folge == 3


# --- /abmelden/ und Ablauf des Tokens ----------------------------------------------------------


def test_abmelden_nur_als_absenden(schein: ScheinForgejo) -> None:
    client = angemeldet(fabrik.nutzer())
    assert client.get("/abmelden/").status_code == 405
    antwort = client.post("/abmelden/")
    assert antwort.status_code == 302 and antwort["Location"] == "/anmelden/"
    assert "_auth_user_id" not in client.session


def test_abgelaufenes_token_meldet_ab(schein: ScheinForgejo) -> None:
    nutzer = fabrik.nutzer(oauth_token_ablauf=timezone.now() - timedelta(minutes=1))
    client = angemeldet(nutzer)
    antwort = client.get("/konto/")
    assert antwort.status_code == 302
    assert antwort["Location"] == "/anmelden/?next=/konto/"
    assert "_auth_user_id" not in client.session


# --- Sichtbarkeit am Client (09 §2, A427, A473) -------------------------------------------------


def _projekt_mit_token(basis_url: str = "http://forgejo:3000") -> tuple[Any, Nutzer]:
    projekt = fabrik.projekt(
        forgejo=fabrik.verbindung("forgejo", einstellungen={"basis_url": basis_url})
    )
    nutzer = fabrik.nutzer(oauth_token=verschluesseln({"token": TOKEN}))
    return projekt, nutzer


@pytest.mark.parametrize(
    ("antwort", "erwartet"),
    [
        (httpx.Response(200, json={"permissions": {"pull": True}}), True),
        (httpx.Response(200, json={"permissions": {"pull": False}}), False),
        (httpx.Response(404, json={}), False),
    ],
)
def test_leserecht_ueber_den_client(
    schein: ScheinForgejo, antwort: httpx.Response, erwartet: bool
) -> None:
    projekt, nutzer = _projekt_mit_token()
    schein.antworten.append(antwort)
    assert sichtbarkeit.anschluss.leserecht(nutzer, projekt) is erwartet
    r = schein.anfragen[0]
    assert r.url.path == f"/api/v1/repos/{projekt.repo_besitzer}/{projekt.repo_name}"
    assert r.headers["authorization"] == f"token {TOKEN}"


@pytest.mark.parametrize(
    "antwort",
    [httpx.Response(503, json={}), httpx.Response(403, json={}), httpx.ConnectError("weg")],
)
def test_abfragefehler_ueber_den_client(schein: ScheinForgejo, antwort: Any) -> None:
    projekt, nutzer = _projekt_mit_token()
    schein.antworten.append(antwort)
    with pytest.raises(sichtbarkeit.AbfrageFehler):
        sichtbarkeit.anschluss.leserecht(nutzer, projekt)


def test_gesperrte_anmeldung_ist_abfragefehler_ohne_anfrage(schein: ScheinForgejo) -> None:
    projekt, nutzer = _projekt_mit_token()
    Ratenstand.objects.filter(verbindung__isnull=True).update(
        gesperrt_bis=timezone.now() + timedelta(minutes=10)
    )
    with pytest.raises(sichtbarkeit.AbfrageFehler):
        sichtbarkeit.anschluss.leserecht(nutzer, projekt)
    assert schein.anfragen == []


def test_401_und_fehlendes_token_sind_token_ungueltig(schein: ScheinForgejo) -> None:
    projekt, nutzer = _projekt_mit_token()
    schein.antworten.append(httpx.Response(401, json={}))
    with pytest.raises(sichtbarkeit.TokenUngueltig):
        sichtbarkeit.anschluss.leserecht(nutzer, projekt)
    ohne = fabrik.nutzer()
    with pytest.raises(sichtbarkeit.TokenUngueltig):
        sichtbarkeit.anschluss.leserecht(ohne, projekt)
    assert len(schein.anfragen) == 1


def test_token_ungueltig_meldet_auf_der_seite_ab(schein: ScheinForgejo) -> None:
    projekt, nutzer = _projekt_mit_token()
    Rolle.objects.create(projekt=projekt, nutzer=nutzer, rolle="admin")
    schein.antworten.append(httpx.Response(401, json={}))
    client = angemeldet(nutzer)
    antwort = client.get(f"/p/{projekt.kurz}/einrichtung/")
    assert antwort.status_code == 302 and antwort["Location"].startswith("/anmelden/?next=")
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    ("basis_url", "erwartet"),
    [("http://forgejo:3000/", True), ("https://anderes.example.org", False), ("", True)],
)
def test_anmelde_instanz(db: None, basis_url: str, erwartet: bool) -> None:
    projekt = fabrik.projekt(
        forgejo=fabrik.verbindung("forgejo", einstellungen={"basis_url": basis_url})
    )
    assert sichtbarkeit.anschluss.anmelde_instanz(projekt) is erwartet
