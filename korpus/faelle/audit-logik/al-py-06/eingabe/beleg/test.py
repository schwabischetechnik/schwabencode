from datetime import date

import pytest
from buecherei import ausleihe, daten


def test_uebertragen_an_gesperrtes_mitglied_wird_abgelehnt(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    daten.mitglied_sperren(v, bestand["personal"], True)
    with pytest.raises(ausleihe.AusleihFehler):
        ausleihe.uebertragen(v, a, bestand["personal"], date(2026, 3, 2))
