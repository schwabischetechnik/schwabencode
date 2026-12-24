"""Test-CA mit Server- und Client-Zertifikaten, erzeugt mit `cryptography` (Basis-Abhängigkeit).

Für die TLS-Seite der Weiterleitung (A694) und für S18 (mTLS). Nichts davon liegt im Repo, alles
entsteht im Test.
"""

import datetime
import ipaddress
import ssl
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

_GUELTIG = datetime.timedelta(days=2)


@dataclass(frozen=True)
class Zertifikat:
    zertifikat_pem: str
    schluessel_pem: str

    def dateien(self, ordner: Path, name: str) -> tuple[Path, Path]:
        """Zertifikat und Schlüssel als Dateien (ssl lädt eine Kette nur aus Dateien)."""
        ordner.mkdir(parents=True, exist_ok=True)
        zert, schluessel = ordner / f"{name}.pem", ordner / f"{name}.key"
        zert.write_text(self.zertifikat_pem, encoding="ascii")
        schluessel.write_text(self.schluessel_pem, encoding="ascii")
        schluessel.chmod(0o600)
        return zert, schluessel


def _pem_schluessel(schluessel: ec.EllipticCurvePrivateKey) -> str:
    return schluessel.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


@dataclass(frozen=True)
class TestCA:
    zertifikat: Zertifikat
    _schluessel: ec.EllipticCurvePrivateKey
    _name: x509.Name

    def ausstellen(self, name: str, *, client: bool = False) -> Zertifikat:
        """Ein Blatt-Zertifikat. Server: gültig für 127.0.0.1 und localhost."""
        schluessel = ec.generate_private_key(ec.SECP256R1())
        jetzt = datetime.datetime.now(datetime.UTC)
        verwendung = ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH
        bau = (
            x509.CertificateBuilder()
            .subject_name(_name(name))
            .issuer_name(self._name)
            .public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - datetime.timedelta(minutes=5))
            .not_valid_after(jetzt + _GUELTIG)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([verwendung]), critical=False)
            # Python 3.13 prüft streng (VERIFY_X509_STRICT): Schlüsselkennungen sind Pflicht.
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key()), critical=False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self._schluessel.public_key()),
                critical=False,
            )
        )
        if not client:
            namen = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            bau = bau.add_extension(x509.SubjectAlternativeName(namen), critical=False)
        zert = bau.sign(self._schluessel, hashes.SHA256())
        pem = zert.public_bytes(serialization.Encoding.PEM).decode("ascii")
        return Zertifikat(pem, _pem_schluessel(schluessel))


def ca_anlegen(name: str = "Schwabencode Test-CA") -> TestCA:
    schluessel = ec.generate_private_key(ec.SECP256R1())
    jetzt = datetime.datetime.now(datetime.UTC)
    zert = (
        x509.CertificateBuilder()
        .subject_name(_name(name))
        .issuer_name(_name(name))
        .public_key(schluessel.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(jetzt - datetime.timedelta(minutes=5))
        .not_valid_after(jetzt + _GUELTIG)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(schluessel.public_key()), critical=False
        )
        .sign(schluessel, hashes.SHA256())
    )
    pem = zert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return TestCA(Zertifikat(pem, _pem_schluessel(schluessel)), schluessel, _name(name))


def server_kontext(server: Zertifikat, ordner: Path) -> ssl.SSLContext:
    """TLS-Kontext für die Serverseite (etwa der Weiterleitung)."""
    kontext = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    kontext.load_cert_chain(*server.dateien(ordner, "server"))
    return kontext


def client_kontext(ca: TestCA) -> ssl.SSLContext:
    """TLS-Kontext eines Clients, der nur der Test-CA vertraut."""
    return ssl.create_default_context(cadata=ca.zertifikat.zertifikat_pem)
