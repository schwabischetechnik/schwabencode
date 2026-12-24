from buecherei import eingabe


def test_sortierung_nur_aus_erlaubten_spalten(v, bestand):
    werte = {"text": "Schwarm", "sortierung": "(SELECT name FROM mitglied)"}
    assert eingabe.bearbeiten(v, "suchen", werte, bestand["leserin"]).status == 400
