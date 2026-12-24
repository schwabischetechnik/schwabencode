# SPDX-License-Identifier: EUPL-1.2
"""Ausnahmen des Kerns, die jede Ansicht gleich beantwortet (A1580).

`SpiegelNichtBereit` ist ein vorübergehender Serverzustand, keine Ablehnung des Nutzers und kein
Fehler der Projektdatei. Eine Stelle fängt sie für alle Ansichten: Status 409 mit dem Text, kein
500. Geschwärzt und gekürzt (`dienst._kurz`) ist der Text nur aus `dienst._quellfehler`. In
`handumsetzung.projektdatei` sind es feste Texte ohne Repo-Inhalt, nur der geprüfte Hauptzweig
steht darin."""

import logging
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from schwabencode_kern.dienst import SpiegelNichtBereit

logger = logging.getLogger(__name__)


class SpiegelNichtBereitMiddleware:
    """Fängt nur `SpiegelNichtBereit` (`process_exception`), jede andere Ausnahme geht weiter."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if not isinstance(exception, SpiegelNichtBereit):
            return None
        logger.info("Spiegel nicht bereit bei %s %s", request.method, request.path)
        return render(request, "409.html", {"exception": str(exception)}, status=409)
