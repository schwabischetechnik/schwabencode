# SPDX-License-Identifier: EUPL-1.2
"""`manage.py anmeldesperre_aufheben` (04 §7): Während die Anmeldung gesperrt ist, kann sich niemand
anmelden, also auch kein Instanz-Admin die Sperre auf einer Seite aufheben."""

from typing import Any

from django.core.management.base import BaseCommand

from schwabencode_web.forgejo.dienste import sperre_aufheben


class Command(BaseCommand):
    help = "Hebt die Sperre der Anmeldung über Forgejo auf (04 §7)."

    def handle(self, *args: Any, **optionen: Any) -> None:
        sperre_aufheben(None)
        self.stdout.write("Sperre der Anmeldung aufgehoben.")
