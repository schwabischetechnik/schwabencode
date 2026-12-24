"""S18 (12 §4): mTLS und Proxy einer gespeicherten Forgejo-Verbindung, ohne Forgejo.

Ein TLS-Server im Testprozess verlangt ein Client-Zertifikat der Test-CA (`CERT_REQUIRED`, nur
TLS 1.3) und antwortet auf `GET /api/v1/version`. Die Verbindung steht als Modellzeile mit
verschlüsselten Geheimnissen in der Datenbank und wird wie im Betrieb über
`forgejo_fuer` bzw. `kern.forgejo.client_bauen` gebaut, ohne Schein-Transport.

Ein Test, ein Fall (Fallzahl der Baustufe, plan-w5c-2 §9 Befund 24): (a) ohne Client-Zertifikat
scheitert die Anfrage, eingeordnet als Ablehnung (Alert certificate_required, A766), (b) mit
Zertifikat gelingt sie, (c) über einen CONNECT-Proxy gelingt sie mit genau einem Tunnel.
"""

import socket
import ssl
import threading
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any

import httpx
import pytest

from schwabencode_kern import forgejo
from schwabencode_web.forgejo.dienste import forgejo_fuer
from schwabencode_web.projekte.geheimnisse import verschluesseln
from schwabencode_web.projekte.models import Verbindung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen import zertifikate
from tests.hilfen.e2e import ScheinUhr, jobs_aufraeumen, ssh_zaehlung  # noqa: F401 (Fixtures)
from tests.hilfen.weiterleitung import ConnectProxy, _schliessen
from tests.hilfen.zertifikate import Zertifikat, ca_anlegen, server_kontext

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

VERSION = {"version": "s18"}
CLIENT_NAME = "schwabencode-s18"


class MtlsServer:
    """Ein TLS-Server, der nur mit Client-Zertifikat antwortet; eine Verbindung nach der anderen.
    Er merkt sich die Anfragen, die Namen der Client-Zertifikate und seine eigenen TLS-Fehler."""

    def __init__(self, kontext: ssl.SSLContext) -> None:
        self._kontext = kontext
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._server.getsockname()[1]
        self.anfragen: list[str] = []
        self.client_namen: list[str] = []
        self.tls_fehler: list[str] = []
        self._faden = threading.Thread(target=self._annehmen, daemon=True)
        self._faden.start()

    def __enter__(self) -> "MtlsServer":
        return self

    def __exit__(
        self,
        art: type[BaseException] | None,
        fehler: BaseException | None,
        spur: TracebackType | None,
    ) -> None:
        _schliessen(self._server)  # shutdown weckt das wartende accept()
        self._faden.join(timeout=5)
        assert not self._faden.is_alive(), "der Server-Faden endet nicht"

    def _annehmen(self) -> None:
        while True:
            try:
                roh, _ = self._server.accept()
            except OSError:
                return  # geschlossen
            roh.settimeout(10)
            # Ein gescheiterter Handschlag schließt den TLS-Socket samt `roh`. Über die Kopie
            # bleibt die Verbindung offen, bis gelesen ist, was der Client schon geschickt hat:
            # Schlösse der Server mit ungelesenen Daten, sähe der Client ein RST (ECONNRESET)
            # statt des Alerts certificate_required.
            kopie = roh.dup()
            try:
                self._bedienen(roh)
            except ssl.SSLError as e:
                self.tls_fehler.append(str(e.reason))
                _leerlesen(kopie)
            except OSError:
                pass
            finally:
                roh.close()
                kopie.close()

    def _bedienen(self, roh: socket.socket) -> None:
        with self._kontext.wrap_socket(roh, server_side=True) as s:
            kopf = b""
            while b"\r\n\r\n" not in kopf:
                teil = s.recv(4096)
                if not teil:
                    return
                kopf += teil
            methode, pfad, _ = kopf.split(b"\r\n", 1)[0].decode("ascii").split(" ", 2)
            self.anfragen.append(f"{methode} {pfad}")
            zertifikat: Any = s.getpeercert() or {}
            namen = dict(teil[0] for teil in zertifikat.get("subject", ()))
            self.client_namen.append(str(namen.get("commonName", "")))
            gefunden = (methode, pfad) == ("GET", "/api/v1/version")
            rumpf = httpx.Response(200, json=VERSION).content if gefunden else b"{}"
            zeile = b"200 OK" if gefunden else b"404 Not Found"
            s.sendall(
                b"HTTP/1.1 " + zeile + b"\r\nContent-Type: application/json\r\n"
                b"Content-Length: " + str(len(rumpf)).encode() + b"\r\n"
                b"Connection: close\r\n\r\n" + rumpf
            )


def _leerlesen(s: socket.socket) -> None:
    """Liest, bis der Client schließt, höchstens 2 s je Lesen."""
    s.settimeout(2)
    try:
        while s.recv(4096):
            pass
    except OSError:
        pass


