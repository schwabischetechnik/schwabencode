"""B8: Seite „Betrieb“ (09 §4) und Herzschlag des Workers (02 §5)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from schwabencode_web.forgejo.models import Aktion, Outbox, OutboxZustand
from schwabencode_web.uebersicht.betrieb import herzschlag_schreiben
from schwabencode_web.uebersicht.models import Herzschlag
from tests.hilfen.web_seiten import angemeldet, besetzung
from tests.web.handlung_hilfen import aufgabe

pytestmark = [pytest.mark.db, pytest.mark.django_db]

URL = "/instanz/betrieb/"


@pytest.mark.parametrize("wer", ["admin", "leitung", "entwickler", "leser", "inaktiv"])
def test_nur_instanz_admins(wer: str) -> None:
    b = besetzung()
    antwort = angemeldet(b.nutzer(wer)).get(URL)
    assert antwort.status_code in (302, 403), antwort.status_code
    assert angemeldet(None).get(URL).status_code == 302  # zur Anmeldung


def test_seite_zeigt_herzschlag_outbox_und_abgleich() -> None:
    b = besetzung()
    c = angemeldet(b.instanz_admin)
    assert "kein Herzschlag" in c.get(URL).content.decode()
    herzschlag_schreiben(timezone.now())
    herzschlag_schreiben(timezone.now())  # eine Zeile, aktualisiert
    assert Herzschlag.objects.count() == 1
    a = aufgabe(b, "triage")
    Outbox.objects.create(
        projekt=b.projekt,
        aufgabe_id=a.id,
        aktion=Aktion.KOMMENTAR_ANLEGEN,
        nutzlast={},
        schluessel="b8-1",
        folge=1,
        zustand=OutboxZustand.GESCHEITERT,
        naechster_versuch_am=timezone.now(),
        letzter_fehler="HTTP 500 von Forgejo",
    )
    seite = c.get(URL).content.decode()
    assert 'id="herzschlag"' in seite and "läuft" in seite
    assert 'id="warteschlangen"' in seite and 'id="abgleich"' in seite
    assert b.projekt.kurz in seite
    assert "gescheitert" in seite and "HTTP 500 von Forgejo" in seite


def test_alter_herzschlag_gilt_als_stehend() -> None:
    b = besetzung()
    herzschlag_schreiben(timezone.now() - timedelta(minutes=5))
    seite = angemeldet(b.instanz_admin).get(URL).content.decode()
    assert "kein Herzschlag" in seite
