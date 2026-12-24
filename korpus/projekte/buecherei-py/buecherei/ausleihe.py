"""Fachlogik: ausleihen, zurückgeben und verlängern."""

import sqlite3
from datetime import date, timedelta

from buecherei import daten, gebuehren

LEIHFRIST_TAGE = 28
VERLAENGERUNG_TAGE = 14
MAX_VERLAENGERUNGEN = 2
MAX_AUSLEIHEN = 5
SPERRGRENZE_CENT = 1000


class AusleihFehler(Exception):
    """Die Ausleihe ist nach den Regeln der Bücherei nicht erlaubt."""


def ausleihen(v: sqlite3.Connection, buch_id: int, mitglied_id: int, heute: date) -> int:
    mitglied = daten.mitglied_holen(v, mitglied_id)
    if mitglied is None:
        raise AusleihFehler("Mitglied unbekannt")
    if mitglied.gesperrt:
        raise AusleihFehler("Mitglied ist gesperrt")
    buch = daten.buch_holen(v, buch_id)
    if buch is None:
        raise AusleihFehler("Buch unbekannt")
    offene = daten.offene_ausleihen(v, mitglied_id)
    if len(offene) >= MAX_AUSLEIHEN:
        raise AusleihFehler("Höchstzahl der Ausleihen erreicht")
    if gebuehren.offene_gebuehren_cent(offene, heute) >= SPERRGRENZE_CENT:
        raise AusleihFehler("Offene Gebühren zu hoch")
    if daten.verliehene_exemplare(v, buch_id) >= buch.exemplare:
        raise AusleihFehler("Kein Exemplar frei")
    faellig = heute + timedelta(days=LEIHFRIST_TAGE)
    return daten.ausleihe_anlegen(v, buch_id, mitglied_id, heute, faellig)


def zurueckgeben(v: sqlite3.Connection, ausleihe_id: int, heute: date) -> int:
    """Schließt die Ausleihe ab und gibt die festgesetzte Gebühr in Cent zurück."""
    ausleihe = daten.ausleihe_holen(v, ausleihe_id)
    if ausleihe is None:
        raise AusleihFehler("Ausleihe unbekannt")
    if ausleihe.zurueck_am is not None:
        raise AusleihFehler("Buch ist bereits zurückgegeben")
    mitglied = daten.mitglied_holen(v, ausleihe.mitglied_id)
    rolle = mitglied.rolle if mitglied else "leser"
    gebuehr = gebuehren.mahngebuehr_cent(ausleihe.faellig_am, heute, rolle)
    daten.ausleihe_abschliessen(v, ausleihe_id, heute, gebuehr)
    return gebuehr


def verlaengern(v: sqlite3.Connection, ausleihe_id: int, heute: date) -> date:
    ausleihe = daten.ausleihe_holen(v, ausleihe_id)
    if ausleihe is None:
        raise AusleihFehler("Ausleihe unbekannt")
    if ausleihe.zurueck_am is not None:
        raise AusleihFehler("Buch ist bereits zurückgegeben")
    if ausleihe.verlaengert >= MAX_VERLAENGERUNGEN:
        raise AusleihFehler("Keine weitere Verlängerung möglich")
    if heute > ausleihe.faellig_am:
        raise AusleihFehler("Überfällige Ausleihen werden nicht verlängert")
    neu = ausleihe.faellig_am + timedelta(days=VERLAENGERUNG_TAGE)
    daten.ausleihe_verlaengern(v, ausleihe_id, neu)
    return neu


def konto(v: sqlite3.Connection, mitglied_id: int, heute: date) -> dict[str, int]:
    """Kontostand eines Mitglieds: offene Ausleihen, festgesetzte und drohende Gebühren."""
    offene = daten.offene_ausleihen(v, mitglied_id)
    return {
        "offen": len(offene),
        "festgesetzt_cent": daten.gebuehren_summe(v, mitglied_id),
        "drohend_cent": gebuehren.offene_gebuehren_cent(offene, heute),
    }
