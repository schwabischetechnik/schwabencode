"""TCP-Weiterleitung im Testprozess (12 §3 „Forgejo-Ausfall und Zählen von Anfragen“).

Die Tests können keinen Dienst anhalten. Darum läuft die Forgejo-Verbindung der Tests über diese
Weiterleitung: Sie lauscht auf `127.0.0.1:<frei>` und leitet an das Ziel (das Test-Forgejo)
weiter. `sperren()` trennt bestehende Verbindungen und schließt neue sofort,
`sperren(art="verweigern")` schließt stattdessen den Lauscher (ECONNREFUSED), `oeffnen()` lässt
wieder durch, auf demselben Port. Gezählt werden angenommene Verbindungen und die Bytes vom
Client zum Ziel (`bytes_hin`); bleibt `bytes_hin` gleich, ging keine Anfrage hinaus, auch nicht
auf einer gehaltenen Verbindung (Keep-Alive).

Mit `tls` entschlüsselt sie auf der Seite zum Client und spricht mit dem Ziel im Klartext (A694):
`GitZugang` nimmt nur `https://` an, das Test-Forgejo spricht `http://`.

`ConnectProxy` ist die Betriebsart CONNECT (S18): Das Ziel nennt der Client je Verbindung.
"""

import selectors
import socket
import ssl
import threading
from types import TracebackType
from typing import Self


class Weiterleitung:
    def __init__(self, host: str, port: int, *, tls: ssl.SSLContext | None = None) -> None:
        self._ziel = (host, port)
        self._tls = tls
        self._sperre = threading.Lock()
        self._gesperrt = False
        self._offen: set[socket.socket] = set()
        self.verbindungen = 0
        self.bytes_hin = 0
        self._laeuft = True
        self._lauscht = False
        self._platzhalter: socket.socket | None = None
        self.port: int = 0
        self._lauscher_oeffnen(0)

    @property
    def adresse(self) -> str:
        return f"{'https' if self._tls else 'http'}://127.0.0.1:{self.port}"

    def sperren(self, art: str = "trennen") -> None:
        """Trennt alle gehaltenen Verbindungen. `art="trennen"` (Vorgabe): Neue Verbindungen werden
        angenommen und sofort geschlossen; ein TLS-Client sieht dann ein EOF im Handshake.
        `art="verweigern"`: Der Lauscher wird geschlossen, ein neuer Client bekommt ECONNREFUSED
        (S08 Variante V, plan-w5c-2 §9 Befund 1). Beides gilt bis `oeffnen()`."""
        if art not in ("trennen", "verweigern"):
            raise ValueError(f"Unbekannte Art der Sperre: {art!r}")
        with self._sperre:
            self._gesperrt = True
            offen, self._offen = self._offen, set()
        for s in offen:
            _schliessen(s)
        if art == "verweigern" and self._lauscht:
            self._lauscher_schliessen()
            self._platzhalter = _gebunden(self.port)

    def oeffnen(self) -> None:
        """Lässt wieder durch. Nach `verweigern` lauscht die Weiterleitung wieder auf demselben
        Port: Die Adresse steht in den gespeicherten Verbindungen der Tests. Während der Sperre
        hält ein gebundener Socket ohne `listen()` den Port (Clients bekommen ECONNREFUSED, kein
        anderer Socket bekommt den Port); hier lauscht er. Erst danach ist die Sperre aufgehoben."""
        if not self._lauscht and self._laeuft:
            self._lauscher_oeffnen(self.port)
        with self._sperre:
            self._gesperrt = False

    def schliessen(self) -> None:
        self._laeuft = False
        self.sperren()
        if self._lauscht:
            self._lauscher_schliessen()
        if self._platzhalter is not None:
            _schliessen(self._platzhalter)
            self._platzhalter = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        art: type[BaseException] | None,
        fehler: BaseException | None,
        spur: TracebackType | None,
    ) -> None:
        self.schliessen()

    # --- intern --------------------------------------------------------------------------------

    def _lauscher_oeffnen(self, port: int) -> None:
        """Lauscher auf `127.0.0.1:<port>` (0: frei wählen) und sein Annahme-Faden. Hält ein
        Platzhalter den Port (nach `verweigern`), lauscht dieser."""
        if self._platzhalter is not None:
            self._server, self._platzhalter = self._platzhalter, None
            self._server.listen()
        else:
            self._server = socket.create_server(("127.0.0.1", port))
        self.port = self._server.getsockname()[1]
        self._lauscht = True
        self._faden = threading.Thread(target=self._annehmen, args=(self._server,), daemon=True)
        self._faden.start()

    def _lauscher_schliessen(self) -> None:
        """`shutdown` weckt den Faden, der in `accept` wartet; danach endet er."""
        self._lauscht = False
        _schliessen(self._server)
        self._faden.join(timeout=5)

    def _annehmen(self, server: socket.socket) -> None:
        while self._laeuft:
            try:
                client, _ = server.accept()
            except OSError:
                return  # Lauscher geschlossen
            with self._sperre:
                if self._gesperrt:
                    _schliessen(client)
                    continue
                self.verbindungen += 1
            threading.Thread(target=self._verbinden, args=(client,), daemon=True).start()

    def _merken(self, *sockets: socket.socket) -> bool:
        with self._sperre:
            if self._gesperrt:
                return False
            self._offen.update(sockets)
            return True

    def _ziel_oeffnen(self, client: socket.socket) -> socket.socket | None:
        """Die Verbindung zum Ziel; `None` heißt: Client abgewiesen (er wird geschlossen)."""
        return socket.create_connection(self._ziel, timeout=10)

    def _verbinden(self, client: socket.socket) -> None:
        try:
            if self._tls is not None:
                client = self._tls.wrap_socket(client, server_side=True)
            ziel = self._ziel_oeffnen(client)
            if ziel is None:
                _schliessen(client)
                return
            ziel.settimeout(None)
        except OSError:
            _schliessen(client)
            return
        if not self._merken(client, ziel):
            _schliessen(client)
            _schliessen(ziel)
            return
        self._pumpen(client, ziel)

    def _pumpen(self, client: socket.socket, ziel: socket.socket) -> None:
        """Beide Richtungen in EINEM Faden: Ein TLS-Socket verträgt kein gleichzeitiges Lesen und
        Schreiben aus zwei Fäden. Daten, die TLS schon entschlüsselt hält (`pending`), sieht
        `select` nicht; sie werden zuerst gelesen."""
        gegenueber = {client: ziel, ziel: client}
        try:
            with selectors.DefaultSelector() as auswahl:
                for s in gegenueber:
                    auswahl.register(s, selectors.EVENT_READ, data=s)
                while True:
                    with self._sperre:
                        if client not in self._offen:
                            return  # gesperrt: `sperren()` hat die Verbindung herausgenommen
                    bereit: list[socket.socket] = [
                        s for s in gegenueber if isinstance(s, ssl.SSLSocket) and s.pending()
                    ]
                    if not bereit:
                        bereit = [k.data for k, _ in auswahl.select(timeout=0.5)]
                    for von in bereit:
                        daten = von.recv(65536)
                        if not daten:
                            return
                        with self._sperre:
                            if self._gesperrt:
                                return
                            if von is client:
                                self.bytes_hin += len(daten)
                        gegenueber[von].sendall(daten)
        except (OSError, ValueError):
            pass  # getrennt oder geschlossen (ValueError: Socket schon zu)
        finally:
            with self._sperre:
                self._offen.discard(client)
                self._offen.discard(ziel)
            _schliessen(client)
            _schliessen(ziel)


