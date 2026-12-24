from datetime import date

from buecherei import gebuehren


def test_faelligkeitstag_ist_puenktlich():
    assert gebuehren.mahngebuehr_cent(date(2026, 3, 29), date(2026, 3, 29)) == 0
    assert gebuehren.mahngebuehr_cent(date(2026, 3, 29), date(2026, 3, 30)) == 50
