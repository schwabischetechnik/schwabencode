from buecherei import eingabe


def test_leser_sieht_kein_fremdes_konto(v, bestand):
    werte = {"mitglied_id": str(bestand["personal"])}
    assert eingabe.bearbeiten(v, "konto", werte, bestand["leserin"]).status == 403
