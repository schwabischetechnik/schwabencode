# SPDX-License-Identifier: EUPL-1.2
"""Seite „Befunde“ einer Aufgabe (09 §4 „Befunde“, 03 §6, Maske 16-befunde), Baustein W5d.

Lesend für alle mit Leserecht: Tabelle aller Befunde mit Filter nach Runde, Quelle, Status und
Schwere. Schreibend für E+ bei offenen Fällen: je Fall „beheben“, „gewollt“ (Grund), „annehmen“
(Grund) über `Dienst.befund_entscheiden`. Repo-Text (Stelle, Folge, Beleg) erreicht die Vorlage
nur über `projekt_seite`, also nach Anmeldung, Sichtbarkeit und Recht.
"""

from typing import Any

from django import forms
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from schwabencode_kern.befund import Wahl
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import grundkennung
from schwabencode_web import rechte
from schwabencode_web.aufgaben import handlungsformulare as hf
from schwabencode_web.aufgaben.ansichten import (
    _aufgabe_oder_404,
    aufgabe_marke,
    ist_offen,
    json_text,
    offene_befundfaelle,
)
from schwabencode_web.aufgaben.handlungsansichten import akteur, ausfuehren
from schwabencode_web.aufgaben.models import Aufgabe, Befund, BefundStatus, Schrittlauf, Schwere
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import projekt_seite

OFFEN = "offen"
STATUS_TEXT = {
    BefundStatus.VERMUTET: ("?", gettext_lazy("Vermutet")),
    BefundStatus.BELEGT: ("!", gettext_lazy("Belegt")),
    BefundStatus.WIDERLEGT: ("✕", gettext_lazy("Widerlegt")),
    BefundStatus.GEWOLLT: ("✓", gettext_lazy("Gewollt")),
    BefundStatus.UNENTSCHIEDEN: ("◷", gettext_lazy("Unentschieden")),
    BefundStatus.BEHOBEN: ("✓", gettext_lazy("Behoben")),
    BefundStatus.ANGENOMMEN: ("✓", gettext_lazy("Angenommen")),
}
WAHL_TEXT = (
    (Wahl.BEHEBEN.value, gettext_lazy("Beheben")),
    (Wahl.GEWOLLT.value, gettext_lazy("Gewollt (Grund)")),
    (Wahl.ANNEHMEN.value, gettext_lazy("Annehmen (Grund)")),
)


class FilterFormular(forms.Form):
    """GET-Filter der Tabelle. Ungültige Werte gelten als „alle“."""

    runde = forms.TypedChoiceField(label=gettext_lazy("Runde"), required=False, coerce=int)
    quelle = forms.ChoiceField(label=gettext_lazy("Quelle"), required=False)
    status = forms.ChoiceField(label=gettext_lazy("Status"), required=False)
    schwere = forms.ChoiceField(label=gettext_lazy("Schwere"), required=False)

    def __init__(self, daten: Any, runden: list[int], quellen: list[str]) -> None:
        super().__init__(daten)
        alle = [("", gettext_lazy("Alle"))]
        felder = self.fields
        felder["runde"].choices = alle + [(str(r), str(r)) for r in runden]  # type: ignore[attr-defined]
        felder["quelle"].choices = alle + [(q, q) for q in quellen]  # type: ignore[attr-defined]
        felder["status"].choices = (  # type: ignore[attr-defined]
            alle
            + [(OFFEN, gettext_lazy("Offene Fälle"))]
            + [(s.value, STATUS_TEXT[s][1]) for s in BefundStatus]
        )
        felder["schwere"].choices = alle + [(s.value, s.label) for s in Schwere]  # type: ignore[attr-defined]

    def werte(self) -> dict[str, Any]:
        """Die gültigen Filterwerte; ein ungültiges Feld fällt weg."""
        self.is_valid()
        return {k: v for k, v in getattr(self, "cleaned_data", {}).items() if v not in ("", None)}


class EntscheidungFormular(hf.Versioniert):
    """Auswahl je offenem Fall (03 §6). Die Pflicht des Grunds prüft der Dienst (A634)."""

    fingerabdruck = forms.CharField(widget=forms.HiddenInput)
    wahl = forms.ChoiceField(label=gettext_lazy("Auswahl"), choices=WAHL_TEXT)
    grund = forms.CharField(label=gettext_lazy("Grund"), required=False, strip=True)


