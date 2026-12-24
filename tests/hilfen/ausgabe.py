# SPDX-License-Identifier: EUPL-1.2
"""Vollständig schemagültige Ausgaben je Schritt für die Dienst-Tests (T-002 B1 A4c-3c-1).

Die Dienst-Tests lehnen aus Zustand, Kennung, Rolle oder Fixplan ab, nicht wegen des Schemas.
Darum speisen sie nur gültige Ausgaben ein: die Grundausgabe aus `tests/hilfen/schein/<schritt>/`,
bei Bedarf mit genau dem einen Feld, das der Fall braucht. Jede Ausgabe wird gegen das AUFGELÖSTE
Schema des Schritts geprüft (`$einbinden` aus `schritte/_gemeinsam/`)."""

import json
from pathlib import Path
from typing import Any

from schwabencode_kern import schema

_WURZEL = Path(__file__).resolve().parents[2]

# Schritt-Ordner und Schein-Datei, aus denen die Grundausgabe eines Schritts kommt. `f-validieren`:
# die zusammengeführte Ausgabe beider Fragen (`minimal.json`, `strukturell.json` sind die Antworten
# je Frage), denn die ganze Ausgabe braucht je einen Weg `minimal` und `strukturell` (A255).
_SCHEIN_ORDNER = {"chat": "chat-entwurf"}
_SCHEIN_DATEI = {
    "plan-review": "kriterien.json",
    "diff-review": "wirkung.json",
    "f-validieren": "gesamt.json",
}


def _gemeinsam() -> dict[str, Any]:
    return {
        d.name.removesuffix(".schema.json"): json.loads(d.read_text(encoding="utf-8"))
        for d in (_WURZEL / "schritte" / "_gemeinsam").glob("*.schema.json")
    }


def _aufgeloest(ordner: str) -> dict[str, Any]:
    roh = json.loads((_WURZEL / "schritte" / ordner / "schema.json").read_text(encoding="utf-8"))
    aufgeloest: dict[str, Any] = schema.aufloesen(roh, _gemeinsam())
    return aufgeloest


def _schein(ordner: str, datei: str) -> dict[str, Any]:
    pfad = _WURZEL / "tests" / "hilfen" / "schein" / ordner / datei
    teil: dict[str, Any] = json.loads(pfad.read_text(encoding="utf-8"))
    return teil


def voll(kennung: str, **aender: Any) -> dict[str, Any]:
    """Schemagültige Ausgabe des Schritts `kennung` (auch mit Zusatz wie `audit:logik`).
    `aender` setzt einzelne Felder der Grundausgabe; das Ergebnis bleibt schemagültig."""
    grund, _, zusatz = kennung.partition(":")
    ordner = _SCHEIN_ORDNER.get(grund, grund)
    if grund == "audit":
        datei = f"{zusatz or 'logik'}.json"
    else:
        datei = _SCHEIN_DATEI.get(grund, "antwort.json")
    if grund == "erkundung":  # die Schein-KI antwortet in zwei Teilen, das Schema gilt für beide
        basis = {**_schein(ordner, "begriffe.json"), **_schein(ordner, "bewertung.json")}
    else:
        basis = _schein(ordner, datei)
    if grund == "f-ursache":  # 05 §10.F2: die Annahme verlangt einen gewählten Kandidaten
        basis["gewaehlt"] = 1
    ausgabe = {**basis, **aender}
    assert schema.validieren(_aufgeloest(ordner), ausgabe) == [], kennung  # Prüfaussage der Hilfe
    return ausgabe


def nacharbeit(n: int) -> tuple[dict[str, Any], ...]:
    """`n` gültige Nacharbeit-Planschritte in der Form von `plan.schritte` (`Aufgabe.nacharbeit`,
    `Stand.nacharbeit_befunde`, `Stand.nacharbeit_pruefungen`); `nacharbeit(0)` ist `()`."""
    return tuple(
        {
            "nr": i,
            "art": "aenderung",
            "ziel": f"Ziel {i}",
            "dateien": [],
            "aenderung": "",
            "beweis": {"befehl": "test", "argumente": [], "erwartet": "gruen"},
        }
        for i in range(1, n + 1)
    )


def fremder_plan(fixplan: dict[str, Any]) -> dict[str, Any]:
    """Ein schemagültiger Plan, der sich vom `fixplan` im Feld `schritte` unterscheidet."""
    plan: dict[str, Any] = voll("f-freigabe")["plan"]
    assert plan["schritte"] != fixplan["schritte"]  # Prüfaussage der Hilfe
    return plan
