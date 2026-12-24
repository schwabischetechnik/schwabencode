# SPDX-License-Identifier: EUPL-1.2
"""Adressen der Startseite mit Eingangsliste und der Tafel eines Projekts (09 §4, W5a)."""

from django.urls import path

from schwabencode_web.uebersicht import ansichten, betrieb, neue_aufgabe

urlpatterns = [
    path("", ansichten.start, name="start"),
    path("eingang/<int:benachrichtigung_id>/gelesen/", ansichten.gelesen, name="eingang_gelesen"),
    path("p/<str:kurz>/", ansichten.tafel, name="tafel"),
    path("instanz/betrieb/", betrieb.betrieb, name="instanz_betrieb"),  # B8, 09 §4
    path("gesund", betrieb.gesund, name="gesund"),  # B10, 01 §9, ohne Anmeldung
]

# Neue Aufgabe und Aufgabe aus Issue (09 §4 „Neue Aufgabe“), W5b-2.
urlpatterns += [
    path("p/<str:kurz>/neu/", neue_aufgabe.neu, name="neue_aufgabe"),
    path("p/<str:kurz>/aus-issue/", neue_aufgabe.aus_issue, name="aus_issue"),
]
