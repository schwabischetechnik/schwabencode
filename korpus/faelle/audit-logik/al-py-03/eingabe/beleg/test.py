from buecherei import eingabe


def test_doppelte_rueckgabe_wird_als_konflikt_gemeldet(v, bestand):
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["leserin"])}
    neu = eingabe.bearbeiten(v, "ausleihen", werte, bestand["leserin"]).inhalt["id"]
    rueckgabe = {"ausleihe_id": str(neu)}
    assert eingabe.bearbeiten(v, "zurueckgeben", rueckgabe, bestand["leserin"]).status == 200
    assert eingabe.bearbeiten(v, "zurueckgeben", rueckgabe, bestand["leserin"]).status == 409
