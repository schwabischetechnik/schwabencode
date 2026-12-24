"""Sperrklinke der Entschlüsselungsstellen (B4d, A1682): jede Stelle, die einen Schlüssel
entschlüsselt, steht in `entschluesselungsstellen.py`. Keine Zeile der Tabelle 01 §6, darum nicht
in `test_architektur.py`. Dass die Regel anschlägt, beweist `test_regeln_erkennen.py`.
"""

from pathlib import Path

from . import regeln

WURZEL = Path(__file__).resolve().parents[2]


def test_entschluesselungsstellen() -> None:
    assert regeln.entschluesselungsstellen(WURZEL) == []
