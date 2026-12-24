# SPDX-License-Identifier: EUPL-1.2
"""Anmeldung über Forgejo im Kern-Client (04 §1 „Anmeldung“, 09 §1, §2, E27): Bau aus den
Variablen `SC_OAUTH_*`, Adresse der Weiterleitung mit PKCE, Code-Tausch, Nutzer, Leserecht und
der Vergleich mit der Anmelde-Instanz. Gegen einen Schein-Transport; nichts verlässt den Prozess."""

import base64
import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from schwabencode_kern import forgejo, git
from tests.hilfen.forgejo_schein import ScheinForgejo, voller_eimer
from tests.hilfen.uhr import FestUhr

ANMELDE_URL = "https://anmeldung.example.org"
REPO = forgejo.Repo("werkstatt", "werk")
NUTZER_TOKEN = "nutzer-wert-zum-test"


@pytest.fixture(autouse=True)
def umgebung(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SC_OAUTH_FORGEJO_URL", ANMELDE_URL + "/")
    for name in (
        "SC_OAUTH_CLIENT_ZERT_DATEI",
        "SC_OAUTH_CLIENT_SCHLUESSEL_DATEI",
        "SC_OAUTH_CA_DATEI",
        "SC_OAUTH_PROXY_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def _anmeldung(schein: ScheinForgejo) -> forgejo.Forgejo:
    uhr = FestUhr()
    return forgejo.client_bauen_anmeldung(
        voller_eimer(uhr.jetzt()), uhr, transport=schein.transport()
    )


def test_anmelde_verbindung_aus_den_variablen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("CA-TEXT", encoding="utf-8")
    monkeypatch.setenv("SC_OAUTH_CA_DATEI", str(ca))
    monkeypatch.setenv("SC_OAUTH_PROXY_URL", "http://proxy.example.org:3128")
    v = forgejo.anmelde_verbindung()
    assert v.basis_url == ANMELDE_URL
    assert (v.kommentar_token, v.code_token) == ("", "")
    assert v.ca_pem == "CA-TEXT" and v.client_zertifikat_pem == ""
    assert v.proxy_url == "http://proxy.example.org:3128"
    assert (v.anfragen_je_sekunde, v.stoss, v.zeitlimit_s) == (2.0, 5, 30.0)


def test_pruefwert_ist_s256_ohne_auffuellung() -> None:
    quelle = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    # Beispiel aus RFC 7636 Anhang B.
    assert forgejo.pruefwert(quelle) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    erwartet = base64.urlsafe_b64encode(hashlib.sha256(b"abc").digest()).rstrip(b"=").decode()
    assert forgejo.pruefwert("abc") == erwartet


def test_anmelde_adresse() -> None:
    adresse = forgejo.anmelde_adresse(
        "zustand-1", "pruef-1", client_id="kunde", rueckkehr="https://sc.example.org/r/"
    )
    teile = urlsplit(adresse)
    assert f"{teile.scheme}://{teile.netloc}{teile.path}" == (
        ANMELDE_URL + "/login/oauth/authorize"
    )
    assert parse_qs(teile.query) == {
        "client_id": ["kunde"],
        "redirect_uri": ["https://sc.example.org/r/"],
        "response_type": ["code"],
        "state": ["zustand-1"],
        "code_challenge": ["pruef-1"],
        "code_challenge_method": ["S256"],
        "scope": ["read:user read:repository"],
    }


def test_token_tauschen_als_formular_ohne_schluessel() -> None:
    schein = ScheinForgejo(
        vorgabe=lambda r: httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
    )
    antwort = _anmeldung(schein).token_tauschen(
        "code-1", "quelle-1", "kunde", "kunden-geheimnis", "https://sc.example.org/r/"
    )
    assert antwort["access_token"] == "t"
    r = schein.anfragen[0]
    assert (r.method, str(r.url)) == ("POST", ANMELDE_URL + "/login/oauth/access_token")
    assert "authorization" not in r.headers
    assert parse_qs(r.content.decode()) == {
        "grant_type": ["authorization_code"],
        "code": ["code-1"],
        "code_verifier": ["quelle-1"],
        "client_id": ["kunde"],
        "client_secret": ["kunden-geheimnis"],
        "redirect_uri": ["https://sc.example.org/r/"],
    }
    assert "code-1" not in str(r.url)


def test_anmelde_nutzer_mit_nutzer_token() -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(200, json={"login": "anna"}))
    assert _anmeldung(schein).anmelde_nutzer(NUTZER_TOKEN) == {"login": "anna"}
    r = schein.anfragen[0]
    assert r.url.path == "/api/v1/user"
    assert r.headers["authorization"] == f"token {NUTZER_TOKEN}"


@pytest.mark.parametrize(
    ("status", "daten", "erwartet"),
    [
        (200, {"permissions": {"pull": True}}, True),
        (200, {"permissions": {"pull": False}}, False),
        (200, {}, False),
        (404, {}, False),
    ],
)
def test_leserecht(status: int, daten: dict[str, object], erwartet: bool) -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(status, json=daten))
    assert _anmeldung(schein).leserecht(REPO, NUTZER_TOKEN) is erwartet
    r = schein.anfragen[0]
    assert r.url.path == "/api/v1/repos/werkstatt/werk"
    assert r.headers["authorization"] == f"token {NUTZER_TOKEN}"


