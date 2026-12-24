# SPDX-License-Identifier: EUPL-1.2
"""Bindung der Speicher-Vertragsreihe (`tests/kern/speicher_vertrag.py`) an `DjangoSpeicher`
gegen PostgreSQL. Dieselbe Reihe läuft am Speicher-Ersatz der Kerntests."""

import pytest
from django.utils import timezone

from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from tests.hilfen import web_fabrik as fabrik
from tests.kern.speicher_vertrag import SpeicherVertrag, Vertragsumgebung

pytestmark = pytest.mark.db


class TestSpeicherVertragDjango(SpeicherVertrag):
    @pytest.fixture
    def umgebung(self, db: None) -> Vertragsumgebung:
        projekt = fabrik.projekt(eingerichtet_am=timezone.now())
        nutzer = fabrik.nutzer("anna")
        fabrik.nutzer("berta")  # ein zweiter Nutzer, damit die Zuordnung über den Namen zählt

        def einrichten(wert: bool) -> None:
            projekt.eingerichtet_am = timezone.now() if wert else None
            projekt.save(update_fields=["eingerichtet_am"])

        return Vertragsumgebung(
            speicher=DjangoSpeicher(projekt),
            nutzer=nutzer.username,
            kurz=projekt.kurz,
            einrichten=einrichten,
        )
