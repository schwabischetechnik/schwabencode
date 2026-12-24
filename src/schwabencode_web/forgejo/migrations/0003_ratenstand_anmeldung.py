# SPDX-License-Identifier: EUPL-1.2
"""02 Ratenstand: die eine Zeile ohne Verbindung für die Anmeldung (04 §1).

Der Eimer startet voll. Die fünf Marken entsprechen der Vorgabe `stoss` einer Forgejo-Verbindung
(02 §2, A409).
"""

from decimal import Decimal

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.utils import timezone

STOSS = Decimal("5")


def anlegen(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    ratenstand = apps.get_model("forgejo", "Ratenstand")
    ratenstand.objects.get_or_create(
        verbindung=None, defaults={"marken": STOSS, "zuletzt_am": timezone.now()}
    )


def entfernen(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    apps.get_model("forgejo", "Ratenstand").objects.filter(verbindung=None).delete()


class Migration(migrations.Migration):
    dependencies = [("forgejo", "0002_initial")]

    operations = [migrations.RunPython(anlegen, entfernen)]
