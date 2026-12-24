from buecherei import eingabe


def test_leeres_feld_zeigt_eigenes_konto(v, bestand):
    antwort = eingabe.bearbeiten(v, "konto", {"mitglied_id": ""}, bestand["leserin"])
    assert antwort.status == 200
