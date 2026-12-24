from datetime import date

from buecherei import ausleihe


def test_konto_mit_festgesetzter_gebuehr(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    ausleihe.zurueckgeben(v, a, date(2026, 3, 31))
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 4, 1))
    stand = ausleihe.konto(v, bestand["leserin"], date(2026, 5, 1))
    assert stand == {"offen": 1, "festgesetzt_cent": 100, "drohend_cent": 100}
