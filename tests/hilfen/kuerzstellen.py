# SPDX-License-Identifier: EUPL-1.2
"""K9b S2 (A821): Gemeinsamer Aufbau der Kürzstellen-Tests (tests/kern/test_kuerzstellen.py,
tests/web/test_kuerzstellen_web.py, tests/web/test_anmeldung.py). Ein harmloser Wert steht dicht
wiederholt im Text, so trifft jeder Schnitt einen. Die Vorrichtung `harmlos_bekannt` gibt ihn der
einen Schwärzung des Kerns über `bekannt=` mit; einbinden per `usefixtures("harmlos_bekannt")`.
Kein Testwert hat die Form eines Geheimnisses.

Der Wert hat mit Trenner eine Periode von 16 Zeichen. Fällt eine Grenze auf ein Vielfaches davon,
schneidet sie zwischen zwei Werten, und auch „erst kürzen, dann schwärzen“ ließe keinen Rest. Die
Gegenprobe misst darum die Mutante, `_rest(geheimnisse.schwaerzen(text[:G]))`, nicht nur den
Schnitt; liegt die Grenze auf der Periode, wird der Text versetzt."""

from collections.abc import Iterable

import pytest

from schwabencode_kern import befund, kette, paket, ssh
from schwabencode_kern.messung import auslesen
from schwabencode_kern.pruefungen import geheimnisse

HARMLOS = "harmloswert4711"  # harmlos; geschwärzt nur, weil `harmlos_bekannt` ihn mitgibt
DICHT = (HARMLOS + " ") * 3000
MIT_NUL = "harmlos\x00wert4711"  # HARMLOS mit NUL darin (A832, Wächter in test_paket_schwaerzen)
# K9b S2a (A861): ein zweiter harmloser Wert ohne gemeinsames 12-Zeichen-Stück mit HARMLOS.
HARMLOS2 = "zweiterfund8823"
# K9b S2a (T-k5): harmlos, mit Bindestrichfolge, 10 Zeichen, also nur als Ganzes gesucht.
KURZ_BINDE = "a--harmlos"
# K9b S2a (T-k8, T-a9): harmlos, 10 Zeichen; `:` und Leerzeichen kodiert eine URL anders als
# `_formen` (httpx lässt `:` im Pfad stehen). Seit C2d ist `quote` mit kleinen Hexziffern eine
# Form: T-k8 kodiert darum zusätzlich `a` und `w`, so findet nur die dekodierte Sicht den Wert.
KURZ_PFAD = "harm: w 47"
# Harmloser gerahmter Prüfkörper (vorher tests/web/test_verbindungen.py, K9b S2a T-k6).
SCHLUESSEL_TEXT = (
    "-----BEGIN TESTSCHLUESSEL-----\nzeile-eins\nzeile-zwei\n-----END TESTSCHLUESSEL-----"
)
_ECHT = geheimnisse.schwaerzen


@pytest.fixture
def harmlos_bekannt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Die eine Schwärzung des Kerns, mit `HARMLOS` in `bekannt`. Ersetzt wird sie im Kern
    (darüber läuft `kuerzen_geschwaerzt`) und unter den Namen, unter denen die geprüften Module
    sie importieren. Fehlt einer, bleibt `HARMLOS` stehen und der Test wird rot, nie grün."""

    def schwaerzen(text: str, *, bekannt: Iterable[str] = (), zeilentreu: bool = False) -> str:
        return _ECHT(text, bekannt=(*bekannt, HARMLOS), zeilentreu=zeilentreu)

    for modul in (geheimnisse, befund, paket, kette, auslesen, ssh):
        monkeypatch.setattr(modul, "schwaerzen", schwaerzen)


def _rest(text: str) -> bool:
    """Ob ein Stück des Werts (4 Zeichen) im Text steht."""
    return any(HARMLOS[i : i + 4] in text for i in range(len(HARMLOS) - 3))


def mutante_liesse_rest(text: str, grenze: int, *, ende: bool = False) -> bool:
    """Gegenprobe: Ob „erst kürzen, dann schwärzen“ an dieser Grenze einen Rest ließe. `text` ist
    genau der Text, den die Stelle schneidet. Nur `_rest(text[:grenze])` wäre bei dichten Werten
    immer wahr und bemerkte nicht, dass eine Grenze auf die Periode rückt (Kalt-Review t2-2)."""
    stueck = (text[-grenze:] if grenze else "") if ende else text[:grenze]
    return _rest(geheimnisse.schwaerzen(stueck))
