# SPDX-License-Identifier: EUPL-1.2
"""Vom Messergebnis zu den Einstellungen (docs/spec/11-messung-m0.md Abschnitt 7).

Die Schwellen sind Annahmen. Der Eigentümer kann sie nach der ersten Messung hier ändern.
"""

from collections.abc import Mapping
from typing import Any

# Urteil je Prüfart: (Trefferquote mindestens, Fehlalarme je Fall höchstens, gescheitert höchstens)
GEEIGNET = (0.60, 1.0, 0.02)
BEDINGT = (0.40, 2.0, 0.05)

KUERZUNG_HOECHSTENS = 0.20
MANCHMAL_HOECHSTENS = 0.30
UEBERANPASSUNG_ABSTAND = 0.15

PRUEFER_PRUEFARTEN = ("plan-review", "audit-logik", "audit-security", "diff-review", "f-ursache")
NICHT_GEMESSENE_PROFILE = ("schreiber", "klein", "chat")

HINWEIS_KUERZUNG = "Eingabebudget erhöhen oder Schritt stärker teilen"
HINWEIS_SCHWER = "Schritt in mehr Einzelfragen zerlegen"
HINWEIS_MANCHMAL = "Zwei Arme und Zusammenführen lohnen sich für diese Prüfart"
HINWEIS_UNGEEIGNET = (
    'Diesen Schritt im Projekt auf Handausführung stellen (`vorgabe_ausfuehrer = "mensch"`)'
)
UEBERANGEPASST = "Prompts auf das Korpus überangepasst"

# Fließkomma-Reste (0,6 − 1e-16) sollen an einer Schwelle nicht entscheiden.
_EPS = 1e-9


def _erfuellt(
    quote: float | None, fehlalarme: float | None, gescheitert: float | None, s: tuple[float, ...]
) -> bool:
    return (
        quote is not None
        and quote >= s[0] - _EPS
        and (fehlalarme or 0.0) <= s[1] + _EPS
        and (gescheitert or 0.0) <= s[2] + _EPS
    )


def urteil(quote: float | None, fehlalarme: float | None, gescheitert: float | None) -> str:
    """`geeignet`, `bedingt` oder `ungeeignet` (11 §7, erste Tabelle)."""
    if _erfuellt(quote, fehlalarme, gescheitert, GEEIGNET):
        return "geeignet"
    if _erfuellt(quote, fehlalarme, gescheitert, BEDINGT):
        return "bedingt"
    return "ungeeignet"


def urteil_aus(k: Mapping[str, Any]) -> str:
    return urteil(k["trefferquote"], k["fehlalarme_je_fall"], k["gescheitert_quote"])


def hinweise(k: Mapping[str, Any], urteil_text: str) -> list[str]:
    """Hinweise aus festen Regeln (11 §7), in der Reihenfolge der Spezifikation."""
    texte = []
    if (k.get("kuerzung") or 0.0) > KUERZUNG_HOECHSTENS:
        texte.append(HINWEIS_KUERZUNG)
    je = k.get("trefferquote_schwierigkeit") or {}
    if "schwer" in je and "leicht" in je and je["schwer"] < je["leicht"] / 2:
        texte.append(HINWEIS_SCHWER)
    if ((k.get("streuung") or {}).get("manchmal") or 0.0) > MANCHMAL_HOECHSTENS:
        texte.append(HINWEIS_MANCHMAL)
    if urteil_text == "ungeeignet":
        texte.append(HINWEIS_UNGEEIGNET)
    return texte


def ueberangepasst(abstimmung: float | None, zurueckgehalten: float | None) -> bool:
    """Abschlussmessung: Quote im zurückgehaltenen Teil mehr als 0,15 unter der Abstimmung."""
    if abstimmung is None or zurueckgehalten is None:
        return False
    return zurueckgehalten < abstimmung - UEBERANPASSUNG_ABSTAND - _EPS


def bestes_modell(je_modell: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> str | None:
    """Bestes Modell für das Profil `pruefer` (11 §7, zweite Tabelle): Mittel der Trefferquoten
    der gemessenen Prüfarten, bei Gleichstand weniger Fehlalarme, dann kürzere Dauer.

    `je_modell`: Modell → Prüfart → Kennzahlen (Teil `abstimmung`)."""
    wertung = []
    for modell, arten in je_modell.items():
        gemessen = [arten[a] for a in PRUEFER_PRUEFARTEN if a in arten]
        quoten = [k["trefferquote"] for k in gemessen if k["trefferquote"] is not None]
        if not quoten:
            continue
        fehlalarme = sum(k["fehlalarme_je_fall"] or 0.0 for k in gemessen) / len(gemessen)
        dauer = sum(k["dauer_median_s"] or 0.0 for k in gemessen) / len(gemessen)
        # Gerundet, damit Fließkomma-Reste (0,8 + 0,4) / 2 ≠ 0,6 keinen Gleichstand brechen.
        mittel = round(sum(quoten) / len(quoten), 9)
        wertung.append((-mittel, round(fehlalarme, 9), dauer, modell))
    return min(wertung)[3] if wertung else None
