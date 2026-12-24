# SPDX-License-Identifier: EUPL-1.2
"""02 Modellprofil: Die erste Migration legt die vier Instanz-Profile mit leerer Verbindung an."""

from django.apps.registry import Apps
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

PROFILE = ("klein", "pruefer", "schreiber", "chat")


def anlegen(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    modellprofil = apps.get_model("projekte", "Modellprofil")
    for name in PROFILE:
        modellprofil.objects.get_or_create(name=name, projekt=None)


def entfernen(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    modellprofil = apps.get_model("projekte", "Modellprofil")
    modellprofil.objects.filter(projekt=None, verbindung=None, name__in=PROFILE).delete()


class Migration(migrations.Migration):
    dependencies = [("projekte", "0001_initial")]

    operations = [migrations.RunPython(anlegen, entfernen)]
