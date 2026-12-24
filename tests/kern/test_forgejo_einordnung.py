# SPDX-License-Identifier: EUPL-1.2
"""Die eine Einordnung der Fehler einer Anfrage (K9, 04 §6, §7, A764–A768).

Einheitentests je Klasse an `forgejo.einordnen`, dann echte Sockets auf 127.0.0.1: ein Proxy, der
annimmt und schließt (TCP, mitten im Handshake, nach dem Handshake), ein TLS-Server mit
`CERT_REQUIRED` gegen einen Client ohne bzw. mit fremdem Zertifikat, und ein Server, dessen
Zertifikat der Client nicht kennt. Zertifikate erzeugt `tests.hilfen.zertifikate` (cryptography).
"""

import contextlib
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from schwabencode_kern import forgejo
from schwabencode_kern.forgejo import Einordnung, Schluessel, einordnen
from tests.hilfen.forgejo_schein import MemRatenzeile, voller_eimer
from tests.hilfen.uhr import FestUhr
from tests.hilfen.zertifikate import TestCA as CA  # Alias: pytest sammelt sie sonst als Testklasse
from tests.hilfen.zertifikate import ca_anlegen, server_kontext

# --- Einheitentests: je Klasse --------------------------------------------------------------


def _kette(fehler: httpx.TransportError, ursache: BaseException) -> httpx.TransportError:
    """Wie im Testabbild gemessen: httpx.X über `__cause__` <- httpcore.X, und httpcore.X hängt
    die Ursache nur an `__context__` (`raise exc from None`, httpcore 1.0.9)."""
    mitte = RuntimeError("httpcore")
    mitte.__context__ = ursache
    mitte.__suppress_context__ = True
    fehler.__cause__ = mitte
    return fehler


def _alert(grund: str) -> ssl.SSLError:
    fehler = ssl.SSLError(1, f"[SSL: {grund}] tlsv1 alert")
    fehler.reason = grund  # type: ignore[misc]  # setzt sonst der ssl-Kern
    return fehler


@pytest.mark.parametrize(
    "ausnahme",
    [
        httpx.ConnectError("Connection refused"),
        httpx.ReadError("Connection reset by peer"),
        httpx.RemoteProtocolError("Server disconnected without sending a response."),
        httpx.ReadTimeout("zu langsam"),
        httpx.ConnectTimeout("zu langsam"),
        httpx.ProxyError("Proxy weg"),
        _kette(
            httpx.ConnectError("x"), ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
        ),
        _kette(httpx.ReadError("x"), ssl.SSLZeroReturnError(6, "TLS/SSL connection closed")),
        _kette(httpx.ReadError("x"), ssl.SSLSyscallError(5, "Some I/O error occurred")),
        _kette(httpx.ReadError("x"), ConnectionResetError(104, "Connection reset by peer")),
        httpx.ConnectError("[SSL: kein Typ in der Kette]"),  # Text allein entscheidet nichts
    ],
)
def test_vorubergehend_netz_abbruch_zeitlimit_eof(ausnahme: httpx.TransportError) -> None:
    assert einordnen(Schluessel.KOMMENTAR, ausnahme=ausnahme) is Einordnung.VORUEBERGEHEND


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
def test_vorubergehend_status(status: int) -> None:
    assert einordnen(Schluessel.CODE, status=status) is Einordnung.VORUEBERGEHEND


@pytest.mark.parametrize("status", [401, 403])
def test_ablehnung_401_403(status: int) -> None:
    assert einordnen(Schluessel.KOMMENTAR, status=status) is Einordnung.ABLEHNUNG


def test_400_ist_ablehnung() -> None:
    """A764: Eine Kante mit verlangtem Client-Zertifikat antwortet ohne Zertifikat mit 400."""
    assert einordnen(Schluessel.KEINER, status=400) is Einordnung.ABLEHNUNG


def test_401_mit_nutzer_token_ist_nur_das_token() -> None:
    assert einordnen(Schluessel.NUTZER, status=401) is Einordnung.TOKEN
    assert einordnen(Schluessel.NUTZER, status=403) is Einordnung.ABLEHNUNG


@pytest.mark.parametrize("grund", sorted(forgejo.ZERTIFIKAT_ZURUECKGEWIESEN))
def test_ablehnung_zertifikats_alert(grund: str) -> None:
    ausnahme = _kette(httpx.ReadError("x"), _alert(grund))
    assert einordnen(Schluessel.KOMMENTAR, ausnahme=ausnahme) is Einordnung.ABLEHNUNG


