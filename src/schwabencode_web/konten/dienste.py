# SPDX-License-Identifier: EUPL-1.2
"""Dienstfunktionen der Nutzerverwaltung (09 §4 „Nutzer“): aktiv setzen, Instanz-Admin setzen.

Beide prüfen das Recht selbst (09 §3). Der letzte aktive Instanz-Admin kann weder deaktiviert
werden noch das Recht verlieren, denn ohne lokale Konten (09 §1) käme niemand mehr in die
Verwaltung (A478). Dieselbe Sperre gilt für `/verwaltung/` (`konten/admin.py`).
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from schwabencode_kern.rollen import Aktion
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.rechte import verlangen


def letzten_admin_schuetzen(ziel: Nutzer, *, aktiv: bool, admin: bool) -> None:
    """Wirft `ValidationError`, wenn danach kein aktiver Instanz-Admin mehr bliebe."""
    if aktiv and admin:
        return
    bisher = Nutzer.objects.select_for_update().filter(is_active=True, ist_instanz_admin=True)
    if not bisher.filter(pk=ziel.pk).exists():
        return
    if not bisher.exclude(pk=ziel.pk).exists():
        raise ValidationError(
            _("Der letzte aktive Instanz-Admin muss aktiv und Instanz-Admin bleiben.")
        )


def nutzer_aktiv_setzen(nutzer: Nutzer, ziel: Nutzer, aktiv: bool) -> Nutzer:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    with transaction.atomic():
        aktuell = Nutzer.objects.select_for_update().get(pk=ziel.pk)
        letzten_admin_schuetzen(aktuell, aktiv=aktiv, admin=aktuell.ist_instanz_admin)
        aktuell.is_active = aktiv
        aktuell.save(update_fields=["is_active", "geaendert_am"])
    return aktuell


def instanz_admin_setzen(nutzer: Nutzer, ziel: Nutzer, wert: bool) -> Nutzer:
    verlangen(nutzer, None, Aktion.INSTANZ_VERWALTEN)
    with transaction.atomic():
        aktuell = Nutzer.objects.select_for_update().get(pk=ziel.pk)
        letzten_admin_schuetzen(aktuell, aktiv=aktuell.is_active, admin=wert)
        aktuell.ist_instanz_admin = wert
        aktuell.save(update_fields=["ist_instanz_admin", "geaendert_am"])
    return aktuell
