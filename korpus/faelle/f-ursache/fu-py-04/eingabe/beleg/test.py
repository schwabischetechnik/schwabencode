from buecherei import eingabe


def test_neue_mitarbeiterin_hat_personalrechte(v, bestand):
    neu = eingabe.bearbeiten(v, "mitarbeiter_anlegen", {"name": "Clara"}, bestand["personal"])
    werte = {"titel": "Momo", "autor": "Michael Ende", "isbn": "9783522202107"}
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, neu.inhalt["id"]).status == 201
