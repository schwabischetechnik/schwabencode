# SPDX-License-Identifier: EUPL-1.2
"""Forgejo-Client (04 §1, §2, §7) und die Regeln des Abgleichs (04 §9) als reine Funktionen.

Die einzige Stelle, die Anfragen an Forgejo baut (01 §3, 04 §1). Jede Anfrage geht durch
`Forgejo._anfrage`: Schutzschalter prüfen, eine Marke aus dem Eimer nehmen, senden, die Antwort
einordnen. Den Stand von Eimer und Schutzschalter hält eine `Ratenzeile` (Django: die Zeile
`Ratenstand` unter Sperre; Tests: im Arbeitsspeicher). Der Kern kennt kein Django (01 §3).
"""

import base64
import hashlib
import json
import os
import re
import ssl
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Any, Protocol, TypeVar
from urllib.parse import urlencode, urlsplit

import httpx

from schwabencode_kern import VERSION
from schwabencode_kern.git import GitTlsFehler
from schwabencode_kern.kommentar import lesen as kommentar_lesen
from schwabencode_kern.kommentar import maschinenblock
from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt, schwaerzen
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_kern.zustand import SCHRITTE

# Wie `llm.Transport` (A42): Aufrufer reichen einen Schein-Transport durch, ohne httpx zu laden.
Transport = httpx.BaseTransport
T = TypeVar("T")

SEITE = 50
SPERRE_ERST = timedelta(minutes=15)
SPERRE_HOECHSTENS = timedelta(hours=4)
# Die Stufe, ab der SPERRE_ERST · 2^stufe die Obergrenze erreicht (4). Darüber wächst sie nicht:
# sonst sprengte 2^stufe nach Tagen Dauerablehnung `timedelta`, und es würde nicht mehr gesperrt.
STUFE_HOECHSTENS = next(s for s in range(64) if SPERRE_ERST * 2**s >= SPERRE_HOECHSTENS)
STUFE_VERGESSEN = timedelta(hours=1)
ABLEHNUNGEN_BIS_SPERRE = 3
ANTWORT_GRENZE = 300  # Zeichen des Antworttexts im Fehlertext, nach dem Schwärzen (A763)
# 04 §7 nennt drei Marken je git-Aufruf, verlangt aber auch eine Marke je Anfrage. git meldet
# sich mit askpass erst nach einer 401 an und sendet so bis zu vier HTTP-Anfragen (A1693).
GIT_MARKEN = 4
ANMELDE_UMFANG = "read:user read:repository"  # 09 §1: eigenen Nutzer und Repositories lesen


@dataclass(frozen=True)
class Verbindung:
    """Eine Forgejo-Verbindung (02 §2, Art `forgejo`) mit entschlüsselten Geheimnissen."""

    basis_url: str
    kommentar_token: str = field(repr=False)  # nie in Protokollen (A1696)
    code_token: str = field(repr=False)
    bot_name: str = ""
    client_zertifikat_pem: str = ""
    client_schluessel_pem: str = field(default="", repr=False)
    ca_pem: str = ""
    proxy_url: str = ""
    anfragen_je_sekunde: float = 2.0
    stoss: int = 5
    zeitlimit_s: float = 30.0


@dataclass(frozen=True)
class Repo:
    besitzer: str
    name: str

    @property
    def pfad(self) -> str:
        return f"/repos/{self.besitzer}/{self.name}"


class Schluessel(Enum):
    """Welcher Schlüssel eine Anfrage trägt (E21, Tabelle 04 §2)."""

    KEINER = "keiner"
    KOMMENTAR = "kommentar"
    CODE = "code"
    NUTZER = "nutzer"


# --- Fehler ---------------------------------------------------------------------------------


class ForgejoFehler(Exception):
    def __init__(self, text: str, status: int | None = None) -> None:
        super().__init__(text)
        self.status = status


class Voruebergehend(ForgejoFehler):
    """Netzfehler (Verbindung verweigert, Reset, Abbruch, SSL-EOF, unerwartetes Schließen),
    Zeitlimit, 429 oder 5xx (auch 502, 503, 504): später erneut (04 §6 „Wiederholung“, S8). Zählt
    nicht für den Schutzschalter: Ein TLS-Proxy, hinter dem Forgejo ausfällt, nimmt an und
    schließt (K9)."""

    def __init__(self, text: str, status: int | None = None, warten_s: float | None = None):
        super().__init__(text, status)
        self.warten_s = warten_s


class Endgueltig(ForgejoFehler):
    """404, 409, 422: eine Wiederholung ändert nichts (04 §6 „Endgültiges Scheitern“)."""


class Abgelehnt(ForgejoFehler):
    """Echte Zurückweisung: Antwort 400, 401 oder 403 (A764), oder ein TLS-Alert des Servers zum
    Client-Zertifikat (fehlt, unbekannte CA, abgelaufen, A766). Zählt für den Schutzschalter
    (04 §7, S9)."""


class Konfigurationsfehler(ForgejoFehler):
    """Die Verbindung ist falsch eingerichtet: Das Serverzertifikat besteht die Prüfung nicht, der
    TLS-Aufbau scheitert an etwas anderem als dem Client-Zertifikat, oder das Schema passt nicht
    (A765, A767). Warten heilt das nicht: procrastinate wiederholt es nicht, die Outbox verwirft
    keine Zeile. Ein gescheiterter TLS-Aufbau zählt dabei für den Schutzschalter (04 §7, A1694),
    ein falsches Schema nicht, denn es wurde nichts gesendet. Der Text nennt die Ursache."""


class Gesperrt(ForgejoFehler):
    """Der Schutzschalter ist offen: Es wurde keine Anfrage gesendet."""

    def __init__(self, bis: datetime) -> None:
        super().__init__(f"Forgejo-Verbindung gesperrt bis {bis.isoformat()}")
        self.bis = bis


class TokenUngueltig(ForgejoFehler):
    """401 auf eine Anfrage mit Nutzer-Token: Das Token gilt nicht mehr (04 §7, 09 §1)."""


# --- Ratenstand: Eimer und Schutzschalter als reine Funktionen ------------------------------


@dataclass(frozen=True)
class Ratenzustand:
    """Die Felder der Zeile `Ratenstand` (02 §4) ohne die Verbindung."""

    marken: float
    zuletzt_am: datetime
    ablehnungen_in_folge: int = 0
    sperrstufe: int = 0
    gesperrt_bis: datetime | None = None
    letzte_ablehnung_am: datetime | None = None


