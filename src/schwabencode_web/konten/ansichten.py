# SPDX-License-Identifier: EUPL-1.2
"""Seiten der Konten: Mein Konto (`/konto/`) und die Instanzseite Nutzer (09 §4).

Die Kontoseite zeigt die Kanäle (09 §7) nur lesend; Speichern und „Testnachricht senden“ folgen
in W5b (A469).
"""

from typing import Any

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from schwabencode_kern.pruefungen.geheimnisse import kuerzen_geschwaerzt
from schwabencode_web import sichtbarkeit
from schwabencode_web.forgejo.dienste import anmeldung_gesperrt_bis
from schwabencode_web.konten import anmeldung, bremse, dienste
from schwabencode_web.konten.formulare import KanalFormular
from schwabencode_web.konten.models import Kanal, Kanaleinstellung, Nutzer
from schwabencode_web.projekte.models import Rolle
from schwabencode_web.seiten import abschnitt_antwort, angemeldet, instanz_seite

# Schalter der Nutzerliste: Feldname im Formular -> Dienstfunktion.
SCHALTER = {
    "aktiv": dienste.nutzer_aktiv_setzen,
    "instanz_admin": dienste.instanz_admin_setzen,
}


def _anmeldeseite(
    request: HttpRequest, weiter: str, fehler: str = "", status: int = 200
) -> HttpResponse:
    gesperrt_bis = anmeldung_gesperrt_bis(timezone.now())
    kontext = {"weiter": weiter, "fehler": fehler, "gesperrt_bis": gesperrt_bis}
    return render(request, "konten/anmelden.html", kontext, status=status)


