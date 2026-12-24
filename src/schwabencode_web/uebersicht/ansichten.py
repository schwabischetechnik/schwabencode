# SPDX-License-Identifier: EUPL-1.2
"""Startseite mit Eingangsliste und Tafel eines Projekts (09 §4 „Start“, „Übersicht“, §6), W5a.

Nur Anzeige über das ORM. Einziger Schreibweg ist „Gelesen“ für eigene Störungen: Sie haben
weder Aufgabe noch Schritt, der Fortgang der Kette kann sie also nie erledigen (A468).
Repo-Text (Titel, Text der Benachrichtigung) erscheint nur für sichtbare Projekte; gefiltert
wird hier vor dem Rendern, nicht in der Vorlage.
"""

from collections.abc import Sequence
from typing import Any

from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET, require_POST

from schwabencode_kern.rollen import Aktion
from schwabencode_web import rechte, sichtbarkeit
from schwabencode_web.aufgaben.ansichten import (
    FREIGABE_SCHRITTE,
    KLASSE_TEXT,
    SPALTEN,
    aufgabe_marke,
    issue_url,
    lage,
    nach_grundkennung,
    repo_web,
    schritt_titel,
    spalte_von,
    zeichen,
)
from schwabencode_web.aufgaben.models import (
    Aufgabe,
    AufgabeZustand,
    Deployprotokoll,
    Kette,
    LaufZustand,
    Schrittlauf,
    Skript,
)
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.laeufe import platz
from schwabencode_web.projekte.models import Projekt, RolleName, UmgebungArt
from schwabencode_web.seiten import angemeldet, ist_htmx, projekt_seite
from schwabencode_web.uebersicht.models import Benachrichtigung, Ereignis

SICHTBAR_JE_SPALTE = 3  # Maske 05-tafel-viele: drei Karten, der Rest unter „+N weitere“ (A465)
UMGEBUNGEN = ((UmgebungArt.INT, _("Integration")), (UmgebungArt.LIVE, _("Live")))
EREIGNIS_TEXT = {
    Ereignis.HANDARBEIT_OFFEN: _("Handarbeit"),
    Ereignis.ANNAHME_OFFEN: _("Annahme offen"),
    Ereignis.ENTSCHEIDUNG_OFFEN: _("Entscheidung offen"),
    Ereignis.FREIGABE_OFFEN: _("Freigabe offen"),
    Ereignis.LAUF_FEHLGESCHLAGEN: _("Lauf fehlgeschlagen"),
    Ereignis.MERGE_OFFEN: _("Merge offen"),
    Ereignis.DEPLOY_BEREIT: _("Deploy bereit"),
    Ereignis.LIVE_BEREIT: _("Live bereit"),
    Ereignis.ABGESCHLOSSEN: _("Abgeschlossen"),
    Ereignis.STOERUNG: _("Störung"),
}
ANLEGEN_ROLLEN = (RolleName.ENTWICKLER, RolleName.LEITUNG, RolleName.ADMIN)


def eingang_zahl(nutzer: Nutzer) -> int:
    """Zähler der Kopfzeile: offene Einträge ohne Projekt oder in Projekten mit eigener Rolle.

    Nur Bedingung 1 der Sichtbarkeit, ohne Forgejo-Abfrage, weil der Kontextprozessor auch auf
    Fehlerseiten läuft (A468). Fehlt das Leserecht im Repo, kann der Zähler höher sein als die
    Liste."""
    offen = Benachrichtigung.objects.filter(nutzer=nutzer, erledigt_am__isnull=True)
    if not nutzer.ist_instanz_admin:
        offen = offen.filter(Q(projekt__isnull=True) | Q(projekt__rollen__nutzer=nutzer))
    return offen.distinct().count()


# --- Startseite ---------------------------------------------------------------------------------


def _eintrag(b: Benachrichtigung) -> dict[str, Any]:
    aufgabe = b.aufgabe
    url = ""
    if aufgabe is not None and b.projekt is not None:
        url = reverse("aufgabe", args=[b.projekt.kurz, aufgabe.pk])
    return {
        "b": b,
        "art": EREIGNIS_TEXT.get(Ereignis(b.ereignis), b.ereignis),
        "aufgabe": aufgabe,
        "marke": aufgabe_marke(aufgabe) if aufgabe is not None else "",
        "url": url,
        "schritt": schritt_titel(b.schritt) if b.schritt else "",
    }


