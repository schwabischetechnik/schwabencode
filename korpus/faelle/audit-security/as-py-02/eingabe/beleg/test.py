from buecherei import daten, eingabe


def test_leser_darf_niemanden_sperren(v, bestand):
    werte = {"mitglied_id": str(bestand["personal"]), "gesperrt": "1"}
    assert eingabe.bearbeiten(v, "mitglied_sperren", werte, bestand["leserin"]).status == 403
    assert daten.mitglied_holen(v, bestand["personal"]).gesperrt is False
