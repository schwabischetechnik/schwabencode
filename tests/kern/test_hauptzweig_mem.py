"""Bindung der Vertragsreihe `HauptzweigVertrag` an den Leser im Arbeitsspeicher (A576)."""

from collections.abc import Mapping

import pytest

from schwabencode_kern.dienst import Hauptzweigleser
from tests.hilfen.speicher import MemHauptzweig
from tests.kern.vertrag_hauptzweig import HauptzweigVertrag, LeserFuer


class TestHauptzweigMem(HauptzweigVertrag):
    @pytest.fixture
    def leser_fuer(self) -> LeserFuer:
        def fuer(dateien: Mapping[str, str]) -> Hauptzweigleser:
            return MemHauptzweig(dateien)

        return fuer
