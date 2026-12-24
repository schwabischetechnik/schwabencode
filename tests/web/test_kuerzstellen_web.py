"""K9b S2 (A821): Die umgestellten Kürzstellen im Web schwärzen vor dem Schnitt. Aufbau aus
tests/hilfen/kuerzstellen.py: ein harmloser Wert dicht wiederholt, so trifft jeder Schnitt einen;
die Vorrichtung `harmlos_bekannt` gibt ihn der Schwärzung über `bekannt=` mit. Die Gegenprobe
zeigt, dass ein Schnitt ohne Schwärzen einen Rest ließe."""

import pytest

from schwabencode_kern import kommentar
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_web.forgejo import aufbereitung
from schwabencode_web.projekte import verbindungen
from tests.hilfen.kuerzstellen import (  # noqa: F401 (Fixtures)
    DICHT,
    _rest,
    harmlos_bekannt,
    mutante_liesse_rest,
)

pytestmark = [
    pytest.mark.db,  # Regel der Django-Tests (test_tabellen_b0, z04)
    pytest.mark.usefixtures("harmlos_bekannt"),
]


def test_chatverlauf() -> None:
    grenze = aufbereitung.CHATVERLAUF_MAX - len(kommentar.KUERZUNG) - 1
    text = aufbereitung._chatverlauf([{"rolle": "nutzer", "text": DICHT * 2}])
    assert mutante_liesse_rest("**nutzer:**\n> " + DICHT * 2, grenze)
    assert text.endswith(kommentar.KUERZUNG) and not _rest(text)


def test_befehlszeile_zeigt_das_geschwaerzte_ende() -> None:
    assert mutante_liesse_rest(DICHT.strip(), 500, ende=True)
    zeile = verbindungen.befehlszeile("ssh", Befehlsergebnis(1, DICHT, 1, False))
    assert not zeile.ok and "[geschwärzt]" in zeile.meldung and not _rest(zeile.meldung)


def test_fehlertext() -> None:
    assert mutante_liesse_rest(f"RuntimeError: {DICHT}", 500)
    assert not _rest(verbindungen.fehlertext(RuntimeError(DICHT)))
