# SPDX-License-Identifier: EUPL-1.2
"""Kontextprozessor der Grundvorlage (09 §5): Anzeigename und Version für Kopf- und Fußzeile,
für angemeldete Nutzer dazu der Zähler der Eingangsliste."""

from typing import Any

from django.conf import settings
from django.http import HttpRequest

from schwabencode_kern import VERSION
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.rechte import ist_aktiv
from schwabencode_web.uebersicht.ansichten import eingang_zahl


def version() -> str:
    return VERSION


def instanz(request: HttpRequest) -> dict[str, Any]:
    werte: dict[str, Any] = {"sc_anzeigename": settings.SC_ANZEIGENAME, "sc_version": version()}
    # Ohne `request.user` (Vorlage außerhalb einer Anfrage) und ohne Anmeldung keine Abfrage.
    nutzer = getattr(request, "user", None)
    if isinstance(nutzer, Nutzer) and ist_aktiv(nutzer):
        werte["sc_eingang_zahl"] = eingang_zahl(nutzer)
    return werte
