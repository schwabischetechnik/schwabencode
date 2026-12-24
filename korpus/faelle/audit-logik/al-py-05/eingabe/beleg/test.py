from datetime import date

from buecherei import ausleihe


def test_konto_rechnet_drohende_gebuehr_zum_uebergebenen_tag(v, bestand):
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    assert ausleihe.konto(v, bestand["leserin"], date(2026, 3, 30))["drohend_cent"] == 50
