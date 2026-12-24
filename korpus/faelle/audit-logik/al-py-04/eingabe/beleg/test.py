from datetime import date

from buecherei import ausleihe, daten


def test_hohe_festgesetzte_gebuehr_sperrt_das_mitglied(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    assert ausleihe.zurueckgeben(v, a, date(2026, 4, 18)) == 1000
    assert daten.mitglied_holen(v, bestand["leserin"]).gesperrt is True
