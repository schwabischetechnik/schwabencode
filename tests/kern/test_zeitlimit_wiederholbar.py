# SPDX-License-Identifier: EUPL-1.2
"""`zeitlimit_s` der LLM-Verbindung (02 Z.54, A583) und `ausfuehrer.wiederholbar` (W3, A598)."""

from typing import Any

import httpx
import pytest

from schwabencode_kern.ausfuehrer import (
    AusgabeUngueltig,
    Modellprofil,
    Verbindung,
    ZeitlimitErreicht,
    gateway_fuer,
    wiederholbar,
)
from schwabencode_kern.forgejo import Einordnung, Schluessel, einordnen
from schwabencode_kern.git import GitFehler
from schwabencode_kern.llm import WARTEZEITEN_S, AnbieterFehler, HttpGateway, Nachricht
from schwabencode_kern.paket import PaketFehler
from tests.hilfen.uhr import FestUhr


def _antwort() -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})


def _anfragen(g: Any, zeitlimit_s: int) -> None:
    g.anfragen(
        [Nachricht("user", "x")],
        {"type": "object"},
        modell="m",
        temperatur=0.0,
        max_ausgabe_token=9,
        zeitlimit_s=zeitlimit_s,
    )


def _gateway_mit_aufzeichnung(
    verbindung: Verbindung, zeiten: list[Any], fehler: Exception | None = None
) -> Any:
    def handler(r: httpx.Request) -> httpx.Response:
        zeiten.append(r.extensions["timeout"]["read"])
        if fehler is not None:
            raise fehler
        return _antwort()

    profil = Modellprofil("p", "m", verbindung=verbindung)
    return gateway_fuer(profil, uhr=FestUhr(), transport=httpx.MockTransport(handler))


def test_vorgabe_der_verbindung_ist_600() -> None:
    assert Verbindung("http://ki.example.org/v1").zeitlimit_s == 600


def test_zeitlimit_je_versuch_ist_das_kleinere() -> None:
    zeiten: list[Any] = []
    v = Verbindung("http://ki.example.org/v1", zeitlimit_s=7)
    _anfragen(_gateway_mit_aufzeichnung(v, zeiten), 30)
    assert zeiten == [7]
    zeiten.clear()
    _anfragen(_gateway_mit_aufzeichnung(v, zeiten), 5)
    assert zeiten == [5]


def test_ohne_angabe_gilt_die_restzeit_des_laufs_bis_600() -> None:
    zeiten: list[Any] = []
    _anfragen(_gateway_mit_aufzeichnung(Verbindung("http://ki.example.org/v1"), zeiten), 900)
    assert zeiten == [600]


def test_ablauf_endet_nach_der_leiter_als_wiederholbarer_anbieterfehler() -> None:
    zeiten: list[Any] = []
    v = Verbindung("http://ki.example.org/v1", zeitlimit_s=7)
    g = _gateway_mit_aufzeichnung(v, zeiten, httpx.ReadTimeout("langsam"))
    with pytest.raises(AnbieterFehler, match="ReadTimeout") as e:
        _anfragen(g, 3000)
    assert zeiten == [7, 7, 7, 7]
    assert wiederholbar(e.value)


def test_http_gateway_vorgabe_ohne_verbindungslimit() -> None:
    zeiten: list[Any] = []

    def handler(r: httpx.Request) -> httpx.Response:
        zeiten.append(r.extensions["timeout"]["read"])
        return _antwort()

    g = HttpGateway("http://ki.example.org/v1", FestUhr(), transport=httpx.MockTransport(handler))
    _anfragen(g, 45)
    assert zeiten == [45]


def _status_fehler(status: int) -> tuple[AnbieterFehler, int]:
    """Der Fehler des Gateways nach einer festen Antwort `status` und die Zahl der Versuche."""
    versuche: list[int] = []

    def handler(r: httpx.Request) -> httpx.Response:
        versuche.append(status)
        return httpx.Response(status, text="nein")

    g = HttpGateway("http://ki.example.org/v1", FestUhr(), transport=httpx.MockTransport(handler))
    with pytest.raises(AnbieterFehler) as e:
        _anfragen(g, 30)
    return e.value, len(versuche)


@pytest.mark.parametrize(
    ("status", "erwartet"),
    [(400, False), (401, False), (404, False), (408, True), (429, True), (503, True)],
)
def test_wiederholbar_nach_status(status: int, erwartet: bool) -> None:
    assert wiederholbar(_status_fehler(status)[0]) is erwartet


def test_408_geht_ueber_die_leiter_wie_429() -> None:
    """408 ist das Zeitlimit einer Kante (A767): vorübergehend, also alle Versuche der Leiter."""
    assert _status_fehler(408)[1] == len(WARTEZEITEN_S) + 1 == _status_fehler(429)[1]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 408, 429, 500, 502, 503, 504])
def test_llm_und_forgejo_ordnen_allgemeine_status_gleich_ein(status: int) -> None:
    """Abschlussliste B4: Allgemeine HTTP-Bedeutungen ordnen beide Clients gleich ein, ohne
    gemeinsame Funktion (llm.py importiert forgejo nicht). „Vorübergehend“ in Forgejo heißt
    „wiederholbar“ im LLM-Client; ein Netzfehler ist in beiden vorübergehend."""
    forgejo_vorubergehend = einordnen(Schluessel.CODE, status=status) is Einordnung.VORUEBERGEHEND
    assert wiederholbar(_status_fehler(status)[0]) is forgejo_vorubergehend


def test_netzfehler_in_beiden_clients_vorubergehend() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("weg")

    g = HttpGateway("http://ki.example.org/v1", FestUhr(), transport=httpx.MockTransport(handler))
    with pytest.raises(AnbieterFehler) as e:
        _anfragen(g, 30)
    assert wiederholbar(e.value)
    ausnahme = httpx.ConnectError("weg")
    assert einordnen(Schluessel.CODE, ausnahme=ausnahme) is Einordnung.VORUEBERGEHEND


@pytest.mark.parametrize(
    ("fehler", "erwartet"),
    [
        (ZeitlimitErreicht("z"), True),
        (AnbieterFehler("netz"), True),
        (AnbieterFehler("401", wiederholbar=False), False),
        (AusgabeUngueltig("u"), False),
        (PaketFehler("p"), False),
        (GitFehler("g"), False),
        (ValueError("v"), False),
    ],
)
def test_wiederholbar_nach_art(fehler: BaseException, erwartet: bool) -> None:
    assert wiederholbar(fehler) is erwartet