def _gefiltert(befunde: list[Befund], werte: dict[str, Any]) -> list[Befund]:
    status = werte.get("status")
    return [
        f
        for f in befunde
        if ("runde" not in werte or f.runde == werte["runde"])
        and ("quelle" not in werte or grundkennung(f.quelle) == werte["quelle"])
        and ("schwere" not in werte or f.schwere == werte["schwere"])
        and (status is None or (ist_offen(f) if status == OFFEN else f.status == status))
    ]


def _linsen(a: Aufgabe) -> dict[tuple[int, str], str]:
    """Linsen je (Runde, Fingerabdruck) aus `ausgabe.befunde[*].linsen` des jüngsten `befunde`-Laufs
    jeder Runde (05 §10.12 Punkt 6, A635)."""
    ergebnis: dict[tuple[int, str], str] = {}
    for x in Schrittlauf.objects.filter(aufgabe=a, schritt="befunde").order_by("nummer"):
        ausgabe = x.ausgabe if isinstance(x.ausgabe, dict) else {}
        for d in ausgabe.get("befunde") or ():
            if not isinstance(d, dict):
                continue
            teile = [
                f"{ln.get('linse', '')}: {ln.get('urteil', '')}"
                for ln in d.get("linsen") or ()
                if isinstance(ln, dict)
            ]
            ergebnis[(x.runde, str(d.get("fingerabdruck", "")))] = ". ".join(teile)
    return ergebnis


def _zeilen(
    a: Aufgabe, befunde: list[Befund], offen: set[int], formulare: dict[int, Any]
) -> list[dict[str, Any]]:
    linsen = _linsen(a)
    return [
        {
            "f": f,
            "status": STATUS_TEXT.get(BefundStatus(f.status), ("", f.status)),
            "beleg": json_text(f.beleg) if f.beleg is not None else "",
            "linsen": linsen.get((f.runde, f.fingerabdruck), ""),
            "form": formulare.get(f.pk) if f.pk in offen else None,
        }
        for f in befunde
    ]


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def befunde(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    """`…/befunde/`: Tabelle mit Filter für L+, Auswahl je offenem Fall für E+ (09 §4)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    meldung = ""
    gebunden: EntscheidungFormular | None = None
    if request.method == "POST":
        rechte.verlangen(request.user, projekt, Aktion.BEFUND_ENTSCHEIDEN)
        gebunden = EntscheidungFormular(data=request.POST)
        if gebunden.is_valid():
            d = gebunden.cleaned_data
            meldung = ausfuehren(
                lambda: dienst_fuer(projekt).befund_entscheiden(
                    akteur(request.user, projekt),
                    a.pk,
                    d["fingerabdruck"],
                    Wahl(d["wahl"]),
                    d["grund"],
                    request.user.username,
                    erwartete_version=d["erwartete_version"],
                )
            )
            if not meldung:
                return redirect("befunde", projekt.kurz, a.pk)
    alle = list(a.befunde.select_related("entschieden_von").order_by("-runde", "pk"))
    darf = rechte.darf(request.user, projekt, Aktion.BEFUND_ENTSCHEIDEN)
    offen = {f.pk for f in offene_befundfaelle(projekt, a)} if darf else set()
    formulare: dict[int, Any] = {}
    for f in alle:
        if f.pk not in offen:
            continue
        # Eigene Kennungen je Befund: mehrere Formulare stehen auf derselben Seite.
        kennung = f"befund-{f.pk}-%s"
        if gebunden is not None and gebunden.data.get("fingerabdruck") == f.fingerabdruck:
            formulare[f.pk] = EntscheidungFormular(data=request.POST, auto_id=kennung)
            formulare[f.pk].is_valid()
        else:
            formulare[f.pk] = EntscheidungFormular(
                initial={"fingerabdruck": f.fingerabdruck, "erwartete_version": a.version},
                auto_id=kennung,
            )
    filter_form = FilterFormular(
        request.GET or None,
        sorted({f.runde for f in alle}, reverse=True),
        sorted({grundkennung(f.quelle) for f in alle}),
    )
    gezeigt = _gefiltert(alle, filter_form.werte() if request.GET else {})
    kontext = {
        "projekt": projekt,
        "aufgabe": a,
        "marke": aufgabe_marke(a),
        "filter": filter_form,
        "zeilen": _zeilen(a, gezeigt, offen, formulare),
        "zahl_offen": len(offen),
        "meldung": meldung,
    }
    status = 400 if request.method == "POST" else 200
    return render(request, "aufgaben/befunde.html", kontext, status=status)
