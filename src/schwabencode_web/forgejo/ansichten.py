# SPDX-License-Identifier: EUPL-1.2
"""Ansichten der App `forgejo`: „erneut senden“ (04 Z.136, 09 Z.55). Dünn: Recht und Wirkung
liegen in `handlungen.erneut_senden`."""

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from schwabencode_kern.rollen import Aktion
from schwabencode_web.forgejo import handlungen
from schwabencode_web.forgejo.dienste import SystemUhr
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite


@require_POST
@projekt_seite(Aktion.OUTBOX_ERNEUT_SENDEN)
def erneut_senden(request: HttpRequest, projekt: Projekt, zeile_id: int) -> HttpResponse:
    """`/p/<kurz>/outbox/<id>/erneut-senden/`. Nur Zeilen einer Aufgabe dieses Projekts; Zeilen
    eines Epics haben in B3 keine Seite (404)."""
    zeile = Outbox.objects.filter(pk=zeile_id, projekt=projekt, aufgabe__isnull=False).first()
    if zeile is None:
        raise Http404("Keine Zeile")
    try:
        handlungen.erneut_senden(request.user, zeile.pk, SystemUhr())
    except handlungen.Ueberholt:
        text = _(
            "Eine jüngere Zeile setzt diesen Stand schon; die alte wird nicht erneut gesendet."
        )
        return HttpResponse(text, status=409, content_type="text/plain; charset=utf-8")
    except handlungen.NichtGescheitert:
        text = _("Diese Zeile ist nicht gescheitert und wird nicht erneut gesendet.")
        return HttpResponse(text, status=409, content_type="text/plain; charset=utf-8")
    return redirect("aufgabe", projekt.kurz, zeile.aufgabe_id)
