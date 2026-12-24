from buecherei import daten, eingabe


def test_gesperrtes_mitglied_ergibt_konflikt(v, bestand):
    daten.mitglied_sperren(v, bestand["leserin"], True)
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["leserin"])}
    assert eingabe.bearbeiten(v, "ausleihen", werte, bestand["leserin"]).status == 409