def test_leserecht_401_ist_token_ungueltig_ohne_ablehnung() -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(401, json={}))
    f = _anmeldung(schein)
    for _ in range(4):
        with pytest.raises(forgejo.TokenUngueltig):
            f.leserecht(REPO, NUTZER_TOKEN)
    assert len(schein.anfragen) == 4  # keine Sperre: 401 mit Nutzer-Token zählt nicht (04 §7)


def test_anmeldung_unterliegt_dem_schutzschalter() -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(403, json={}))
    f = _anmeldung(schein)
    for _ in range(3):
        with pytest.raises(forgejo.Abgelehnt):
            f.leserecht(REPO, NUTZER_TOKEN)
    with pytest.raises(forgejo.Gesperrt):
        f.token_tauschen("c", "q", "k", "g", "https://sc.example.org/r/")
    assert len(schein.anfragen) == 3


class GitAbgelehnt(Exception):
    pass


def test_git_zugriff_nimmt_vier_marken_und_zaehlt_ablehnungen() -> None:
    """04 §7: eine Marke je HTTP-Anfrage, git sendet je Aufruf bis zu vier (A1693); eine
    Ablehnung zählt für den Schutzschalter."""
    uhr = FestUhr()
    eimer = voller_eimer(uhr.jetzt())
    f = forgejo.Forgejo(forgejo.anmelde_verbindung(), eimer, uhr, transport=None)
    assert f.git_zugriff(lambda: "ok") == "ok"
    assert eimer.zustand.marken == 1.0

    def ablehnen() -> str:
        raise GitAbgelehnt("403")

    for _ in range(3):
        uhr.vor(10)
        with pytest.raises(forgejo.Abgelehnt):
            f.git_zugriff(ablehnen, (GitAbgelehnt,))
    aufrufe: list[int] = []
    with pytest.raises(forgejo.Gesperrt):
        f.git_zugriff(lambda: aufrufe.append(1))
    assert aufrufe == []


def test_git_tls_fehler_zaehlt_immer_und_heisst_konfigurationsfehler() -> None:
    """04 §7, A1694: ein gescheiterter TLS-Aufbau über git zählt, auch wenn der Aufrufer nur
    `GitAblehnung` nennt oder gar nichts, und wird als Konfigurationsfehler gemeldet."""
    uhr = FestUhr()
    eimer = voller_eimer(uhr.jetzt())
    f = forgejo.Forgejo(forgejo.anmelde_verbindung(), eimer, uhr, transport=None)

    def tls() -> str:
        raise git.GitTlsFehler("server verification failed: certificate signer not trusted")

    for nennt in [(), (git.GitAblehnung,), ()]:
        uhr.vor(10)
        with pytest.raises(forgejo.Konfigurationsfehler):
            f.git_zugriff(tls, nennt)
    assert eimer.zustand.gesperrt_bis is not None


@pytest.mark.parametrize(
    ("basis_url", "erwartet"),
    [
        (ANMELDE_URL, True),
        (ANMELDE_URL + "/", True),
        ("HTTPS://Anmeldung.Example.org", True),
        (ANMELDE_URL + ":443", True),  # Standardport, dieselbe Instanz
        (ANMELDE_URL + ":8443", False),
        ("https://andere.example.org", False),
        (ANMELDE_URL + "/unterpfad", False),
    ],
)
def test_auf_anmelde_instanz(basis_url: str, erwartet: bool) -> None:
    assert forgejo.auf_anmelde_instanz(basis_url) is erwartet