class Ratenzeile(Protocol):
    """Die eine Zeile des Ratenstands einer Verbindung (A421).

    `aendern` sperrt die Zeile, ruft `f` mit dem gelesenen Stand und schreibt den neuen Stand
    zurück, alles in einem Zug. So teilen `web` und `worker` denselben Eimer (04 §7).
    """

    def aendern(self, f: Callable[[Ratenzustand], tuple[Ratenzustand, T]]) -> T: ...


def _stufe_pruefen(z: Ratenzustand, jetzt: datetime) -> Ratenzustand:
    """Eine Stunde ohne Ablehnung setzt `sperrstufe` auf 0 (04 §7). Die Stunde zählt ab dem Ende
    der Sperre: Während der Sperre wird nichts gesendet, also kann auch nichts abgelehnt werden,
    und ohne diese Regel erreichte die Sperre nie die 4 Stunden aus 04 §7 (A422)."""
    if not z.sperrstufe or z.letzte_ablehnung_am is None:
        return z
    seit = max(z.letzte_ablehnung_am, z.gesperrt_bis or z.letzte_ablehnung_am)
    return replace(z, sperrstufe=0) if jetzt - seit >= STUFE_VERGESSEN else z


def marke_nehmen(
    z: Ratenzustand, jetzt: datetime, rate: float, stoss: int
) -> tuple[Ratenzustand, float]:
    """Füllt nach verstrichener Zeit auf und nimmt eine Marke. Rückgabe: neuer Stand und 0, oder
    der unveränderte Eimer (aufgefüllt) und die Wartezeit in Sekunden bis zur nächsten Marke."""
    verstrichen = max(0.0, (jetzt - z.zuletzt_am).total_seconds())
    marken = min(float(stoss), z.marken + verstrichen * rate)
    z = replace(z, marken=marken, zuletzt_am=max(jetzt, z.zuletzt_am))
    if marken >= 1.0:
        return replace(z, marken=marken - 1.0), 0.0
    return z, (1.0 - marken) / rate


def gesperrt(z: Ratenzustand, jetzt: datetime) -> datetime | None:
    return z.gesperrt_bis if z.gesperrt_bis is not None and jetzt < z.gesperrt_bis else None


def ablehnung(
    z: Ratenzustand, jetzt: datetime, fehler: str
) -> tuple[Ratenzustand, datetime | None]:
    """Zählt eine Ablehnung. Ab der dritten in Folge wird gesperrt (04 §7); die Folge zählt bis zur
    nächsten erfolgreichen Antwort weiter, eine Ablehnung nach einer Sperre sperrt also sofort
    wieder, eine Stufe länger (A422). Rückgabe: neuer Stand und das neue `gesperrt_bis`."""
    z = _stufe_pruefen(z, jetzt)
    z = replace(z, ablehnungen_in_folge=z.ablehnungen_in_folge + 1, letzte_ablehnung_am=jetzt)
    if z.ablehnungen_in_folge < ABLEHNUNGEN_BIS_SPERRE:
        return z, None
    stufe = min(z.sperrstufe, STUFE_HOECHSTENS)
    dauer = min(SPERRE_ERST * 2**stufe, SPERRE_HOECHSTENS)
    bis = jetzt + dauer
    return replace(z, gesperrt_bis=bis, sperrstufe=stufe + 1), bis


def _sperre_oder_marke(
    z: Ratenzustand, *, jetzt: datetime, rate: float, stoss: int
) -> tuple[Ratenzustand, tuple[datetime | None, float]]:
    """Bei offenem Schutzschalter dessen Ende, sonst `marke_nehmen`."""
    if bis := gesperrt(z, jetzt):
        return z, (bis, 0.0)
    z, warten = marke_nehmen(z, jetzt, rate, stoss)
    return z, (None, warten)


def erfolg(z: Ratenzustand, jetzt: datetime) -> Ratenzustand:
    return replace(_stufe_pruefen(z, jetzt), ablehnungen_in_folge=0)


# --- Client ---------------------------------------------------------------------------------


def _version() -> str:
    return VERSION


def ssl_kontext(v: Verbindung) -> ssl.SSLContext:
    """Prüfung gegen `ca_pem` oder die Systemzertifikate, nie abschaltbar; Client-Zertifikat (mTLS),
    wenn beide PEM gesetzt sind. `ssl` lädt Zertifikate nur aus Dateien: Sie liegen für die Dauer
    des Ladens in einem privaten temporären Ordner (0700) und sind danach gelöscht (A424)."""
    kontext = ssl.create_default_context(cadata=v.ca_pem or None)
    if v.client_zertifikat_pem and v.client_schluessel_pem:
        with tempfile.TemporaryDirectory(prefix="sc-mtls-") as ordner:
            zert, schluessel = Path(ordner) / "zert.pem", Path(ordner) / "schluessel.pem"
            for pfad, inhalt in (
                (zert, v.client_zertifikat_pem),
                (schluessel, v.client_schluessel_pem),
            ):
                fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as datei:
                    datei.write(inhalt)
            kontext.load_cert_chain(str(zert), str(schluessel))
    return kontext


def _token(v: Verbindung, schluessel: Schluessel, nutzer_token: str) -> str:
    return {
        Schluessel.KEINER: "",
        Schluessel.KOMMENTAR: v.kommentar_token,
        Schluessel.CODE: v.code_token,
        Schluessel.NUTZER: nutzer_token,
    }[schluessel]


def client_bauen(
    v: Verbindung,
    schluessel: Schluessel,
    *,
    transport: Transport | None = None,
    nutzer_token: str = "",
) -> httpx.Client:
    """Der eine Bau eines httpx-Clients für Forgejo (04 §1)."""
    kopf = {"User-Agent": f"schwabencode/{_version()}", "Accept": "application/json"}
    if token := _token(v, schluessel, nutzer_token):
        kopf["Authorization"] = f"token {token}"
    if transport is None:
        transport = httpx.HTTPTransport(verify=ssl_kontext(v), proxy=v.proxy_url or None)
    return httpx.Client(
        base_url=v.basis_url.rstrip("/") + "/api/v1",
        headers=kopf,
        timeout=httpx.Timeout(v.zeitlimit_s),
        transport=transport,
    )


def _anmelde_url() -> str:
    """`SC_OAUTH_FORGEJO_URL`: Nur dieses Modul liest sie (04 §1); fehlt sie, ist das ein Fehler."""
    return os.environ["SC_OAUTH_FORGEJO_URL"].strip().rstrip("/")


