from datetime import date

import pytest
from buecherei import ausleihe, daten

HEUTE = date(2026, 3, 1)


def test_ausleihen_setzt_frist(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    assert daten.ausleihe_holen(v, a).faellig_am == date(2026, 3, 29)


def test_gesperrtes_mitglied(v, bestand):
    daten.mitglied_sperren(v, bestand["leserin"], True)
    with pytest.raises(ausleihe.AusleihFehler, match="gesperrt"):
        ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)


def test_kein_exemplar_frei(v, bestand):
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    ausleihe.ausleihen(v, bestand["buch"], bestand["personal"], HEUTE)
    with pytest.raises(ausleihe.AusleihFehler, match="Exemplar"):
        ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)


def test_hoechstzahl(v, bestand):
    for i in range(ausleihe.MAX_AUSLEIHEN):
        buch = daten.buch_anlegen(v, f"Band {i}", "Autor", f"978000000000{i}")
        ausleihe.ausleihen(v, buch, bestand["leserin"], HEUTE)
    with pytest.raises(ausleihe.AusleihFehler, match="Höchstzahl"):
        ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)


def test_drohende_gebuehren_sperren(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    spaet = daten.ausleihe_holen(v, a).faellig_am.replace(month=4, day=18)
    with pytest.raises(ausleihe.AusleihFehler, match="Gebühren"):
        ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], spaet)


def test_rueckgabe_mit_gebuehr(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    assert ausleihe.zurueckgeben(v, a, date(2026, 4, 1)) == 150
    with pytest.raises(ausleihe.AusleihFehler, match="bereits"):
        ausleihe.zurueckgeben(v, a, date(2026, 4, 2))


def test_rueckgabe_am_faelligkeitstag_kostet_nichts(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    assert ausleihe.zurueckgeben(v, a, date(2026, 3, 29)) == 0


def test_verlaengern_bis_zur_grenze(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    assert ausleihe.verlaengern(v, a, HEUTE) == date(2026, 4, 12)
    assert ausleihe.verlaengern(v, a, HEUTE) == date(2026, 4, 26)
    with pytest.raises(ausleihe.AusleihFehler, match="Verlängerung"):
        ausleihe.verlaengern(v, a, HEUTE)


def test_ueberfaellig_nicht_verlaengerbar(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    with pytest.raises(ausleihe.AusleihFehler, match="Überfällige"):
        ausleihe.verlaengern(v, a, date(2026, 3, 30))


def test_konto(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], HEUTE)
    ausleihe.zurueckgeben(v, a, date(2026, 3, 31))
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 4, 1))
    stand = ausleihe.konto(v, bestand["leserin"], date(2026, 5, 1))
    assert stand == {"offen": 1, "festgesetzt_cent": 100, "drohend_cent": 100}
