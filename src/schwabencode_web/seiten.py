# SPDX-License-Identifier: EUPL-1.2
"""Seitenrahmen (09 §4 Kopf): Jede Seite prüft Anmeldung, Sichtbarkeit und Recht.

- Nicht angemeldet: Weiterleitung zu `LOGIN_URL`. Inaktive Nutzer gelten als nicht angemeldet,
  weil Djangos Anmelde-Backend sie beim Laden der Sitzung verwirft.
- Projekt unbekannt oder unsichtbar: 404.
- Recht fehlt: 403 mit der nötigen Rolle (`rechte.KeinRecht`, Vorlage `403.html`).
- Lehnt Forgejo das Token des Nutzers ab: Abmeldung und neue Anmeldung (09 §1).

Seiten der Verwaltung (`verwaltung=True`) erreichen Instanz-Admins auch ohne Leserecht im Repo
(09 §2 letzter Absatz, A472); sie zeigen keine Inhalte aus dem Repo.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any, Concatenate

from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from schwabencode_kern.rollen import Aktion
from schwabencode_web import rechte, sichtbarkeit
from schwabencode_web.projekte.models import Projekt

ProjektAnsicht = Callable[Concatenate[HttpRequest, Projekt, ...], HttpResponse]
Ansicht = Callable[..., HttpResponse]


def ist_htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true"


def _anmelden(request: HttpRequest) -> HttpResponse:
    """Zur Anmeldung (A480). Nach einem Absenden führt `next` zur Startseite, nicht zurück auf
    die reine POST-Adresse; htmx bekommt `HX-Redirect`, damit die ganze Seite wechselt."""
    weiter = request.get_full_path() if request.method == "GET" else "/"
    antwort = redirect_to_login(weiter)
    if ist_htmx(request):
        umleitung = HttpResponse(status=200)
        umleitung["HX-Redirect"] = antwort["Location"]
        return umleitung
    return antwort


def _mit_anmeldung(ansicht: Ansicht) -> Ansicht:
    """Anmeldepflicht; lehnt Forgejo irgendwo in der Seite das Token ab: abmelden (09 §1)."""

    @wraps(ansicht)
    def innen(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not rechte.ist_aktiv(request.user):
            return _anmelden(request)
        if rechte.token_abgelaufen(request.user):
            logout(request)  # Token abgelaufen: neu anmelden, keine Erneuerung (09 §1)
            return _anmelden(request)
        try:
            return ansicht(request, *args, **kwargs)
        except sichtbarkeit.TokenUngueltig:
            logout(request)
            return _anmelden(request)

    return innen


def angemeldet(ansicht: Ansicht) -> Ansicht:
    return _mit_anmeldung(ansicht)


def instanz_seite(ansicht: Ansicht) -> Ansicht:
    """Verwaltung der Instanz: nur Instanz-Admins (09 §4)."""

    @wraps(ansicht)
    def innen(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        rechte.verlangen(request.user, None, Aktion.INSTANZ_VERWALTEN)
        return ansicht(request, *args, **kwargs)

    return _mit_anmeldung(innen)


def _sieht(nutzer: Any, projekt: Projekt, verwaltung: bool) -> bool:
    if verwaltung and nutzer.ist_instanz_admin:
        return True
    return sichtbarkeit.sichtbar(nutzer, projekt)


def projekt_seite(
    aktion: Aktion, *, verwaltung: bool = False
) -> Callable[[ProjektAnsicht], Ansicht]:
    """Seite unter `/p/<kurz>/`: die Ansicht bekommt das Projekt statt `kurz`."""

    def dekorator(ansicht: ProjektAnsicht) -> Ansicht:
        @wraps(ansicht)
        def innen(request: HttpRequest, kurz: str, *args: Any, **kwargs: Any) -> HttpResponse:
            nutzer = request.user
            projekt = Projekt.objects.filter(kurz=kurz).first()
            if projekt is None or not _sieht(nutzer, projekt, verwaltung):
                raise Http404("Projekt nicht gefunden")
            rechte.verlangen(nutzer, projekt, aktion)
            return ansicht(request, projekt, *args, **kwargs)

        return _mit_anmeldung(innen)

    return dekorator


def abschnitt_antwort(
    request: HttpRequest,
    vorlage: str,
    kontext: dict[str, Any],
    ziel: str,
    erfolg: bool,
    ganze_seite: Callable[[], HttpResponse],
) -> HttpResponse:
    """Antwort auf das Absenden eines Abschnitts.

    htmx bekommt den Abschnitt neu (mit Fehlern oder Bestätigung). Ohne JavaScript folgt nach
    Erfolg eine Weiterleitung (POST-Redirect-GET), bei Fehlern die ganze Seite mit den Fehlern.
    """
    if ist_htmx(request):
        # `oob`: Teile außerhalb des Ziels, die mit ersetzt werden (Kopf der Einrichtung).
        return render(request, vorlage, kontext | {"gespeichert": erfolg, "oob": True})
    if erfolg:
        return redirect(ziel)
    return ganze_seite()
