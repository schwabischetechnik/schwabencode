from buecherei import eingabe


def test_umlaute_zaehlen_als_ein_zeichen(v, bestand):
    werte = {"text": "Ü" * 60}
    assert eingabe.bearbeiten(v, "suchen", werte, bestand["leserin"]).status == 200
