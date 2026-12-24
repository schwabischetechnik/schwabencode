# SPDX-License-Identifier: EUPL-1.2
"""Rechtematrix (docs/spec/09 Abschnitt 3). `darf` ist die einzige Stelle, die entscheidet."""

from dataclasses import dataclass
from enum import StrEnum

from schwabencode_kern.zustand import Rolle


class Aktion(StrEnum):
    ANSEHEN = "ansehen"
    AUFGABE_ANLEGEN = "aufgabe_anlegen"
    AUFGABE_AUS_ISSUE = "aufgabe_aus_issue"
    FEHLER_MELDEN = "fehler_melden"
    CHAT_NACHRICHT = "chat_nachricht"
    CHAT_ENTWURF = "chat_entwurf"
    ENTWURF_ENTSCHEIDEN = "entwurf_entscheiden"
    LAUF_STARTEN = "lauf_starten"
    NEU_STARTEN = "neu_starten"
    MODELLPROFIL_WAEHLEN = "modellprofil_waehlen"
    RUNDENGRENZE_WEITER = "rundengrenze_weiter"
    RUNDENGRENZE_ABBRECHEN = "rundengrenze_abbrechen"
    FOLGEAUFGABE_ANLEGEN = "folgeaufgabe_anlegen"
    FORTSETZEN_IN = "fortsetzen_in"
    HANDERGEBNIS = "handergebnis"
    TRIAGE_URSACHE_ENTSCHEIDEN = "triage_ursache_entscheiden"
    BEFUND_ENTSCHEIDEN = "befund_entscheiden"
    UEBERSPRINGEN_LEICHT = "ueberspringen_leicht"
    PAUSIEREN = "pausieren"
    FORTSETZEN = "fortsetzen"
    DEPLOY_AUSLOESEN = "deploy_ausloesen"
    ENTSCHEIDUNGEN_BEANTWORTEN = "entscheidungen_beantworten"
    PLAN_FREIGEBEN = "plan_freigeben"
    UEBERSPRINGEN_PRUEFUNG = "ueberspringen_pruefung"
    UEBERSPRINGEN_DEPLOY = "ueberspringen_deploy"
    VORPRUEFUNG_UEBERSTEUERN = "vorpruefung_uebersteuern"
    ABBRECHEN = "abbrechen"
    OUTBOX_ERNEUT_SENDEN = "outbox_erneut_senden"
    DEFINITIONSVORSCHLAG_ENTSCHEIDEN = "definitionsvorschlag_entscheiden"
    PROJEKT_EINRICHTEN = "projekt_einrichten"
    INSTANZ_VERWALTEN = "instanz_verwalten"


@dataclass(frozen=True)
class Kontext:
    """Zusätzliche Bedingungen (09 Abschnitt 3). `umgebung` ist `int`, `live` oder `dev`."""

    umgebung: str | None = None
    ist_instanz_admin: bool = False


_L, _E, _P, _A = Rolle.LESER, Rolle.ENTWICKLER, Rolle.LEITUNG, Rolle.ADMIN

# Kleinste Rolle je Aktion. Jede Rolle schließt die Rechte der Rollen links von ihr ein.
_MINDESTROLLE: dict[Aktion, Rolle] = {
    Aktion.ANSEHEN: _L,
    Aktion.AUFGABE_ANLEGEN: _E,
    Aktion.AUFGABE_AUS_ISSUE: _E,
    Aktion.FEHLER_MELDEN: _E,
    Aktion.CHAT_NACHRICHT: _E,
    Aktion.CHAT_ENTWURF: _E,
    Aktion.ENTWURF_ENTSCHEIDEN: _E,
    Aktion.LAUF_STARTEN: _E,
    Aktion.NEU_STARTEN: _E,
    Aktion.MODELLPROFIL_WAEHLEN: _E,
    Aktion.RUNDENGRENZE_WEITER: _E,
    Aktion.RUNDENGRENZE_ABBRECHEN: _P,
    Aktion.FOLGEAUFGABE_ANLEGEN: _E,  # live: P (siehe darf)
    Aktion.FORTSETZEN_IN: _P,
    Aktion.HANDERGEBNIS: _E,
    Aktion.TRIAGE_URSACHE_ENTSCHEIDEN: _E,
    Aktion.BEFUND_ENTSCHEIDEN: _E,
    Aktion.UEBERSPRINGEN_LEICHT: _E,
    Aktion.PAUSIEREN: _E,
    Aktion.FORTSETZEN: _E,
    Aktion.DEPLOY_AUSLOESEN: _E,  # live: P (siehe darf)
    Aktion.ENTSCHEIDUNGEN_BEANTWORTEN: _P,
    Aktion.PLAN_FREIGEBEN: _P,
    Aktion.UEBERSPRINGEN_PRUEFUNG: _P,
    Aktion.UEBERSPRINGEN_DEPLOY: _P,
    Aktion.VORPRUEFUNG_UEBERSTEUERN: _P,
    Aktion.ABBRECHEN: _P,
    Aktion.OUTBOX_ERNEUT_SENDEN: _P,
    Aktion.DEFINITIONSVORSCHLAG_ENTSCHEIDEN: _P,
    Aktion.PROJEKT_EINRICHTEN: _A,
    Aktion.INSTANZ_VERWALTEN: _A,
}

_UMGEBUNGSAKTIONEN = frozenset({Aktion.DEPLOY_AUSLOESEN, Aktion.FOLGEAUFGABE_ANLEGEN})
_UMGEBUNG_MINDESTROLLE = {"int": _E, "live": _P}


def darf(rolle: Rolle | None, aktion: Aktion, kontext: Kontext) -> bool:
    """Darf `rolle` die `aktion` ausführen? Ohne Rolle (kein Mitglied) ist nichts erlaubt.

    Instanz-Admins haben in jedem Projekt die Rolle `admin`. Die Verwaltung der Instanz
    selbst ist ihnen vorbehalten, auch ein Projekt-Admin darf sie nicht.
    """
    wirksam = Rolle.ADMIN if kontext.ist_instanz_admin else rolle
    if wirksam is None:
        return False
    if aktion is Aktion.INSTANZ_VERWALTEN:
        return kontext.ist_instanz_admin
    mindest = _MINDESTROLLE[aktion]
    if aktion in _UMGEBUNGSAKTIONEN:
        # `dev` benutzt nur das Programm; eine unbekannte Umgebung ist nie ein Freibrief.
        if kontext.umgebung not in _UMGEBUNG_MINDESTROLLE:
            return False
        mindest = _UMGEBUNG_MINDESTROLLE[kontext.umgebung]
    return wirksam.mindestens(mindest)
