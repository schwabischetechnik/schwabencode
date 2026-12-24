# SPDX-License-Identifier: EUPL-1.2
"""Forgejo-Client gegen einen httpx-Schein-Transport (04 §11 Punkt 1): Kopfzeilen, Schlüsselwahl je
Endpunkt (Tabelle 04 §2, ein Fall je Zeile), mTLS, Proxy, Zeitlimit, seitenweises Lesen."""

import json
import re
import ssl
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from schwabencode_kern import forgejo
from tests.hilfen.forgejo_schein import VERBINDUNG, ScheinForgejo, seiten, voller_eimer
from tests.hilfen.spec_tabelle import Zeile, faelle, zeilen
from tests.hilfen.uhr import FestUhr

DATEI = "04-forgejo.md"
UEBERSCHRIFT = "## 2. Benutzte Endpunkte"
REPO = forgejo.Repo("werkstatt", "werk")


def _client(schein: ScheinForgejo, uhr: FestUhr | None = None) -> forgejo.Forgejo:
    uhr = uhr or FestUhr()
    return forgejo.Forgejo(
        VERBINDUNG, voller_eimer(uhr.jetzt(), stoss=500), uhr, transport=schein.transport()
    )


def _kopf(r: httpx.Request) -> str | None:
    return r.headers.get("authorization")


KOMMENTAR = "token kommentar-wert-zum-test"
CODE = "token code-wert-zum-test"


def _aufrufe(fj: forgejo.Forgejo) -> dict[int, list[tuple[Any, str | None]]]:
    """Je Zeile der Tabelle 04 §2 die Aufrufe und der erwartete Kopf `Authorization`."""
    seit = datetime(2026, 12, 1, tzinfo=UTC)
    return {
        1: [(lambda: fj.version(), None)],
        2: [
            (lambda: fj.nutzer(forgejo.Schluessel.KOMMENTAR), KOMMENTAR),
            (lambda: fj.nutzer(forgejo.Schluessel.CODE), CODE),
        ],
        3: [
            (lambda: fj.repo(REPO, forgejo.Schluessel.KOMMENTAR), KOMMENTAR),
            (lambda: fj.repo(REPO, forgejo.Schluessel.CODE), CODE),
        ],
        4: [(lambda: fj.etiketten(REPO), KOMMENTAR)],
        5: [(lambda: fj.issue_anlegen(REPO, "T", "B", [1]), KOMMENTAR)],
        6: [(lambda: fj.issue_aendern(REPO, 7, zustand="closed"), KOMMENTAR)],
        7: [(lambda: fj.issue_lesen(REPO, 7), KOMMENTAR)],
        8: [(lambda: fj.issues_seit(REPO, seit), KOMMENTAR)],
        9: [(lambda: fj.etiketten_ersetzen(REPO, 7, [1, 2]), KOMMENTAR)],
        10: [(lambda: fj.kommentar_anlegen(REPO, 7, "Text"), KOMMENTAR)],
        11: [(lambda: fj.kommentar_aendern(REPO, 99, "Text"), KOMMENTAR)],
        12: [(lambda: fj.kommentare_seit(REPO, seit), KOMMENTAR)],
        13: [(lambda: fj.kommentare_eines_issues(REPO, 7), KOMMENTAR)],
        14: [(lambda: fj.pr_anlegen(REPO, "T", "B", "zweig", "main"), CODE)],
        15: [(lambda: fj.pr_lesen(REPO, 3), KOMMENTAR)],
        16: [(lambda: fj.offene_prs(REPO), CODE)],
        17: [(lambda: fj.etikett_anlegen(REPO, "pausiert", "#6e7781"), KOMMENTAR)],
        18: [(lambda: fj.sichtbar(REPO, "nutzer-wert-zum-test"), "token nutzer-wert-zum-test")],
    }


def _code(zeile: Zeile) -> str:
    """Der Inhalt der ersten Rückstriche in der Spalte „Methode und Pfad“."""
    treffer = re.search(r"`([^`]+)`", zeile.zellen[1])
    assert treffer is not None
    return treffer.group(1)


def _pfad_aus_zeile(zeile: Zeile) -> tuple[str, str]:
    methode, pfad = _code(zeile).split(" ", 1)
    pfad = pfad.split("?")[0]
    pfad = pfad.replace("{o}", REPO.besitzer).replace("{r}", REPO.name)
    return methode, pfad.replace("{nr}", "{}").replace("{id}", "{}")


def test_tabelle_hat_achtzehn_zeilen() -> None:
    assert len(zeilen(DATEI, UEBERSCHRIFT)) == 18


