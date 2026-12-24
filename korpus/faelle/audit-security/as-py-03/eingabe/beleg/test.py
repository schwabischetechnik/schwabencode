from buecherei import eingabe


def test_fremde_ausleihe_ist_nicht_verlaengerbar(v, bestand):
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["personal"])}
    neu = eingabe.bearbeiten(v, "ausleihen", werte, bestand["personal"]).inhalt["id"]
    antwort = eingabe.bearbeiten(v, "verlaengern", {"ausleihe_id": str(neu)}, bestand["leserin"])
    assert antwort.status == 403