def _stand(projekt: Projekt) -> list[dict[str, Any]]:
    """Stand je Umgebung `int` und `live`: Commit, Zeit, zugehörige Aufgabe (A466)."""
    umgebungen = {u.art: u for u in projekt.umgebungen.all()}
    stand = []
    for art, name in UMGEBUNGEN:
        u = umgebungen.get(art)
        commit = u.stand_commit if u is not None else ""
        aufgabe = None
        if u is not None and commit:
            deploy = (
                Deployprotokoll.objects.filter(umgebung=u, commit=commit, skript=Skript.DEPLOY)
                .select_related("aufgabe")
                .order_by("-beendet_am", "-pk")
                .first()
            )
            aufgabe = deploy.aufgabe if deploy is not None else None
        stand.append(
            {
                "name": name,
                "commit": commit[:7],
                "am": u.stand_am if u is not None else None,
                "smoke_gescheitert": u is not None and u.smoke_gescheitert,
                "aufgabe": aufgabe,
                "marke": aufgabe_marke(aufgabe) if aufgabe is not None else "",
            }
        )
    return stand


def _offene_freigaben(projekt: Projekt) -> list[Aufgabe]:
    return list(
        Aufgabe.objects.filter(
            projekt=projekt, zustand=AufgabeZustand.AKTIV, schritt__in=FREIGABE_SCHRITTE
        ).order_by("pk")
    )


@require_GET
@angemeldet
def start(request: HttpRequest) -> HttpResponse:
    """`/`: „Wartet auf mich“ (unerledigte Einträge, je Projekt, älteste oben), darüber die
    Störungen, darunter die sichtbaren Projekte mit ihren Zahlen (09 §4, §6, Maske 01-start)."""
    nutzer: Any = request.user
    projekte = sichtbarkeit.sichtbare_projekte(nutzer)
    sichtbar = {p.pk for p in projekte}
    offen = (
        Benachrichtigung.objects.filter(nutzer=nutzer, erledigt_am__isnull=True)
        .select_related("projekt", "aufgabe")
        .order_by("angelegt_am", "pk")
    )
    stoerungen: list[dict[str, Any]] = []
    gruppen: dict[int | None, list[dict[str, Any]]] = {}
    for b in offen:
        if b.projekt_id is not None and b.projekt_id not in sichtbar:
            continue
        if b.ereignis == Ereignis.STOERUNG:
            stoerungen.append(_eintrag(b))
        else:
            gruppen.setdefault(b.projekt_id, []).append(_eintrag(b))
    namen: dict[int | None, str] = {p.pk: p.name for p in projekte}
    gruppenliste = [
        {"name": namen.get(pk, _("Ohne Projekt")), "eintraege": eintraege}
        for pk, eintraege in gruppen.items()
    ]
    meine = [
        {
            "projekt": p,
            "aktiv": Aufgabe.objects.filter(projekt=p, zustand=AufgabeZustand.AKTIV).count(),
            "freigaben": len(_offene_freigaben(p)),
            "stand": _stand(p),
        }
        for p in projekte
    ]
    kontext = {
        "stoerungen": stoerungen,
        "gruppen": gruppenliste,
        "anzahl": len(stoerungen) + sum(len(g["eintraege"]) for g in gruppenliste),
        "meine": meine,
    }
    return render(request, "uebersicht/start.html", kontext)


@require_POST
@angemeldet
def gelesen(request: HttpRequest, benachrichtigung_id: int) -> HttpResponse:
    """`/eingang/<id>/gelesen/`: erledigt eine eigene, offene Störung (A468)."""
    jetzt = timezone.now()
    nutzer: Any = request.user
    geaendert = Benachrichtigung.objects.filter(
        pk=benachrichtigung_id,
        nutzer=nutzer,
        ereignis=Ereignis.STOERUNG,
        erledigt_am__isnull=True,
    ).update(erledigt_am=jetzt, geaendert_am=jetzt)
    if not geaendert:
        raise Http404("Keine offene Störung")
    return redirect("start")


# --- Tafel --------------------------------------------------------------------------------------


