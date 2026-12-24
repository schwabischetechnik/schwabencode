from buecherei import daten, eingabe


def test_eilausleihe_beachtet_die_sperre(v, bestand):
    daten.mitglied_sperren(v, bestand["leserin"], True)
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["leserin"]), "eilig": "1"}
    assert eingabe.bearbeiten(v, "ausleihen", werte, bestand["leserin"]).status == 409
