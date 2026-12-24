"""Mahngebühren: Verspätung in Tagen, Gebühr je Rückgabe und offene Gebühren am Stichtag."""

from datetime import date

from buecherei.daten import Ausleihe

GEBUEHR_JE_TAG_CENT = 50
HOECHSTGEBUEHR_CENT = 1500
GEBUEHRENFREIE_ROLLEN = frozenset({"personal"})


def verspaetung_tage(faellig: date, zurueck: date) -> int:
    """Ganze Tage nach dem Fälligkeitstag. Rückgabe am Fälligkeitstag ist pünktlich."""
    return max(0, (zurueck - faellig).days)


def mahngebuehr_cent(faellig: date, zurueck: date, rolle: str = "leser") -> int:
    if rolle in GEBUEHRENFREIE_ROLLEN:
        return 0
    tage = verspaetung_tage(faellig, zurueck)
    return min(tage * GEBUEHR_JE_TAG_CENT, HOECHSTGEBUEHR_CENT)


def offene_gebuehren_cent(ausleihen: list[Ausleihe], stichtag: date) -> int:
    """Gebühren, die bei Rückgabe aller noch offenen Ausleihen am Stichtag fällig wären."""
    summe = 0
    for ausleihe in ausleihen:
        if ausleihe.zurueck_am is None:
            summe += mahngebuehr_cent(ausleihe.faellig_am, stichtag)
    return summe


def als_euro(cent: int) -> str:
    vorzeichen = "-" if cent < 0 else ""
    cent = abs(cent)
    return f"{vorzeichen}{cent // 100},{cent % 100:02d} €"