def _warteschlange(projekt: Projekt) -> dict[str, Any]:
    """Laufende und wartende KI-Läufe des Projekts, je wartendem Lauf seine Position in der
    Warteschlange seiner LLM-Verbindung: Priorität aufsteigend, dann Eingang (06, A466). Es zählen
    nur Läufe, die `ki_platz` startet, mit denselben Schlüsseln wie die Platzwahl (A541)."""
    z = platz.zuordnung()
    wartend = list(platz.wartende())
    position: dict[int, int] = {}
    zaehler: dict[int | None, int] = {}
    for lauf in wartend:
        schluessel = platz.schluessel_von(lauf.aufgabe.projekt_id, lauf.modellprofil, z)
        zaehler[schluessel] = zaehler.get(schluessel, 0) + 1
        position[lauf.pk] = zaehler[schluessel]
    eigene = [lauf for lauf in wartend if lauf.aufgabe.projekt_id == projekt.pk]
    laufend = list(
        platz.ki_laeufe(LaufZustand.LAEUFT).filter(aufgabe__projekt=projekt).order_by("pk")
    )
    return {
        "laufend": [{"marke": aufgabe_marke(lauf.aufgabe), "lauf": lauf} for lauf in laufend],
        "wartend": [
            {
                "marke": aufgabe_marke(lauf.aufgabe),
                "titel": schritt_titel(lauf.schritt),
                "platz": position[lauf.pk],
            }
            for lauf in eigene
        ],
    }


def _karten(projekt: Projekt) -> tuple[list[dict[str, Any]], int]:
    aufgaben = list(
        Aufgabe.objects.filter(
            projekt=projekt, zustand__in=(AufgabeZustand.AKTIV, AufgabeZustand.PAUSIERT)
        ).order_by("pk")
    )
    laeufe: dict[int, list[Schrittlauf]] = {}
    for lauf in Schrittlauf.objects.filter(aufgabe__in=aufgaben).only(
        "aufgabe_id", "schritt", "runde", "nummer", "zustand", "art"
    ):
        laeufe.setdefault(lauf.aufgabe_id, []).append(lauf)
    web = repo_web(projekt)
    spalten: list[list[dict[str, Any]]] = [[] for _s in SPALTEN]
    for a in aufgaben:
        des_schritts = nach_grundkennung(laeufe.get(a.pk, [])).get(a.schritt, [])
        wort = lage(a, des_schritts)
        symbol, text = zeichen("mensch" if wort == "ergebnis" else wort)
        spalten[spalte_von(a.schritt)].append(
            {
                "aufgabe": a,
                "url": reverse("aufgabe", args=[projekt.kurz, a.pk]),
                "issue_url": issue_url(projekt, a.issue_nr, web),
                "schritt": schritt_titel(a.schritt),
                "klasse": KLASSE_TEXT.get(a.klasse, a.klasse),
                "fehlerkette": a.kette == Kette.FEHLER,
                "symbol": symbol,
                "text": text,
            }
        )
    return [
        {
            "titel": titel,
            "anzahl": len(karten),
            "sichtbar": karten[:SICHTBAR_JE_SPALTE],
            "weitere": karten[SICHTBAR_JE_SPALTE:],
        }
        for (titel, _n), karten in zip(SPALTEN, spalten, strict=True)
    ], len(aufgaben)


def _anlegen_koennen(projekt: Projekt) -> Sequence[str]:
    return list(
        Nutzer.objects.filter(
            rollen__projekt=projekt, rollen__rolle__in=ANLEGEN_ROLLEN, is_active=True
        )
        .order_by("anzeigename")
        .values_list("anzeigename", flat=True)
        .distinct()
    )


@require_GET
@projekt_seite(Aktion.ANSEHEN)
def tafel(request: HttpRequest, projekt: Projekt) -> HttpResponse:
    """`/p/<kurz>/`: Tafel nach Schritt mit Kopfleiste; htmx lädt alle 15 s nur `_tafel.html`."""
    spalten, anzahl = _karten(projekt)
    darf_anlegen = rechte.darf(request.user, projekt, Aktion.AUFGABE_ANLEGEN)
    kontext = {
        "projekt": projekt,
        "spalten": spalten,
        "anzahl": anzahl,
        "stand": _stand(projekt),
        "schlange": _warteschlange(projekt),
        "freigaben": [
            {"aufgabe": a, "marke": aufgabe_marke(a), "titel": schritt_titel(a.schritt)}
            for a in _offene_freigaben(projekt)
        ],
        "darf_anlegen": darf_anlegen,
        "darf_fehler_melden": rechte.darf(request.user, projekt, Aktion.FEHLER_MELDEN),
        "anlegen_koennen": [] if darf_anlegen else _anlegen_koennen(projekt),
    }
    vorlage = "uebersicht/_tafel.html" if ist_htmx(request) else "uebersicht/tafel.html"
    antwort = render(request, vorlage, kontext)
    patch_vary_headers(antwort, ["HX-Request"])
    return antwort
