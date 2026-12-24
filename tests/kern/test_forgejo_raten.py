# SPDX-License-Identifier: EUPL-1.2
"""Ratenbegrenzung und Schutzschalter (04 §7, §11 Punkte 2 und 3).

Der Eimer ist eine reine Funktion über `Ratenzustand`; der Client nimmt vor jeder Anfrage eine
Marke und sendet bei offenem Schutzschalter nichts (Zähler am Schein-Transport)."""

import ssl
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from schwabencode_kern import forgejo
from tests.hilfen.forgejo_schein import VERBINDUNG, MemRatenzeile, ScheinForgejo, voller_eimer
from tests.hilfen.uhr import FestUhr

REPO = forgejo.Repo("werkstatt", "werk")
START = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)


@settings(max_examples=200, deadline=None)
@given(
    rate=st.sampled_from([0.5, 1.0, 2.0, 5.0]),
    stoss=st.integers(min_value=1, max_value=10),
    abstaende=st.lists(st.floats(min_value=0.0, max_value=1.5), min_size=1, max_size=120),
)
def test_kein_sekundenfenster_mit_mehr_als_stoss_plus_rate(
    rate: float, stoss: int, abstaende: list[float]
) -> None:
    """Anfragen zu beliebigen Zeiten; vergeben ist eine Marke, wenn `marke_nehmen` 0 liefert."""
    zustand = forgejo.Ratenzustand(marken=float(stoss), zuletzt_am=START)
    jetzt = START
    vergeben: list[datetime] = []
    for abstand in abstaende:
        jetzt += timedelta(seconds=abstand)
        zustand, warten = forgejo.marke_nehmen(zustand, jetzt, rate, stoss)
        assert warten >= 0
        if warten == 0:
            vergeben.append(jetzt)
    for i, beginn in enumerate(vergeben):
        im_fenster = [t for t in vergeben[i:] if t < beginn + timedelta(seconds=1)]
        assert len(im_fenster) <= stoss + rate


def test_wartezeit_bis_zur_naechsten_marke() -> None:
    zustand = forgejo.Ratenzustand(marken=0.0, zuletzt_am=START)
    zustand, warten = forgejo.marke_nehmen(zustand, START, 2.0, 5)
    assert warten == pytest.approx(0.5)
    zustand, warten = forgejo.marke_nehmen(zustand, START + timedelta(seconds=0.5), 2.0, 5)
    assert warten == 0


def test_client_wartet_ueber_die_uhr_und_nimmt_dann_die_marke() -> None:
    uhr = FestUhr()
    zeile = MemRatenzeile(forgejo.Ratenzustand(marken=0.0, zuletzt_am=uhr.jetzt()))
    schein = ScheinForgejo()
    forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport()).issue_lesen(REPO, 1)
    assert uhr.geschlafen == [pytest.approx(0.5)]
    assert len(schein.anfragen) == 1


# --- Schutzschalter ---------------------------------------------------------------------------


def _client(
    status: int, uhr: FestUhr
) -> tuple[forgejo.Forgejo, ScheinForgejo, MemRatenzeile, list]:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(status, text="nein"))
    zeile = voller_eimer(uhr.jetzt(), stoss=50)
    sperren: list[tuple[datetime, str]] = []
    fj = forgejo.Forgejo(
        VERBINDUNG,
        zeile,
        uhr,
        transport=schein.transport(),
        bei_sperre=lambda bis, fehler: sperren.append((bis, fehler)),
    )
    return fj, schein, zeile, sperren


@pytest.mark.parametrize("status", [400, 401, 403])
def test_nach_drei_ablehnungen_bis_gesperrt_bis_keine_anfrage(status: int) -> None:
    uhr = FestUhr()
    fj, schein, zeile, sperren = _client(status, uhr)
    for _ in range(3):
        with pytest.raises(forgejo.Abgelehnt):
            fj.issue_lesen(REPO, 1)
    assert len(schein.anfragen) == 3
    bis = uhr.jetzt() + timedelta(minutes=15)
    assert zeile.zustand.gesperrt_bis == bis and zeile.zustand.sperrstufe == 1
    assert [b for b, _ in sperren] == [bis]
    while uhr.jetzt() < bis:
        with pytest.raises(forgejo.Gesperrt):
            fj.issue_lesen(REPO, 1)
        uhr.vor(60)
    assert len(schein.anfragen) == 3


_NUTZER_TOKEN = "nutzer-wert-zum-test"
_KLIENT_GEHEIMNIS = "klient-geheimnis-4711"
_CODE = "tauschcode-zum-test-0815"
_PRUEFER = "pruefwert-zum-test-0815"


