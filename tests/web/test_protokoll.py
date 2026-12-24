# SPDX-License-Identifier: EUPL-1.2
"""A1696: Jede Protokollzeile auf stdout ist geschwärzt, auch der Stacktrace."""

import logging
import sys

import pytest

from schwabencode_kern import ausfuehrer, forgejo
from schwabencode_web import einstellungen
from schwabencode_web.protokoll import SchwaerzendeZeile

pytestmark = pytest.mark.db

# Laufzeit zusammengesetzt, damit kein Geheimnis-Muster im Quelltext steht.
SCHLUESSELBLOCK = "-----BEGIN " + "PRIVATE KEY-----\nMIIabc\n-----END " + "PRIVATE KEY-----"
ADRESSE = "https://" + "konto" + ":" + "kennwort99" + "@" + "forgejo.example.org/o/r.git"


def _zeile(nachricht: str, *args: object, mit_ausnahme: bool = False) -> str:
    ausnahme = None
    if mit_ausnahme:
        try:
            raise RuntimeError(f"Abruf gescheitert: {ADRESSE}")
        except RuntimeError:
            ausnahme = sys.exc_info()
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, nachricht, args, ausnahme)
    return SchwaerzendeZeile("%(levelname)s %(message)s").format(record)


def test_nachricht_und_argumente_werden_geschwaerzt() -> None:
    aus = _zeile("Schlüssel %s", SCHLUESSELBLOCK)
    assert "MIIabc" not in aus and "[geschwärzt]" in aus


def test_stacktrace_von_logger_exception_wird_geschwaerzt() -> None:
    aus = _zeile("Anmeldung gescheitert", mit_ausnahme=True)
    assert "Traceback" in aus and "kennwort99" not in aus


def test_einstellungen_nutzen_den_formatter() -> None:
    """Nur die Angabe; `dictConfig` im pytest-Prozess änderte dessen Logging (vgl.
    `test_einstellungen_logging`)."""
    formatter = einstellungen.LOGGING["formatters"]
    assert isinstance(formatter, dict)
    assert formatter["zeile"]["()"] == "schwabencode_web.protokoll.SchwaerzendeZeile"
    assert SchwaerzendeZeile.__module__ == "schwabencode_web.protokoll"


def test_verbindungen_zeigen_ihre_geheimnisse_nicht_im_repr() -> None:
    v = forgejo.Verbindung(
        basis_url="https://forgejo.example.org",
        kommentar_token="kt-" + "1" * 20,
        code_token="ct-" + "2" * 20,
        client_schluessel_pem="pem-" + "3" * 20,
    )
    llm = ausfuehrer.Verbindung(basis_url="http://llm.example.org", api_schluessel="as-" + "4" * 20)
    for text in (repr(v), repr(llm)):
        assert not any(z * 20 in text for z in "1234"), text
