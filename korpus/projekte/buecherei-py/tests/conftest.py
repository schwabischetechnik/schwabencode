import pytest
from buecherei import daten


@pytest.fixture
def v():
    verbindung = daten.verbinden()
    yield verbindung
    verbindung.close()


@pytest.fixture
def bestand(v):
    """Ein Buch mit zwei Exemplaren, eine Leserin, ein Mitarbeiter."""
    buch = daten.buch_anlegen(v, "Der Schwarm", "Frank Schätzing", "9783462034745", 2)
    leserin = daten.mitglied_anlegen(v, "Anna")
    personal = daten.mitglied_anlegen(v, "Bernd", "personal")
    return {"buch": buch, "leserin": leserin, "personal": personal}
