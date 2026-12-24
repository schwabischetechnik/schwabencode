from datetime import date

from buecherei import ausleihe


def test_verlaengerung_zaehlt_ab_faelligkeit(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    assert ausleihe.verlaengern(v, a, date(2026, 3, 10)) == date(2026, 4, 12)
