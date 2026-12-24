# SPDX-License-Identifier: EUPL-1.2
"""URL-Wurzel. Die Seiten aus 09 §4 kommen mit ihren Bausteinen dazu."""

from django.urls import include, path

from schwabencode_web.verwaltung import verwaltung

urlpatterns = [
    path("verwaltung/", verwaltung.urls),
]

# B3 (W3a): Einrichtung, Instanzseiten, Mein Konto.
urlpatterns += [
    path("", include("schwabencode_web.projekte.urls")),
    path("", include("schwabencode_web.konten.urls")),
]

# B3 (W5a): lesende Seiten Start mit Eingangsliste, Tafel, Aufgabe, Lauf.
urlpatterns += [
    path("", include("schwabencode_web.uebersicht.urls")),
    path("", include("schwabencode_web.aufgaben.urls")),
]

# B3 (W5c): gescheiterte Outbox-Zeile erneut senden.
urlpatterns += [
    path("", include("schwabencode_web.forgejo.urls")),
]