def _dateiinhalt(variable: str) -> str:
    pfad = os.environ.get(variable, "").strip()
    return Path(pfad).read_text(encoding="utf-8") if pfad else ""


def anmelde_verbindung() -> Verbindung:
    """Die Forgejo-Instanz der Anmeldung aus den Variablen `SC_OAUTH_*` (04 §1), ohne Bot-Schlüssel;
    die Vorgaben 2.0 je Sekunde, Stoß 5 und 30 Sekunden gelten (04 §7)."""
    return Verbindung(
        basis_url=_anmelde_url(),
        kommentar_token="",
        code_token="",
        client_zertifikat_pem=_dateiinhalt("SC_OAUTH_CLIENT_ZERT_DATEI"),
        client_schluessel_pem=_dateiinhalt("SC_OAUTH_CLIENT_SCHLUESSEL_DATEI"),
        ca_pem=_dateiinhalt("SC_OAUTH_CA_DATEI"),
        proxy_url=os.environ.get("SC_OAUTH_PROXY_URL", "").strip(),
    )


def client_bauen_anmeldung(
    ratenzeile: "Ratenzeile",
    uhr: Uhr,
    *,
    transport: Transport | None = None,
    bei_sperre: Callable[[datetime, str], None] | None = None,
) -> "Forgejo":
    """Der Client der Anmeldung (04 §1): Code-Tausch, Nutzer und Sichtbarkeit mit Nutzer-Token.
    `ratenzeile` ist die Zeile `Ratenstand` ohne Verbindung (Eimer und Schutzschalter, A485)."""
    return Forgejo(
        anmelde_verbindung(), ratenzeile, uhr, transport=transport, bei_sperre=bei_sperre
    )


def pruefwert(quelle: str) -> str:
    """PKCE-Prüfwert `S256` (RFC 7636): base64url von SHA-256 der Quelle, ohne `=`."""
    roh = hashlib.sha256(quelle.encode("ascii")).digest()
    return base64.urlsafe_b64encode(roh).rstrip(b"=").decode("ascii")


def anmelde_adresse(state: str, pruefwert: str, *, client_id: str, rueckkehr: str) -> str:
    """Die Adresse, zu der `/anmelden/` weiterleitet (04 §1, 09 §1)."""
    abfrage = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": rueckkehr,
            "response_type": "code",
            "state": state,
            "code_challenge": pruefwert,
            "code_challenge_method": "S256",
            "scope": ANMELDE_UMFANG,
        }
    )
    return f"{_anmelde_url()}/login/oauth/authorize?{abfrage}"


_STANDARDPORT = {"https": 443, "http": 80}