@pytest.mark.parametrize(
    ("token", "aufruf"),
    [
        (VERBINDUNG.kommentar_token, lambda fj: fj.kommentar_anlegen(REPO, 1, "text")),
        (VERBINDUNG.code_token, lambda fj: fj.pr_anlegen(REPO, "t", "x", "kopf", "main")),
        (_NUTZER_TOKEN, lambda fj: fj.anmelde_nutzer(_NUTZER_TOKEN)),
        (_KLIENT_GEHEIMNIS, lambda fj: fj.token_tauschen("c", "q", "id", _KLIENT_GEHEIMNIS, "r")),
        # T (K9b): auch der gespiegelte `code` und `code_verifier` des Tauschs
        (_CODE, lambda fj: fj.token_tauschen(_CODE, _PRUEFER, "id", _KLIENT_GEHEIMNIS, "r")),
        (_PRUEFER, lambda fj: fj.token_tauschen(_CODE, _PRUEFER, "id", _KLIENT_GEHEIMNIS, "r")),
    ],
)
def test_antworttext_wird_vor_dem_kuerzen_geschwaerzt(
    token: str, aufruf: Callable[[forgejo.Forgejo], object]
) -> None:
    """Jedes gesendete Geheimnis steht über die Grenze von 300 Zeichen hinweg im Antworttext
    (K9, A763): Kommentar-, Code- und Nutzer-Token, das Geheimnis des OAuth-Klienten."""
    rumpf = "x " * ((forgejo.ANTWORT_GRENZE - 5) // 2) + token
    uhr = FestUhr()
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(400, text=rumpf))
    fj = forgejo.Forgejo(VERBINDUNG, voller_eimer(uhr.jetzt()), uhr, transport=schein.transport())
    with pytest.raises(forgejo.Abgelehnt) as fehler:
        aufruf(fj)
    assert token[:3] not in str(fehler.value)
    assert str(fehler.value).endswith(" [gesch")  # der Schnitt trifft die Schwärzung


def test_geheim_als_str_wird_abgewiesen_ohne_anfrage_und_ohne_marke() -> None:
    """S4 (A820): Ein nackter str würde Zeichen für Zeichen zu bekannten Werten."""
    uhr = FestUhr()
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(200, json={}))
    zeile = voller_eimer(uhr.jetzt())
    vorher = zeile.zustand
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    with pytest.raises(TypeError, match="kein einzelner str"):
        fj._anfrage("GET", "/user", forgejo.Schluessel.KOMMENTAR, geheim="abc")
    assert schein.anfragen == [] and zeile.zustand == vorher


def test_transportfehler_text_wird_mit_den_bekannten_werten_geschwaerzt() -> None:
    """S1 (A820): Auch der Text eines Transportfehlers geht geschwärzt an `_fehler`."""
    uhr = FestUhr()
    schein = ScheinForgejo(
        vorgabe=lambda r: httpx.ConnectError(f"weg über {VERBINDUNG.kommentar_token}")
    )
    fj = forgejo.Forgejo(VERBINDUNG, voller_eimer(uhr.jetzt()), uhr, transport=schein.transport())
    with pytest.raises(forgejo.Voruebergehend) as fehler:
        fj.issue_lesen(REPO, 1)
    assert VERBINDUNG.kommentar_token not in str(fehler.value)
    assert "[geschwärzt]" in str(fehler.value)


def _verkettet(fehler: httpx.TransportError, ursache: BaseException) -> httpx.TransportError:
    mitte = RuntimeError("httpcore")  # wie httpx/httpcore: `__cause__`, dann `__context__`
    mitte.__context__ = ursache
    mitte.__suppress_context__ = True
    fehler.__cause__ = mitte
    return fehler


def test_serverzertifikat_ungueltig_ist_konfigurationsfehler_und_sperrt_nach_drei() -> None:
    """Der Typ in der Kette entscheidet, nicht der Text (A768): Die Zertifikatsprüfung ist ein
    Konfigurationsfehler (A765) und zählt als gescheiterter TLS-Aufbau (04 §7, A1694)."""
    uhr = FestUhr()
    schein = ScheinForgejo(
        vorgabe=lambda r: _verkettet(
            httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]"),
            ssl.SSLCertVerificationError(1, "certificate verify failed"),
        )
    )
    zeile = voller_eimer(uhr.jetzt())
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    for _ in range(3):
        with pytest.raises(forgejo.Konfigurationsfehler):
            fj.issue_lesen(REPO, 1)
    assert zeile.zustand.gesperrt_bis is not None
    vorher = len(schein.anfragen)
    with pytest.raises(forgejo.Gesperrt):
        fj.issue_lesen(REPO, 1)
    assert len(schein.anfragen) == vorher


