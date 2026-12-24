"""Die Weiterleitung aus tests/hilfen/weiterleitung.py gegen das Test-Forgejo (12 §3).

Kein S-Name: läuft mit `make e2e`, nicht in der Auswahl `-k` einer Baustufe.
"""

import socket
import ssl
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from tests.hilfen.e2e import forgejo_url
from tests.hilfen.weiterleitung import ConnectProxy, Weiterleitung
from tests.hilfen.zertifikate import ca_anlegen, client_kontext, server_kontext

pytestmark = pytest.mark.e2e


def _ziel() -> tuple[str, int]:
    teile = urlsplit(forgejo_url())
    assert teile.hostname and teile.port
    return teile.hostname, teile.port


def _gesund(adresse: str, verify: ssl.SSLContext | bool = True) -> int:
    return httpx.get(f"{adresse}/api/healthz", timeout=10, verify=verify).status_code


def test_leitet_weiter_sperrt_und_oeffnet_wieder() -> None:
    with Weiterleitung(*_ziel()) as w:
        assert _gesund(w.adresse) == 200
        assert w.verbindungen == 1 and w.bytes_hin > 0
        w.sperren()
        vorher = w.bytes_hin
        with pytest.raises(httpx.TransportError):
            _gesund(w.adresse)
        assert w.bytes_hin == vorher, "nach der Sperre geht kein Byte an Forgejo"
        assert w.verbindungen == 1, "gesperrt: die Verbindung wird nicht gezählt"
        w.oeffnen()
        assert _gesund(w.adresse) == 200
        assert w.verbindungen == 2 and w.bytes_hin > vorher


def test_sperren_trennt_eine_gehaltene_verbindung() -> None:
    """Keep-Alive: Auch auf einer schon offenen Verbindung geht nach der Sperre nichts hinaus."""
    with Weiterleitung(*_ziel()) as w, httpx.Client(base_url=w.adresse, timeout=10) as client:
        assert client.get("/api/healthz").status_code == 200
        w.sperren()
        vorher = w.bytes_hin
        with pytest.raises(httpx.TransportError):
            client.get("/api/healthz")
        assert w.bytes_hin == vorher


def test_verweigern_schliesst_den_lauscher_und_oeffnet_denselben_port() -> None:
    """`sperren(art="verweigern")` (S08 Variante V): Der Lauscher ist zu, ein neuer Client bekommt
    ECONNREFUSED statt einer angenommenen und geschlossenen Verbindung. Auch eine gehaltene
    Verbindung ist getrennt. `oeffnen()` lauscht wieder auf DEMSELBEN Port, denn die Adresse
    steht in der gespeicherten Verbindung."""
    with Weiterleitung(*_ziel()) as w, httpx.Client(base_url=w.adresse, timeout=10) as gehalten:
        port = w.port
        assert gehalten.get("/api/healthz").status_code == 200
        w.sperren(art="verweigern")
        vorher = w.bytes_hin
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=5).close()
        with pytest.raises(httpx.ConnectError):
            _gesund(w.adresse)
        with pytest.raises(httpx.TransportError):
            gehalten.get("/api/healthz")
        assert w.bytes_hin == vorher, "nach der Sperre geht kein Byte an Forgejo"
        assert w.verbindungen == 1
        # Der Port bleibt während der Sperre belegt: Kein anderer Socket kann ihn nehmen.
        with socket.socket() as fremd, pytest.raises(OSError):
            fremd.bind(("127.0.0.1", port))
        w.oeffnen()
        assert w.port == port and w.adresse.endswith(f":{port}")
        assert _gesund(w.adresse) == 200
        assert w.verbindungen == 2 and w.bytes_hin > vorher
        # Zweimal sperren und öffnen geht ebenso; danach schließt `schliessen` sauber.
        w.sperren(art="verweigern")
        w.sperren(art="verweigern")
        w.oeffnen()
        w.oeffnen()
        assert _gesund(w.adresse) == 200


def test_unbekannte_art_der_sperre_ist_ein_fehler() -> None:
    with Weiterleitung(*_ziel()) as w, pytest.raises(ValueError, match="Art der Sperre"):
        w.sperren(art="irgendwie")


def test_mit_tls_gegen_die_test_ca(tmp_path: Path) -> None:
    ca = ca_anlegen()
    tls = server_kontext(ca.ausstellen("127.0.0.1"), tmp_path)
    with Weiterleitung(*_ziel(), tls=tls) as w:
        assert w.adresse.startswith("https://127.0.0.1:")
        assert _gesund(w.adresse, verify=client_kontext(ca)) == 200
        with pytest.raises(httpx.ConnectError):
            _gesund(w.adresse, verify=client_kontext(ca_anlegen("fremde CA")))


def test_connect_proxy_tunnelt_und_zaehlt(tmp_path: Path) -> None:
    """Betriebsart CONNECT (S18): httpx baut zum https-Ziel einen Tunnel über den Proxy auf."""
    ca = ca_anlegen()
    tls = server_kontext(ca.ausstellen("127.0.0.1"), tmp_path)
    with Weiterleitung(*_ziel(), tls=tls) as w, ConnectProxy() as proxy:
        assert proxy.adresse.startswith("http://127.0.0.1:")
        antwort = httpx.get(
            f"{w.adresse}/api/healthz", proxy=proxy.adresse, verify=client_kontext(ca), timeout=10
        )
        assert antwort.status_code == 200
        assert proxy.tunnel == 1 and proxy.ziele == [("127.0.0.1", w.port)]
        assert proxy.bytes_hin > 0 and w.verbindungen == 1


def test_connect_proxy_leitet_nutzdaten_hinter_dem_kopf_weiter() -> None:
    """CONNECT und die ersten Nutzdaten in EINEM `sendall`: Der Rest hinter dem Kopf geht in den
    Tunnel, nicht verloren."""
    host, port = _ziel()
    anfrage = (
        f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n"
        f"GET /api/healthz HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n"
    ).encode()
    with ConnectProxy() as proxy, socket.create_connection(("127.0.0.1", proxy.port), 10) as s:
        s.sendall(anfrage)
        antwort = b""
        while teil := s.recv(65536):
            antwort += teil
    assert antwort.startswith(b"HTTP/1.1 200 Connection established\r\n\r\nHTTP/1.1 200 OK")
    assert proxy.tunnel == 1 and proxy.ziele == [(host, port)]


def test_connect_proxy_weist_andere_anfragen_ab() -> None:
    """Eine Anfrage ohne CONNECT bekommt 405 und öffnet keinen Tunnel."""
    with ConnectProxy() as proxy:
        assert httpx.get(f"{proxy.adresse}/api/healthz", timeout=10).status_code == 405
        assert proxy.tunnel == 0 and proxy.ziele == []
