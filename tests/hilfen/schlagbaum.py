"""Fixtures für den Schlagbaum in `geheimnisse.py` (01 §8, E30, Bau W1).

- `web_prozess`: Der Test läuft so, als hätte der web-Einstieg den Schlagbaum gesetzt. Danach stellt
  `monkeypatch` den alten Wert wieder her. In `src` gibt es keine Rücknahme.
- `verbotene_versuche`: Der Spion sitzt AM Schlagbaum. Im Namensraum von `geheimnisse.py` ersetzt
  eine zählende Unterklasse `EntschluesselnInWeb`. `entschluesseln` sucht den Namen beim `raise`
  erst zur Laufzeit, deshalb zählt jeder verbotene Versuch, auch wenn ein Aufrufer die Ausnahme
  verschluckt. Weil es eine Unterklasse ist, greift `except EntschluesselnInWeb` an anderer Stelle
  weiter. Ein zweiter Zähler an `_klartext` hält fest, aus welcher Funktion jeder Aufruf kommt.
"""

import sys
from dataclasses import dataclass, field
from typing import Any

import pytest

from schwabencode_web.projekte import geheimnisse


@dataclass
class Spion:
    versuche: int = 0
    klartext: list[str] = field(default_factory=list)


@pytest.fixture
def web_prozess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geheimnisse, "_WEB_PROZESS", True)


@pytest.fixture
def verbotene_versuche(monkeypatch: pytest.MonkeyPatch) -> Spion:
    spion = Spion()

    class Zaehler(geheimnisse.EntschluesselnInWeb):
        def __init__(self, *args: Any) -> None:
            spion.versuche += 1
            super().__init__(*args)

    echt = geheimnisse._klartext

    def klartext(geheim: bytes | memoryview) -> dict[str, Any]:
        spion.klartext.append(sys._getframe(1).f_code.co_name)
        return echt(geheim)

    monkeypatch.setattr(geheimnisse, "EntschluesselnInWeb", Zaehler)
    monkeypatch.setattr(geheimnisse, "_klartext", klartext)
    return spion
