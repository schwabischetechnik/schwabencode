# SPDX-License-Identifier: EUPL-1.2
"""Adressen der Einrichtung und der Instanzseiten Projekte und Modellprofile (09 §4)."""

from django.urls import path

from schwabencode_web.projekte import ansichten, verbindungsseiten

E = "p/<str:kurz>/einrichtung/"

urlpatterns = [
    path(E, ansichten.einrichtung, name="einrichtung"),
    path(f"{E}stammdaten/", ansichten.stammdaten, name="einrichtung_stammdaten"),
    path(f"{E}arbeitsort/", ansichten.arbeitsort, name="einrichtung_arbeitsort"),
    path(f"{E}umgebung/<str:art>/", ansichten.umgebung, name="einrichtung_umgebung"),
    path(f"{E}rollen/", ansichten.rolle_vergeben, name="einrichtung_rolle_vergeben"),
    path(
        f"{E}rollen/<int:nutzer_id>/entziehen/",
        ansichten.rolle_entziehen,
        name="einrichtung_rolle_entziehen",
    ),
    path(f"{E}modelle/<str:name>/", ansichten.projektprofil, name="einrichtung_profil"),
    path(
        f"{E}modelle/<str:name>/entfernen/",
        ansichten.projektprofil_entfernen,
        name="einrichtung_profil_entfernen",
    ),
    path("instanz/projekte/", ansichten.instanz_projekte, name="instanz_projekte"),
    path("instanz/modelle/", ansichten.instanz_modelle, name="instanz_modelle"),
    path("instanz/modelle/<str:name>/", ansichten.instanz_modell, name="instanz_modell"),
    path("instanz/verbindungen/", verbindungsseiten.liste, name="instanz_verbindungen"),
    path(f"{E}verbindungen/", ansichten.verbindungen, name="einrichtung_verbindungen"),
    path(f"{E}einrichten/", ansichten.einrichten, name="einrichtung_einrichten"),
    path(f"{E}einrichten/stand/", ansichten.einrichten_stand, name="einrichtung_stand"),
    path(
        "instanz/verbindungen/neu/<str:art>/",
        verbindungsseiten.neu,
        name="instanz_verbindung_neu",
    ),
    path("instanz/verbindungen/<int:pk>/", verbindungsseiten.verbindung, name="instanz_verbindung"),
    path(
        "instanz/verbindungen/<int:pk>/testen/",
        verbindungsseiten.testen,
        name="instanz_verbindung_testen",
    ),
    path(
        "instanz/verbindungen/<int:pk>/hostschluessel/",
        verbindungsseiten.hostschluessel,
        name="instanz_verbindung_hostschluessel",
    ),
    path(
        "instanz/verbindungen/<int:pk>/hostschluessel/uebernehmen/",
        verbindungsseiten.hostschluessel_uebernehmen,
        name="instanz_verbindung_hostschluessel_uebernehmen",
    ),
    path(
        "instanz/verbindungen/<int:pk>/sperre-aufheben/",
        verbindungsseiten.sperre_aufheben,
        name="instanz_verbindung_sperre_aufheben",
    ),
]
