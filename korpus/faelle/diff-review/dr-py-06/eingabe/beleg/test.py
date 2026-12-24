from datetime import date

from buecherei import ausleihe, gebuehren


def test_drohende_gebuehr_hat_eine_obergrenze(v, bestand):
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    stand = ausleihe.konto(v, bestand["leserin"], date(2026, 12, 1))
    assert stand["drohend_cent"] == gebuehren.HOECHSTGEBUEHR_CENT
