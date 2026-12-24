# SPDX-License-Identifier: EUPL-1.2
"""Die App verbindet beim Start das Signal, das jeden neuen KI-Lauf einreiht (06 §1, A522)."""

from django.apps import AppConfig
from django.db.models.signals import post_save


class LaeufeConfig(AppConfig):
    name = "schwabencode_web.laeufe"
    label = "laeufe"

    def ready(self) -> None:
        from schwabencode_web.laeufe import tasks

        post_save.connect(
            tasks.bei_neuem_lauf, sender="aufgaben.Schrittlauf", dispatch_uid="laeufe-ki-platz"
        )
