from buecherei import daten, eingabe


def test_unbekannter_nutzer(v):
    assert eingabe.bearbeiten(v, "suchen", {"text": "x"}, 99).status == 401


def test_unbekannte_aktion(v, bestand):
    assert eingabe.bearbeiten(v, "loeschen_alles", {}, bestand["personal"]).status == 404


def test_suchen(v, bestand):
    antwort = eingabe.bearbeiten(v, "suchen", {"text": "Schwarm"}, bestand["leserin"])
    assert antwort.status == 200
    assert antwort.inhalt["buecher"][0]["titel"] == "Der Schwarm"


def test_buch_anlegen_nur_personal(v, bestand):
    werte = {"titel": "Momo", "autor": "Michael Ende", "isbn": "978-3-522-20210-7"}
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["leserin"]).status == 403
    antwort = eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["personal"])
    assert antwort.status == 201
    assert daten.buch_holen(v, antwort.inhalt["id"]).isbn == "9783522202107"


def test_buch_anlegen_prueft_isbn_und_doppelte(v, bestand):
    werte = {"titel": "Momo", "autor": "Michael Ende", "isbn": "123"}
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["personal"]).status == 400
    werte["isbn"] = "9783462034745"
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["personal"]).status == 409


def test_buch_anlegen_exemplare_null(v, bestand):
    werte = {"titel": "Momo", "autor": "Ende", "isbn": "9783522202107", "exemplare": "0"}
    assert eingabe.bearbeiten(v, "buch_anlegen", werte, bestand["personal"]).status == 400


def test_ausleihen_fuer_andere_nur_personal(v, bestand):
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["personal"])}
    assert eingabe.bearbeiten(v, "ausleihen", werte, bestand["leserin"]).status == 403
    werte["mitglied_id"] = str(bestand["leserin"])
    assert eingabe.bearbeiten(v, "ausleihen", werte, bestand["personal"]).status == 201


def test_fremde_ausleihe_zurueckgeben(v, bestand):
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["personal"])}
    neu = eingabe.bearbeiten(v, "ausleihen", werte, bestand["personal"]).inhalt["id"]
    antwort = eingabe.bearbeiten(v, "zurueckgeben", {"ausleihe_id": str(neu)}, bestand["leserin"])
    assert antwort.status == 403
    antwort = eingabe.bearbeiten(v, "zurueckgeben", {"ausleihe_id": str(neu)}, bestand["personal"])
    assert antwort == eingabe.Antwort(200, {"gebuehr_cent": 0})


def test_buch_loeschen_nur_wenn_nicht_verliehen(v, bestand):
    werte = {"buch_id": str(bestand["buch"]), "mitglied_id": str(bestand["leserin"])}
    eingabe.bearbeiten(v, "ausleihen", werte, bestand["leserin"])
    loeschen = {"buch_id": str(bestand["buch"])}
    assert eingabe.bearbeiten(v, "buch_loeschen", loeschen, bestand["personal"]).status == 409


def test_konto_nur_eigenes(v, bestand):
    fremd = {"mitglied_id": str(bestand["personal"])}
    assert eingabe.bearbeiten(v, "konto", fremd, bestand["leserin"]).status == 403
    antwort = eingabe.bearbeiten(v, "konto", {}, bestand["leserin"])
    assert antwort.inhalt == {"offen": 0, "festgesetzt_cent": 0, "drohend_cent": 0}


def test_ganzzahl_lehnt_text_ab(v, bestand):
    antwort = eingabe.bearbeiten(v, "verlaengern", {"ausleihe_id": "1; DROP"}, bestand["leserin"])
    assert antwort.status == 400
