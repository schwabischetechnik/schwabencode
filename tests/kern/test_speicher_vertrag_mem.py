# SPDX-License-Identifier: EUPL-1.2
"""Bindung der Speicher-Vertragsreihe an den Speicher-Ersatz `MemSpeicher` der Kerntests."""

import pytest

from tests.hilfen.speicher import NUTZER, MemSpeicher
from tests.kern.speicher_vertrag import SpeicherVertrag, Vertragsumgebung


class TestSpeicherVertragMem(SpeicherVertrag):
    @pytest.fixture
    def umgebung(self) -> Vertragsumgebung:
        sp = MemSpeicher()

        def einrichten(wert: bool) -> None:
            sp.eingerichtet = wert

        return Vertragsumgebung(speicher=sp, nutzer=NUTZER, kurz="probe", einrichten=einrichten)
