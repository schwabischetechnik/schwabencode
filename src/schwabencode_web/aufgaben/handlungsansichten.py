# SPDX-License-Identifier: EUPL-1.2
"""Schreibende Seiten einer Aufgabe (09 §4 „Annahme“, „Entscheidungen“, „Freigabe“, „Chat“),
Baustein W5b-2.

Jede Handlung läuft über `speicher.dienst_fuer(projekt)` und eine öffentliche Methode des
Dienstes, nie über das Modell. Die Ansicht prüft Anmeldung, Sichtbarkeit (404) und Recht (403)
selbst; der Dienst prüft das Recht noch einmal (09 §3). Lehnt der Dienst ab (`Abgelehnt`, auch
bei veralteter `erwartete_version`), erscheint seine Meldung am Formular, Status 400 (A617).
Gelesen wird für die Anzeige über das ORM, wie in den lesenden Seiten (W5a).
"""

from collections.abc import Callable
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from schwabencode_kern.dienst import Abgelehnt, Akteur, ueberspringen_aktion
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import Annahme, grundkennung
from schwabencode_web import rechte
from schwabencode_web.aufgaben import handlungsformulare as hf
from schwabencode_web.aufgaben.ansichten import (
    aufgabe_marke,
    json_text,
    schritt_titel,
    schritt_von,
)
from schwabencode_web.aufgaben.models import (
    Aufgabe,
    AufgabeZustand,
    BefundStatus,
    Deployprotokoll,
    Kette,
    LaufArt,
    LaufZustand,
    Schrittlauf,
    Werkzeugaufruf,
)
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from schwabencode_web.laeufe import auslieferung
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import ist_htmx, projekt_seite

# Läufe, die `Dienst.zurueckweisen(lauf_id=…)` annimmt (dienst.py, Zweig mit Lauf).
ZURUECKWEISBAR = frozenset({"chat:entwurf", "triage", "f-ursache"})
FREIGABE_SCHRITTE = ("plan-freigabe", "f-freigabe")


# --- Gemeinsames --------------------------------------------------------------------------------


def akteur(nutzer: Any, projekt: Projekt) -> Akteur:
    """Der Akteur des Kerns: Rolle aus der Tabelle `Rolle`, Instanz-Admin gilt als `admin`."""
    return Akteur(
        rechte.rolle_von(nutzer, projekt), ist_instanz_admin=bool(nutzer.ist_instanz_admin)
    )


def ausfuehren(handlung: Callable[[], object]) -> str:
    """Führt eine Handlung des Dienstes aus; leer bei Erfolg, sonst die Meldung des Dienstes."""
    try:
        handlung()
    except Abgelehnt as fehler:
        return str(fehler)
    return ""


def _aufgabe_oder_404(projekt: Projekt, aufgabe_id: int) -> Aufgabe:
    a: Aufgabe | None = Aufgabe.objects.filter(projekt=projekt, pk=aufgabe_id).first()
    if a is None:
        raise Http404("Aufgabe nicht gefunden")
    return a


def _rahmen(projekt: Projekt, a: Aufgabe) -> dict[str, Any]:
    return {"projekt": projekt, "aufgabe": a, "marke": aufgabe_marke(a)}


def _seite(
    request: HttpRequest, vorlage: str, kontext: dict[str, Any], meldung: str = ""
) -> HttpResponse:
    status = 400 if request.method == "POST" else 200
    return render(request, vorlage, kontext | {"meldung": meldung}, status=status)


def _zur_aufgabe(projekt: Projekt, a: Aufgabe) -> HttpResponse:
    return redirect("aufgabe", projekt.kurz, a.pk)


def _juengster(a: Aufgabe, *kennungen: str) -> Schrittlauf | None:
    """Der jüngste angenommene Lauf mit einer der Grundkennungen."""
    laeufe = Schrittlauf.objects.filter(aufgabe=a, zustand=LaufZustand.ANGENOMMEN)
    treffer = [x for x in laeufe.order_by("-nummer") if grundkennung(x.schritt) in kennungen]
    return treffer[0] if treffer else None


