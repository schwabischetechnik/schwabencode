# SPDX-License-Identifier: EUPL-1.2
"""Admin-Oberfläche von Django unter `/verwaltung/` (02 §6).

Zugang nur für aktive Nutzer mit `ist_instanz_admin`. Alle Tabellen sind nur lesbar eingetragen.
Die einzige Ausnahme ist Nutzer mit den Feldern `is_active` und `ist_instanz_admin`
(`konten/admin.py`).
"""

from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest

from schwabencode_web import rechte


class Verwaltung(admin.AdminSite):
    site_url = None

    def has_permission(self, request: HttpRequest) -> bool:
        nutzer: Any = request.user
        if rechte.token_abgelaufen(nutzer):
            return False  # wie auf jeder Seite (09 §1): abgelaufen heißt abgemeldet
        return bool(nutzer.is_active and getattr(nutzer, "ist_instanz_admin", False))


if TYPE_CHECKING:
    # Zur Laufzeit ist ModelAdmin nicht generisch (django-stubs-ext gehört nicht zur Laufzeit).
    _Basis = admin.ModelAdmin[Model]
else:
    _Basis = admin.ModelAdmin


class NurLesen(_Basis):
    """Eintrag ohne Anlegen, Ändern und Löschen; die Ansicht zeigt alle Felder."""

    def has_add_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_view_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return self.admin_site.has_permission(request)

    def has_module_permission(self, request: HttpRequest) -> bool:
        return self.admin_site.has_permission(request)


verwaltung = Verwaltung(name="verwaltung")


def nur_lesen(*modelle: type[Model]) -> None:
    for modell in modelle:
        verwaltung.register(modell, NurLesen)
