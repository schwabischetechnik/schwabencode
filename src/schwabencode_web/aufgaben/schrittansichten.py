# SPDX-License-Identifier: EUPL-1.2
"""Handformular eines Schritts (09 §4 „Handformular“, E10), Baustein W5b-1.

`/p/<kurz>/a/<id>/schritt/<kennung>/hand/`: oben das Eingabepaket, darunter das Formular aus dem
Ausgabeschema (`schrittformulare`). Eingereicht wird nur über `dienst_fuer(projekt)` und
`Dienst.handergebnis`, nie über das Modell; der Dienst prüft Recht, Version, Schema und
Programmregeln selbst noch einmal (09 §3). Seine Ablehnung (`Abgelehnt`) erscheint als Meldung am
Formular, die Eingaben bleiben stehen.

Statuscodes (A494): Fehler am Feld 200, Ablehnung des Dienstes und veraltete Version 409, Schritt
nicht aktuell 409 ohne Formular, unbekannte Kennung 404. Fehlendes Recht 403 und unsichtbares
Projekt 404 kommen aus `projekt_seite`.
"""

from typing import Any

from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from schwabencode_kern.dienst import Abgelehnt, Akteur
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import grundkennung
from schwabencode_web import rechte
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.ansichten import (
    Quelle,
    _aufgabe_oder_404,
    _quellen,
    aufgabe_marke,
    json_text,
    schritt_titel,
)
from schwabencode_web.aufgaben.models import Aufgabe, AufgabeZustand
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

KONFLIKT = gettext_lazy(
    "Die Aufgabe wurde inzwischen geändert. Bitte die Seite neu laden; "
    "deine Eingaben stehen unten noch und lassen sich vorher kopieren."
)


def _eingabepaket(a: Aufgabe, kennung: str) -> dict[str, Any]:
    """Das Eingabepaket des jüngsten Laufs dieses Schritts mit Eingabe (A493). Ohne solchen Lauf
    die Unterlagen aus der Datenbank: Aufgabentext und, wo vorhanden, Planentwurf und Plan. Das
    vollständige Paket stellt nur der Worker zusammen (05 §4, Arbeitsplatz)."""
    grund = grundkennung(kennung)
    for lauf in a.laeufe.order_by("-nummer"):
        if grundkennung(lauf.schritt) != grund:
            continue
        quellen = _quellen(lauf.eingabe)
        if quellen:
            return {"lauf": lauf, "quellen": quellen}
    text = "\n\n".join(t for t in (a.titel, a.beschreibung) if t)
    quellen = [Quelle(_("Aufgabe"), text, gekuerzt=False)]
    if a.plan_entwurf is not None:
        quellen.append(Quelle(_("Planentwurf"), json_text(a.plan_entwurf), gekuerzt=False))
    if a.plan is not None:
        quellen.append(Quelle(_("Plan"), json_text(a.plan), gekuerzt=False))
    return {"lauf": None, "quellen": quellen}


def _seite(
    request: HttpRequest,
    projekt: Projekt,
    a: Aufgabe,
    kennung: str,
    kontext: dict[str, Any],
    status: int = 200,
) -> HttpResponse:
    grund = grundkennung(kennung)
    basis = {
        "projekt": projekt,
        "aufgabe": a,
        "marke": aufgabe_marke(a),
        "kennung": kennung,
        "titel": _("%(schritt)s von Hand") % {"schritt": schritt_titel(grund)},
        "hinweis": _(sf.HINWEIS.get(grund, "")),
        "aufgabe_url": reverse("aufgabe", args=[projekt.kurz, a.pk]),
    }
    return render(request, "aufgaben/schritt_hand.html", basis | kontext, status=status)


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.HANDERGEBNIS)
def schritt_hand(
    request: HttpRequest, projekt: Projekt, aufgabe_id: int, kennung: str
) -> HttpResponse:
    if not sf.ist_handkennung(kennung):
        raise Http404("Kein Handformular für diesen Schritt")
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    if a.zustand != AufgabeZustand.AKTIV or a.schritt != grundkennung(kennung):
        meldung = _("Dieser Schritt ist gerade nicht dran. Die Aufgabe steht bei „%(s)s“.") % {
            "s": schritt_titel(a.schritt)
        }
        return _seite(request, projekt, a, kennung, {"nicht_dran": meldung}, status=409)

    schema = sf.formschema_fuer(kennung)
    daten: Any = QueryDict()
    fehler: dict[str, list[str]] = {}
    meldung = ""
    status = 200
    version = str(a.version)
    if request.method == "POST":
        daten = request.POST
        version = str(request.POST.get("erwartete_version", ""))
        befehl = str(request.POST.get("liste", ""))
        if befehl:
            daten = _als_querydict(sf.liste_aendern(request.POST, befehl, list(request.POST)))
        else:
            wert, fehler = sf.lesen(schema, request.POST)
            if not fehler:
                try:
                    erwartet = int(version)
                except ValueError:
                    erwartet = -1
                nutzer = request.user
                akteur = Akteur(
                    rechte.rolle_von(nutzer, projekt),
                    ist_instanz_admin=bool(getattr(nutzer, "ist_instanz_admin", False)),
                )
                name = str(getattr(nutzer, "username", ""))
                try:
                    if kennung == handumsetzung.KENNUNG:
                        # A293: erst gegen den Aufgabenzweig prüfen, dann mit Beleg einreichen.
                        handumsetzung.einreichen(projekt, a.pk, wert, akteur, name, erwartet)
                    else:
                        dienst_fuer(projekt).handergebnis(
                            akteur,
                            a.pk,
                            sf.ergaenzen(kennung, wert),
                            name,
                            kennung,
                            erwartete_version=erwartet,
                        )
                except handumsetzung.Konflikt:
                    meldung, status = str(KONFLIKT), 409
                except handumsetzung.Ablehnung as e:
                    status = 409
                    if e.am_feld:  # Maske 12: der Grund am Feld „Commit“ (A740)
                        fehler = {"/commit": [e.text]}
                    else:
                        meldung = e.text
                except Abgelehnt as e:
                    a.refresh_from_db()
                    meldung = str(KONFLIKT) if a.version != erwartet else str(e)
                    status = 409
                else:
                    return redirect("aufgabe", projekt.kurz, a.pk)

    kontext = {
        "formular": sf.baum(schema, daten, fehler),
        "fehlerzahl": sum(len(f) for f in fehler.values()),
        "meldung": meldung,
        "erwartete_version": version,
        "paket": _eingabepaket(a, kennung),
    }
    return _seite(request, projekt, a, kennung, kontext, status=status)


def _als_querydict(daten: dict[str, list[str]]) -> QueryDict:
    q = QueryDict(mutable=True)
    for name, werte in daten.items():
        q.setlist(name, werte)
    return q
