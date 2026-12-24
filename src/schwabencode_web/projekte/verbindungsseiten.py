# SPDX-License-Identifier: EUPL-1.2
"""Seiten der Verbindungen (`/instanz/verbindungen/`, 09 §4, nur Instanz-Admin).

Recht prüft der Seitenrahmen (`instanz_seite`), gespeichert wird über `verbindungen.py`, das das
Recht noch einmal prüft. Nach Erfolg folgt eine Weiterleitung (POST-Redirect-GET); die
Ergebnisse von „Verbindung testen“ und „Hostschlüssel abrufen“ stehen in der Antwort selbst.
"""

from typing import Any

from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from schwabencode_kern.ssh import SshFehler
from schwabencode_web.projekte import verbindungen
from schwabencode_web.projekte.models import Verbindung, VerbindungArt
from schwabencode_web.seiten import instanz_seite

VORLAGE = "projekte/verbindung.html"


def _zeile(v: Verbindung) -> dict[str, Any]:
    ergebnis = v.zuletzt_geprueft_ergebnis
    return {
        "v": v,
        "gesperrt_bis": verbindungen.gesperrt_bis(v),
        "ergebnis": "" if not ergebnis else ("Fehler" if "Fehler" in ergebnis else "bestanden"),
    }


@require_GET
@instanz_seite
def liste(request: HttpRequest) -> HttpResponse:
    zeilen = [_zeile(v) for v in Verbindung.objects.order_by("name")]
    return render(
        request,
        "projekte/instanz_verbindungen.html",
        {"zeilen": zeilen, "arten": list(verbindungen.FELDER)},
    )


def _seite(
    request: HttpRequest,
    formular: verbindungen.VerbindungFormular,
    v: Verbindung | None,
    **extra: Any,
) -> HttpResponse:
    kontext = {
        "formular": formular,
        "art": formular.art,
        "verbindung": v,
        "testbar": formular.art in (VerbindungArt.FORGEJO, VerbindungArt.SSH),
        "gesperrt_bis": verbindungen.gesperrt_bis(v) if v is not None else None,
    }
    return render(request, VORLAGE, kontext | extra)


def _absenden(formular: verbindungen.VerbindungFormular, dienst: Any) -> Verbindung | None:
    if not formular.is_valid():
        return None
    try:
        ergebnis: Verbindung = dienst(formular.cleaned_data)
    except ValidationError as fehler:
        formular.add_error(None, fehler)
        return None
    return ergebnis


@require_http_methods(["GET", "POST"])
@instanz_seite
def neu(request: HttpRequest, art: str) -> HttpResponse:
    if art not in verbindungen.FELDER:
        raise Http404("Unbekannte Art")
    formular = verbindungen.VerbindungFormular(art, request.POST or None)
    if request.method == "POST":
        nutzer: Any = request.user
        v = _absenden(formular, lambda d: verbindungen.verbindung_anlegen(nutzer, art, d))
        if v is not None:
            return redirect("instanz_verbindung", v.pk)
    return _seite(request, formular, None)


@require_http_methods(["GET", "POST"])
@instanz_seite
def verbindung(request: HttpRequest, pk: int) -> HttpResponse:
    v = get_object_or_404(Verbindung, pk=pk)
    formular = verbindungen.VerbindungFormular(v.art, request.POST or None, verbindung=v)
    if request.method == "POST":
        nutzer: Any = request.user
        neu = _absenden(formular, lambda d: verbindungen.verbindung_aendern(nutzer, v, d))
        if neu is not None:
            return redirect("instanz_verbindung", v.pk)
    return _seite(request, formular, v)


@require_POST
@instanz_seite
def testen(request: HttpRequest, pk: int) -> HttpResponse:
    v = get_object_or_404(Verbindung, pk=pk)
    if v.art not in (VerbindungArt.FORGEJO, VerbindungArt.SSH):
        raise Http404("Für diese Art gibt es keinen Test")
    nutzer: Any = request.user
    zeilen = verbindungen.verbindung_testen(nutzer, v)
    v.refresh_from_db()
    formular = verbindungen.VerbindungFormular(v.art, verbindung=v)
    return _seite(request, formular, v, pruefung=zeilen)


@require_POST
@instanz_seite
def hostschluessel(request: HttpRequest, pk: int) -> HttpResponse:
    v = get_object_or_404(Verbindung, pk=pk, art=VerbindungArt.SSH)
    nutzer: Any = request.user
    fehler = ""
    try:
        gefunden = verbindungen.hostschluessel_abrufen(nutzer, v)
    except (SshFehler, ValueError) as e:
        gefunden, fehler = [], verbindungen.fehlertext(e)
    formular = verbindungen.VerbindungFormular(v.art, verbindung=v)
    return _seite(request, formular, v, hostschluessel=gefunden, hostschluessel_fehler=fehler)


@require_POST
@instanz_seite
def hostschluessel_uebernehmen(request: HttpRequest, pk: int) -> HttpResponse:
    v = get_object_or_404(Verbindung, pk=pk, art=VerbindungArt.SSH)
    nutzer: Any = request.user
    try:
        verbindungen.hostschluessel_uebernehmen(nutzer, v, request.POST.get("zeile", ""))
    except ValidationError as e:
        formular = verbindungen.VerbindungFormular(v.art, verbindung=v)
        return _seite(request, formular, v, hostschluessel_fehler=" ".join(e.messages))
    return redirect("instanz_verbindung", v.pk)


@require_POST
@instanz_seite
def sperre_aufheben(request: HttpRequest, pk: int) -> HttpResponse:
    v = get_object_or_404(Verbindung, pk=pk, art=VerbindungArt.FORGEJO)
    nutzer: Any = request.user
    verbindungen.sperre_aufheben(nutzer, v)
    return redirect("instanz_verbindung", v.pk)