class ConnectProxy(Weiterleitung):
    """Betriebsart CONNECT (S18): ein HTTP-Proxy, wie ihn `proxy_url` einer Verbindung meint.

    Er liest `CONNECT host:port`, öffnet die Verbindung zum genannten Ziel, antwortet `200` und
    leitet danach die Bytes unverändert in beide Richtungen weiter (TLS bleibt Ende zu Ende).
    Gezählt werden die geöffneten Tunnel (`tunnel`) und ihre Ziele (`ziele`). Jede andere
    Anfrage bekommt `405` und öffnet keinen Tunnel. `sperren`/`oeffnen` wirken wie oben."""

    KOPF_GRENZE = 8192

    def __init__(self) -> None:
        self.tunnel = 0
        self.ziele: list[tuple[str, int]] = []
        super().__init__("", 0)  # kein festes Ziel: Es steht in jeder CONNECT-Anfrage

    def _ziel_oeffnen(self, client: socket.socket) -> socket.socket | None:
        client.settimeout(10)
        kopf = b""
        while b"\r\n\r\n" not in kopf:
            teil = client.recv(4096)
            if not teil or len(kopf) + len(teil) > self.KOPF_GRENZE:
                return None
            kopf += teil
        # Was im selben Lesen hinter dem Kopf kam, gehört schon in den Tunnel.
        kopf, rest = kopf.split(b"\r\n\r\n", 1)
        teile = kopf.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if len(teile) != 3 or teile[0] != "CONNECT":
            client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
            return None
        host, _, port = teile[1].rpartition(":")
        try:
            ziel = socket.create_connection((host, int(port)), timeout=10)
        except (OSError, ValueError):
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            return None
        try:
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if rest:
                ziel.sendall(rest)
        except OSError:
            _schliessen(ziel)
            raise  # `_verbinden` schließt den Client
        client.settimeout(None)
        with self._sperre:
            self.bytes_hin += len(rest)
            self.tunnel += 1
            self.ziele.append((host, int(port)))
        return ziel


def _gebunden(port: int) -> socket.socket:
    """Ein Socket auf `127.0.0.1:<port>`, gebunden, aber ohne `listen()`: Er hält den Port, und ein
    Client bekommt ECONNREFUSED. `SO_REUSEADDR` wie bei `socket.create_server` unter POSIX, damit
    Verbindungen des alten Lauschers im TIME_WAIT nicht stören."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        s.close()
        raise
    return s


def _schliessen(s: socket.socket) -> None:
    try:
        s.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    s.close()