def test_falsches_schema_zaehlt_nicht() -> None:
    """Ohne TLS-Aufbau wurde nichts gesendet: Konfigurationsfehler ohne Ablehnung (A1694)."""
    uhr = FestUhr()
    schein = ScheinForgejo(vorgabe=lambda r: httpx.UnsupportedProtocol("ftp"))
    zeile = voller_eimer(uhr.jetzt())
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    with pytest.raises(forgejo.Konfigurationsfehler):
        fj.issue_lesen(REPO, 1)
    assert zeile.zustand.ablehnungen_in_folge == 0


def test_ssl_im_text_allein_entscheidet_nichts() -> None:
    """Ohne `ssl.SSLError` in der Kette ist ein Transportfehler vorübergehend (A768)."""
    uhr = FestUhr()
    schein = ScheinForgejo(vorgabe=lambda r: httpx.ConnectError("[SSL: irgendwas]"))
    zeile = voller_eimer(uhr.jetzt())
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    with pytest.raises(forgejo.Voruebergehend):
        fj.issue_lesen(REPO, 1)
    assert zeile.zustand.ablehnungen_in_folge == 0


def test_netzfehler_ohne_tls_ist_voruebergehend_und_keine_ablehnung() -> None:
    uhr = FestUhr()
    schein = ScheinForgejo(vorgabe=lambda r: httpx.ConnectError("Connection refused"))
    zeile = voller_eimer(uhr.jetzt())
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    for _ in range(4):
        with pytest.raises(forgejo.Voruebergehend):
            fj.issue_lesen(REPO, 1)
    assert zeile.zustand.ablehnungen_in_folge == 0


def test_erfolg_setzt_die_folge_zurueck() -> None:
    uhr = FestUhr()
    fj, schein, zeile, _ = _client(403, uhr)
    for _ in range(2):
        with pytest.raises(forgejo.Abgelehnt):
            fj.issue_lesen(REPO, 1)
    schein.vorgabe = lambda r: httpx.Response(200, json={})
    fj.issue_lesen(REPO, 1)
    assert zeile.zustand.ablehnungen_in_folge == 0 and zeile.zustand.gesperrt_bis is None


def test_sperrstufe_verdoppelt_bis_vier_stunden() -> None:
    z = forgejo.Ratenzustand(marken=5.0, zuletzt_am=START)
    jetzt = START
    dauern = []
    for runde in range(7):
        # Nach Ablauf einer Sperre sperrt schon die nächste Ablehnung (A422).
        for _ in range(3 if runde == 0 else 1):
            z, _neu = forgejo.ablehnung(z, jetzt, "403")
        assert z.gesperrt_bis is not None
        dauern.append(z.gesperrt_bis - jetzt)
        jetzt = z.gesperrt_bis
    assert dauern[:5] == [timedelta(minutes=15 * 2**i) for i in range(5)]
    assert dauern[5:] == [timedelta(hours=4), timedelta(hours=4)]


@pytest.mark.parametrize("stufe", [5, 37, 1000])
def test_hohe_sperrstufe_sperrt_weiter_vier_stunden(stufe: int) -> None:
    """Tagelange Dauerablehnung: 2^stufe sprengte sonst `timedelta` (OverflowError), es würde
    nicht mehr gesperrt (04 §7 „keine einzige Anfrage“)."""
    z = forgejo.Ratenzustand(marken=5.0, zuletzt_am=START, sperrstufe=stufe)
    for _ in range(3):
        z, _neu = forgejo.ablehnung(z, START, "403")
    assert z.gesperrt_bis == START + timedelta(hours=4)
    assert z.sperrstufe <= forgejo.STUFE_HOECHSTENS + 1


def test_ablehnung_nach_einer_sperre_sperrt_sofort_wieder() -> None:
    """ANNAHME A422: Die Folge zählt über die Sperre hinweg, bis eine Antwort gelingt."""
    z = forgejo.Ratenzustand(marken=5.0, zuletzt_am=START)
    for _ in range(3):
        z, _neu = forgejo.ablehnung(z, START, "403")
    nach = z.gesperrt_bis
    assert nach is not None
    z, neu = forgejo.ablehnung(z, nach, "403")
    assert neu == nach + timedelta(minutes=30)


def test_eine_stunde_ohne_ablehnung_setzt_sperrstufe_zurueck() -> None:
    z = forgejo.Ratenzustand(marken=5.0, zuletzt_am=START)
    for _ in range(3):
        z, _neu = forgejo.ablehnung(z, START, "403")
    assert z.sperrstufe == 1 and z.gesperrt_bis == START + timedelta(minutes=15)
    # Die Stunde zählt ab dem Ende der Sperre (A422).
    z = forgejo.erfolg(z, START + timedelta(minutes=74))
    assert z.sperrstufe == 1
    z = forgejo.erfolg(z, START + timedelta(minutes=75))
    assert z.sperrstufe == 0
