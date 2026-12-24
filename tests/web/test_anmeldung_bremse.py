# SPDX-License-Identifier: EUPL-1.2
"""Bremse der Anmeldung (Entscheidung des Leitstands 12.12.2026, A490) und Ablauf des `state`.

Vor dem Code-Tausch stehen zwei Grenzen: je Client-Adresse und für alle zusammen. Ist eine
erreicht, zeigt die Anwendung eine Fehlerseite und fragt Forgejo nicht. So können Besucher den
Schutzschalter der Anmeldung (04 §7) nicht in einem Zeitraum auslösen.
Forgejo ist ein Schein-Transport; keine Anfrage verlässt den Prozess.
"""

from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.test import Client, override_settings
from django.utils import timezone

from schwabencode_kern import forgejo
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.konten import anmeldung, bremse
from schwabencode_web.konten.models import Anmeldeversuch
from tests.hilfen.forgejo_schein import ScheinForgejo
from tests.hilfen.uhr import FestUhr

pytestmark = pytest.mark.db

TOKEN = "nutzer-wert-zum-test"
FORGEJO_NUTZER = {"id": 41, "login": "anna", "full_name": "Anna", "email": "a@example.org"}
TAUSCH = "/login/oauth/access_token"


@pytest.fixture
def schein(db: None, monkeypatch: pytest.MonkeyPatch) -> ScheinForgejo:
    s = ScheinForgejo()
    s.wenn("POST", TAUSCH, lambda r: httpx.Response(200, json={"access_token": TOKEN}))
    s.wenn("GET", "/user", lambda r: httpx.Response(200, json=FORGEJO_NUTZER))
    uhr = FestUhr()
    uhr.zeit = timezone.now()
    monkeypatch.setattr(
        anmeldung,
        "client_fabrik",
        lambda: forgejo_dienste.anmeldung_fuer(uhr, transport=s.transport()),
    )
    return s


def _tausch_scheitert(schein: ScheinForgejo) -> None:
    schein.regeln.insert(
        0,
        lambda r: (
            httpx.Response(400, json={"error": "invalid_grant"})
            if r.url.path.endswith("access_token")
            else None
        ),
    )


def _versuch(adresse: str, **kopf: str) -> Any:
    """Anmeldung beginnen und mit gültigem `state` zurückkehren, von `adresse` aus."""
    client = Client(REMOTE_ADDR=adresse, **kopf)
    antwort = client.post("/anmelden/", {"next": "/"})
    state = parse_qs(urlsplit(antwort["Location"]).query)["state"][0]
    return client.get("/anmelden/rueckkehr/", {"code": "c", "state": state})


def _tausche(schein: ScheinForgejo) -> int:
    return sum(1 for r in schein.anfragen if r.url.path.endswith("access_token"))


def test_grenze_je_adresse_danach_keine_anfrage(schein: ScheinForgejo) -> None:
    _tausch_scheitert(schein)
    for _ in range(bremse.GRENZE_JE_ADRESSE):
        assert _versuch("2001:db8::1").status_code == 502
    gebremst = _versuch("2001:db8::1")
    assert gebremst.status_code == 429
    assert "Zu viele Anmeldeversuche" in gebremst.content.decode()
    assert _tausche(schein) == bremse.GRENZE_JE_ADRESSE


def test_globale_grenze_danach_keine_anfrage(schein: ScheinForgejo) -> None:
    _tausch_scheitert(schein)
    for nr in range(bremse.GRENZE_GESAMT):
        assert _versuch(f"2001:db8:1::{nr}").status_code == 502
    gebremst = _versuch("2001:db8:2::1")
    assert gebremst.status_code == 429
    assert _tausche(schein) == bremse.GRENZE_GESAMT


def test_globale_grenze_liegt_unter_dem_schutzschalter() -> None:
    assert bremse.GRENZE_GESAMT < forgejo.ABLEHNUNGEN_BIS_SPERRE
    assert bremse.GRENZE_JE_ADRESSE <= bremse.GRENZE_GESAMT


def test_besucher_loesen_den_schutzschalter_nicht_aus(schein: ScheinForgejo) -> None:
    from schwabencode_web.forgejo.models import Ratenstand

    _tausch_scheitert(schein)
    for nr in range(10):
        _versuch(f"2001:db8:3::{nr}")
    zeile = Ratenstand.objects.get(verbindung__isnull=True)
    assert zeile.gesperrt_bis is None
    assert zeile.ablehnungen_in_folge < forgejo.ABLEHNUNGEN_BIS_SPERRE


def test_gelungene_anmeldung_verbraucht_die_grenze_nicht(schein: ScheinForgejo) -> None:
    for _ in range(bremse.GRENZE_GESAMT + 2):
        assert _versuch("2001:db8:4::1").status_code == 302
    assert not Anmeldeversuch.objects.exists()