def _server_kontext(ca: zertifikate.TestCA, ordner: Path) -> ssl.SSLContext:
    kontext = server_kontext(ca.ausstellen("127.0.0.1"), ordner)
    kontext.minimum_version = ssl.TLSVersion.TLSv1_3
    kontext.verify_mode = ssl.CERT_REQUIRED
    kontext.load_verify_locations(cadata=ca.zertifikat.zertifikat_pem)
    return kontext


def _verbindung(
    port: int, ca: zertifikate.TestCA, client: Zertifikat | None, proxy_url: str = ""
) -> Verbindung:
    """Eine gespeicherte Forgejo-Verbindung wie nach dem Formular: Geheimnisse verschlüsselt."""
    geheim = {
        "kommentar_token": "s18-kommentar",
        "code_token": "s18-code",
        "ca_pem": ca.zertifikat.zertifikat_pem,
    }
    if client is not None:
        geheim["client_zertifikat_pem"] = client.zertifikat_pem
        geheim["client_schluessel_pem"] = client.schluessel_pem
    einstellungen = {
        "basis_url": f"https://127.0.0.1:{port}",
        "bot_name": "sc-bot",
        "proxy_url": proxy_url,
    }
    return fabrik.verbindung(
        "forgejo", einstellungen=einstellungen, geheimnisse=verschluesseln(geheim)
    )


def _kette(fehler: BaseException) -> list[BaseException]:
    """Die Ausnahme und ihre Ursachen (`__cause__`, sonst `__context__`)."""
    glieder: list[BaseException] = []
    glied: BaseException | None = fehler
    while glied is not None and all(glied is not g for g in glieder):
        glieder.append(glied)
        glied = glied.__cause__ or glied.__context__
    return glieder


def _fehlerbild(fehler: BaseException) -> str:
    return " <- ".join(
        f"{type(g).__name__}" + (f"[{g.reason}]" if isinstance(g, ssl.SSLError) else "")
        for g in _kette(fehler)
    )


def test_S18_mtls_und_proxy(tmp_path: Path, record_property: Callable[[str, object], None]) -> None:
    ca = ca_anlegen()
    client = ca.ausstellen(CLIENT_NAME, client=True)
    uhr = ScheinUhr()
    with MtlsServer(_server_kontext(ca, tmp_path)) as server, ConnectProxy() as proxy:
        # (a) Ohne Client-Zertifikat: Der Server weist ab, die Einordnung ist eine Ablehnung.
        ohne = forgejo_fuer(_verbindung(server.port, ca, None), uhr=uhr)
        with pytest.raises(forgejo.ForgejoFehler) as gescheitert:
            ohne.version()
        bild = _fehlerbild(gescheitert.value)
        record_property("s18_fehlerbild_ohne_zertifikat", bild)  # gemessen, im JUnit-Bericht
        ursache = gescheitert.value.__cause__
        assert isinstance(ursache, httpx.TransportError), bild
        art = forgejo.einordnen(forgejo.Schluessel.KEINER, ausnahme=ursache)
        assert art is forgejo.Einordnung.ABLEHNUNG, f"{art}: {bild}"
        assert isinstance(gescheitert.value, forgejo.Abgelehnt), bild
        gruende = [g.reason for g in _kette(gescheitert.value) if isinstance(g, ssl.SSLError)]
        assert gruende == ["TLSV13_ALERT_CERTIFICATE_REQUIRED"], bild
        assert server.anfragen == [], "ohne Zertifikat erreicht keine Anfrage den Server"
        assert server.tls_fehler, "der Server hat den Handschlag abgewiesen"

        # (b) Mit Client-Zertifikat: 200 und JSON, über den Bau des Clients und über `Forgejo`.
        mit = forgejo_fuer(_verbindung(server.port, ca, client), uhr=uhr)
        with forgejo.client_bauen(mit.v, forgejo.Schluessel.KEINER) as c:
            antwort = c.get("/version")
        assert antwort.status_code == 200 and antwort.json() == VERSION
        assert mit.version() == VERSION
        assert server.anfragen == ["GET /api/v1/version"] * 2
        assert server.client_namen == [CLIENT_NAME] * 2
        assert proxy.tunnel == 0, "ohne proxy_url geht keine Anfrage über den Proxy"

        # (c) Mit proxy_url: dieselbe Anfrage durch genau einen CONNECT-Tunnel.
        ueber_proxy = forgejo_fuer(_verbindung(server.port, ca, client, proxy.adresse), uhr=uhr)
        assert ueber_proxy.v.proxy_url == proxy.adresse
        assert ueber_proxy.version() == VERSION
        assert proxy.tunnel == 1 and proxy.ziele == [("127.0.0.1", server.port)]
        assert server.anfragen == ["GET /api/v1/version"] * 3
        assert server.client_namen == [CLIENT_NAME] * 3
