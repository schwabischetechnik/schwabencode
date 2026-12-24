from datetime import date

import pytest
from buecherei import gebuehren
from buecherei.daten import Ausleihe

FAELLIG = date(2026, 3, 29)


@pytest.mark.parametrize(
    ("zurueck", "cent"),
    [
        (date(2026, 3, 28), 0),
        (FAELLIG, 0),
        (date(2026, 3, 30), 50),
        (date(2026, 4, 8), 500),
        (date(2026, 6, 1), 1500),
    ],
)
def test_mahngebuehr(zurueck, cent):
    assert gebuehren.mahngebuehr_cent(FAELLIG, zurueck) == cent


def test_personal_zahlt_nichts():
    assert gebuehren.mahngebuehr_cent(FAELLIG, date(2026, 5, 1), "personal") == 0


def test_offene_gebuehren_nur_fuer_offene_ausleihen():
    offen = Ausleihe(1, 1, 1, date(2026, 3, 1), FAELLIG, None, 0, 0)
    zu = Ausleihe(2, 1, 1, date(2026, 3, 1), FAELLIG, date(2026, 4, 1), 0, 150)
    assert gebuehren.offene_gebuehren_cent([offen, zu], date(2026, 4, 2)) == 200


@pytest.mark.parametrize(
    ("cent", "text"), [(0, "0,00 €"), (5, "0,05 €"), (1250, "12,50 €"), (-75, "-0,75 €")]
)
def test_als_euro(cent, text):
    assert gebuehren.als_euro(cent) == text
