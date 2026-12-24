# SPDX-License-Identifier: EUPL-1.2
"""Neue Aufgabe und Aufgabe aus Issue (09 §4 „Neue Aufgabe“), Baustein W5b-2.

Beide Formulare legen die Aufgabe über `speicher.dienst_fuer(projekt)` an. „Aufgabe aus Issue“
liest Titel und Text des Issues über den Forgejo-Client des Projekts, zeigt sie zur Bestätigung
und liest sie beim Übernehmen erneut: Titel und Text kommen nie aus dem Formular (A622).
`anschluss.lesen` ist austauschbar, damit Tests ohne Forgejo auskommen.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from django import forms
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from schwabencode_kern import forgejo
from schwabencode_kern.dienst import Abgelehnt, ProjektLadefehler
from schwabencode_kern.rollen import Aktion
from schwabencode_web import rechte
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo import dienste as forgejo_dienste
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

logger = logging.getLogger(__name__)


def _issue_von_forgejo(projekt: Projekt, nr: int) -> Mapping[str, Any]:
    """`GET /repos/{o}/{r}/issues/{nr}` mit dem Client der Forgejo-Verbindung des Projekts."""
    client = forgejo_dienste.forgejo_fuer(projekt.forgejo, uhr=forgejo_dienste.SystemUhr())
    roh = client.issue_lesen(forgejo.Repo(projekt.repo_besitzer, projekt.repo_name), nr)
    return roh if isinstance(roh, Mapping) else {}


@dataclass
class Anschluss:
    lesen: Callable[[Projekt, int], Mapping[str, Any]] = _issue_von_forgejo


anschluss = Anschluss()


class IssueUnbrauchbar(Exception):
    """Das Issue lässt sich nicht übernehmen; der Text erscheint am Formular."""


def issue_lesen(projekt: Projekt, nr: int) -> tuple[str, str]:
    """Titel und Text eines offenen Issues. Ein Pull Request oder ein geschlossenes Issue wird
    abgewiesen (die Forgejo-API liefert unter `/issues/` auch Pull Requests)."""
    try:
        roh = anschluss.lesen(projekt, nr)
    except forgejo.ForgejoFehler as fehler:
        raise IssueUnbrauchbar(
            _("Das Issue ließ sich nicht lesen: %(fehler)s") % {"fehler": fehler}
        ) from fehler
    if roh.get("pull_request"):
        raise IssueUnbrauchbar(_("#%(nr)s ist ein Pull Request, kein Issue.") % {"nr": nr})
    if roh.get("state") == "closed":
        raise IssueUnbrauchbar(_("Das Issue #%(nr)s ist geschlossen.") % {"nr": nr})
    return str(roh.get("title") or ""), str(roh.get("body") or "")


class NeueAufgabeFormular(forms.Form):
    nachricht = forms.CharField(
        label=gettext_lazy("Erste Nachricht an den Chat"),
        strip=True,
        widget=forms.Textarea(attrs={"rows": 5}),
    )


class IssueFormular(forms.Form):
    nr = forms.IntegerField(label=gettext_lazy("Issue-Nummer"), min_value=1)


def _antwort(
    request: HttpRequest, vorlage: str, kontext: dict[str, Any], meldung: str = ""
) -> HttpResponse:
    status = 400 if request.method == "POST" else 200
    return render(request, vorlage, kontext | {"meldung": meldung}, status=status)


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def neu(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """`/p/<kurz>/neu/`: legt die Aufgabe an und schickt die erste Nachricht an den Chat, in
    einer Transaktion (A623); danach öffnet sich der Chat. Ohne Titel (A615)."""
    rechte.verlangen(request.user, projekt, Aktion.AUFGABE_ANLEGEN)
    form = NeueAufgabeFormular(data=request.POST if request.method == "POST" else None)
    meldung = ""
    if form.is_bound and form.is_valid():
        ak = akteur(request.user, projekt)
        nutzer = request.user.username
        dienst = dienst_fuer(projekt)
        try:
            with transaction.atomic():
                a = dienst.aufgabe_anlegen(ak, nutzer)
                dienst.chat_nachricht(
                    ak, a.id, form.cleaned_data["nachricht"], nutzer, erwartete_version=a.version
                )
        except Abgelehnt as fehler:
            meldung = str(fehler)
            if isinstance(fehler, ProjektLadefehler):
                # Die Störung, die der Dienst im äußeren atomic schrieb, ist mit ihm zurückgerollt;
                # sie entsteht hier nach dem Block (A433: keine zweite mit gleichem Text).
                try:
                    forgejo_dienste.ladefehler_melden(projekt, str(fehler))
                except Exception:
                    logger.exception("Ladefehler nicht gemeldet")
        else:
            return redirect("chat", projekt.kurz, a.id)
    return _antwort(
        request, "uebersicht/handlung_neu.html", {"projekt": projekt, "form": form}, meldung
    )


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def aus_issue(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """`/p/<kurz>/aus-issue/`: „lesen“ zeigt Titel und Text zur Bestätigung, „übernehmen“ legt
    die Aufgabe an. Repo-Text erscheint erst nach Sichtbarkeit und Recht (`projekt_seite`)."""
    rechte.verlangen(request.user, projekt, Aktion.AUFGABE_AUS_ISSUE)
    form = IssueFormular(data=request.POST if request.method == "POST" else None)
    kontext: dict[str, Any] = {"projekt": projekt, "form": form, "issue": None}
    if not (form.is_bound and form.is_valid()):
        return _antwort(request, "uebersicht/handlung_aus_issue.html", kontext)
    nr = form.cleaned_data["nr"]
    try:
        titel, text = issue_lesen(projekt, nr)
    except IssueUnbrauchbar as fehler:
        return _antwort(request, "uebersicht/handlung_aus_issue.html", kontext, str(fehler))
    if request.POST.get("aktion") != "uebernehmen":
        kontext["issue"] = {"nr": nr, "titel": titel, "text": text}
        return render(request, "uebersicht/handlung_aus_issue.html", kontext | {"meldung": ""})
    try:
        a = dienst_fuer(projekt).aufgabe_aus_issue(
            akteur(request.user, projekt), nr, request.user.username, titel, text
        )
    except Abgelehnt as fehler:
        return _antwort(request, "uebersicht/handlung_aus_issue.html", kontext, str(fehler))
    return redirect("aufgabe", projekt.kurz, a.id)
