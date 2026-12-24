"""Zeilen einer Tabelle der Spezifikation als Testfälle (Bauauftrag §4 Punkt 3).

Ein Test, dessen Fälle die Zeilen einer Tabelle sind, liest die Tabelle zur Laufzeit aus
`docs/spec/` und bekommt je Zeile einen Fall mit der Kennung `z<Nr, zweistellig>-<Kurzname>`.
Das Belegwerkzeug (`werkzeuge/belege.py`) verlangt genau diese Kennung für jede Zeile. Wächst die
Tabelle, kommt ein Fall dazu, der ohne Erwartung rot ist, statt unbemerkt ungeprüft zu bleiben.

    ZEILEN = zeilen("03-zustandsmaschine.md", "## 10. Unveränderliche Regeln")

    @pytest.mark.parametrize("zeile", ZEILEN)
    def test_regel(zeile: Zeile) -> None:
        ...  # zeile.nr, zeile.zellen, zeile.name

Hat eine Zeile mehrere Fälle (Kreuzprodukt mit Rollen und dergleichen), muss die Kennung trotzdem
mit `z<Nr>` beginnen: `zeile_id(zeile, "leser")` ergibt `z03-name-leser`.
"""

import importlib.util
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

import pytest

WURZEL = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("belege", WURZEL / "werkzeuge" / "belege.py")
assert _spec is not None and _spec.loader is not None
_belege = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_belege)


class Zeile(NamedTuple):
    nr: int  # 1-basiert, in der Reihenfolge der Tabelle
    zellen: tuple[str, ...]  # Zellen wie in der Datei, nur zugeschnitten
    name: str  # erste Zelle ohne Rückstriche und Sternchen

    def __str__(self) -> str:
        return zeile_id(self)


def _kurz(name: str) -> str:
    ascii_ = re.sub(r"[^A-Za-z0-9]+", "-", name.replace("ä", "ae").replace("ö", "oe"))
    ascii_ = ascii_.replace("ü", "ue").replace("ß", "ss").replace("Ä", "Ae").replace("Ö", "Oe")
    ascii_ = re.sub(r"[^A-Za-z0-9]+", "-", ascii_.replace("Ü", "Ue")).strip("-")
    return ascii_[:30].strip("-") or "zeile"


def zeile_id(zeile: Zeile, *zusatz: str) -> str:
    """Kennung `z03-kurzname[-zusatz…]`: beginnt immer mit der Zeilennummer."""
    teile = [f"z{zeile.nr:02d}", _kurz(zeile.name), *(_kurz(z) for z in zusatz)]
    return "-".join(teile)


def zeilen(datei: str, ueberschrift: str, nr: int = 1) -> list[Zeile]:
    """Datenzeilen der `nr`-ten Tabelle unter der Überschrift in `docs/spec/<datei>`."""
    text = (WURZEL / "docs" / "spec" / datei).read_text(encoding="utf-8")
    ergebnis = []
    for i, zellen in enumerate(_belege.tabellenzellen(text, ueberschrift, nr), 1):
        name = zellen[0].replace("`", "").strip("*")
        ergebnis.append(Zeile(i, tuple(zellen), name))
    return ergebnis


def faelle(datei: str, ueberschrift: str, nr: int = 1) -> list[object]:
    """`pytest.param`-Liste mit einem Fall je Zeile, Kennung `z<Nr>-<Kurzname>`."""
    return [pytest.param(z, id=zeile_id(z)) for z in zeilen(datei, ueberschrift, nr)]


def ohne_rueckstriche(zelle: str) -> str:
    return zelle.replace("`", "")


def zuordnen(
    datei: str,
    ueberschrift: str,
    eintraege: Sequence[tuple[str, Sequence[object]]],
    zeile_von: Callable[[str, Sequence[object]], int | str],
    nr: int = 1,
) -> list[object]:
    """Ordnet vorhandene Fälle `(Name, Argumente)` den Zeilen der Tabelle zu.

    `zeile_von(name, argumente)` liefert die 1-basierte Zeilennummer oder den Zeilennamen. Beim
    Sammeln
    scheitert es laut, wenn ein Fall keiner Zeile gehört oder eine Zeile keinen Fall hat; die
    Kennung der Fälle beginnt mit `z<Nr>`.
    """
    tabelle = zeilen(datei, ueberschrift, nr)
    je_name = {z.name: z for z in tabelle}
    ergebnis: list[object] = []
    benutzt: set[int] = set()
    for name, argumente in eintraege:
        ziel = zeile_von(name, argumente)
        z = tabelle[ziel - 1] if isinstance(ziel, int) else je_name[ziel]
        benutzt.add(z.nr)
        ergebnis.append(pytest.param(*argumente, id=zeile_id(z, name)))
    ohne = [z.name for z in tabelle if z.nr not in benutzt]
    assert not ohne, f"Zeilen der Tabelle {ueberschrift} ohne Fall: {ohne}"
    return ergebnis
