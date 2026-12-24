from datetime import date

from buecherei import ausleihe, daten, eingabe


def test_festgesetzte_gebuehren_bleiben_beim_loeschen_erhalten(v, bestand):
    a = ausleihe.ausleihen(v, bestand["buch"], bestand["leserin"], date(2026, 3, 1))
    ausleihe.zurueckgeben(v, a, date(2026, 3, 31))
    eingabe.bearbeiten(v, "buch_loeschen", {"buch_id": str(bestand["buch"])}, bestand["personal"])
    assert daten.gebuehren_summe(v, bestand["leserin"]) == 100
