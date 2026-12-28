# SPDX-License-Identifier: EUPL-1.2
"""Lesende Seiten der Aufgaben (09 §4 „Aufgabe“ und „Lauf“), Baustein W5a.

Nur Anzeige über das ORM. Handlungen (Schaltflächen der Schritte, Annahme, Entscheidungen,
Freigaben, Chat) baut W5b; ihre Stellen sind in den Vorlagen als leere Blöcke markiert.
Repo-Text (Titel, Plan, Ausgaben, Befunde) erreicht eine Vorlage nur über `projekt_seite`, also
nach Anmeldung, Sichtbarkeit und Recht.

Die Hilfen für Kartenzeichen, Schrittzustand und Forgejo-Verweise nutzt auch die Tafel
(`uebersicht/ansichten.py`).
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.encoding import escape_uri_path
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_GET

from schwabencode_kern.dienst import VERMERK_BAUSTUFE
from schwabencode_kern.kette import aktuelle_runde
from schwabencode_kern.rollen import Aktion
from schwabencode_kern.zustand import (
    SCHRITT_NACH_KENNUNG,
    SCHRITTE,
    Annahme,
    Schritt,
    grundkennung,
)
from schwabencode_web import rechte
from schwabencode_web.aufgaben import handlungsformulare, schrittformulare, steuerung
from schwabencode_web.aufgaben.models import (
    Aufgabe,
    AufgabeZustand,
    Befund,
    Kette,
    LaufArt,
    LaufZustand,
    PauseGrund,
    Schrittlauf,
)
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, ist_offen
from schwabencode_web.forgejo.models import OutboxZustand
from schwabencode_web.projekte.models import Projekt
from schwabencode_web.seiten import ist_htmx, projekt_seite

# Spalten der Tafel und Gruppen der Schrittleiste, Reihenfolge nach 09 §4 „Übersicht“.
SPALTEN: tuple[tuple[Any, frozenset[str]], ...] = (
    (_("Planung"), frozenset({"0", "1", "2", "3", "F1", "F2", "F3", "F4"})),
    (_("Plan-Prüfung"), frozenset({"4", "5", "6"})),
    (_("Freigabe"), frozenset({"7", "F5"})),
    (_("Umsetzung"), frozenset({"8"})),
    (_("Prüfung"), frozenset({"9", "10", "11", "12"})),
    (_("Pull Request"), frozenset({"13"})),
    (_("Auslieferung"), frozenset({"14", "15"})),
    (_("Rückblick"), frozenset({"16"})),
)
FREIGABE_SCHRITTE = ("plan-freigabe", "f-freigabe")
AKTIVE_LAEUFE = (LaufZustand.WARTEND, LaufZustand.LAEUFT)

# Zustand eines Schritts in der Schrittleiste (09 §4 „Aufgabe“, A467): Zeichen und Text.
SCHRITTZUSTAND = {
    "offen": ("○", _("Offen")),
    "laeuft": ("▶", _("Läuft")),
    "ergebnis": ("◆", _("Ergebnis")),
    "angenommen": ("✓", _("Angenommen")),
    "zurueckgewiesen": ("✕", _("Zurückgewiesen")),
    "uebersprungen": ("»", _("Übersprungen")),
    "fehlgeschlagen": ("!", _("Fehlgeschlagen")),
    "abgebrochen": ("✕", _("Abgebrochen")),
}
# Lage einer Aufgabe: die vier Zeichen der Tafel (09 §4 „Übersicht“) und die Endzustände.
LAGE = {
    "laeuft": ("▶", _("Läuft")),
    "mensch": ("◷", _("Wartet auf Mensch")),
    "fehlgeschlagen": ("!", _("Fehlgeschlagen")),
    "pausiert": ("Ⅱ", _("Pausiert")),
    "abgeschlossen": ("✓", _("Abgeschlossen")),
    "abgebrochen": ("✕", _("Abgebrochen")),
}
LAUFZUSTAND_TEXT = {
    LaufZustand.WARTEND: _("Wartend"),
    LaufZustand.LAEUFT: _("Läuft"),
    LaufZustand.ERGEBNIS: _("Ergebnis"),
    LaufZustand.ANGENOMMEN: _("Angenommen"),
    LaufZustand.ZURUECKGEWIESEN: _("Zurückgewiesen"),
    LaufZustand.FEHLGESCHLAGEN: _("Fehlgeschlagen"),
    LaufZustand.ABGEBROCHEN: _("Abgebrochen"),
}
LAUFART_TEXT = {
    LaufArt.KI: _("KI"),
    LaufArt.MENSCH: _("Mensch"),
    LaufArt.PROGRAMM: _("Programm"),
    LaufArt.UEBERSPRUNGEN: _("Übersprungen"),
}
AUFGABEZUSTAND_TEXT = {
    AufgabeZustand.AKTIV: ("●", _("Aktiv")),
    AufgabeZustand.PAUSIERT: ("Ⅱ", _("Pausiert")),
    AufgabeZustand.ABGESCHLOSSEN: ("✓", _("Abgeschlossen")),
    AufgabeZustand.ABGEBROCHEN: ("✕", _("Abgebrochen")),
}
KLASSE_TEXT = {
    "unbestimmt": _("unbestimmt"),
    "trivial": _("trivial"),
    "normal": _("normal"),
    "gross": _("groß"),
}
PAUSE_TEXT = {
    PauseGrund.NUTZER: _("Von Hand pausiert."),
    PauseGrund.ISSUE_GESCHLOSSEN: _("Das Issue wurde geschlossen."),
    PauseGrund.PR_GESCHLOSSEN: _("Der Pull Request wurde ohne Merge geschlossen."),
    PauseGrund.MERGE_OHNE_PRUEFUNG: _("Der Pull Request wurde ohne Prüfung gemergt."),
    PauseGrund.ISSUE_ANLEGEN_GESCHEITERT: _("Das Issue ließ sich nicht anlegen."),
}
# Satz zum aktuellen Schritt je Lage (Masken 10-aufgabe-*).
LAGE_SATZ = {
    "laeuft": _("Ein Lauf ist in Arbeit."),
    "ergebnis": _("Das Ergebnis wartet auf die Annahme."),
    "mensch": _("Der Schritt wartet auf einen Menschen."),
    "fehlgeschlagen": _("Der letzte Lauf ist fehlgeschlagen."),
    "pausiert": _("Die Aufgabe ist pausiert."),
    "abgeschlossen": _("Die Aufgabe ist abgeschlossen."),
    "abgebrochen": _("Die Aufgabe ist abgebrochen."),
}


# --- Forgejo-Verweise ---------------------------------------------------------------------------


def repo_web(projekt: Projekt) -> str:
    """Adresse des Repos in der Forgejo-Oberfläche oder leer, wenn keine taugliche Basis da ist.

    Nur `http(s)://`, damit eine falsch gepflegte Basis keinen ausführbaren Verweis erzeugt."""
    basis = str((projekt.forgejo.einstellungen or {}).get("basis_url") or "").rstrip("/")
    if not basis.startswith(("https://", "http://")):
        return ""
    return f"{basis}/{escape_uri_path(projekt.repo_besitzer)}/{escape_uri_path(projekt.repo_name)}"


def issue_url(projekt: Projekt, nr: int | None, web: str | None = None) -> str:
    web = repo_web(projekt) if web is None else web
    return f"{web}/issues/{nr}" if web and nr is not None else ""


# --- Zustand eines Schritts aus seinen Läufen ---------------------------------------------------


def schritt_von(kennung: str) -> Schritt | None:
    return SCHRITT_NACH_KENNUNG.get(grundkennung(kennung))


# Zusätze, die ein Wort sind und kein Name: sie erscheinen ausgeschrieben. Ebenen und Arme der
# Prüfkette (`audit:logik`, `diff-review:a`) bleiben Kennungen.
ZUSATZ_TITEL = {"entwurf": _("Entwurf"), "nachricht": _("Nachricht"), "hand": _("von Hand")}


def schritt_titel(kennung: str) -> str:
    """Titel des Schritts, bei Unterläufen mit Zusatz („Audit-Ebenen: logik“,
    „Planungs-Chat: Entwurf“)."""
    s = schritt_von(kennung)
    if s is None:
        return kennung
    zusatz = kennung.partition(":")[2]
    return f"{s.titel}: {ZUSATZ_TITEL.get(zusatz, zusatz)}" if zusatz else s.titel


def schrittzustand(laeufe: Iterable[Schrittlauf]) -> str:
    """Zustand eines Schritts aus allen seinen Läufen (Grundkennung), A464/A467.

    Es zählt nur die jüngste Runde. Darin je volle Kennung der jüngste Lauf, damit parallele
    Unterläufe (`audit:<ebene>`, `diff-review:<arm>`) einander nicht verdecken: läuft einer, läuft
    der Schritt; sonst ist einer fehlgeschlagen; sonst wartet ein Ergebnis; und so fort."""
    alle = list(laeufe)
    if not alle:
        return "offen"
    runde = max(lauf.runde for lauf in alle)
    juengste: dict[str, Schrittlauf] = {}
    for lauf in alle:
        if lauf.runde != runde:
            continue
        bisher = juengste.get(lauf.schritt)
        if bisher is None or lauf.nummer > bisher.nummer:
            juengste[lauf.schritt] = lauf
    zustaende = {lauf.zustand for lauf in juengste.values()}
    for zustand, wort in (
        (AKTIVE_LAEUFE, "laeuft"),
        ((LaufZustand.FEHLGESCHLAGEN,), "fehlgeschlagen"),
        ((LaufZustand.ERGEBNIS,), "ergebnis"),
        ((LaufZustand.ZURUECKGEWIESEN,), "zurueckgewiesen"),
        ((LaufZustand.ABGEBROCHEN,), "abgebrochen"),
    ):
        if zustaende & set(zustand):
            return wort
    if all(lauf.art == LaufArt.UEBERSPRUNGEN for lauf in juengste.values()):
        return "uebersprungen"
    return "angenommen"


def nach_grundkennung(laeufe: Iterable[Schrittlauf]) -> dict[str, list[Schrittlauf]]:
    gruppen: dict[str, list[Schrittlauf]] = {}
    for lauf in laeufe:
        gruppen.setdefault(grundkennung(lauf.schritt), []).append(lauf)
    return gruppen


def lage(aufgabe: Aufgabe, laeufe_des_schritts: Sequence[Schrittlauf]) -> str:
    """Lage einer Aufgabe für Tafel und Kopf (A464): pausiert, läuft, fehlgeschlagen, sonst
    wartet sie auf einen Menschen. Ein Ergebnis zur Annahme heißt im Kopf `ergebnis`."""
    if aufgabe.zustand == AufgabeZustand.PAUSIERT:
        return "pausiert"
    if aufgabe.zustand == AufgabeZustand.ABGESCHLOSSEN:
        return "abgeschlossen"
    if aufgabe.zustand == AufgabeZustand.ABGEBROCHEN:
        return "abgebrochen"
    zustand = schrittzustand(laeufe_des_schritts)
    if zustand in ("laeuft", "fehlgeschlagen", "ergebnis"):
        return zustand
    return "mensch"


def zeichen(wort: str) -> tuple[str, Any]:
    """Zeichen und Text einer Lage; `ergebnis` trägt auf der Tafel „wartet auf Mensch“."""
    if wort == "ergebnis":
        return SCHRITTZUSTAND["ergebnis"]
    return LAGE[wort]


def spalte_von(kennung: str) -> int:
    """Index der Spalte; ein unbekannter Schritt fällt in die erste, damit keine Karte fehlt."""
    s = schritt_von(kennung)
    for i, (_titel, nummern) in enumerate(SPALTEN):
        if s is not None and s.nr in nummern:
            return i
    return 0


def dauer_text(ms: int | None) -> str:
    if ms is None:
        return ""
    sekunden = ms // 1000
    if sekunden < 60:
        return f"{sekunden} s"
    if sekunden < 3600:
        return f"{sekunden // 60} min"
    return f"{sekunden // 3600} h {sekunden % 3600 // 60} min"


def aufgabe_marke(aufgabe: Aufgabe) -> str:
    return f"#{aufgabe.issue_nr}" if aufgabe.issue_nr is not None else f"A{aufgabe.pk}"


def json_text(wert: Any) -> str:
    if isinstance(wert, str):
        return wert
    return json.dumps(wert, indent=2, ensure_ascii=False, sort_keys=True)


# --- Verweise auf die Handlungen (W5d, A627) ----------------------------------------------------


def annahme_aktion(kennung: str) -> Aktion | None:
    """Die Aktion, die die Annahme eines Laufs verlangt (03 §3 Spalte Annahme), oder `None` ohne
    menschliche Annahme. Gleiche Zuordnung wie `handlungsansichten._annahme_lauf` (A628)."""
    s = schritt_von(kennung)
    if s is None or s.annahme not in (Annahme.MENSCH_EPLUS, Annahme.MENSCH_PPLUS):
        return None
    return (
        Aktion.PLAN_FREIGEBEN if s.annahme is Annahme.MENSCH_PPLUS else Aktion.ENTWURF_ENTSCHEIDEN
    )


def annahme_verweis(nutzer: Any, projekt: Projekt, aufgabe: Aufgabe, lauf: Schrittlauf) -> str:
    """Adresse der Annahme, wenn der Lauf jetzt darauf wartet und der Nutzer sie darf; sonst leer.
    Dieselben Bedingungen wie die Seite selbst (A619)."""
    aktion = annahme_aktion(lauf.schritt)
    if (
        aktion is None
        or aufgabe.zustand != AufgabeZustand.AKTIV
        or lauf.zustand != LaufZustand.ERGEBNIS
        or grundkennung(lauf.schritt) != aufgabe.schritt
        or not rechte.darf(nutzer, projekt, aktion)
    ):
        return ""
    return reverse("annahme", args=[projekt.kurz, aufgabe.pk, lauf.nummer])


def offene_befundfaelle(projekt: Projekt, aufgabe: Aufgabe) -> list[Befund]:
    """Offene Fälle aus 03 §6, über die `Dienst.befund_entscheiden` jetzt entscheiden lässt: Aufgabe
    aktiv im Schritt `befunde`, ein angenommener `befunde`-Lauf der aktuellen Runde, Befunde dieser
    Runde außer `plan-review`, offen nach `ist_offen` (A633). Die Prüfung selbst bleibt im
    Dienst."""
    if aufgabe.schritt != "befunde" or aufgabe.zustand != AufgabeZustand.AKTIV:
        return []
    runde = aktuelle_runde(DjangoSpeicher(projekt).aufgabe_lesen(aufgabe.pk), "befunde")
    angenommen = Schrittlauf.objects.filter(
        aufgabe=aufgabe, schritt="befunde", zustand=LaufZustand.ANGENOMMEN, runde=runde
    )
    if not angenommen.exists():
        return []
    return [
        f
        for f in aufgabe.befunde.filter(runde=runde)
        .select_related("entschieden_von")
        .order_by("pk")
        if grundkennung(f.quelle) != "plan-review" and ist_offen(f)
    ]


def _verweise(
    nutzer: Any, projekt: Projekt, aufgabe: Aufgabe, des_schritts: Sequence[Schrittlauf]
) -> list[dict[str, Any]]:
    """Verweise des Blocks „aktueller Schritt“ auf Annahme, Entscheidungen, Freigabe und Befunde,
    nur wenn Zustand und Rolle die Handlung erlauben (09 §3, §4, A628)."""
    if aufgabe.zustand != AufgabeZustand.AKTIV:
        return []
    verweise: list[dict[str, Any]] = []
    ergebnisse = [x for x in des_schritts if x.zustand == LaufZustand.ERGEBNIS]
    if ergebnisse:
        juengster = max(ergebnisse, key=lambda x: x.nummer)
        url = annahme_verweis(nutzer, projekt, aufgabe, juengster)
        if url:
            verweise.append({"url": url, "text": _("Ergebnis annehmen oder zurückweisen")})
    args = [projekt.kurz, aufgabe.pk]
    if aufgabe.schritt == "entscheidungen" and rechte.darf(
        nutzer, projekt, Aktion.ENTSCHEIDUNGEN_BEANTWORTEN
    ):
        verweise.append(
            {"url": reverse("entscheidungen", args=args), "text": _("Entscheidungen beantworten")}
        )
    if aufgabe.schritt in FREIGABE_SCHRITTE and rechte.darf(nutzer, projekt, Aktion.PLAN_FREIGEBEN):
        name = "plan_freigabe" if aufgabe.schritt == "plan-freigabe" else "f_freigabe"
        text = _("Plan freigeben") if name == "plan_freigabe" else _("Fixplan freigeben")
        verweise.append({"url": reverse(name, args=args), "text": text})
    umgebung = {"deploy-integration": "int", "deploy-live": "live"}.get(aufgabe.schritt)
    if umgebung and rechte.darf(nutzer, projekt, Aktion.DEPLOY_AUSLOESEN, umgebung):
        name = aufgabe.schritt.replace("-", "_")
        verweise.append({"url": reverse(name, args=args), "text": _("Vorprüfungen und Auslösen")})
    if rechte.darf(nutzer, projekt, Aktion.BEFUND_ENTSCHEIDEN) and offene_befundfaelle(
        projekt, aufgabe
    ):
        verweise.append({"url": reverse("befunde", args=args), "text": _("Befunde entscheiden")})
    return verweise


# --- Aufgabenseite ------------------------------------------------------------------------------


def _aufgabe_oder_404(projekt: Projekt, aufgabe_id: int) -> Aufgabe:
    aufgabe: Aufgabe | None = Aufgabe.objects.filter(projekt=projekt, pk=aufgabe_id).first()
    if aufgabe is None:
        raise Http404("Aufgabe nicht gefunden")
    return aufgabe


def eigene_rolle(nutzer: Any, projekt: Projekt) -> str:
    rolle = rechte.rolle_von(nutzer, projekt)
    if rolle is not None:
        return str(rechte.ROLLENNAMEN[rolle])
    return str(rechte.INSTANZ_ADMIN) if nutzer.ist_instanz_admin else ""


def _schritte_der_kette(aufgabe: Aufgabe) -> list[Schritt]:
    """Hauptkette 0–16; Fehlerkette F1–F5 und danach 8–16 (A467)."""
    haupt = [s for s in SCHRITTE if not s.nr.startswith("F")]
    if aufgabe.kette != Kette.FEHLER:
        return haupt
    fehler = [s for s in SCHRITTE if s.nr.startswith("F")]
    return fehler + [s for s in haupt if int(s.nr) >= 8]


def _schrittleiste(aufgabe: Aufgabe, gruppen: dict[str, list[Schrittlauf]]) -> list[dict[str, Any]]:
    leiste: list[dict[str, Any]] = [{"titel": t, "schritte": []} for t, _n in SPALTEN]
    for s in _schritte_der_kette(aufgabe):
        laeufe = gruppen.get(s.kennung, [])
        wort = schrittzustand(laeufe)
        symbol, text = SCHRITTZUSTAND[wort]
        juengster = max(laeufe, key=lambda lauf: lauf.nummer, default=None)
        leiste[spalte_von(s.kennung)]["schritte"].append(
            {
                "nr": s.nr,
                "titel": s.titel,
                "symbol": symbol,
                "text": text,
                "aktuell": s.kennung == aufgabe.schritt,
                "anker": f"lauf-{juengster.nummer}" if juengster else "",
            }
        )
    return [gruppe for gruppe in leiste if gruppe["schritte"]]


def _kopf_kontext(
    request: HttpRequest, projekt: Projekt, aufgabe: Aufgabe, laeufe: Sequence[Schrittlauf]
) -> dict[str, Any]:
    web = repo_web(projekt)
    des_schritts = nach_grundkennung(laeufe).get(aufgabe.schritt, [])
    wort = lage(aufgabe, des_schritts)
    fehler = ""
    if wort == "fehlgeschlagen":
        gescheitert = [lauf for lauf in des_schritts if lauf.zustand == LaufZustand.FEHLGESCHLAGEN]
        fehler = max(gescheitert, key=lambda lauf: lauf.nummer).fehler if gescheitert else ""
    juengster = max(des_schritts, key=lambda lauf: lauf.nummer, default=None)
    s = schritt_von(aufgabe.schritt)
    symbol, text = zeichen(wort)
    return {
        "projekt": projekt,
        "aufgabe": aufgabe,
        "marke": aufgabe_marke(aufgabe),
        "rolle": eigene_rolle(request.user, projekt),
        "zustand": AUFGABEZUSTAND_TEXT[AufgabeZustand(aufgabe.zustand)],
        "klasse": KLASSE_TEXT.get(aufgabe.klasse, aufgabe.klasse),
        "fehlerkette": aufgabe.kette == Kette.FEHLER,
        "issue_url": issue_url(projekt, aufgabe.issue_nr, web),
        "zweig_url": f"{web}/src/branch/{escape_uri_path(aufgabe.zweig)}"
        if web and aufgabe.zweig
        else "",
        "pr_url": f"{web}/pulls/{aufgabe.pr_nr}" if web and aufgabe.pr_nr is not None else "",
        "sperrliste": handlungsformulare.sperrliste_text(aufgabe.sperrliste or []),
        "lage": {"wort": wort, "symbol": symbol, "text": text, "satz": LAGE_SATZ[wort]},
        "schritt_nr": s.nr if s else "",
        "schritt_titel": schritt_titel(aufgabe.schritt),
        "fehler": fehler,
        "pause_text": PAUSE_TEXT.get(PauseGrund(aufgabe.pause_grund), "")
        if aufgabe.pause_grund
        else "",
        "seit": juengster.angelegt_am if juengster else aufgabe.geaendert_am,
        "nachladen": any(lauf.zustand in AKTIVE_LAEUFE for lauf in laeufe),
        # W5b-1: Verweis zum Handformular des aktuellen Schritts (09 §4, A495).
        "hand_url": schrittformulare.hand_url(
            request.user, projekt, aufgabe, any(lauf.zustand in AKTIVE_LAEUFE for lauf in laeufe)
        ),
        # W5d: Verweise auf Annahme, Entscheidungen, Freigabe und Befunde (A627, A628).
        "verweise": _verweise(request.user, projekt, aufgabe, des_schritts),
        "befunde_url": reverse("befunde", args=[projekt.kurz, aufgabe.pk]),
        # Pausieren, fortsetzen, abbrechen, Rundengrenze nach Zustand und Rolle (09 §4).
        "steuerung": steuerung.moeglich(request.user, projekt, aufgabe),
    }


def _laufzeile(lauf: Schrittlauf) -> dict[str, Any]:
    wer = lauf.ausgefuehrt_von or lauf.ausgeloest_von
    return {
        "lauf": lauf,
        "titel": schritt_titel(lauf.schritt),
        "art": LAUFART_TEXT.get(LaufArt(lauf.art), lauf.art),
        "zustand": LAUFZUSTAND_TEXT.get(LaufZustand(lauf.zustand), lauf.zustand),
        "wer": wer.anzeigename if wer is not None else "",
        "dauer": dauer_text(lauf.dauer_ms),
    }


def _antwort(request: HttpRequest, vorlage: str, kontext: dict[str, Any]) -> HttpResponse:
    antwort = render(request, vorlage, kontext)
    patch_vary_headers(antwort, ["HX-Request"])
    return antwort


@require_GET
@projekt_seite(Aktion.ANSEHEN)
def aufgabe(request: HttpRequest, projekt: Projekt, aufgabe_id: int) -> HttpResponse:
    """`/p/<kurz>/a/<id>/`: Kopf, aktueller Schritt, Schrittleiste, Unterlagen, Laufverlauf.

    Mit `HX-Request` nur Kopf und aktueller Schritt (Nachladen alle 5 s, solange ein Lauf
    `wartend` oder `laeuft` ist)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    laeufe = list(a.laeufe.select_related("ausgeloest_von", "ausgefuehrt_von").order_by("-nummer"))
    kontext = _kopf_kontext(request, projekt, a, laeufe)
    if ist_htmx(request):
        return _antwort(request, "aufgaben/_aufgabe_kopf.html", kontext)
    kontext |= {
        "leiste": _schrittleiste(a, nach_grundkennung(laeufe)),
        "plan": json_text(a.plan) if a.plan is not None else "",
        "befunde": list(a.befunde.order_by("-runde", "pk")),
        "notizen": list(a.notizen.order_by("angelegt_am", "pk")),
        "chat": list(a.chat.select_related("nutzer").order_by("angelegt_am", "pk")),
        "deploys": list(a.deploys.select_related("umgebung").order_by("-begonnen_am", "-pk")),
        "outbox": list(a.outbox.order_by("folge")),
        "laeufe": [_laufzeile(lauf) for lauf in laeufe],
    }
    kontext["outbox_gescheitert"] = [
        o for o in kontext["outbox"] if o.zustand == OutboxZustand.GESCHEITERT
    ]
    kontext["darf_erneut_senden"] = rechte.darf(request.user, projekt, Aktion.OUTBOX_ERNEUT_SENDEN)
    return _antwort(request, "aufgaben/aufgabe.html", kontext)


