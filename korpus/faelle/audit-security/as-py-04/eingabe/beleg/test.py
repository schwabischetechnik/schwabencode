from buecherei import eingabe


def test_leere_isbn_wird_abgelehnt(v, bestand):
    werte = {"titel": "Momo", "autor": "Michael Ende", "isbn": ""}
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["personal"]).status == 400
