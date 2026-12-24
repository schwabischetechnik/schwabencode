from datetime import date

import pytest
from buecherei import ausleihe


def test_meldung_nennt_die_gebuehren(v, bestand):
    ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    zweite = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 4, 10))
    with pytest.raises(ausleihe.AusleihFehler, match="Gebühren"):
        ausleihe.verlaengern(v, zweite, date(2026, 4, 18))