@pytest.mark.parametrize("zeile", faelle(DATEI, UEBERSCHRIFT))
def test_endpunkt(zeile: Zeile) -> None:
    """Methode, Pfad und Schlüssel jeder Zeile; die Abfrage aus der Zeile (z. B. `limit=50`)."""
    schein = ScheinForgejo(
        vorgabe=lambda r: httpx.Response(200, json=[] if r.method == "GET" else {"id": 1})
    )
    fj = _client(schein)
    methode, muster = _pfad_aus_zeile(zeile)
    for aufruf, kopf in _aufrufe(fj)[zeile.nr]:
        schein.anfragen.clear()
        aufruf()
        r = schein.anfragen[0]
        assert r.method == methode
        pfad = r.url.path.removeprefix("/api/v1")
        teile_soll, teile_ist = muster.split("/"), pfad.split("/")
        assert len(teile_soll) == len(teile_ist), (muster, pfad)
        for s, i in zip(teile_soll, teile_ist, strict=True):
            assert s == "{}" or s == i, (muster, pfad)
        assert _kopf(r) == kopf
        assert kopf is None or kopf not in str(r.url)
        for abfrage in _code(zeile).split("?", 1)[1:]:
            for teil in abfrage.split("&"):
                name, wert = teil.split("=")
                if wert not in {"…", "n"}:
                    assert r.url.params.get(name) == wert, (name, r.url)


def test_kopfzeilen_und_basis() -> None:
    schein = ScheinForgejo()
    _client(schein).issue_lesen(REPO, 1)
    r = schein.anfragen[0]
    assert str(r.url).startswith("https://forgejo.example.org/api/v1/repos/werkstatt/werk/")
    assert r.headers["user-agent"].startswith("schwabencode/")


def test_zeitlimit_aus_verbindung() -> None:
    v = forgejo.Verbindung(**{**VERBINDUNG.__dict__, "zeitlimit_s": 7.5})
    with forgejo.client_bauen(
        v,
        forgejo.Schluessel.KOMMENTAR,
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    ) as c:
        assert c.timeout == httpx.Timeout(7.5)


def test_seitenweises_lesen() -> None:
    schein = ScheinForgejo()
    eintraege = [{"id": i} for i in range(1, 121)]
    schein.wenn("GET", "/repos/werkstatt/werk/issues/comments", seiten(eintraege))
    ergebnis = _client(schein).kommentare_seit(REPO, datetime(2026, 12, 1, tzinfo=UTC))
    assert [e["id"] for e in ergebnis] == list(range(1, 121))
    assert [r.url.params["page"] for r in schein.anfragen] == ["1", "2", "3"]
    assert {r.url.params["limit"] for r in schein.anfragen} == {"50"}
    assert schein.anfragen[0].url.params["since"] == "2026-12-01T00:00:00Z"


def test_volle_letzte_seite_fragt_eine_leere_nach() -> None:
    schein = ScheinForgejo()
    schein.wenn("GET", "/repos/werkstatt/werk/labels", seiten([{"id": i} for i in range(50)]))
    assert len(_client(schein).etiketten(REPO)) == 50
    assert len(schein.anfragen) == 2


# --- mTLS und Proxy -------------------------------------------------------------------------


def _zertifikat() -> tuple[str, str]:
    """Selbstsigniertes Zertifikat, zur Laufzeit erzeugt: Im Quelltext steht kein Schlüssel."""
    schluessel = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "schwabencode-test")])
    jetzt = datetime.now(UTC)
    zert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(schluessel.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(jetzt - timedelta(days=1))
        .not_valid_after(jetzt + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(schluessel, hashes.SHA256())
    )
    pem_zert = zert.public_bytes(serialization.Encoding.PEM).decode()
    pem_schluessel = schluessel.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return pem_zert, pem_schluessel


def test_mtls_laedt_zertifikat_und_eigene_ca(monkeypatch: pytest.MonkeyPatch) -> None:
    pem_zert, pem_schluessel = _zertifikat()
    geladen: list[tuple[str, str]] = []
    original = ssl.SSLContext.load_cert_chain

    def mitschreiben(self: ssl.SSLContext, certfile: str, keyfile: str | None = None) -> None:
        with open(certfile) as z, open(keyfile or certfile) as s:
            geladen.append((z.read(), s.read()))
        original(self, certfile, keyfile)

    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", mitschreiben)
    v = forgejo.Verbindung(
        **{
            **VERBINDUNG.__dict__,
            "client_zertifikat_pem": pem_zert,
            "client_schluessel_pem": pem_schluessel,
            "ca_pem": pem_zert,
        }
    )
    kontext = forgejo.ssl_kontext(v)
    assert geladen == [(pem_zert, pem_schluessel)]
    assert kontext.verify_mode == ssl.CERT_REQUIRED and kontext.check_hostname
    assert [c["subject"] for c in kontext.get_ca_certs()] == [
        ((("commonName", "schwabencode-test"),),)
    ]


def test_ohne_zertifikat_kein_load_cert_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    aufrufe: list[object] = []
    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", lambda *a, **k: aufrufe.append(a))
    kontext = forgejo.ssl_kontext(VERBINDUNG)
    assert aufrufe == [] and kontext.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize("proxy", ["", "http://proxy.example.org:3128"])
def test_transport_mit_kontext_und_proxy(monkeypatch: pytest.MonkeyPatch, proxy: str) -> None:
    gebaut: list[dict[str, Any]] = []

    class Aufzeichner(httpx.MockTransport):
        def __init__(self, **kwargs: Any) -> None:
            gebaut.append(kwargs)
            super().__init__(lambda r: httpx.Response(200, json={}))

    monkeypatch.setattr(httpx, "HTTPTransport", Aufzeichner)
    v = forgejo.Verbindung(**{**VERBINDUNG.__dict__, "proxy_url": proxy})
    with forgejo.client_bauen(v, forgejo.Schluessel.KOMMENTAR):
        pass
    assert len(gebaut) == 1
    assert isinstance(gebaut[0]["verify"], ssl.SSLContext)
    assert gebaut[0]["proxy"] == (proxy or None)


def test_sichtbarkeit_401_ist_keine_ablehnung() -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(401))
    uhr = FestUhr()
    zeile = voller_eimer(uhr.jetzt())
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    for _ in range(5):
        with pytest.raises(forgejo.TokenUngueltig):
            fj.sichtbar(REPO, "nutzer-wert-zum-test")
    assert zeile.zustand.ablehnungen_in_folge == 0 and zeile.zustand.gesperrt_bis is None