@pytest.mark.parametrize(
    "ausnahme",
    [
        _kette(httpx.ConnectError("x"), ssl.SSLCertVerificationError(1, "verify failed")),
        _kette(httpx.ConnectError("x"), _alert("SSLV3_ALERT_HANDSHAKE_FAILURE")),
        _kette(httpx.ConnectError("x"), _alert("WRONG_VERSION_NUMBER")),
        httpx.UnsupportedProtocol("Request URL has an unsupported protocol 'ftp://'."),
    ],
)
def test_konfigurationsfehler(ausnahme: httpx.TransportError) -> None:
    assert einordnen(Schluessel.KOMMENTAR, ausnahme=ausnahme) is Einordnung.KONFIGURATION


@pytest.mark.parametrize("status", [404, 409, 422])
def test_endgueltig(status: int) -> None:
    assert einordnen(Schluessel.KOMMENTAR, status=status) is Einordnung.ENDGUELTIG


def test_zyklische_kette_endet() -> None:
    a, b = httpx.ReadError("a"), RuntimeError("b")
    a.__cause__, b.__context__ = b, a
    assert einordnen(Schluessel.KOMMENTAR, ausnahme=a) is Einordnung.VORUEBERGEHEND


def test_kein_fehler_ist_keine_einordnung() -> None:
    with pytest.raises(ValueError):
        einordnen(Schluessel.KOMMENTAR, status=200)


# --- Echte Sockets ------------------------------------------------------------------------------

Behandlung = Callable[[socket.socket], None]


class Server:
    """Nimmt auf 127.0.0.1 `anzahl` Verbindungen an und behandelt jede mit `behandeln`."""

    def __init__(self, behandeln: Behandlung, anzahl: int) -> None:
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(20)
        self.port = self.sock.getsockname()[1]
        self._behandeln, self._anzahl = behandeln, anzahl
        self._faden = threading.Thread(target=self._laufen, daemon=True)
        self._faden.start()

    def _laufen(self) -> None:
        for _ in range(self._anzahl):
            try:
                verbindung, _ = self.sock.accept()
            except OSError:
                return
            with contextlib.suppress(OSError):
                self._behandeln(verbindung)

    def schliessen(self) -> None:
        self.sock.close()
        self._faden.join(timeout=20)


@contextlib.contextmanager
def _server(behandeln: Behandlung, anzahl: int = 1) -> Iterator[Server]:
    server = Server(behandeln, anzahl)
    try:
        yield server
    finally:
        server.schliessen()


def _tcp_schliessen(verbindung: socket.socket) -> None:
    verbindung.close()


def _hallo_lesen_und_schliessen(verbindung: socket.socket) -> None:
    """Ein TLS-Proxy, der annimmt und schließt: SSL-EOF mitten im Handshake."""
    verbindung.recv(4096)
    verbindung.close()


def _tls_dann_schliessen(kontext: ssl.SSLContext) -> Behandlung:
    def behandeln(verbindung: socket.socket) -> None:
        with kontext.wrap_socket(verbindung, server_side=True) as tls:
            tls.recv(65536)  # Anfrage lesen, dann zu ohne Antwort: kein Reset, ein sauberer Schluss

    return behandeln


def _antworten(kontext: ssl.SSLContext) -> Behandlung:
    """TLS-Server; scheitert der Handshake, bleibt die Verbindung kurz offen, damit der Client
    den Alert liest und nicht nur einen Reset sieht."""

    def behandeln(verbindung: socket.socket) -> None:
        try:
            with kontext.wrap_socket(verbindung, server_side=True) as tls:
                tls.recv(65536)
                tls.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
        except ssl.SSLError:
            time.sleep(0.5)
            verbindung.close()

    return behandeln


@pytest.fixture(scope="module")
def ca() -> CA:
    return ca_anlegen()


@pytest.fixture(scope="module")
def fremde_ca() -> CA:
    return ca_anlegen("Fremde Test-CA")


def _mtls_kontext(ca: CA, ordner: Path) -> ssl.SSLContext:
    kontext = server_kontext(ca.ausstellen("localhost"), ordner)
    kontext.verify_mode = ssl.CERT_REQUIRED
    kontext.load_verify_locations(cadata=ca.zertifikat.zertifikat_pem)
    return kontext


