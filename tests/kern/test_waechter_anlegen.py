"""Wächter zu A4t-0: `dienst.py` legt Läufe nur über die eine Hilfe `_lauf_anlegen` an.

Gezählt werden die DIREKTEN Speicheraufrufe, also die Zeichenkette `self.s.lauf_anlegen(` im
Quelltext von `dienst.py`. Nicht gezählt wird `lauf_anlegen(` allein: sie trifft auch die Hilfe
und ihre Aufrufer. Eine weitere Anlegestelle würde die Prüfung der Hilfe (A4t) umgehen.
"""

from pathlib import Path

_DIENST = Path(__file__).resolve().parents[2] / "src" / "schwabencode_kern" / "dienst.py"
_DIREKT = "self.s.lauf_anlegen("
_HILFE = "def _lauf_anlegen(self, lauf: Lauf) -> Lauf:"


def test_nur_die_hilfe_ruft_den_speicher_zum_anlegen() -> None:
    text = _DIENST.read_text(encoding="utf-8")
    assert text.count(_DIREKT) == 1


def test_der_direkte_aufruf_steht_in_der_hilfe() -> None:
    text = _DIENST.read_text(encoding="utf-8")
    kopf = text.index(_HILFE)
    ab_hilfe = text[kopf:]
    # Der direkte Aufruf liegt vor der nächsten Methode, also im Rumpf der Hilfe.
    assert ab_hilfe.index(_DIREKT) < ab_hilfe.index("\n    def ", len(_HILFE))