def test_sichtbarkeit_404_heisst_nicht_sichtbar() -> None:
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(404))
    assert _client(schein).sichtbar(REPO, "nutzer-wert-zum-test") is False


# --- Etiketten einzeln (A454): außerhalb der Tabelle 04 §2, Prüfung wie je Zeile ------------

# Methode, Pfad, Schlüssel und Rumpf je neuem Endpunkt; Antwort wie bei Forgejo.
ZUSATZ: list[tuple[str, Any, str, str, Any, httpx.Response]] = [
    (
        "etiketten_hinzufuegen",
        lambda fj: fj.etiketten_hinzufuegen(REPO, 7, [1, 2]),
        "POST",
        "/repos/werkstatt/werk/issues/7/labels",
        {"labels": [1, 2]},
        httpx.Response(200, json=[{"id": 1}, {"id": 2}]),
    ),
    (
        "etikett_entfernen",
        lambda fj: fj.etikett_entfernen(REPO, 7, 3),
        "DELETE",
        "/repos/werkstatt/werk/issues/7/labels/3",
        None,
        httpx.Response(204),
    ),
]


@pytest.mark.parametrize("fall", ZUSATZ, ids=[f[0] for f in ZUSATZ])
def test_zusatz_endpunkt(fall: tuple[str, Any, str, str, Any, httpx.Response]) -> None:
    """Methode, Pfad, Kommentar-Schlüssel und Rumpf; DELETE mit 204 ohne Inhalt wirft nicht."""
    _, aufruf, methode, pfad, rumpf, antwort = fall
    schein = ScheinForgejo(vorgabe=lambda r: antwort)
    aufruf(_client(schein))
    (r,) = schein.anfragen
    assert r.method == methode and r.url.path.removeprefix("/api/v1") == pfad
    assert _kopf(r) == KOMMENTAR
    if rumpf is None:
        assert r.content == b""
    else:
        assert json.loads(r.content) == rumpf


@pytest.mark.parametrize("fall", ZUSATZ, ids=[f[0] for f in ZUSATZ])
def test_zusatz_endpunkt_nimmt_eine_marke(
    fall: tuple[str, Any, str, str, Any, httpx.Response],
) -> None:
    _, aufruf, *_, antwort = fall
    uhr = FestUhr()
    zeile = voller_eimer(uhr.jetzt(), stoss=5)
    schein = ScheinForgejo(vorgabe=lambda r: antwort)
    aufruf(forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport()))
    assert zeile.zustand.marken == 4.0


@pytest.mark.parametrize("fall", ZUSATZ, ids=[f[0] for f in ZUSATZ])
def test_zusatz_endpunkt_schutzschalter(
    fall: tuple[str, Any, str, str, Any, httpx.Response],
) -> None:
    """403 zählt als Ablehnung, die dritte sperrt; während der Sperre keine Anfrage (04 §7)."""
    _, aufruf, *_ = fall
    uhr = FestUhr()
    zeile = voller_eimer(uhr.jetzt(), stoss=50)
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(403, text="nein"))
    fj = forgejo.Forgejo(VERBINDUNG, zeile, uhr, transport=schein.transport())
    for _ in range(3):
        with pytest.raises(forgejo.Abgelehnt):
            aufruf(fj)
    assert zeile.zustand.gesperrt_bis == uhr.jetzt() + timedelta(minutes=15)
    with pytest.raises(forgejo.Gesperrt):
        aufruf(fj)
    assert len(schein.anfragen) == 3


@pytest.mark.parametrize("status", [404, 422])
def test_etikett_entfernen_endgueltig(status: int) -> None:
    """Die Einordnung bleibt beim Client; was 404/422 beim Entfernen heißt, entscheidet der
    Versand (A672)."""
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(status, json={}))
    with pytest.raises(forgejo.Endgueltig):
        _client(schein).etikett_entfernen(REPO, 7, 3)
