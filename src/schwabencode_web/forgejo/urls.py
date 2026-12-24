# SPDX-License-Identifier: EUPL-1.2
"""Adressen der App `forgejo` (04 Z.136, W5c)."""

from django.urls import path

from schwabencode_web.forgejo import ansichten

urlpatterns = [
    path(
        "p/<str:kurz>/outbox/<int:zeile_id>/erneut-senden/",
        ansichten.erneut_senden,
        name="outbox_erneut_senden",
    ),
]
