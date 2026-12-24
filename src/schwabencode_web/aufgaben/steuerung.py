# SPDX-License-Identifier: EUPL-1.2
"""Steuerung einer Aufgabe im Kopf ihrer Seite (09 §4 „Aufgabe“: pausieren, fortsetzen,
abbrechen; 03 §8 „fortsetzen in“ und die Rundengrenze).

Die Ansicht zeigt nur, was Zustand und Rolle erlauben, und ruft dann die Methode des Dienstes;
der Dienst prüft Recht, Zustand und Version noch einmal (09 §3). Seine Ablehnung kommt als Text
mit Status 409 zurück, wie beim Überspringen.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django import forms
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from schwabencode_kern.dienst import Dienst
from schwabencode_kern.kette import MAX_PRUEF_RUNDE
from schwabencode_kern.rollen import Aktion
from schwabencode_web import rechte
from schwabencode_web.aufgaben.handlungsformulare import Versioniert
from schwabencode_web.aufgaben.models import Aufgabe, AufgabeZustand, PauseGrund
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

# 03 §8: nach geschlossenem PR und nach Merge ohne Prüfung geht es nur mit „fortsetzen in“ weiter.
NUR_FORTSETZEN_IN = frozenset({PauseGrund.PR_GESCHLOSSEN, PauseGrund.MERGE_OHNE_PRUEFUNG})
RUNDENGRENZE_SCHRITTE = ("pruefungen", "befunde")

Aufruf = Callable[[Dienst, Any, int, str, str, int], object]


@dataclass(frozen=True)
class Wahl:
    text: Any
    aktion: Aktion
    grund_pflicht: bool
    aufruf: Aufruf


WAHLEN: dict[str, Wahl] = {
    "pausieren": Wahl(
        gettext_lazy("Pausieren"),
        Aktion.PAUSIEREN,
        False,
        lambda d, ak, aid, grund, n, v: d.pausieren(ak, aid, n, erwartete_version=v),
    ),
    "fortsetzen": Wahl(
        gettext_lazy("Fortsetzen"),
        Aktion.FORTSETZEN,
        False,
        lambda d, ak, aid, grund, n, v: d.fortsetzen(ak, aid, n, erwartete_version=v),
    ),
    "fortsetzen_in": Wahl(
        gettext_lazy("Fortsetzen in neuem Durchgang"),
        Aktion.FORTSETZEN_IN,
        True,
        lambda d, ak, aid, grund, n, v: d.fortsetzen_in(ak, aid, grund, n, erwartete_version=v),
    ),
    "abbrechen": Wahl(
        gettext_lazy("Aufgabe abbrechen"),
        Aktion.ABBRECHEN,
        True,
        lambda d, ak, aid, grund, n, v: d.abbrechen(ak, aid, grund, n, erwartete_version=v),
    ),
    "runde_ki": Wahl(
        gettext_lazy("Weitere Runde mit KI"),
        Aktion.RUNDENGRENZE_WEITER,
        False,
        lambda d, ak, aid, grund, n, v: d.rundengrenze_entscheiden(
            ak, aid, "ki", n, erwartete_version=v
        ),
    ),
    "runde_hand": Wahl(
        gettext_lazy("Weitere Runde von Hand"),
        Aktion.RUNDENGRENZE_WEITER,
        False,
        lambda d, ak, aid, grund, n, v: d.rundengrenze_entscheiden(
            ak, aid, "hand", n, erwartete_version=v
        ),
    ),
    "runde_abbrechen": Wahl(
        gettext_lazy("An der Rundengrenze abbrechen"),
        Aktion.RUNDENGRENZE_ABBRECHEN,
        False,
        lambda d, ak, aid, grund, n, v: d.rundengrenze_entscheiden(
            ak, aid, "abbrechen", n, erwartete_version=v
        ),
    ),
}


class SteuerFormular(Versioniert):
    grund = forms.CharField(required=False, strip=True)


def _passend(a: Aufgabe) -> list[str]:
    """Die Wahlen, die der Zustand der Aufgabe zulässt (der Dienst entscheidet endgültig)."""
    if a.zustand == AufgabeZustand.PAUSIERT:
        weiter = "fortsetzen_in" if a.pause_grund in NUR_FORTSETZEN_IN else "fortsetzen"
        return [weiter, "abbrechen"]
    if a.zustand != AufgabeZustand.AKTIV:
        return []
    wahlen = ["pausieren", "abbrechen"]
    if a.schritt in RUNDENGRENZE_SCHRITTE and a.pruef_runde >= MAX_PRUEF_RUNDE:
        wahlen = ["runde_ki", "runde_hand", "runde_abbrechen", *wahlen]
    return wahlen


def moeglich(nutzer: Any, projekt: Projekt, a: Aufgabe) -> list[dict[str, Any]]:
    """Die Knöpfe für den Kopf: je Wahl, die Zustand und Rolle erlauben, Text und Grundpflicht."""
    return [
        {"wahl": w, "text": WAHLEN[w].text, "grund_pflicht": WAHLEN[w].grund_pflicht}
        for w in _passend(a)
        if rechte.darf(nutzer, projekt, WAHLEN[w].aktion)
    ]


@require_POST
@projekt_seite(Aktion.ANSEHEN)
def steuern(request: HttpRequest, projekt: Projekt, aufgabe_id: int, wahl: str) -> HttpResponse:
    """`…/steuern/<wahl>/`: eine Wahl aus `WAHLEN`, mit Grund, wo er Pflicht ist."""
    # Hier und nicht oben: `ansichten` braucht `moeglich`, `handlungsansichten` braucht `ansichten`.
    from schwabencode_web.aufgaben.handlungsansichten import akteur, ausfuehren

    eintrag = WAHLEN.get(wahl)
    a: Aufgabe | None = Aufgabe.objects.filter(projekt=projekt, pk=aufgabe_id).first()
    if eintrag is None or a is None:
        raise Http404("Unbekannte Steuerung")
    rechte.verlangen(request.user, projekt, eintrag.aktion)
    form = SteuerFormular(data=request.POST)
    if not form.is_valid():
        return HttpResponse(_("Die Seite ist veraltet. Bitte neu laden."), status=400)
    d = form.cleaned_data
    if eintrag.grund_pflicht and not d["grund"]:
        return HttpResponse(_("Der Grund ist Pflicht."), status=400)
    meldung = ausfuehren(
        lambda: eintrag.aufruf(
            dienst_fuer(projekt),
            akteur(request.user, projekt),
            a.pk,
            d["grund"],
            request.user.username,
            d["erwartete_version"],
        )
    )
    if meldung:
        return HttpResponse(meldung, status=409)
    return redirect("aufgabe", projekt.kurz, a.pk)
