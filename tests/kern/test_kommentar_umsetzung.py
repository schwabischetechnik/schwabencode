# SPDX-License-Identifier: EUPL-1.2
"""B1 K3 (Kernplan A4o-5): der Umsetzungskommentar weist Dateien außerhalb des Planschritts aus
(05 §10 `umsetzung`, Regel 12: „erlaubt, werden aber im Kommentar ausgewiesen“; A235–A237).

Reine Funktion `kommentar.lesbar`; kein Ablehnen, keine Programmregel. Der Aufruf für `umsetzung`
mit den Dateien des Planschritts ist später (L:6, B5)."""

from typing import Any

from schwabencode_kern import kommentar
from schwabencode_kern.kommentar import AUSSERHALB
from schwabencode_kern.schema import PROGRAMMREGELN, validieren
from tests.hilfen.ausgabe import _aufgeloest, voll


def _gueltig(ausgabe: dict[str, Any]) -> dict[str, Any]:
    assert validieren(_aufgeloest("umsetzung"), ausgabe) == []
    return ausgabe


def _basis() -> dict[str, Any]:
    """Der Schein `umsetzung/antwort.json` mit `geaenderte_dateien` = `a.py`, `b.py`."""
    return _gueltig(voll("umsetzung", geaenderte_dateien=["a.py", "b.py"]))


def _vermerk(text: str) -> str | None:
    """Der Absatz mit dem Vermerk, `None` ohne ihn."""
    return next((a for a in text.split("\n\n") if a.startswith(AUSSERHALB)), None)


def test_schein_ist_schemagueltig() -> None:
    assert _gueltig(voll("umsetzung"))["geaenderte_dateien"] == ["src/beispiel.py"]


def test_r_datei_ausserhalb_wird_ausgewiesen() -> None:
    text = kommentar.lesbar("umsetzung", _basis(), planschritt_dateien=["a.py"])
    absatz = _vermerk(text)
    assert absatz is not None, text
    assert "`b.py`" in absatz and "a.py" not in absatz
    # Die Zusammenfassung bleibt der erste Absatz, der Vermerk folgt ihr.
    assert text.split("\n\n")[0] == voll("umsetzung")["zusammenfassung"]


def test_r_unterlauf_kennung_und_reihenfolge_der_ausgabe() -> None:
    """Die Läufe heißen `umsetzung:<nr>` (Unterläufe, A235); die Reihenfolge ist die der Ausgabe."""
    ausgabe = _gueltig(voll("umsetzung", geaenderte_dateien=["z.py", "a.py", "m.py", "z.py"]))
    absatz = _vermerk(kommentar.lesbar("umsetzung:n2", ausgabe, planschritt_dateien=["a.py"]))
    assert absatz == f"{AUSSERHALB}: `z.py`, `m.py`"


def test_g1_alle_dateien_im_planschritt_kein_vermerk() -> None:
    text = kommentar.lesbar("umsetzung", _basis(), planschritt_dateien=["b.py", "a.py", "c.py"])
    assert AUSSERHALB not in text


def test_g2_ohne_planschritt_kein_vermerk() -> None:
    assert AUSSERHALB not in kommentar.lesbar("umsetzung", _basis())
    assert AUSSERHALB not in kommentar.lesbar("umsetzung", _basis(), planschritt_dateien=None)


def test_g3_andere_kennung_kein_vermerk() -> None:
    text = kommentar.lesbar("audit", _basis(), planschritt_dateien=["a.py"])
    assert AUSSERHALB not in text


def test_vergleich_ist_exakt() -> None:
    """A237: keine Normalisierung, `./a.py` ist nicht `a.py`."""
    absatz = _vermerk(kommentar.lesbar("umsetzung", _basis(), planschritt_dateien=["./a.py"]))
    assert absatz == f"{AUSSERHALB}: `a.py`, `b.py`"


def test_keine_programmregel_fuer_umsetzung() -> None:
    """Regel 12 lehnt nicht ab: für `umsetzung` bindet keine Programmregel."""
    assert "umsetzung" not in PROGRAMMREGELN
