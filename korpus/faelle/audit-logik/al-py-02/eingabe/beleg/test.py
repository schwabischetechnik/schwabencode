from datetime import date

import pytest
from buecherei import ausleihe, daten


def test_sechste_ausleihe_wird_abgelehnt(v, bestand):
    for i in range(ausleihe.MAX_AUSLEIHEN):
        buch = daten.buch_anlegen(v, f"Band {i}", "Autor", f"978111111111{i}")
        ausleihe.ausleihen(v, buch, bestand["leserin"], date(2026, 3, 1))
    with pytest.raises(ausleihe.AusleihFehler):
        ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
