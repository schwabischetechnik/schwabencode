# SPDX-License-Identifier: EUPL-1.2
"""Schemagültige Ausgaben für Zufallsfolgen (T-002 B1 A4c-3c-2).

Die Eigenschaftstests ziehen keine Ausgaben, sondern WIRKUNGSWERTE: Zahlen, Wahrheitswerte, Listen
und Aufzählungswerte der Felder, die die Wirkung der Kette bestimmen. Aus den Wirkungswerten und
dem Schritt, für den die Ausgabe gemeldet wird, baut `fuer_schritt` eine Ausgabe, die gegen das
aufgelöste Schema des Schritts gültig ist: Grundlage ist die geprüfte Schein-Ausgabe (`voll`), und
ein Wirkungswert wird nur gesetzt, wo das Schema des Schritts das Feld kennt."""

import copy
from collections.abc import Mapping
from typing import Any

from schwabencode_kern import schema
from schwabencode_kern.kette import Stand
from tests.hilfen import ausgabe as basis
from tests.hilfen.befunde import befunde_liste

# Die Werte, die das Schema für `sperrliste` erlaubt (schritte/pruefungen/schema.json).
SPERR_KATEGORIEN = (
    "datenbank",
    "berechtigung",
    "zahlung",
    "deploy",
    "abhaengigkeiten",
    "geheimnisse",
    "produktionsdaten",
    "schwabencode",
    "projekt",
    "ausnahme",
)
# Die Werte, die das Schema für `absicht` erlaubt (schritte/f-ursache/schema.json).
ABSICHTEN = ("defekt", "gewollt", "gewollt_aber_unsichtbar")


def _grundausgabe(kennung: str) -> tuple[str, dict[str, Any]]:
    """Schritt-Ordner und Grundausgabe für die Kennung eines Laufs oder einer Aufgabe."""
    if kennung == "chat:nachricht":
        return "chat-nachricht", copy.deepcopy(basis._schein("chat-nachricht", "antwort.json"))
    grund = kennung.partition(":")[0]
    ordner = basis._SCHEIN_ORDNER.get(grund, grund)
    return ordner, basis.voll(kennung)


def _offene_entscheidungen(anzahl: int, ab: int = 1) -> list[dict[str, Any]]:
    vorlage = basis._schein("planentwurf", "antwort.offene-entscheidung.json")
    eintrag = vorlage["offene_entscheidungen"][0]
    return [{**copy.deepcopy(eintrag), "nr": nr} for nr in range(ab, ab + anzahl)]


def _nach_stand(ordner: str, ausgabe: dict[str, Any], stand: Stand) -> None:
    """K3 (A4o-2, A219): passt die Ausgabe an die Programmregeln 9, 10 und 11 an, deren Umfeld der
    Dienst aus dem Stand bildet. `entscheidungen`: die Antworten gelten den offenen Nummern des
    Plans in ihrer Reihenfolge (die ANZAHL bleibt der Wirkungswert; fehlen Antworten, lehnt der
    Dienst ab). `plankorrektur`: jeder Anlass aus dem Stand steht in `aenderungen`, und neue
    offene Entscheidungen tragen Nummern hinter den beantworteten."""
    if ordner == "entscheidungen":
        offen = list(stand.offene_nummern)
        frei = max(offen, default=0) + 1
        for i, antwort in enumerate(ausgabe["antworten"]):
            antwort["nr"] = offen[i] if i < len(offen) else frei + i - len(offen)
    elif ordner == "plankorrektur":
        noetig = [
            *stand.belegte_fingerabdruecke,
            *(f"entscheidung:{n}" for n in stand.beantwortete_nummern),
            *(["zurueckweisung"] if stand.plan_zurueckgewiesen else []),
        ]
        da = {x["anlass"] for x in ausgabe["aenderungen"]}
        ausgabe["aenderungen"] += [
            {"anlass": x, "was": "eingearbeitet"} for x in noetig if x not in da
        ]
        plan = ausgabe["plan"]
        ab = max(stand.beantwortete_nummern, default=0) + 1
        plan["offene_entscheidungen"] = _offene_entscheidungen(
            len(plan["offene_entscheidungen"]), ab
        )


def fuer_schritt(kennung: str, w: Mapping[str, Any], stand: Stand | None = None) -> dict[str, Any]:
    """Schemagültige Ausgabe für `kennung`, mit den Wirkungswerten `w` dort gesetzt, wo das Schema
    des Schritts das Feld kennt. Fehlt ein Wirkungswert, bleibt der Wert der Grundausgabe. Mit
    `stand` erfüllt die Ausgabe auch die Programmregeln, die das Umfeld des Stands lesen."""
    ordner, ausgabe = _grundausgabe(kennung)
    if ordner == "befunde":
        for feld in ("belegt", "offen"):
            if feld in w:
                ausgabe[feld] = w[feld]
        ausgabe["befunde"] = befunde_liste(ausgabe["belegt"], ausgabe["offen"])
    elif ordner == "pruefungen":
        if "bestanden" in w:
            ausgabe["bestanden"] = w["bestanden"]
        if "funde" in w:
            ausgabe["sperrliste"] = list(w["funde"])
        if "gescheitert" in w:
            vorlage = ausgabe["pruefungen"][0]
            ausgabe["pruefungen"] = [
                {**vorlage, "name": f"p{i}", "sperrend": sperrend, "bestanden": bestanden}
                for i, (sperrend, bestanden) in enumerate(w["gescheitert"])
            ]
    elif ordner in ("deploy-integration", "deploy-live"):
        if "bestanden" in w:
            ausgabe["bestanden"] = w["bestanden"]
    elif ordner == "entscheidungen":
        if "beantwortet" in w:
            vorlage = ausgabe["antworten"][0]
            ausgabe["antworten"] = [{**vorlage, "nr": nr} for nr in range(1, w["beantwortet"] + 1)]
    elif ordner in ("planentwurf", "plankorrektur"):
        if "offene_entscheidungen" in w:
            plan = ausgabe["plan"] if ordner == "plankorrektur" else ausgabe
            plan["offene_entscheidungen"] = _offene_entscheidungen(w["offene_entscheidungen"])
    elif ordner == "f-ursache":
        if "absicht" in w:
            if w["absicht"] != "defekt":  # die Schein-Ausgabe zur Absicht „gewollt“ trägt den Beleg
                ausgabe = basis._schein("f-ursache", "antwort.gewollt.json")
            ausgabe["absicht"] = w["absicht"]
        # 05 Z.508: die KI liefert `gewaehlt` immer `null`; der Mensch setzt den Wert bei der
        # Annahme (`annehmen(…, geaenderte_felder=…)`) oder im Handformular.
        ausgabe["gewaehlt"] = None
    if stand is not None:
        _nach_stand(ordner, ausgabe, stand)
    pruefung = schema.validieren(basis._aufgeloest(ordner), ausgabe)
    assert pruefung == [], (kennung, pruefung)  # Prüfaussage der Hilfe
    return ausgabe