def test_grenze_gilt_nur_im_zeitraum(schein: ScheinForgejo) -> None:
    _tausch_scheitert(schein)
    _versuch("2001:db8:5::1")
    Anmeldeversuch.objects.update(am=timezone.now() - bremse.ZEITRAUM - timedelta(seconds=1))
    assert _versuch("2001:db8:5::1").status_code == 502
    assert _tausche(schein) == 2


def test_adresse_wird_nicht_im_klartext_gespeichert(schein: ScheinForgejo) -> None:
    _tausch_scheitert(schein)
    _versuch("2001:db8:6::1")
    gespeichert = Anmeldeversuch.objects.get().adresse
    assert "2001:db8:6::1" not in gespeichert and len(gespeichert) == 64


# --- Client-Adresse ----------------------------------------------------------------------------


def test_gefaelschter_proxy_kopf_ohne_konfiguration_aendert_die_adresse_nicht(
    schein: ScheinForgejo,
) -> None:
    _tausch_scheitert(schein)
    _versuch("2001:db8:7::1", HTTP_X_FORWARDED_FOR="2001:db8:f::1")
    gebremst = _versuch("2001:db8:7::1", HTTP_X_FORWARDED_FOR="2001:db8:f::2")
    assert gebremst.status_code == 429
    assert _tausche(schein) == 1


@override_settings(SC_PROXY_ADRESSKOPF="X-Forwarded-For")
def test_konfigurierter_proxy_kopf_nimmt_den_letzten_eintrag(schein: ScheinForgejo) -> None:
    _tausch_scheitert(schein)
    # Den ersten Eintrag kann der Besucher frei setzen; der letzte stammt vom Proxy.
    _versuch("2001:db8:8::1", HTTP_X_FORWARDED_FOR="2001:db8:f::1, 2001:db8:e::7")
    gebremst = _versuch("2001:db8:8::1", HTTP_X_FORWARDED_FOR="2001:db8:f::9, 2001:db8:e::7")
    assert gebremst.status_code == 429
    assert _versuch("2001:db8:8::1", HTTP_X_FORWARDED_FOR="2001:db8:e::8").status_code == 502


@pytest.mark.parametrize(
    ("kopf", "erwartet"),
    [
        ({}, "2001:db8:9::1"),
        ({"HTTP_X_FORWARDED_FOR": "2001:db8:e::7"}, "2001:db8:9::1"),
    ],
)
def test_client_adresse_ohne_konfiguration(kopf: dict[str, str], erwartet: str) -> None:
    from django.test import RequestFactory

    anfrage = RequestFactory().get("/", REMOTE_ADDR="2001:db8:9::1", **kopf)
    assert bremse.client_adresse(anfrage) == erwartet


@override_settings(SC_PROXY_ADRESSKOPF="X-Real-IP")
@pytest.mark.parametrize(
    ("wert", "erwartet"),
    [("2001:db8:e::7", "2001:db8:e::7"), ("kein-ip", "2001:db8:9::1"), ("", "2001:db8:9::1")],
)
def test_client_adresse_mit_konfiguration(wert: str, erwartet: str) -> None:
    from django.test import RequestFactory

    anfrage = RequestFactory().get("/", REMOTE_ADDR="2001:db8:9::1", HTTP_X_REAL_IP=wert)
    assert bremse.client_adresse(anfrage) == erwartet


# --- state: an die Sitzung gebunden, einmalig, mit Ablauf -------------------------------------


def test_state_laeuft_ab(schein: ScheinForgejo) -> None:
    client = Client()
    antwort = client.post("/anmelden/", {"next": "/"})
    state = parse_qs(urlsplit(antwort["Location"]).query)["state"][0]
    sitzung = client.session
    gemerkt = sitzung[anmeldung.SITZUNG]
    gemerkt["beginn"] = (
        timezone.now() - anmeldung.STATE_GUELTIG - timedelta(seconds=1)
    ).timestamp()
    sitzung[anmeldung.SITZUNG] = gemerkt
    sitzung.save()
    abgelaufen = client.get("/anmelden/rueckkehr/", {"code": "c", "state": state})
    assert abgelaufen.status_code == 400
    assert schein.anfragen == []


def test_state_aus_fremder_sitzung_gilt_nicht(schein: ScheinForgejo) -> None:
    eigener = Client()
    antwort = eigener.post("/anmelden/", {"next": "/"})
    state = parse_qs(urlsplit(antwort["Location"]).query)["state"][0]
    fremder = Client()
    fremder.post("/anmelden/", {"next": "/"})
    assert fremder.get("/anmelden/rueckkehr/", {"code": "c", "state": state}).status_code == 400
    assert schein.anfragen == []
