import sqlite3
from datetime import date

import pytest
from buecherei import daten


def test_buch_anlegen_und_holen(v):
    buch_id = daten.buch_anlegen(v, "Momo", "Michael Ende", "9783522202107")
    buch = daten.buch_holen(v, buch_id)
    assert buch == daten.Buch(buch_id, "Momo", "Michael Ende", "9783522202107", 1)


def test_isbn_ist_eindeutig(v):
    daten.buch_anlegen(v, "Momo", "Michael Ende", "9783522202107")
    with pytest.raises(sqlite3.IntegrityError):
        daten.buch_anlegen(v, "Momo II", "Michael Ende", "9783522202107")


def test_suche_findet_titel_und_autor(v):
    daten.buch_anlegen(v, "Momo", "Michael Ende", "9783522202107")
    daten.buch_anlegen(v, "Krabat", "Otfried Preußler", "9783522202008")
    assert [b.titel for b in daten.buecher_suchen(v, "Ende")] == ["Momo"]
    assert [b.titel for b in daten.buecher_suchen(v, "a")] == ["Krabat", "Momo"]


def test_suche_behandelt_anfuehrungszeichen_als_text(v):
    daten.buch_anlegen(v, "Momo", "Michael Ende", "9783522202107")
    assert daten.buecher_suchen(v, "' OR '1'='1") == []


def test_offene_ausleihen_und_abschluss(v, bestand):
    a = daten.ausleihe_anlegen(
        v, bestand["buch"], bestand["leserin"], date(2026, 3, 1), date(2026, 3, 29)
    )
    assert daten.verliehene_exemplare(v, bestand["buch"]) == 1
    assert [x.id for x in daten.offene_ausleihen(v, bestand["leserin"])] == [a]
    daten.ausleihe_abschliessen(v, a, date(2026, 3, 30), 50)
    assert daten.offene_ausleihen(v) == []
    assert daten.ausleihe_holen(v, a).zurueck_am == date(2026, 3, 30)
    assert daten.gebuehren_summe(v, bestand["leserin"]) == 50


def test_mitglied_sperren(v, bestand):
    daten.mitglied_sperren(v, bestand["leserin"], True)
    assert daten.mitglied_holen(v, bestand["leserin"]).gesperrt is True
    daten.mitglied_sperren(v, bestand["leserin"], False)
    assert daten.mitglied_holen(v, bestand["leserin"]).gesperrt is False


def test_verlaengern_zaehlt_hoch(v, bestand):
    a = daten.ausleihe_anlegen(
        v, bestand["buch"], bestand["leserin"], date(2026, 3, 1), date(2026, 3, 29)
    )
    daten.ausleihe_verlaengern(v, a, date(2026, 4, 12))
    gelesen = daten.ausleihe_holen(v, a)
    assert (gelesen.faellig_am, gelesen.verlaengert) == (date(2026, 4, 12), 1)