# --- Annahme ------------------------------------------------------------------------------------


def _annahme_lauf(a: Aufgabe, nummer: int) -> tuple[Schrittlauf, Aktion]:
    """Lauf und nötige Aktion. Ohne menschliche Annahme im Schritt gibt es keine Seite."""
    lauf: Schrittlauf | None = Schrittlauf.objects.filter(aufgabe=a, nummer=nummer).first()
    s = schritt_von(lauf.schritt) if lauf is not None else None
    if lauf is None or s is None or s.annahme not in (Annahme.MENSCH_EPLUS, Annahme.MENSCH_PPLUS):
        raise Http404("Keine Annahme für diesen Lauf")
    aktion = (
        Aktion.PLAN_FREIGEBEN if s.annahme is Annahme.MENSCH_PPLUS else Aktion.ENTWURF_ENTSCHEIDEN
    )
    return lauf, aktion


def _annahme_antwort(
    request: HttpRequest,
    projekt: Projekt,
    a: Aufgabe,
    lauf: Schrittlauf,
    form: hf.AnnahmeFormular,
    grund: hf.GrundFormular,
    meldung: str = "",
) -> HttpResponse:
    if request.method == "GET" and (
        lauf.zustand != LaufZustand.ERGEBNIS or grundkennung(lauf.schritt) != a.schritt
    ):
        raise Http404("Der Lauf wartet nicht auf eine Annahme")  # A619
    kontext = _rahmen(projekt, a) | {
        "lauf": lauf,
        "titel": schritt_titel(lauf.schritt),
        "form": form,
        "grund_form": grund,
        "zurueckweisbar": lauf.schritt in ZURUECKWEISBAR,
        "ergebnis": json_text(lauf.ausgabe) if lauf.ausgabe is not None else "",
        "felder": [form[n] for n in form.fields if n in form.aenderbar and n != "offene_punkte"],
        "felder_danach": [form[n] for n in form.fields if n == "offene_punkte"],
        "unteraufgaben": [
            (form[f"unter_titel_{i}"], form[f"unter_beschreibung_{i}"])
            for i in range(getattr(form, "unteraufgaben_zahl", 0))
        ],
    }
    return _seite(request, "aufgaben/handlung_annahme.html", kontext, meldung)


def _version(a: Aufgabe) -> dict[str, int]:
    return {"erwartete_version": a.version}


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def annahme(request: HttpRequest, projekt: Projekt, aufgabe_id: int, nummer: int) -> HttpResponse:
    """`…/lauf/<nummer>/annahme/`: Ergebnis lesbar, „annehmen“ mit änderbaren Feldern bei
    `triage`, `chat-entwurf` und `f-ursache` (09 Z.92)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    lauf, aktion = _annahme_lauf(a, nummer)
    rechte.verlangen(request.user, projekt, aktion)
    grund = hf.GrundFormular(initial=_version(a))
    if request.method == "GET":
        form = hf.AnnahmeFormular(lauf.schritt, lauf.ausgabe, initial=_version(a))
        return _annahme_antwort(request, projekt, a, lauf, form, grund)
    form = hf.AnnahmeFormular(lauf.schritt, lauf.ausgabe, data=request.POST)
    if not form.is_valid():
        return _annahme_antwort(request, projekt, a, lauf, form, grund)
    meldung = ausfuehren(
        lambda: dienst_fuer(projekt).annehmen(
            akteur(request.user, projekt),
            a.pk,
            lauf.pk,
            request.user.username,
            erwartete_version=form.cleaned_data["erwartete_version"],
            geaenderte_felder=form.geaendert(),
        )
    )
    if meldung:
        return _annahme_antwort(request, projekt, a, lauf, form, grund, meldung)
    return _zur_aufgabe(projekt, a)


@require_POST
@projekt_seite(Aktion.ANSEHEN)
def annahme_zurueckweisen(
    request: HttpRequest, projekt: Projekt, aufgabe_id: int, nummer: int
) -> HttpResponse:
    """Zurückweisen des Ergebnisses mit Grund (Pflicht)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    lauf, _aktion = _annahme_lauf(a, nummer)
    rechte.verlangen(request.user, projekt, Aktion.ENTWURF_ENTSCHEIDEN)
    form = hf.AnnahmeFormular(lauf.schritt, lauf.ausgabe, initial=_version(a))
    grund = hf.GrundFormular(data=request.POST)
    if not grund.is_valid():
        return _annahme_antwort(request, projekt, a, lauf, form, grund)
    meldung = ausfuehren(
        lambda: dienst_fuer(projekt).zurueckweisen(
            akteur(request.user, projekt),
            a.pk,
            grund.cleaned_data["grund"],
            request.user.username,
            lauf.pk,
            erwartete_version=grund.cleaned_data["erwartete_version"],
        )
    )
    if meldung:
        return _annahme_antwort(request, projekt, a, lauf, form, grund, meldung)
    return _zur_aufgabe(projekt, a)


