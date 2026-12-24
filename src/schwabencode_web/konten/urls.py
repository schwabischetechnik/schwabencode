# SPDX-License-Identifier: EUPL-1.2
"""Adressen von Mein Konto und der Instanzseite Nutzer (09 §4)."""

from django.urls import path

from schwabencode_web.konten import ansichten

urlpatterns = [
    path("konto/", ansichten.konto, name="konto"),
    path("instanz/nutzer/", ansichten.instanz_nutzer, name="instanz_nutzer"),
    path("instanz/nutzer/<int:nutzer_id>/", ansichten.nutzer_setzen, name="instanz_nutzer_setzen"),
]

# W3b: Anmeldung über Forgejo (09 §1, 04 §1).
urlpatterns += [
    path("anmelden/", ansichten.anmelden, name="anmelden"),
    path("anmelden/rueckkehr/", ansichten.anmelden_rueckkehr, name="anmelden_rueckkehr"),
    path("abmelden/", ansichten.abmelden, name="abmelden"),
]
