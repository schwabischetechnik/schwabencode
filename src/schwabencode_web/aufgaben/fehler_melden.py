# SPDX-License-Identifier: EUPL-1.2
"""„Fehler melden“ (09 §4 „Neue Aufgabe“, Maske 21-fehler-melden), Baustein W5d.

`/p/<kurz>/fehler/` legt über `Dienst.fehler_melden` eine Aufgabe der Fehlerkette an. Der Dienst
nimmt Titel und Beschreibung (A273). Die Felder „erwartet“, „beobachtet“, „Schritte zum
Nachstellen“, „Protokollauszug“ und „betroffene Umgebung“ gehen als Abschnitte in die Beschreibung.
Jedes Freitextfeld, der Titel eingeschlossen, wird vorher mit `geheimnisse.schwaerzen` geschwärzt
(A636, A751): Titel und Beschreibung gehen ins Issue nach Forgejo.
"""

from typing import Any

from django import forms
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from schwabencode_kern.dienst import Abgelehnt
from schwabencode_kern.pruefungen.geheimnisse import schwaerzen
from schwabencode_kern.rollen import Aktion
from schwabencode_web import rechte
from schwabencode_web.aufgaben.handlungsansichten import akteur
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

# `dev` benutzt nur das Programm (09 §3), gemeldet wird für Integration oder Live.
UMGEBUNGEN = (("int", gettext_lazy("Integration")), ("live", gettext_lazy("Live")))


def _textfeld(label: Any, zeilen: int = 3, pflicht: bool = True) -> forms.CharField:
    return forms.CharField(
        label=label,
        required=pflicht,
        strip=True,
        widget=forms.Textarea(attrs={"rows": zeilen}),
    )


class FehlerFormular(forms.Form):
    """Felder in der Reihenfolge aus 09 §4 und Maske 21."""

    titel = forms.CharField(label=gettext_lazy("Titel"), max_length=200, strip=True)
    erwartet = _textfeld(gettext_lazy("Erwartet"))
    beobachtet = _textfeld(gettext_lazy("Beobachtet"))
    schritte = _textfeld(gettext_lazy("Schritte zum Nachstellen"), zeilen=4)
    auszug = _textfeld(gettext_lazy("Protokollauszug (optional)"), zeilen=6, pflicht=False)
    umgebung = forms.ChoiceField(
        label=gettext_lazy("Betroffene Umgebung"), choices=UMGEBUNGEN, widget=forms.RadioSelect
    )

    def geschwaerzt(self, feld: str) -> str:
        """Ein Freitextfeld nach der einen Kernschwärzung (A636, A751): Was hier steht, wird
        gespeichert und geht ins Issue nach Forgejo."""
        return schwaerzen(self.cleaned_data[feld])

    def beschreibung(self) -> str:
        """Markdown für Aufgabe und Issue; jedes Freitextfeld geschwärzt (A751), der Auszug in
        einem Codeblock."""
        teile = [
            f"## {_('Erwartet')}\n\n{self.geschwaerzt('erwartet')}",
            f"## {_('Beobachtet')}\n\n{self.geschwaerzt('beobachtet')}",
            f"## {_('Schritte zum Nachstellen')}\n\n{self.geschwaerzt('schritte')}",
        ]
        d = self.cleaned_data
        if d["auszug"]:
            auszug = self.geschwaerzt("auszug").replace("```", "` ` `")
            teile.append(f"## {_('Protokollauszug')}\n\n```\n{auszug}\n```")
        umgebung = dict(UMGEBUNGEN)[d["umgebung"]]
        teile.append(f"## {_('Betroffene Umgebung')}\n\n{umgebung}")
        return "\n\n".join(teile) + "\n"


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def fehler_melden(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """`/p/<kurz>/fehler/`: Formular für E+ (A618); Erfolg öffnet die neue Aufgabe."""
    rechte.verlangen(request.user, projekt, Aktion.FEHLER_MELDEN)
    form = FehlerFormular(data=request.POST if request.method == "POST" else None)
    meldung = ""
    if form.is_bound and form.is_valid():
        try:
            a = dienst_fuer(projekt).fehler_melden(
                akteur(request.user, projekt),
                request.user.username,
                form.geschwaerzt("titel"),
                form.beschreibung(),
            )
        except Abgelehnt as fehler:
            meldung = str(fehler)
        else:
            return redirect("aufgabe", projekt.kurz, a.id)
    status = 400 if request.method == "POST" else 200
    kontext = {"projekt": projekt, "form": form, "meldung": meldung}
    return render(request, "aufgaben/fehler_melden.html", kontext, status=status)
