# SPDX-License-Identifier: EUPL-1.2
"""Seiten der Projekte: Einrichtung (`/p/<kurz>/einrichtung/`) und Instanzseiten Projekte und
Modellprofile (09 §4).

Die Ansichten entscheiden nichts selbst: Recht und Sichtbarkeit prüft der Seitenrahmen
(`seiten.py`), gespeichert wird über die Dienstfunktionen, die das Recht noch einmal prüfen.
"""

from collections.abc import Callable, Mapping
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from schwabencode_kern.rollen import Aktion
from schwabencode_web import sichtbarkeit
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte import dienste
from schwabencode_web.projekte import einrichtung as einrichtung_dienst
from schwabencode_web.projekte.formulare import (
    ArbeitsortFormular,
    ProfilFormular,
    ProjektAnlegenFormular,
    RolleFormular,
    StammdatenFormular,
    UmgebungFormular,
    VerbindungenFormular,
)
from schwabencode_web.projekte.models import (
    Modellprofil,
    Profilname,
    Projekt,
    Rolle,
    Umgebung,
    UmgebungArt,
)
from schwabencode_web.seiten import abschnitt_antwort, instanz_seite, ist_htmx, projekt_seite

EINRICHTEN = Aktion.PROJEKT_EINRICHTEN


def _kopie(projekt: Projekt) -> Projekt:
    """Frische Zeile für ein Formular: `is_valid()` schreibt die Eingabe in die Instanz."""
    return Projekt.objects.get(pk=projekt.pk)


def _speichern(formular: forms.BaseForm, dienst: Callable[[Mapping[str, Any]], object]) -> bool:
    """Formular prüfen und den Dienst rufen; Fehler des Dienstes landen am Formular."""
    if not formular.is_valid():
        return False
    try:
        dienst(formular.cleaned_data)
    except ValidationError as fehler:
        formular.add_error(None, fehler)
        return False
    return True


# --- Einrichtung -----------------------------------------------------------------------------


def _umgebungen(projekt: Projekt, gebunden: Mapping[str, forms.BaseForm]) -> list[dict[str, Any]]:
    vorhanden = {u.art: u for u in Umgebung.objects.filter(projekt=projekt)}
    return [
        {
            "art": art,
            "vorhanden": art in vorhanden,
            "formular": gebunden.get(f"umgebung-{art}")
            or UmgebungFormular(
                instance=vorhanden.get(art) or Umgebung(projekt=projekt, art=art),
                prefix=f"umgebung-{art}",
            ),
        }
        for art in UmgebungArt.values
    ]


def _profile(projekt: Projekt, gebunden: Mapping[str, forms.BaseForm]) -> list[dict[str, Any]]:
    eigene = {p.name: p for p in Modellprofil.objects.filter(projekt=projekt)}
    instanz = {p.name: p for p in Modellprofil.objects.filter(projekt=None)}
    zeilen = []
    for name in Profilname.values:
        # Ohne eigenes Profil zeigt das Formular die Werte der Instanz als Vorschlag.
        vorlage = eigene.get(name) or Modellprofil(
            name=name,
            projekt=projekt,
            **{f: getattr(instanz[name], f) for f in dienste.PROFIL if name in instanz},
        )
        zeilen.append(
            {
                "name": name,
                "eigen": name in eigene,
                "formular": gebunden.get(f"profil-{name}")
                or ProfilFormular(instance=vorlage, prefix=f"profil-{name}"),
            }
        )
    return zeilen


def _einrichtung_kontext(
    projekt: Projekt,
    gebunden: Mapping[str, forms.BaseForm] | None = None,
    *,
    nutzer: Nutzer | None = None,
) -> dict[str, Any]:
    gebunden = gebunden or {}
    return {
        "projekt": projekt,
        # Fortschritt des letzten „Projekt einrichten“, wie ihn der Betrachter sehen darf (A457).
        "einrichtung": einrichtung_dienst.anzeige(nutzer, projekt) if nutzer else None,
        "nur_ueber_rollen": sichtbarkeit.nur_ueber_rollen(projekt),
        "stammdaten": gebunden.get("stammdaten")
        or StammdatenFormular(instance=projekt, prefix="stammdaten"),
        "arbeitsort": gebunden.get("arbeitsort")
        or ArbeitsortFormular(instance=projekt, prefix="arbeitsort"),
        "verbindungen": gebunden.get("verbindungen")
        or VerbindungenFormular(instance=projekt, prefix="verbindungen"),
        "umgebungen": _umgebungen(projekt, gebunden),
        "rollen": Rolle.objects.filter(projekt=projekt)
        .select_related("nutzer")
        .order_by("nutzer__username"),
        "rolle_formular": gebunden.get("rollen") or RolleFormular(prefix="rollen"),
        "profile": _profile(projekt, gebunden),
    }


