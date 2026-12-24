# SPDX-License-Identifier: EUPL-1.2
"""02 Abgleichstand: Ereignisse an den Kern, die noch nicht zugestellt sind (A451)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("forgejo", "0003_ratenstand_anmeldung")]

    operations = [
        migrations.AddField(
            model_name="abgleichstand",
            name="offene_ereignisse",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