# --- Laufseite ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Quelle:
    name: str
    text: str
    gekuerzt: bool


def _quellen(eingabe: Any) -> list[Quelle]:
    """Die Quellen des Eingabepakets (paket.py `als_json`), wenn die Eingabe diese Form hat."""
    roh = eingabe.get("quellen") if isinstance(eingabe, dict) else None
    if not isinstance(roh, list):
        return []
    return [
        Quelle(str(q.get("name", "")), str(q.get("text", "")), bool(q.get("gekuerzt")))
        for q in roh
        if isinstance(q, dict)
    ]


@require_GET
@projekt_seite(Aktion.ANSEHEN)
def lauf(request: HttpRequest, projekt: Projekt, aufgabe_id: int, nummer: int) -> HttpResponse:
    """`/p/<kurz>/a/<id>/lauf/<nummer>/`: Laufdaten, Fehler und die Reiter Ergebnis,
    Eingabepaket, Rohausgaben, Werkzeugaufrufe, Protokoll (09 §4 „Lauf“)."""
    a = _aufgabe_oder_404(projekt, aufgabe_id)
    gefunden = (
        Schrittlauf.objects.filter(aufgabe=a, nummer=nummer)
        .select_related("ausgeloest_von", "ausgefuehrt_von", "entschieden_von")
        .first()
    )
    if gefunden is None:
        raise Http404("Lauf nicht gefunden")
    web = repo_web(projekt)
    kommentar = ""
    if web and a.issue_nr is not None and gefunden.kommentar_id is not None:
        kommentar = f"{issue_url(projekt, a.issue_nr, web)}#issuecomment-{gefunden.kommentar_id}"
    quellen = _quellen(gefunden.eingabe)
    kontext = {
        "projekt": projekt,
        "aufgabe": a,
        "marke": aufgabe_marke(a),
        "zeile": _laufzeile(gefunden),
        "lauf": gefunden,
        "kommentar_url": kommentar,
        "annahme_url": annahme_verweis(request.user, projekt, a, gefunden),
        "ergebnis": json_text(gefunden.ausgabe) if gefunden.ausgabe is not None else "",
        # 00 Z.72, A741: Eine Umsetzung von Hand ohne Arbeitsplatz (B3) trägt den Vermerk.
        "vermerk_baustufe": (
            VERMERK_BAUSTUFE
            if (gefunden.ausgabe or {}).get("beweis_ausgabe") == VERMERK_BAUSTUFE
            else ""
        ),
        "quellen": quellen,
        "eingabe": "" if quellen else json_text(gefunden.eingabe),
        "rohausgaben": [json_text(r) for r in gefunden.rohausgaben or []],
        "protokoll": [json_text(p) for p in gefunden.protokoll or []],
        "werkzeugaufrufe": [
            {"aufruf": w, "argumente": json_text(w.argumente), "dauer": dauer_text(w.dauer_ms)}
            for w in gefunden.werkzeugaufrufe.order_by("nummer")
        ],
    }
    return render(request, "aufgaben/lauf.html", kontext)