def _adresse_normal(url: str) -> str:
    """Schema, Host und Port wie der Browser sie vergleicht: der Standardport (443 bei https,
    80 bei http) fällt weg, sonst gleiche Adresse.
    Sonst hielte E27 dieselbe Instanz für eine andere, und die Sichtbarkeit liefe nur über
    Rollen (09 §2), also offen statt geschlossen."""
    teile = urlsplit(url.strip())
    schema = teile.scheme.lower()
    pfad = teile.path.rstrip("/")
    try:
        port = teile.port
    except ValueError:  # kein gültiger Port: so roh vergleichen, wie es dasteht
        return f"{schema}://{teile.netloc.lower()}{pfad}"
    host = (teile.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"  # IPv6
    if port is not None and port != _STANDARDPORT.get(schema):
        host = f"{host}:{port}"
    return f"{schema}://{host}{pfad}"


def auf_anmelde_instanz(basis_url: str) -> bool:
    """E27: Liegt eine Verbindung mit `basis_url` auf der Forgejo-Instanz der Anmeldung?"""
    return _adresse_normal(basis_url) == _adresse_normal(_anmelde_url())


def _zeit(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _warten_aus(antwort: httpx.Response, jetzt: datetime) -> float | None:
    """`Retry-After` in Sekunden oder als HTTP-Datum (04 §6)."""
    wert = antwort.headers.get("retry-after", "").strip()
    if not wert:
        return None
    if wert.isdigit():
        return float(wert)
    try:
        return max(0.0, (parsedate_to_datetime(wert) - jetzt).total_seconds())
    except (TypeError, ValueError):
        return None


class Einordnung(Enum):
    """Wohin ein Fehler einer Anfrage gehört (04 §6, §7; K9)."""

    VORUEBERGEHEND = "voruebergehend"
    ABLEHNUNG = "ablehnung"
    KONFIGURATION = "konfiguration"
    ENDGUELTIG = "endgueltig"
    TOKEN = "token"


# TLS-Alerts, mit denen der Server das Client-Zertifikat zurückweist (`ssl.SSLError.reason`, A766).
# `handshake_failure` fehlt bewusst: mehrdeutig (Chiffren, oder kein Zertifikat unter TLS 1.2). Es
# heißt darum Konfigurationsfehler, zählt für den Schutzschalter aber trotzdem (A1694).
ZERTIFIKAT_ZURUECKGEWIESEN = frozenset(
    {
        "TLSV13_ALERT_CERTIFICATE_REQUIRED",
        "SSLV3_ALERT_BAD_CERTIFICATE",
        "TLSV1_ALERT_UNKNOWN_CA",
        "SSLV3_ALERT_CERTIFICATE_EXPIRED",
        "SSLV3_ALERT_CERTIFICATE_REVOKED",
        "SSLV3_ALERT_CERTIFICATE_UNKNOWN",
        "SSLV3_ALERT_UNSUPPORTED_CERTIFICATE",
        "TLSV1_ALERT_ACCESS_DENIED",
    }
)
# Die Gegenseite hat die Verbindung geschlossen oder abgebrochen: ein Netzfehler (S8).
_SSL_NETZ = (ssl.SSLEOFError, ssl.SSLZeroReturnError, ssl.SSLSyscallError)


def _ssl_ursache(fehler: BaseException) -> ssl.SSLError | None:
    """Der `ssl.SSLError` in der Kette, sonst None. httpx hängt httpcore an `__cause__`, httpcore
    den ssl-Fehler aber nur an `__context__` (`raise exc from None`), darum zählen beide."""
    gesehen: set[int] = set()
    glied: BaseException | None = fehler
    while glied is not None and id(glied) not in gesehen:
        if isinstance(glied, ssl.SSLError):
            return glied
        gesehen.add(id(glied))
        glied = glied.__cause__ or glied.__context__
    return None


def einordnen(
    schluessel: Schluessel,
    *,
    status: int | None = None,
    ausnahme: httpx.TransportError | None = None,
) -> Einordnung:
    """Die EINE Einordnung jedes Fehlers einer Anfrage: ein Transportfehler (`ausnahme`) oder eine
    Antwort ab 400 (`status`). Erkannt wird über Typen und `ssl.SSLError.reason`, nie über den
    Text (A768). Fehler beim Bau des Clients (Zertifikat unlesbar) sind keine Fehler der Anfrage
    und kommen hier nicht an (A767)."""
    if ausnahme is not None:
        tls = _ssl_ursache(ausnahme)
        if isinstance(tls, ssl.SSLCertVerificationError):
            return Einordnung.KONFIGURATION
        if tls is not None and getattr(tls, "reason", None) in ZERTIFIKAT_ZURUECKGEWIESEN:
            return Einordnung.ABLEHNUNG
        if tls is not None and not isinstance(tls, _SSL_NETZ):
            return Einordnung.KONFIGURATION
        if isinstance(ausnahme, httpx.UnsupportedProtocol):
            return Einordnung.KONFIGURATION
        return Einordnung.VORUEBERGEHEND
    if status is None or status < 400:
        raise ValueError(f"kein Fehler einer Anfrage: status={status}")
    if status == 401 and schluessel is Schluessel.NUTZER:
        return Einordnung.TOKEN
    if status in (400, 401, 403):
        return Einordnung.ABLEHNUNG
    if status in (408, 429) or status >= 500:  # 408: Zeitlimit einer Kante (A767)
        return Einordnung.VORUEBERGEHEND
    return Einordnung.ENDGUELTIG


class Forgejo:
    """Anfragen an eine Forgejo-Verbindung, je Zeile der Tabelle 04 §2 eine Methode."""

    def __init__(
        self,
        verbindung: Verbindung,
        ratenzeile: Ratenzeile,
        uhr: Uhr,
        *,
        transport: Transport | None = None,
        bei_sperre: Callable[[datetime, str], None] | None = None,
    ) -> None:
        self.v = verbindung
        self.zeile = ratenzeile
        self.uhr = uhr
        self.transport = transport
        self.bei_sperre = bei_sperre

    # Ablauf je Anfrage ------------------------------------------------------------------------

    def _marke(self) -> None:
        while True:
            nehmen = partial(
                _sperre_oder_marke,
                jetzt=self.uhr.jetzt(),
                rate=self.v.anfragen_je_sekunde,
                stoss=self.v.stoss,
            )
            bis, warten = self.zeile.aendern(nehmen)
            if bis is not None:
                raise Gesperrt(bis)
            if warten <= 0:
                return
            self.uhr.schlafen(warten)

    def _zaehlen(self, text: str) -> None:
        """Eine Ablehnung für den Schutzschalter (04 §7): die dritte in Folge sperrt."""
        jetzt = self.uhr.jetzt()
        neu = self.zeile.aendern(lambda z: ablehnung(z, jetzt, text))
        if neu is not None and self.bei_sperre is not None:
            self.bei_sperre(neu, text)

    def _ablehnung(self, text: str, status: int | None) -> Abgelehnt:
        self._zaehlen(text)
        return Abgelehnt(text, status)

    def _anfrage(
        self,
        methode: str,
        pfad: str,
        schluessel: Schluessel,
        *,
        params: Mapping[str, str | int] | None = None,
        daten: Any = None,
        formular: Mapping[str, str] | None = None,
        nutzer_token: str = "",
        geheim: Iterable[str] = (),
    ) -> httpx.Response:
        if isinstance(geheim, str):  # ein nackter str würde Zeichen für Zeichen bekannt (A820)
            raise TypeError("geheim ist eine Folge von Werten, kein einzelner str")
        # Alles, was diese Anfrage an Geheimem sendet, kann die Antwort spiegeln (A763).
        alle = (self.v.kommentar_token, self.v.code_token, nutzer_token, *geheim)
        bekannt = [g for g in alle if g]
        self._marke()
        try:
            with client_bauen(
                self.v, schluessel, transport=self.transport, nutzer_token=nutzer_token
            ) as c:
                antwort = c.request(methode, pfad, params=params, json=daten, data=formular)
        except httpx.TransportError as e:
            art = einordnen(schluessel, ausnahme=e)
            text = schwaerzen(f"{type(e).__name__}: {e}", bekannt=bekannt)  # Tiefenschutz
            if art is Einordnung.KONFIGURATION and _ssl_ursache(e) is not None:
                self._zaehlen(text)  # 04 §7: jeder gescheiterte TLS-Aufbau zählt (A1694)
            raise self._fehler(art, text, None) from e
        status = antwort.status_code
        if status < 400:
            jetzt = self.uhr.jetzt()
            self.zeile.aendern(lambda z: (erfolg(z, jetzt), None))
            return antwort
        rumpf = kuerzen_geschwaerzt(antwort.text, ANTWORT_GRENZE, bekannt=bekannt)
        art = einordnen(schluessel, status=status)
        warten = (
            _warten_aus(antwort, self.uhr.jetzt()) if art is Einordnung.VORUEBERGEHEND else None
        )
        raise self._fehler(art, f"{methode} {pfad}: {status} {rumpf}", status, warten)

    def _fehler(
        self, art: Einordnung, text: str, status: int | None, warten_s: float | None = None
    ) -> ForgejoFehler:
        """Bildet die Einordnung auf die Ausnahme ab; entschieden ist schon (`einordnen`)."""
        if art is Einordnung.ABLEHNUNG:
            return self._ablehnung(text, status)
        if art is Einordnung.VORUEBERGEHEND:
            return Voruebergehend(text, status, warten_s)
        if art is Einordnung.TOKEN:
            return TokenUngueltig(text, status)
        if art is Einordnung.KONFIGURATION:
            return Konfigurationsfehler(text, status)
        return Endgueltig(text, status)

    def _json(self, methode: str, pfad: str, schluessel: Schluessel, **kw: Any) -> Any:
        return self._anfrage(methode, pfad, schluessel, **kw).json()

    def _seiten(
        self, pfad: str, schluessel: Schluessel, params: Mapping[str, str | int]
    ) -> list[dict[str, Any]]:
        """Liest `limit=50&page=n`, bis eine Seite weniger als 50 Einträge hat (04 §2)."""
        alle: list[dict[str, Any]] = []
        seite = 1
        while True:
            teil = self._json(
                "GET", pfad, schluessel, params={**params, "limit": SEITE, "page": seite}
            )
            alle.extend(teil)
            if len(teil) < SEITE:
                return alle
            seite += 1

    # Endpunkte (Tabelle 04 §2) ---------------------------------------------------------------

    def version(self) -> Any:
        return self._json("GET", "/version", Schluessel.KEINER)

    def nutzer(self, schluessel: Schluessel) -> Any:
        return self._json("GET", "/user", schluessel)

    def repo(self, repo: Repo, schluessel: Schluessel) -> Any:
        return self._json("GET", repo.pfad, schluessel)

    def etiketten(self, repo: Repo) -> list[dict[str, Any]]:
        return self._seiten(f"{repo.pfad}/labels", Schluessel.KOMMENTAR, {})

    def issue_anlegen(self, repo: Repo, titel: str, text: str, etiketten: Iterable[int]) -> Any:
        daten = {"title": titel, "body": text, "labels": list(etiketten)}
        return self._json("POST", f"{repo.pfad}/issues", Schluessel.KOMMENTAR, daten=daten)

    def issue_aendern(
        self,
        repo: Repo,
        nr: int,
        *,
        titel: str | None = None,
        text: str | None = None,
        zustand: str | None = None,
    ) -> Any:
        felder = {"title": titel, "body": text, "state": zustand}
        daten = {k: w for k, w in felder.items() if w is not None}
        return self._json("PATCH", f"{repo.pfad}/issues/{nr}", Schluessel.KOMMENTAR, daten=daten)

    def issue_lesen(self, repo: Repo, nr: int) -> Any:
        return self._json("GET", f"{repo.pfad}/issues/{nr}", Schluessel.KOMMENTAR)

    def issues_seit(self, repo: Repo, seit: datetime) -> list[dict[str, Any]]:
        params = {"state": "all", "type": "issues", "labels": "schwabencode", "since": _zeit(seit)}
        return self._seiten(f"{repo.pfad}/issues", Schluessel.KOMMENTAR, params)

    def etiketten_ersetzen(self, repo: Repo, nr: int, etiketten: Iterable[int]) -> Any:
        pfad = f"{repo.pfad}/issues/{nr}/labels"
        return self._json("PUT", pfad, Schluessel.KOMMENTAR, daten={"labels": list(etiketten)})

    # Außerhalb der Tabelle 04 §2 (A454): Etiketten einzeln, damit fremde unberührt bleiben.

    def etiketten_hinzufuegen(self, repo: Repo, nr: int, etiketten: Iterable[int]) -> Any:
        pfad = f"{repo.pfad}/issues/{nr}/labels"
        return self._json("POST", pfad, Schluessel.KOMMENTAR, daten={"labels": list(etiketten)})

    def etikett_entfernen(self, repo: Repo, nr: int, etikett_id: int) -> None:
        """Antwort 204 ohne Inhalt, daher `_anfrage` statt `_json`."""
        self._anfrage(
            "DELETE", f"{repo.pfad}/issues/{nr}/labels/{etikett_id}", Schluessel.KOMMENTAR
        )

    def kommentar_anlegen(self, repo: Repo, nr: int, text: str) -> Any:
        pfad = f"{repo.pfad}/issues/{nr}/comments"
        return self._json("POST", pfad, Schluessel.KOMMENTAR, daten={"body": text})

    def kommentar_aendern(self, repo: Repo, kommentar_id: int, text: str) -> Any:
        pfad = f"{repo.pfad}/issues/comments/{kommentar_id}"
        return self._json("PATCH", pfad, Schluessel.KOMMENTAR, daten={"body": text})

    def kommentare_seit(self, repo: Repo, seit: datetime) -> list[dict[str, Any]]:
        pfad = f"{repo.pfad}/issues/comments"
        return self._seiten(pfad, Schluessel.KOMMENTAR, {"since": _zeit(seit)})

    def kommentare_eines_issues(self, repo: Repo, nr: int) -> Any:
        return self._json("GET", f"{repo.pfad}/issues/{nr}/comments", Schluessel.KOMMENTAR)

    def pr_anlegen(self, repo: Repo, titel: str, text: str, kopf: str, basis: str) -> Any:
        daten = {"title": titel, "body": text, "head": kopf, "base": basis}
        return self._json("POST", f"{repo.pfad}/pulls", Schluessel.CODE, daten=daten)

    def pr_lesen(self, repo: Repo, nr: int) -> Any:
        return self._json("GET", f"{repo.pfad}/pulls/{nr}", Schluessel.KOMMENTAR)

    def offene_prs(self, repo: Repo) -> list[dict[str, Any]]:
        return self._seiten(f"{repo.pfad}/pulls", Schluessel.CODE, {"state": "open"})

    def etikett_anlegen(self, repo: Repo, name: str, farbe: str) -> Any:
        daten = {"name": name, "color": farbe}
        return self._json("POST", f"{repo.pfad}/labels", Schluessel.KOMMENTAR, daten=daten)

    # Anmeldung (04 §1 „Anmeldung“, 09 §1, §2): nur über `client_bauen_anmeldung` ------------

    def token_tauschen(
        self, code: str, quelle: str, client_id: str, client_secret: str, rueckkehr: str
    ) -> Any:
        """Code gegen Token (OAuth2 mit PKCE, `quelle` = code_verifier). Die Adresse liegt außerhalb
        von `/api/v1`, daher absolut; der Code geht als Formular, nie in der URL."""
        adresse = self.v.basis_url.rstrip("/") + "/login/oauth/access_token"
        formular = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": quelle,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": rueckkehr,
        }
        return self._json(
            "POST",
            adresse,
            Schluessel.KEINER,
            formular=formular,
            geheim=(code, quelle, client_secret),
        )

    def anmelde_nutzer(self, nutzer_token: str) -> Any:
        return self._json("GET", "/user", Schluessel.NUTZER, nutzer_token=nutzer_token)

    def leserecht(self, repo: Repo, nutzer_token: str) -> bool:
        """Bedingung 2 aus 09 §2: 200 und `permissions.pull` wahr. 404 heißt kein Recht (A427)."""
        try:
            daten = self._json("GET", repo.pfad, Schluessel.NUTZER, nutzer_token=nutzer_token)
        except Endgueltig as e:
            if e.status == 404:
                return False
            raise
        rechte = daten.get("permissions") if isinstance(daten, dict) else None
        return isinstance(rechte, dict) and rechte.get("pull") is True

    # git über diese Verbindung (04 §7, 07): GIT_MARKEN je Aufruf, Schutzschalter ------------

    def git_zugriff(
        self, aufruf: Callable[[], T], ablehnung: tuple[type[Exception], ...] = ()
    ) -> T:
        """Führt `aufruf` (einen git-Netzzugriff) erst nach `GIT_MARKEN` Marken aus. Während
        einer Sperre geschieht nichts (`Gesperrt`); ein Fehler aus `ablehnung` zählt für den
        Schutzschalter wie 400/401/403, jeder Erfolg setzt die Folge zurück. Ein gescheiterter
        TLS-Aufbau (`git.GitTlsFehler`) zählt immer und heißt `Konfigurationsfehler` (A1694)."""
        for _ in range(GIT_MARKEN):
            self._marke()
        try:
            ergebnis = aufruf()
        except GitTlsFehler as e:
            self._zaehlen(f"git: {e}")
            raise Konfigurationsfehler(f"git: {e}") from e
        except ablehnung as e:
            raise self._ablehnung(f"git: {e}", None) from e
        jetzt = self.uhr.jetzt()
        self.zeile.aendern(lambda z: (erfolg(z, jetzt), None))
        return ergebnis

    def sichtbar(self, repo: Repo, nutzer_token: str) -> bool:
        """Sichtbarkeit des Repos für einen Nutzer (09 §2): 404 heißt nicht sichtbar."""
        try:
            self._anfrage("GET", repo.pfad, Schluessel.NUTZER, nutzer_token=nutzer_token)
        except Endgueltig as e:
            if e.status == 404:
                return False
            raise
        return True


# --- Abgleich: Tabelle 04 §9 „Beobachtung → Reaktion“ als reine Funktion -------------------

HINWEIS_ETIKETTEN = (
    "Die Etiketten dieses Issues führt Schwabencode. Eine Änderung von Hand wurde zurückgesetzt."
)
HINWEIS_BEENDET = "Diese Aufgabe ist beendet. Für weitere Arbeit bitte eine neue Aufgabe anlegen."
NOTIZ_BEENDET_OFFEN = "Das Issue wurde in Forgejo wieder geöffnet, die Aufgabe ist beendet."
ETIKETTEN_HINWEIS_ABSTAND = timedelta(hours=1)
PLAN_ANFANG = "<!-- schwabencode:plan:anfang -->"
PLAN_ENDE = "<!-- schwabencode:plan:ende -->"
_MARKE = re.compile(r"<!-- schwabencode:(aufgabe|epic) (\{.*\}) -->")
_ZEILENMARKE = re.compile(r"<!-- schwabencode:zeile (\{.*\}) -->")

# Die Etiketten der Tabelle 04 §3; alle anderen gehören den Menschen.
VERWALTETE_ETIKETTEN = frozenset(
    {"schwabencode", "kette/haupt", "kette/fehler", "wartet-auf-mensch", "pausiert"}
    | {f"klasse/{k}" for k in ("trivial", "normal", "gross")}
    | {f"schritt/{s.kennung}" for s in SCHRITTE}
)
# Farben aus 04 §3; „Projekt einrichten“ legt fehlende Etiketten so an (04 §8 Schritt 4).
ETIKETT_FARBEN: dict[str, str] = {
    "schwabencode": "#1f6feb",
    "kette/haupt": "#6e7781",
    "kette/fehler": "#6e7781",
    **{f"schritt/{s.kennung}": "#0e8a16" for s in SCHRITTE},
    **{f"klasse/{k}": "#bf8700" for k in ("trivial", "normal", "gross")},
    "wartet-auf-mensch": "#d73a4a",
    "pausiert": "#6e7781",
}


@dataclass(frozen=True)
class GelesenesIssue:
    nr: int
    offen: bool
    etiketten: frozenset[str]
    text: str


@dataclass(frozen=True)
class GelesenerKommentar:
    id: int
    issue_nr: int
    autor: str
    text: str


@dataclass(frozen=True)
class GelesenerPR:
    """Ein PR, gelesen für die Aufgabe `aufgabe_id` unter der Nummer `nr` (A1005). Die Zuordnung
    geht über die Aufgabe, das Ereignis trägt `nr`. Unter A1007 wechselt `Aufgabe.pr_nr` nie von
    einer Nummer auf eine andere; zwischen Lesen und Neuladen kann sie nur `fortsetzen_in` leeren,
    und dann lehnt der Dienst das Ereignis ab."""

    nr: int
    aufgabe_id: int
    offen: bool
    gemergt: bool
    merge_commit: str
    kopf: str


@dataclass(frozen=True)
class LaufKommentar:
    lauf_id: int
    soll: str  # Text der letzten gesendeten Outbox-Zeile dieses Laufs (04 §9)


@dataclass(frozen=True)
class AufgabeStand:
    """Was der Abgleich aus der Datenbank über eine Aufgabe wissen muss.

    `soll_etiketten` und `soll_beschreibung` sind `None`, wenn nicht verglichen wird (A425).
    `laeufe_ohne_kommentar`: Lauf-Nummer → Lauf-ID der Läufe mit gesendetem Kommentar-Auftrag,
    aber ohne `kommentar_id` (04 §6, verlorene Antwort). `lauf_kommentare`: Lauf-Nummer →
    (Lauf-ID, `kommentar_id`) der Läufe, die schon einen Kommentar haben; findet sich ein älterer
    Bot-Kommentar desselben Laufs, gilt er (04 §6, A484)."""

    id: int
    issue_nr: int | None
    zustand: str
    schritt: str
    kopf_commit: str = ""
    pr_nr: int | None = None
    soll_etiketten: frozenset[str] | None = None
    soll_beschreibung: str | None = None
    laufkommentare: Mapping[int, LaufKommentar] = field(default_factory=dict)
    laeufe_ohne_kommentar: Mapping[int, int] = field(default_factory=dict)
    lauf_kommentare: Mapping[int, tuple[int, int]] = field(default_factory=dict)
    etiketten_hinweis_am: datetime | None = None
    beendet_hinweis: bool = False
    # A712: `fortsetzen` hat `issue_oeffnen` angelegt, und die Zeile ist noch offen.
    issue_oeffnen_offen: bool = False


@dataclass(frozen=True)
class EpicStand:
    id: int
    issue_nr: int | None


@dataclass(frozen=True)
class AbgleichEingabe:
    jetzt: datetime
    bot_name: str
    aufgaben: tuple[AufgabeStand, ...]
    epics: tuple[EpicStand, ...]
    notizen: Mapping[int, str]  # forgejo_kommentar_id → Text der Notiz
    issues: tuple[GelesenesIssue, ...]
    kommentare: tuple[GelesenerKommentar, ...]
    prs: tuple[GelesenerPR, ...]


@dataclass(frozen=True)
class OutboxReaktion:
    aufgabe_id: int
    aktion: str
    nutzlast: Mapping[str, Any]
    art: str  # Kennung der Regel; der Job legt sie als `abgleich` in die Nutzlast (A430)
    lauf_id: int | None = None


@dataclass(frozen=True)
class NotizReaktion:
    aufgabe_id: int
    kommentar_id: int | None  # None: Notiz der Anwendung
    autor: str
    text: str


@dataclass(frozen=True)
class IssueNrReaktion:
    issue_nr: int
    aufgabe_id: int | None = None
    epic_id: int | None = None


@dataclass(frozen=True)
class KommentarIdReaktion:
    lauf_id: int
    kommentar_id: int


@dataclass(frozen=True)
class EreignisReaktion:
    """Ein Ereignis an den Kern-Dienst (03 §8); angeschlossen wird es in W4 (A420)."""

    aufgabe_id: int
    ereignis: str
    daten: Mapping[str, Any]


Reaktion = OutboxReaktion | NotizReaktion | IssueNrReaktion | KommentarIdReaktion | EreignisReaktion


def marke_schreiben(art: str, kennung: int, kette: str = "") -> str:
    """Die Marke der ersten Zeile eines Issues (04 §4): `art` ist `aufgabe` oder `epic`."""
    daten: dict[str, Any] = {"v": 1, art: kennung}
    if art == "aufgabe":
        daten["kette"] = kette
    return f"<!-- schwabencode:{art} {json.dumps(daten, separators=(',', ':'))} -->"


def marke_lesen(text: str) -> tuple[str, int] | None:
    """Die Marke `schwabencode:aufgabe` oder `schwabencode:epic` in der ersten Zeile (04 §4)."""
    erste = text.split("\n", 1)[0].strip()
    treffer = _MARKE.fullmatch(erste)
    if treffer is None:
        return None
    try:
        daten = json.loads(treffer.group(2))
    except json.JSONDecodeError:
        return None
    wert = daten.get(treffer.group(1)) if isinstance(daten, dict) else None
    if not isinstance(wert, int) or isinstance(wert, bool):
        return None
    return treffer.group(1), wert


def zeilenmarke_schreiben(zeile_id: int, am: str) -> str:
    """Die erste Zeile eines Kommentars aus `kommentar_anlegen` (A1001): ID und Anlagezeit der
    Outbox-Zeile. Nach verlorener Antwort findet die Wiederholung daran genau den Kommentar dieser
    Zeile. Die Zeit gehört dazu, weil eine neue Datenbank IDs erneut vergibt, die Kommentare in
    Forgejo aber bleiben."""
    daten = json.dumps({"v": 1, "zeile": zeile_id, "am": am}, separators=(",", ":"))
    return f"<!-- schwabencode:zeile {daten} -->"


def zeilenmarke_lesen(text: str) -> tuple[int, str] | None:
    """Die Zeilenmarke in der ersten Zeile eines Kommentars als (ID, Anlagezeit), `None` ohne
    gültige Marke."""
    treffer = _ZEILENMARKE.fullmatch(text.split("\n", 1)[0].strip())
    if treffer is None:
        return None
    try:
        daten = json.loads(treffer.group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(daten, dict):
        return None
    zeile, am = daten.get("zeile"), daten.get("am")
    if not isinstance(zeile, int) or isinstance(zeile, bool) or not isinstance(am, str) or not am:
        return None
    return zeile, am


def _plan_bereich(text: str) -> tuple[int, int] | None:
    anfang = text.find(PLAN_ANFANG)
    ende = text.find(PLAN_ENDE, anfang + 1) if anfang >= 0 else -1
    return None if ende < 0 else (anfang, ende + len(PLAN_ENDE))


def _erste_zeile_der_anwendung(text: str) -> bool:
    return text.startswith("<!-- schwabencode:")


def beschreibung_wiederherstellen(ist: str, soll: str) -> str:
    """Erste Zeile und Plan-Bereich aus `soll`, alles andere aus `ist` (04 §4, §9).

    Eine erste Zeile ohne Marke `schwabencode:` hat ein Mensch geschrieben: Sie bleibt stehen, die
    Soll-Zeile kommt davor (A426). Fehlt der Plan-Bereich, kommt der Soll-Bereich ans Ende."""
    soll_kopf = soll.split("\n", 1)[0]
    bereich = _plan_bereich(soll)
    soll_plan = soll[bereich[0] : bereich[1]] if bereich else ""
    rumpf = ist.split("\n", 1)[1] if "\n" in ist else ""
    if not _erste_zeile_der_anwendung(ist):
        rumpf = ist
    ist_bereich = _plan_bereich(rumpf)
    if ist_bereich is not None:
        rumpf = rumpf[: ist_bereich[0]] + soll_plan + rumpf[ist_bereich[1] :]
    elif soll_plan:
        rumpf = rumpf.rstrip("\n") + "\n\n" + soll_plan
    return f"{soll_kopf}\n{rumpf}"


def beschreibung_weicht_ab(ist: str, soll: str) -> bool:
    return beschreibung_wiederherstellen(ist, soll) != ist


def _hinweis(text: str, art: str) -> dict[str, str]:
    return {"text": text + "\n\n" + maschinenblock({"hinweis": art, "von": "", "grund": ""})}


def _issue_reaktionen(a: AufgabeStand, issue: GelesenesIssue, jetzt: datetime) -> list[Reaktion]:
    r: list[Reaktion] = []
    beendet = a.zustand in ("abgeschlossen", "abgebrochen")
    # ABWEICHUNG von 04 §9 (A712): Solange das Wiederöffnen nach `fortsetzen` noch in der Outbox
    # steht, ist das geschlossene Issue der alte Stand, kein neues Schließen.
    if not issue.offen and a.zustand == "aktiv" and not a.issue_oeffnen_offen:
        r.append(EreignisReaktion(a.id, "issue_geschlossen", {}))
    if issue.offen and beendet and not a.beendet_hinweis:
        r.append(NotizReaktion(a.id, None, "", NOTIZ_BEENDET_OFFEN))
        r.append(
            OutboxReaktion(
                a.id, "kommentar_anlegen", _hinweis(HINWEIS_BEENDET, "beendet"), "beendet-hinweis"
            )
        )
    if (
        a.soll_etiketten is not None
        and (issue.etiketten & VERWALTETE_ETIKETTEN) != a.soll_etiketten
    ):
        neu = sorted((issue.etiketten - VERWALTETE_ETIKETTEN) | a.soll_etiketten)
        r.append(OutboxReaktion(a.id, "etiketten_setzen", {"etiketten": neu}, "etiketten"))
        zuletzt = a.etiketten_hinweis_am
        if zuletzt is None or jetzt - zuletzt >= ETIKETTEN_HINWEIS_ABSTAND:
            hinweis = _hinweis(HINWEIS_ETIKETTEN, "etiketten")
            r.append(OutboxReaktion(a.id, "kommentar_anlegen", hinweis, "etiketten-hinweis"))
    if a.soll_beschreibung is not None and beschreibung_weicht_ab(issue.text, a.soll_beschreibung):
        text = beschreibung_wiederherstellen(issue.text, a.soll_beschreibung)
        r.append(OutboxReaktion(a.id, "issue_aendern", {"text": text}, "beschreibung"))
    return r


def _zuordnung(e: AbgleichEingabe, issue: GelesenesIssue) -> Reaktion | None:
    """Issue mit Marke, deren Aufgabe oder Epic noch keine `issue_nr` hat (04 §6, §9)."""
    marke = marke_lesen(issue.text)
    if marke is None:
        return None
    art, kennung = marke
    if art == "aufgabe":
        for a in e.aufgaben:
            if a.id == kennung and a.issue_nr is None:
                return IssueNrReaktion(issue.nr, aufgabe_id=a.id)
    else:
        for ep in e.epics:
            if ep.id == kennung and ep.issue_nr is None:
                return IssueNrReaktion(issue.nr, epic_id=ep.id)
    return None


def _kommentar_reaktionen(
    e: AbgleichEingabe, je_issue: Mapping[int, AufgabeStand]
) -> list[Reaktion]:
    """Notizen, Korrekturen der Laufkommentare und die Regel „der ältere gilt“ (04 §6).

    Zwei Bot-Kommentare mit demselben `lauf` entstehen, wenn eine Antwort verloren ging und die
    Wiederholung neu anlegte. Der älteste gilt, auch wenn `kommentar_id` schon auf den jüngeren
    zeigt; der jüngere bleibt unverändert stehen und wird nicht mehr verglichen (A484)."""
    r: list[Reaktion] = []
    aeltester: dict[int, int] = {}  # Lauf-ID → kleinste Kommentar-ID ohne bisherige ID
    abgeloest: dict[int, int] = {}  # Lauf-ID → älterer Kommentar statt der bisherigen ID
    bisher: dict[int, int] = {}  # Lauf-ID → bisherige `kommentar_id`
    bot = [k for k in e.kommentare if k.autor == e.bot_name and k.issue_nr in je_issue]
    for k in bot:
        stand = je_issue[k.issue_nr]
        block = kommentar_lesen(k.text)
        nummer = block.daten.get("lauf") if block is not None else None
        if not isinstance(nummer, int) or isinstance(nummer, bool):
            continue
        if (lauf_id := stand.laeufe_ohne_kommentar.get(nummer)) is not None:
            aeltester[lauf_id] = min(aeltester.get(lauf_id, k.id), k.id)
        elif (gesetzt := stand.lauf_kommentare.get(nummer)) is not None and k.id < gesetzt[1]:
            lauf_id, bisher[gesetzt[0]] = gesetzt
            abgeloest[lauf_id] = min(abgeloest.get(lauf_id, k.id), k.id)
    ersetzt = {bisher[lauf_id] for lauf_id in abgeloest}
    for k in e.kommentare:
        a = je_issue.get(k.issue_nr)
        if a is None:
            continue
        if k.autor != e.bot_name:
            if e.notizen.get(k.id) != k.text:
                r.append(NotizReaktion(a.id, k.id, k.autor, k.text))
            continue
        lk = a.laufkommentare.get(k.id)
        if lk is not None and k.id not in ersetzt and k.text != lk.soll:
            nutzlast = {"text": lk.soll}
            r.append(
                OutboxReaktion(
                    a.id, "kommentar_aendern", nutzlast, f"kommentar:{k.id}", lauf_id=lk.lauf_id
                )
            )
    r.extend(KommentarIdReaktion(lauf_id, kid) for lauf_id, kid in aeltester.items())
    r.extend(KommentarIdReaktion(lauf_id, kid) for lauf_id, kid in abgeloest.items())
    return r


def _pr_reaktionen(a: AufgabeStand, pr: GelesenerPR) -> list[Reaktion]:
    """A1005: Jedes PR-Ereignis trägt die Nummer, unter der der PR gelesen wurde. Ob es zur
    Aufgabe gehört, entscheidet der Dienst unter der Sperre der Aufgabe (A1002, A1003)."""
    if pr.gemergt:
        daten = {"merge_commit_sha": pr.merge_commit, "kopf": pr.kopf, "pr_nr": pr.nr}
        return [EreignisReaktion(a.id, "pr_gemergt", daten)]
    if not pr.offen:
        return [EreignisReaktion(a.id, "pr_geschlossen", {"pr_nr": pr.nr})]
    # Ein nicht lesbarer Kopf (leer) ist keine beobachtete Änderung (A1002).
    if a.schritt == "pull-request" and pr.kopf and pr.kopf != a.kopf_commit:
        return [EreignisReaktion(a.id, "pr_kopf_geaendert", {"kopf": pr.kopf, "pr_nr": pr.nr})]
    return []


def abgleich_reaktionen(e: AbgleichEingabe) -> list[Reaktion]:
    """Aus dem Gelesenen und dem Stand der Datenbank die Reaktionen nach Tabelle 04 §9.

    Rein: keine Ein- und Ausgabe, die Zeit kommt als `e.jetzt`. Die Reihenfolge ist fest:
    je Issue (Zuordnung, Zustand, Etiketten, Beschreibung), dann Kommentare, dann PRs."""
    je_issue = {a.issue_nr: a for a in e.aufgaben if a.issue_nr is not None}
    je_id = {a.id: a for a in e.aufgaben}
    r: list[Reaktion] = []
    for issue in e.issues:
        a = je_issue.get(issue.nr)
        if a is None:
            if (zuordnung := _zuordnung(e, issue)) is not None:
                r.append(zuordnung)
            continue
        r.extend(_issue_reaktionen(a, issue, e.jetzt))
    r.extend(_kommentar_reaktionen(e, je_issue))
    for pr in e.prs:
        if (a := je_id.get(pr.aufgabe_id)) is not None:  # A1005: die Aufgabe, für die gelesen
            r.extend(_pr_reaktionen(a, pr))
    return r