def _ziel(projekt: Projekt, anker: str) -> str:
    return reverse("einrichtung", args=[projekt.kurz]) + f"#{anker}"


def _abschnitt(
    request: HttpRequest,
    projekt: Projekt,
    schluessel: str,
    vorlage: str,
    formular: forms.BaseForm,
    erfolg: bool,
) -> HttpResponse:
    aktuell = _kopie(projekt)
    gebunden = {} if erfolg else {schluessel: formular}
    nutzer: Any = request.user
    kontext = _einrichtung_kontext(aktuell, gebunden, nutzer=nutzer)
    kontext["abschnitt"] = schluessel
    return abschnitt_antwort(
        request,
        vorlage,
        kontext,
        _ziel(aktuell, schluessel),
        erfolg,
        lambda: render(request, "projekte/einrichtung.html", kontext),
    )


@require_GET
@projekt_seite(EINRICHTEN, verwaltung=True)
def einrichtung(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    nutzer: Any = request.user
    return render(
        request, "projekte/einrichtung.html", _einrichtung_kontext(projekt, nutzer=nutzer)
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def stammdaten(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    formular = StammdatenFormular(request.POST, instance=_kopie(projekt), prefix="stammdaten")
    nutzer: Any = request.user
    erfolg = _speichern(formular, lambda d: dienste.stammdaten_aendern(nutzer, projekt, d))
    return _abschnitt(request, projekt, "stammdaten", "projekte/_stammdaten.html", formular, erfolg)


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def arbeitsort(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    formular = ArbeitsortFormular(request.POST, instance=_kopie(projekt), prefix="arbeitsort")
    nutzer: Any = request.user
    erfolg = _speichern(formular, lambda d: dienste.arbeitsort_aendern(nutzer, projekt, d))
    return _abschnitt(request, projekt, "arbeitsort", "projekte/_arbeitsort.html", formular, erfolg)


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def verbindungen(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """Forgejo-Verbindung umhängen (A488)."""
    formular = VerbindungenFormular(request.POST, instance=_kopie(projekt), prefix="verbindungen")
    nutzer: Any = request.user
    erfolg = _speichern(formular, lambda d: dienste.verbindungen_aendern(nutzer, projekt, d))
    return _abschnitt(
        request, projekt, "verbindungen", "projekte/_verbindungen.html", formular, erfolg
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def einrichten(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """„Projekt einrichten“ (04 §8) als Job starten (A455). htmx bekommt den Abschnitt mit dem
    Fortschritt, sonst folgt die Seite (POST-Redirect-GET). Läuft schon einer: Meldung."""
    nutzer: Any = request.user
    try:
        einrichtung_dienst.einrichtung_starten(nutzer, projekt)
    except einrichtung_dienst.EinrichtungLaeuft:
        kontext = _einrichtung_kontext(_kopie(projekt), nutzer=nutzer)
        kontext["einrichten_fehler"] = True
        vorlage = "projekte/_einrichten.html" if ist_htmx(request) else "projekte/einrichtung.html"
        return render(request, vorlage, kontext)
    if ist_htmx(request):
        return render(
            request, "projekte/_einrichten.html", _einrichtung_kontext(projekt, nutzer=nutzer)
        )
    return redirect(_ziel(projekt, "einrichten"))


@require_GET
@projekt_seite(EINRICHTEN, verwaltung=True)
def einrichten_stand(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """Der Abschnitt „Projekt einrichten“ allein: htmx lädt ihn nach, solange der Lauf läuft."""
    nutzer: Any = request.user
    return render(
        request, "projekte/_einrichten.html", _einrichtung_kontext(projekt, nutzer=nutzer)
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def umgebung(request: HttpRequest, projekt: Projekt, art: str) -> HttpResponse:
    if art not in UmgebungArt.values:
        return HttpResponse(status=404)
    instanz = Umgebung.objects.filter(projekt=projekt, art=art).first()
    formular = UmgebungFormular(
        request.POST,
        instance=instanz or Umgebung(projekt=projekt, art=art),
        prefix=f"umgebung-{art}",
    )
    nutzer: Any = request.user
    erfolg = _speichern(formular, lambda d: dienste.umgebung_speichern(nutzer, projekt, art, d))
    return _abschnitt(
        request, projekt, f"umgebung-{art}", "projekte/_umgebungen.html", formular, erfolg
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def rolle_vergeben(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    formular = RolleFormular(request.POST, prefix="rollen")
    nutzer: Any = request.user
    erfolg = _speichern(
        formular,
        lambda d: dienste.rolle_vergeben(nutzer, projekt, d["nutzer"], d["rolle"]),
    )
    return _abschnitt(request, projekt, "rollen", "projekte/_rollen.html", formular, erfolg)


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def rolle_entziehen(request: HttpRequest, projekt: Projekt, nutzer_id: int) -> HttpResponse:
    ziel = get_object_or_404(Nutzer, pk=nutzer_id)
    nutzer: Any = request.user
    dienste.rolle_entziehen(nutzer, projekt, ziel)
    return _abschnitt(
        request, projekt, "rollen", "projekte/_rollen.html", RolleFormular(prefix="rollen"), True
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def projektprofil(request: HttpRequest, projekt: Projekt, name: str) -> HttpResponse:
    if name not in Profilname.values:
        return HttpResponse(status=404)
    instanz = Modellprofil.objects.filter(projekt=projekt, name=name).first()
    formular = ProfilFormular(
        request.POST,
        instance=instanz or Modellprofil(projekt=projekt, name=name),
        prefix=f"profil-{name}",
    )
    nutzer: Any = request.user
    erfolg = _speichern(
        formular, lambda d: dienste.projektprofil_speichern(nutzer, projekt, name, d)
    )
    return _abschnitt(
        request, projekt, f"profil-{name}", "projekte/_profile.html", formular, erfolg
    )


@require_POST
@projekt_seite(EINRICHTEN, verwaltung=True)
def projektprofil_entfernen(request: HttpRequest, projekt: Projekt, name: str) -> HttpResponse:
    if name not in Profilname.values:
        return HttpResponse(status=404)
    nutzer: Any = request.user
    dienste.projektprofil_entfernen(nutzer, projekt, name)
    formular = ProfilFormular(prefix=f"profil-{name}")
    return _abschnitt(request, projekt, f"profil-{name}", "projekte/_profile.html", formular, True)


# --- Verwaltung der Instanz ------------------------------------------------------------------


@require_http_methods(["GET", "POST"])
@instanz_seite
def instanz_projekte(request: HttpRequest) -> HttpResponse:
    formular = ProjektAnlegenFormular(request.POST or None, prefix="neu")
    if request.method == "POST" and formular.is_valid():
        nutzer: Any = request.user
        try:
            projekt = dienste.projekt_anlegen(nutzer, formular.cleaned_data)
        except ValidationError as fehler:
            formular.add_error(None, fehler)
        else:
            return redirect("einrichtung", projekt.kurz)
    projekte = Projekt.objects.order_by("name").select_related("forgejo")
    return render(
        request, "projekte/instanz_projekte.html", {"projekte": projekte, "formular": formular}
    )


def _instanzprofile(gebunden: Mapping[str, forms.BaseForm] | None = None) -> list[dict[str, Any]]:
    gebunden = gebunden or {}
    profile = {p.name: p for p in Modellprofil.objects.filter(projekt=None)}
    return [
        {
            "name": name,
            "formular": gebunden.get(name)
            or ProfilFormular(instance=profile.get(name), prefix=f"profil-{name}"),
        }
        for name in Profilname.values
    ]


@require_GET
@instanz_seite
def instanz_modelle(request: HttpRequest) -> HttpResponse:
    return render(request, "projekte/instanz_modelle.html", {"profile": _instanzprofile()})


@require_POST
@instanz_seite
def instanz_modell(request: HttpRequest, name: str) -> HttpResponse:
    profil = Modellprofil.objects.filter(projekt=None, name=name).first()
    if profil is None:
        return HttpResponse(status=404)
    formular = ProfilFormular(request.POST, instance=profil, prefix=f"profil-{name}")
    nutzer: Any = request.user
    erfolg = _speichern(formular, lambda d: dienste.instanzprofil_aendern(nutzer, name, d))
    profile = _instanzprofile({} if erfolg else {name: formular})
    kontext = {"profile": profile, "abschnitt": name}
    return abschnitt_antwort(
        request,
        "projekte/_instanzprofil.html",
        kontext | {"zeile": next(p for p in profile if p["name"] == name)},
        reverse("instanz_modelle") + f"#profil-{name}",
        erfolg,
        lambda: render(request, "projekte/instanz_modelle.html", kontext),
    )
