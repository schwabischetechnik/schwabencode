# SPDX-License-Identifier: EUPL-1.2
"""Seite „Betrieb“ der Instanz (09 §4, B8): Herzschlag des Workers, Länge der Warteschlangen,
offene und gescheiterte Outbox-Zeilen, Abgleichstand je Projekt. Nur lesen, nur Instanz-Admin."""

from datetime import datetime, timedelta

from django.db import DatabaseError
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_web.forgejo.models import Outbox, OutboxZustand
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import instanz_seite
from schwabencode_web.uebersicht.models import Herzschlag

HERZSCHLAG_ALT = timedelta(seconds=120)
"""01 §9: älter als 120 Sekunden, dann gilt der Worker als stehend (Takt 30 s)."""

WARTEND = ("todo", "doing")


def herzschlag_schreiben(jetzt: datetime) -> None:
    """Die eine Zeile `id = 1` (02 §5); der Worker schreibt sie alle 30 Sekunden."""
    Herzschlag.objects.update_or_create(pk=1, defaults={"zuletzt_am": jetzt})


def _herzschlag() -> datetime | None:
    return Herzschlag.objects.filter(pk=1).values_list("zuletzt_am", flat=True).first()


@require_GET
def gesund(request: HttpRequest) -> HttpResponse:
    """01 §9, ohne Anmeldung: 200, wenn die Datenbank antwortet und der Worker in den letzten
    120 Sekunden einen Herzschlag schrieb, sonst 503. Der Text nennt nur den Grund."""
    try:
        schlag = _herzschlag()
    except DatabaseError:
        return HttpResponse("Datenbank nicht erreichbar\n", status=503, content_type="text/plain")
    if schlag is None or timezone.now() - schlag > HERZSCHLAG_ALT:
        return HttpResponse("kein Herzschlag des Workers\n", status=503, content_type="text/plain")
    return HttpResponse("ok\n", content_type="text/plain")


@require_GET
@instanz_seite
def betrieb(request: HttpRequest) -> HttpResponse:
    jetzt = timezone.now()
    schlag = _herzschlag()
    schlangen = (
        ProcrastinateJob.objects.filter(status__in=WARTEND)
        .values("queue_name")
        .annotate(
            wartend=Count("id", filter=Q(status="todo")),
            laufend=Count("id", filter=Q(status="doing")),
        )
        .order_by("queue_name")
    )
    outbox = (
        Outbox.objects.filter(zustand__in=(OutboxZustand.OFFEN, OutboxZustand.GESCHEITERT))
        .values("projekt__kurz", "zustand")
        .annotate(zahl=Count("id"))
        .order_by("projekt__kurz", "zustand")
    )
    gescheitert = Outbox.objects.filter(zustand=OutboxZustand.GESCHEITERT).order_by("-pk")[:20]
    projekte = Projekt.objects.order_by("name").select_related("abgleichstand")
    return render(
        request,
        "uebersicht/betrieb.html",
        {
            "herzschlag": schlag,
            "worker_laeuft": schlag is not None and jetzt - schlag <= HERZSCHLAG_ALT,
            "schlangen": list(schlangen),
            "outbox": list(outbox),
            "gescheitert": gescheitert,
            "projekte": projekte,
        },
    )