def _sicheres_ziel(request: HttpRequest, weiter: str) -> str:
    erlaubt = url_has_allowed_host_and_scheme(
        weiter, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return weiter if weiter and erlaubt else "/"


@require_http_methods(["GET", "POST"])
def anmelden(request: HttpRequest) -> HttpResponse:
    """`/anmelden/` (09 §1, §4): die Schaltfläche; ihr Absenden leitet mit `state` und PKCE zu
    Forgejo weiter. Ist der Schutzschalter der Anmeldung offen, wird nichts gesendet (04 §1)."""
    if request.method == "GET":
        return _anmeldeseite(request, _sicheres_ziel(request, request.GET.get("next", "")))
    weiter = _sicheres_ziel(request, request.POST.get("next", ""))
    if anmeldung_gesperrt_bis(timezone.now()) is not None:
        return _anmeldeseite(request, weiter, status=503)
    beginn = anmeldung.beginnen(weiter, timezone.now())
    request.session[anmeldung.SITZUNG] = beginn.als_sitzung()
    return redirect(anmeldung.weiterleitung(beginn))


@require_GET
def anmelden_rueckkehr(request: HttpRequest) -> HttpResponse:
    """`/anmelden/rueckkehr/`: `state` prüfen (einmalig), Code tauschen, Nutzer anmelden."""
    gemerkt = request.session.pop(anmeldung.SITZUNG, None)
    weiter = str((gemerkt or {}).get("weiter") or "/")
    if not anmeldung.state_passt(gemerkt, request.GET.get("state", ""), timezone.now()):
        return _anmeldeseite(request, weiter, _("Die Anmeldung ist abgelaufen."), status=400)
    if fehler := request.GET.get("error", ""):
        text = _("Forgejo hat die Anmeldung abgelehnt: %(fehler)s") % {
            "fehler": kuerzen_geschwaerzt(fehler, 100)
        }
        return _anmeldeseite(request, weiter, text, status=400)
    code = request.GET.get("code", "")
    if not code:
        return _anmeldeseite(request, weiter, _("Forgejo hat keinen Code geliefert."), status=400)
    assert gemerkt is not None
    try:
        nutzer = anmeldung.abschliessen(gemerkt, code, bremse.client_adresse(request))
    except anmeldung.KontoInaktiv:
        return _anmeldeseite(request, weiter, _("Dieses Konto ist deaktiviert."), status=403)
    except anmeldung.AnmeldungGescheitert as e:
        return _anmeldeseite(request, weiter, str(e), status=e.status)
    login(request, nutzer, backend="django.contrib.auth.backends.ModelBackend")
    return redirect(_sicheres_ziel(request, weiter))


@require_POST
def abmelden(request: HttpRequest) -> HttpResponse:
    """`/abmelden/`: beendet nur die Sitzung der Anwendung (09 §1)."""
    logout(request)
    return redirect("anmelden")


@require_GET
@angemeldet
def konto(request: HttpRequest) -> HttpResponse:
    nutzer: Any = request.user
    sichtbar = {p.pk for p in sichtbarkeit.sichtbare_projekte(nutzer)}
    rollen = [
        r
        for r in Rolle.objects.filter(nutzer=nutzer)
        .select_related("projekt")
        .order_by("projekt__name")
        if r.projekt_id in sichtbar
    ]
    kontext = {"nutzer": nutzer, "rollen": rollen, "kanaele": _kanaele(nutzer)}
    return render(request, "konten/konto.html", kontext)


# Kanäle der Kontoseite (09 §7): Name und die Einstellung, die der Betreiber setzen muss.
KANAELE = (
    (Kanal.EMAIL, _lazy("E-Mail"), "SC_SMTP_URL"),
    (Kanal.TELEGRAM, _lazy("Telegram"), "SC_TELEGRAM_TOKEN"),
    (Kanal.WEBHOOK, _lazy("Webhook"), None),
)


def _kanaele(nutzer: Nutzer) -> list[dict[str, Any]]:
    """Stand der Kanäle, nur lesend (A469): beim Betreiber aktiv? Eigene Einstellung aktiv?
    Das Ziel ist verschlüsselt und erscheint nur als „gesetzt“."""
    eigene = {k.kanal: k for k in Kanaleinstellung.objects.filter(nutzer=nutzer)}
    liste = []
    for kanal, name, variable in KANAELE:
        einstellung = eigene.get(kanal)
        betreiber_aktiv = variable is None or bool(getattr(settings, variable, ""))
        liste.append(
            {
                "name": name,
                "variable": variable or "",
                "betreiber_aktiv": betreiber_aktiv,
                "einstellung": einstellung,
                "ziel_gesetzt": einstellung is not None and len(bytes(einstellung.ziel)) > 0,
                # W5d (A638): Formular nur zur Anzeige, Speichern kommt mit B8.
                "form": KanalFormular(str(kanal), einstellung is not None and einstellung.aktiv)
                if betreiber_aktiv
                else None,
            }
        )
    return liste


def _liste() -> list[Nutzer]:
    return list(Nutzer.objects.order_by("username"))


@require_GET
@instanz_seite
def instanz_nutzer(request: HttpRequest) -> HttpResponse:
    return render(request, "konten/instanz_nutzer.html", {"nutzerliste": _liste()})


@require_POST
@instanz_seite
def nutzer_setzen(request: HttpRequest, nutzer_id: int) -> HttpResponse:
    ziel = get_object_or_404(Nutzer, pk=nutzer_id)
    schalter = request.POST.get("schalter", "")
    if schalter not in SCHALTER:
        return HttpResponse("Unbekannter Schalter", status=400)
    wert = request.POST.get("wert") == "1"
    nutzer: Any = request.user
    fehler = ""
    try:
        ziel = SCHALTER[schalter](nutzer, ziel, wert)
    except ValidationError as e:
        fehler = " ".join(e.messages)
    kontext = {"n": ziel, "fehler": fehler, "nutzerliste": _liste()}
    return abschnitt_antwort(
        request,
        "konten/_nutzerzeile.html",
        kontext,
        reverse("instanz_nutzer") + f"#nutzer-{ziel.pk}",
        not fehler,
        lambda: render(request, "konten/instanz_nutzer.html", kontext, status=400),
    )
