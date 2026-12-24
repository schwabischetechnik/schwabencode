"""Vertragsreihe für alle Umsetzungen von `dienst.Hauptzweigleser` (A576, plan-b4c-p23 §1, §7).

Die Reihe steht in der Klasse `HauptzweigVertrag`; eine Bindung erbt sie und liefert die Fixture
`leser_fuer`: aus Pfad → Inhalt wird ein Leser, dessen Hauptzweig genau diese Dateien trägt.
Bindungen:
- `tests/kern/test_hauptzweig_mem.py`: `tests.hilfen.speicher.MemHauptzweig`.
- `tests/web/test_spiegel_hauptzweig.py`: `laeufe.spiegel.spiegel_hauptzweig` über einen echten
  Spiegel (`tests/hilfen/spiegel.py`).
"""

from collections.abc import Callable, Mapping

import pytest

from schwabencode_kern.befund import Pruefung, pruefung_ausfuehren
from schwabencode_kern.dienst import Hauptzweigleser

DATEIEN = {
    "README.md": "# Beispiel\nhallo\n",
    "src/a.py": "x = 1\n",
    "src/sub/b.py": "def begruessung():\n    return 'hallo'\n",
}

LeserFuer = Callable[[Mapping[str, str]], Hauptzweigleser]


class HauptzweigVertrag:
    @pytest.fixture
    def leser_fuer(self) -> LeserFuer:
        raise NotImplementedError

    def test_fester_pfad_und_inhalt(self, leser_fuer: LeserFuer) -> None:
        z = leser_fuer(DATEIEN)()
        assert z.finde("README.md") == ["README.md"]
        assert z.lies("src/sub/b.py") == DATEIEN["src/sub/b.py"]

    def test_glob_wie_path_glob(self, leser_fuer: LeserFuer) -> None:
        """A574: `*` überschreitet kein `/`, `**` steht für beliebig viele Ebenen."""
        z = leser_fuer(DATEIEN)()
        assert z.finde("src/*.py") == ["src/a.py"]
        assert z.finde("src/**/*.py") == ["src/a.py", "src/sub/b.py"]
        assert z.finde("src/") == []

    def test_unbekannter_pfad_ist_none_bzw_leer(self, leser_fuer: LeserFuer) -> None:
        z = leser_fuer(DATEIEN)()
        assert z.finde("fehlt.py") == []
        assert z.lies("fehlt.py") is None

    def test_pfad_mit_punktpunkt_ist_nicht_ausfuehrbar(self, leser_fuer: LeserFuer) -> None:
        z = leser_fuer(DATEIEN)()
        p = Pruefung("muster_vorhanden", "src/../README.md", "hallo", None)
        assert pruefung_ausfuehren(p, z).ergebnis == "nicht_ausfuehrbar"

    def test_pruefung_gegen_den_stand(self, leser_fuer: LeserFuer) -> None:
        z = leser_fuer(DATEIEN)()
        p = Pruefung("anzahl_treffer", "src/**/*.py", "hallo", 1)
        assert pruefung_ausfuehren(p, z).ergebnis == "trifft_zu"

    def test_jeder_aufruf_liest_neu(self, leser_fuer: LeserFuer) -> None:
        """Der Leser ist eine Fabrik: zwei Aufrufe sind zwei Lesungen, keine geteilte Liste."""
        leser = leser_fuer(DATEIEN)
        assert leser() is not leser()
