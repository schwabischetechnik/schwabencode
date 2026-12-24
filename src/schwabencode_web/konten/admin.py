# SPDX-License-Identifier: EUPL-1.2
"""Konten in `/verwaltung/` (02 §6).

Nutzer mit zwei änderbaren Feldern, Kanaleinstellung nur lesbar.
"""

from typing import Any

from django import forms
from django.db import transaction
from django.db.models import Model
from django.http import HttpRequest

from schwabencode_web.konten.dienste import letzten_admin_schuetzen
from schwabencode_web.konten.models import Anmeldeversuch, Kanaleinstellung, Nutzer
from schwabencode_web.verwaltung import NurLesen, nur_lesen, verwaltung

NUTZER_AENDERBAR = ("is_active", "ist_instanz_admin")


class NutzerFormular(forms.ModelForm):  # zur Laufzeit nicht generisch
    """Auch hier bleibt der letzte aktive Instanz-Admin bestehen (A478)."""

    def clean(self) -> dict[str, Any]:
        daten = super().clean() or {}
        if self.instance.pk is not None:
            with transaction.atomic():
                letzten_admin_schuetzen(
                    self.instance,
                    aktiv=bool(daten.get("is_active")),
                    admin=bool(daten.get("ist_instanz_admin")),
                )
        return daten


class NutzerVerwaltung(NurLesen):
    form = NutzerFormular
    fields = ("username", "anzeigename", "email", "forgejo_id", *NUTZER_AENDERBAR, "last_login")
    readonly_fields = ("username", "anzeigename", "email", "forgejo_id", "last_login")
    list_display = ("username", "anzeigename", *NUTZER_AENDERBAR)

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return self.admin_site.has_permission(request)


verwaltung.register(Nutzer, NutzerVerwaltung)
nur_lesen(Kanaleinstellung)
nur_lesen(Anmeldeversuch)