def _client(
    port: int, ca: CA, zertifikat: tuple[str, str] = ("", "")
) -> tuple[forgejo.Forgejo, MemRatenzeile]:
    uhr = FestUhr()
    zeile = voller_eimer(uhr.jetzt())
    v = forgejo.Verbindung(
        basis_url=f"https://127.0.0.1:{port}",
        kommentar_token="kommentar-wert-zum-test",
        code_token="code-wert-zum-test",
        client_zertifikat_pem=zertifikat[0],
        client_schluessel_pem=zertifikat[1],
        ca_pem=ca.zertifikat.zertifikat_pem,
        zeitlimit_s=10.0,
    )
    return forgejo.Forgejo(v, zeile, uhr), zeile


@pytest.mark.parametrize("art", ["tcp", "hallo", "tls"])
def test_proxy_nimmt_an_und_schliesst_ist_voruebergehend(art: str, ca: CA, tmp_path: Path) -> None:
    """Dreimal in Folge: vorübergehend, der Schutzschalter bleibt zu (S8 statt S9)."""
    behandeln = {
        "tcp": _tcp_schliessen,
        "hallo": _hallo_lesen_und_schliessen,
        "tls": _tls_dann_schliessen(server_kontext(ca.ausstellen("localhost"), tmp_path)),
    }[art]
    with _server(behandeln, anzahl=3) as server:
        fj, zeile = _client(server.port, ca)
        for _ in range(3):
            with pytest.raises(forgejo.Voruebergehend) as fehler:
                fj.version()
            ursache = fehler.value.__cause__
            if art == "hallo":  # genau der Fall, den die alte Einordnung als Ablehnung zählte
                assert ursache is not None
                assert isinstance(forgejo._ssl_ursache(ursache), ssl.SSLEOFError)
            if art == "tls":
                assert isinstance(ursache, httpx.RemoteProtocolError)
    assert zeile.zustand.ablehnungen_in_folge == 0 and zeile.zustand.gesperrt_bis is None


def test_client_ohne_zertifikat_wird_abgelehnt_und_sperrt_nach_drei(ca: CA, tmp_path: Path) -> None:
    """Gegentest: Der Alert `certificate_required` ist eine Ablehnung, drei sperren (S9)."""
    with _server(_antworten(_mtls_kontext(ca, tmp_path)), anzahl=3) as server:
        fj, zeile = _client(server.port, ca)
        for _ in range(3):
            with pytest.raises(forgejo.Abgelehnt) as fehler:
                fj.version()
            assert isinstance(fehler.value.__cause__, httpx.TransportError)
        assert zeile.zustand.gesperrt_bis is not None
        with pytest.raises(forgejo.Gesperrt):
            fj.version()


def test_client_mit_fremdem_zertifikat_wird_abgelehnt(
    ca: CA, fremde_ca: CA, tmp_path: Path
) -> None:
    fremd = fremde_ca.ausstellen("client", client=True)
    with _server(_antworten(_mtls_kontext(ca, tmp_path)), anzahl=1) as server:
        fj, zeile = _client(server.port, ca, (fremd.zertifikat_pem, fremd.schluessel_pem))
        with pytest.raises(forgejo.Abgelehnt):
            fj.version()
    assert zeile.zustand.ablehnungen_in_folge == 1


def test_client_mit_richtigem_zertifikat_kommt_durch(ca: CA, tmp_path: Path) -> None:
    """Kontrolle des Aufbaus: Mit dem Zertifikat der CA antwortet derselbe Server."""
    eigen = ca.ausstellen("client", client=True)
    with _server(_antworten(_mtls_kontext(ca, tmp_path)), anzahl=1) as server:
        fj, zeile = _client(server.port, ca, (eigen.zertifikat_pem, eigen.schluessel_pem))
        assert fj.version() == {}
    assert zeile.zustand.ablehnungen_in_folge == 0


def test_serverzertifikat_unbekannt_ist_konfigurationsfehler(
    ca: CA, fremde_ca: CA, tmp_path: Path
) -> None:
    kontext = server_kontext(fremde_ca.ausstellen("localhost"), tmp_path)
    with _server(_antworten(kontext), anzahl=3) as server:
        fj, zeile = _client(server.port, ca)
        for _ in range(3):
            with pytest.raises(forgejo.Konfigurationsfehler) as fehler:
                fj.version()
            assert not isinstance(fehler.value, forgejo.Voruebergehend | forgejo.Abgelehnt)
    # 04 §7: jeder gescheiterte TLS-Aufbau zählt, der dritte sperrt (A1694).
    assert zeile.zustand.ablehnungen_in_folge == 3 and zeile.zustand.gesperrt_bis is not None
