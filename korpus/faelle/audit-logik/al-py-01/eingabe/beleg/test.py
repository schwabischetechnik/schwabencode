from datetime import date

from buecherei import gebuehren


def test_ein_tag_verspaetung_kostet_fuenfzig_cent():
    assert gebuehren.mahngebuehr_cent(date(2026, 3, 29), date(2026, 3, 30)) == 50