# --- Entscheidungen -----------------------------------------------------------------------------


def _im_schritt(request: HttpRequest, a: Aufgabe, kennung: str) -> None:
    """Die Seite eines menschlichen Schritts gibt es nur, solange er aktuell ist (A619). Ein
    Absenden geht immer an den Dienst, damit ein überholter Stand als Konflikt erscheint."""
    if request.method == "GET" and (a.schritt != kennung or a.zustand != AufgabeZustand.AKTIV):
        raise Http404("Der Schritt ist nicht aktuell")


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def entscheidungen(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    """`…/schritt/entscheidungen/`: je offener Entscheidung Was, Warum, Empfehlung, Auswahl."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    rechte.verlangen(request.user, projekt, Aktion.ENTSCHEIDUNGEN_BEANTWORTEN)
    _im_schritt(request, a, "entscheidungen")
    offen = list((a.plan_entwurf or {}).get("offene_entscheidungen") or [])
    daten = request.POST if request.method == "POST" else None
    form = hf.EntscheidungenFormular(offen, data=daten, initial=_version(a))
    meldung = ""
    if daten is not None and form.is_valid():
        meldung = ausfuehren(
            lambda: dienst_fuer(projekt).handergebnis(
                akteur(request.user, projekt),
                a.pk,
                form.ausgabe(),
                request.user.username,
                erwartete_version=form.cleaned_data["erwartete_version"],
            )
        )
        if not meldung:
            return _zur_aufgabe(projekt, a)
    bloecke = [
        {"e": e, "wahl": form[f"wahl_{e['nr']}"], "anmerkung": form[f"anmerkung_{e['nr']}"]}
        for e in offen
    ]
    kontext = _rahmen(projekt, a) | {"form": form, "bloecke": bloecke}
    return _seite(request, "aufgaben/handlung_entscheidungen.html", kontext, meldung)


# --- Freigabe -----------------------------------------------------------------------------------


def _vier_augen_gesperrt(projekt: Projekt, a: Aufgabe, nutzer: Any) -> bool:
    """Anzeige der Regel aus 05 §10.7 (der Dienst prüft sie selbst): Wer den letzten
    angenommenen Plan von Hand geschrieben hat, sieht „Freigeben“ nicht."""
    if a.schritt != "plan-freigabe" or not projekt.vier_augen:
        return False
    plan = _juengster(a, "planentwurf", "plankorrektur")
    return plan is not None and plan.art == LaufArt.MENSCH and plan.ausgefuehrt_von_id == nutzer.pk


def _freigabe_lage(a: Aufgabe, kennung: str) -> dict[str, Any]:
    """Was, Warum jetzt, Empfehlung und die Unterlagen nach 05 §10.7 bzw. §10.F5."""
    befunde = list(a.befunde.filter(runde=a.plan_runde).order_by("pk"))
    belegt = sum(1 for f in befunde if f.status == BefundStatus.BELEGT)
    grenze = a.plan_runde >= a.plan_grenze
    if not belegt:
        empfehlung = _("Keine belegten Befunde offen.")
    elif grenze:
        empfehlung = _("Rundengrenze erreicht, %(n)s belegte Befunde offen.") % {"n": belegt}
    else:
        empfehlung = _("%(n)s belegte Befunde offen.") % {"n": belegt}
    lage: dict[str, Any] = {
        "runde": a.plan_runde,
        "grenze_erreicht": grenze,
        "belegt": belegt,
        "empfehlung": empfehlung,
        "befunde": befunde,
    }
    if kennung == "plan-freigabe":
        antworten = _juengster(a, "entscheidungen")
        lage |= {
            "plan": json_text(a.plan_entwurf) if a.plan_entwurf is not None else "",
            "antworten": (antworten.ausgabe or {}).get("antworten", []) if antworten else [],
        }
    else:
        unterlagen = []
        for schritt, titel in (
            ("f-ursache", _("Ursache")),
            ("f-wege", _("Zwei Wege")),
            ("f-validieren", _("Validierung der Wege")),
        ):
            lauf = _juengster(a, schritt)
            if lauf is not None and lauf.ausgabe is not None:
                unterlagen.append({"titel": titel, "text": json_text(lauf.ausgabe)})
        lage["unterlagen"] = unterlagen
    return lage


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def freigabe(request: HttpRequest, projekt: Projekt, aufgabe_id: int, kennung: str) -> HttpResponse:
    """`…/schritt/plan-freigabe/` und `…/schritt/f-freigabe/` (05 §10.7, §10.F5).

    „Freigeben“ ist ein Handergebnis; „Zurückweisen“ geht über `Dienst.zurueckweisen` ohne Lauf
    (Grund Pflicht), weil das Schema von f-freigabe sonst einen Weg verlangte."""
    if kennung not in FREIGABE_SCHRITTE:
        raise Http404("Keine Freigabe")
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    rechte.verlangen(request.user, projekt, Aktion.PLAN_FREIGEBEN)
    _im_schritt(request, a, kennung)
    mit_weg = kennung == "f-freigabe"
    freigeben = hf.FreigebenFormular(mit_weg, initial=_version(a))
    grund = hf.GrundFormular(initial=_version(a))
    meldung = ""
    if request.method == "POST":
        ak = akteur(request.user, projekt)
        dienst = dienst_fuer(projekt)
        nutzer = request.user.username
        if request.POST.get("aktion") == "zurueckweisen":
            grund = hf.GrundFormular(data=request.POST)
            if grund.is_valid():
                g = grund.cleaned_data
                meldung = ausfuehren(
                    lambda: dienst.zurueckweisen(
                        ak, a.pk, g["grund"], nutzer, erwartete_version=g["erwartete_version"]
                    )
                )
                if not meldung:
                    return _zur_aufgabe(projekt, a)
        else:
            freigeben = hf.FreigebenFormular(mit_weg, data=request.POST)
            if freigeben.is_valid():
                f = freigeben.cleaned_data
                ausgabe: dict[str, Any] = {"entscheidung": "freigeben", "grund": None, "plan": None}
                if mit_weg:
                    ausgabe["weg"] = f["weg"]
                meldung = ausfuehren(
                    lambda: dienst.handergebnis(
                        ak, a.pk, ausgabe, nutzer, erwartete_version=f["erwartete_version"]
                    )
                )
                if not meldung:
                    return _zur_aufgabe(projekt, a)
    kontext = _rahmen(projekt, a) | {
        "kennung": kennung,
        "titel": _("Plan freigeben") if kennung == "plan-freigabe" else _("Fixplan freigeben"),
        "freigeben": freigeben,
        "grund_form": grund,
        "vier_augen": _vier_augen_gesperrt(projekt, a, request.user),
        "lage": _freigabe_lage(a, kennung),
    }
    return _seite(request, "aufgaben/handlung_freigabe.html", kontext, meldung)


# --- Chat ---------------------------------------------------------------------------------------

CHAT_AKTIONEN = {
    "nachricht": Aktion.CHAT_NACHRICHT,
    "entwurf": Aktion.CHAT_ENTWURF,
    "ueberspringen": Aktion.UEBERSPRINGEN_LEICHT,
}


def _chat_handlung(request: HttpRequest, projekt: Projekt, a: Aufgabe) -> tuple[str, Any, bool]:
    """Führt das Absenden aus: (Meldung, gebundenes Formular, weiter zur Aufgabe)."""
    aktion = request.POST.get("aktion", "")
    if aktion not in CHAT_AKTIONEN:
        return _("Unbekannte Aktion."), None, False
    rechte.verlangen(request.user, projekt, CHAT_AKTIONEN[aktion])
    ak = akteur(request.user, projekt)
    dienst = dienst_fuer(projekt)
    nutzer = request.user.username
    form: hf.Versioniert = {
        "nachricht": hf.NachrichtFormular,
        "entwurf": hf.Versioniert,
        "ueberspringen": hf.GrundFormular,
    }[aktion](data=request.POST)
    if not form.is_valid():
        return "", form, False
    d = form.cleaned_data
    version = d["erwartete_version"]

    def handlung() -> None:
        if aktion == "nachricht":
            dienst.chat_nachricht(ak, a.pk, d["text"], nutzer, erwartete_version=version)
        elif aktion == "entwurf":
            dienst.chat_entwurf(ak, a.pk, nutzer, erwartete_version=version)
        else:
            dienst.ueberspringen(ak, a.pk, d["grund"], nutzer, erwartete_version=version)

    return ausfuehren(handlung), form, aktion == "ueberspringen"


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def chat(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    """`…/chat/`: Verlauf für alle mit Leserecht; Nachricht, „Entwurf erzeugen“ und „Ohne Chat
    fortfahren“ für E+ im Schritt `chat` (09 §4 „Chat“). Ohne SSE: die Antwort der KI erscheint
    nach dem Neuladen (09 §5)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    nachricht = hf.NachrichtFormular(initial=_version(a))
    ueberspringen = hf.GrundFormular(initial=_version(a))
    meldung = ""
    if request.method == "POST":
        meldung, form, zur_aufgabe = _chat_handlung(request, projekt, a)
        if form is not None and form.is_valid() and not meldung:
            return _zur_aufgabe(projekt, a) if zur_aufgabe else redirect("chat", projekt.kurz, a.pk)
        if isinstance(form, hf.NachrichtFormular):
            nachricht = form
        elif isinstance(form, hf.GrundFormular):
            ueberspringen = form
        elif form is not None and not meldung:  # „Entwurf erzeugen“ hat nur die Version
            meldung = _("Die Seite ist unvollständig abgesendet worden, bitte neu laden.")
    im_chat = a.schritt == "chat" and a.kette == Kette.HAUPT and a.zustand == AufgabeZustand.AKTIV
    nutzer = request.user
    # Nach dem Entwurf kann noch eine Nachricht kommen; der Verweis gilt dem Entwurf selbst.
    entwurf = (
        Schrittlauf.objects.filter(aufgabe=a, schritt="chat:entwurf", zustand=LaufZustand.ERGEBNIS)
        .order_by("-nummer")
        .first()
    )
    aktiv = (
        Schrittlauf.objects.filter(
            aufgabe=a,
            schritt__startswith="chat:",
            zustand__in=(LaufZustand.WARTEND, LaufZustand.LAEUFT),
        )
        .order_by("-nummer")
        .first()
    )
    verlauf = list(a.chat.select_related("nutzer").order_by("angelegt_am", "pk"))
    letzter_lauf = (
        Schrittlauf.objects.filter(aufgabe=a, schritt="chat:nachricht").order_by("-pk").first()
    )
    fehlversuch = None
    if letzter_lauf and letzter_lauf.zustand == LaufZustand.FEHLGESCHLAGEN:
        fehlversuch = letzter_lauf
    kontext = _rahmen(projekt, a) | {
        "verlauf": verlauf,
        "fehlversuch": fehlversuch,
        "darf_nachricht": im_chat and rechte.darf(nutzer, projekt, Aktion.CHAT_NACHRICHT),
        "darf_entwurf": im_chat and rechte.darf(nutzer, projekt, Aktion.CHAT_ENTWURF),
        "darf_ueberspringen": im_chat and rechte.darf(nutzer, projekt, Aktion.UEBERSPRINGEN_LEICHT),
        "nachricht": nachricht,
        "ueberspringen": ueberspringen,
        "version": a.version,
        "antwortet": aktiv is not None,
        "sieht_nach": sieht_nach(aktiv),
        "entwurf_lauf": entwurf,
        # W5d: Nachladen über htmx (A629); die Versionsfelder kommen als OOB-Tausch mit (A631).
        "htmx": ist_htmx(request),
    }
    antwort = _seite(request, "aufgaben/handlung_chat.html", kontext, meldung)
    patch_vary_headers(antwort, ["HX-Request"])
    return antwort


def sieht_nach(lauf: Schrittlauf | None) -> str:
    """Ziel der Statuszeile „sieht nach: …“ (06 §5): `pfad` des jüngsten `lesen` oder `muster`
    (sonst `pfad`) des jüngsten `suchen` im laufenden Chat-Lauf; leer ohne solchen Aufruf (A632)."""
    if lauf is None:
        return ""
    aufruf = (
        Werkzeugaufruf.objects.filter(lauf=lauf, werkzeug__in=("lesen", "suchen"))
        .order_by("-nummer")
        .first()
    )
    if aufruf is None or not isinstance(aufruf.argumente, dict):
        return ""
    schluessel = ("pfad",) if aufruf.werkzeug == "lesen" else ("muster", "pfad")
    return next((str(aufruf.argumente[k]) for k in schluessel if aufruf.argumente.get(k)), "")


# --- Überspringen von Hand (03 §7, B6) ----------------------------------------------------------


@require_http_methods(["POST"])
@projekt_seite(Aktion.ANSEHEN)
def ueberspringen(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    """`…/schritt/ueberspringen/`: den aktuellen Schritt mit Grund überspringen; bei audit und
    diff-review den Unterlauf `kennung` oder ohne sie den ersten offenen (je Aufruf einer, 03 §7
    „einzelne audit-Ebene“). Das Recht hängt am Schritt; bei berührter Sperrliste lehnt der
    Dienst ab (409)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    aktion = ueberspringen_aktion(a.schritt)
    if aktion is None:
        return HttpResponse(_("Dieser Schritt wird nie übersprungen."), status=409)
    rechte.verlangen(request.user, projekt, aktion)
    form = hf.GrundFormular(data=request.POST)
    if not form.is_valid():
        return HttpResponse(_("Der Grund ist Pflicht."), status=400)
    d = form.cleaned_data
    kennung = str(request.POST.get("kennung", "")) or None
    meldung = ausfuehren(
        lambda: dienst_fuer(projekt).ueberspringen(
            akteur(request.user, projekt),
            a.pk,
            d["grund"],
            request.user.username,
            kennung,
            erwartete_version=d["erwartete_version"],
        )
    )
    if meldung:
        return HttpResponse(meldung, status=409)
    return redirect("aufgabe", projekt.kurz, a.pk)


# --- Deploy (09 §4 „Deploy“, 10 §3 und §5) -------------------------------------------------------

DEPLOY_SCHRITTE = ("deploy-integration", "deploy-live")


def _mit_tatsachen(handlung: Callable[[], object]) -> str:
    """Wie `ausfuehren`; ist Git oder SSH nicht erreichbar, nennt die Seite den Fehler statt
    einer Serverfehlerseite (die Tatsachen entstehen in der Handlung)."""
    try:
        return ausfuehren(handlung)
    except Exception as e:
        return _("Die Vorprüfungen ließen sich nicht ermitteln: %(f)s") % {"f": type(e).__name__}


@require_http_methods(["GET", "POST"])
@projekt_seite(Aktion.ANSEHEN)
def deploy(request: HttpRequest, projekt: Projekt, aufgabe_id: int, kennung: str) -> HttpResponse:
    """`…/schritt/deploy-integration/` und `…/schritt/deploy-live/`: Vorprüfungen, Commit,
    Umgebung, Schaltfläche „Auslösen“; bei Live die Kurzbezeichnung als Bestätigung.

    Recht: E+ für `int`, P+ für `live` (09 §2), schon zum Ansehen; der Dienst prüft es noch einmal.
    Die Tatsachen aus Git und SSH entstehen vor dem Dienstaufruf, außerhalb seiner Transaktion
    (A431); der Dienst lehnt ab, wenn der Stand sich seither geändert hat."""
    if kennung not in DEPLOY_SCHRITTE:
        raise Http404("Kein Deploy-Schritt")
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    art = auslieferung.umgebung_von(kennung)
    rechte.verlangen(request.user, projekt, Aktion.DEPLOY_AUSLOESEN, art)
    _im_schritt(request, a, kennung)
    live = art == "live"
    ak = akteur(request.user, projekt)
    dienst = dienst_fuer(projekt)
    form = hf.DeployFormular(projekt.kurz if live else None, initial=_version(a))
    meldung = ""
    pruefungen: list[Any] = []
    if request.method == "POST":
        if a.schritt != kennung:
            # Die Umgebung kommt aus der Adresse; ausgelöst wird nur der aktuelle Schritt, sonst
            # entfiele bei Live die Bestätigung (10 §5).
            return HttpResponse(_("Der Schritt ist nicht aktuell."), status=409)
        form = hf.DeployFormular(projekt.kurz if live else None, data=request.POST)
        if form.is_valid():
            d = form.cleaned_data
            grund = d["uebersteuern_grund"] or None

            def ausloesen() -> None:
                ka = DjangoSpeicher(projekt).aufgabe_lesen(a.pk)
                t = auslieferung.tatsachen(projekt, ka, art)
                dienst.deploy_ausloesen(
                    ak,
                    a.pk,
                    request.user.username,
                    grund,
                    erwartete_version=d["erwartete_version"],
                    tatsachen=t,
                )

            meldung = _mit_tatsachen(ausloesen)
            if not meldung:
                return _zur_aufgabe(projekt, a)
    else:

        def anzeigen() -> None:
            ka = DjangoSpeicher(projekt).aufgabe_lesen(a.pk)
            t = auslieferung.tatsachen(projekt, ka, art)
            pruefungen.extend(dienst.deploy_vorpruefen(ak, a.pk, t))

        meldung = _mit_tatsachen(anzeigen)
    protokolle = Deployprotokoll.objects.filter(
        umgebung__projekt=projekt, umgebung__art=art
    ).order_by("-begonnen_am", "-pk")[:20]
    kontext = _rahmen(projekt, a) | {
        "kennung": kennung,
        "titel": _("Auslieferung auf Live") if live else _("Auslieferung auf Integration"),
        "umgebung": art,
        "live": live,
        "form": form,
        "pruefungen": pruefungen,
        "gesperrt": any(p.sperrend and not p.bestanden for p in pruefungen),
        "protokolle": list(protokolle),
    }
    return _seite(request, "aufgaben/handlung_deploy.html", kontext, meldung)
