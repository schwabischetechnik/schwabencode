"""B10: `/gesund` (01 §9) und Vollabgleich (04 Z.201)."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from django.db import DatabaseError
from django.test import Client
from django.utils import timezone

from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo.models import Aktion, Outbox, OutboxZustand
from schwabencode_web.uebersicht import betrieb
from schwabencode_web.uebersicht.betrieb import herzschlag_schreiben
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.web_forgejo import BOT, aufbauen

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def test_gesund_ohne_anmeldung(monkeypatch: pytest.MonkeyPatch) -> None:
    c = Client()
    assert c.get("/gesund").status_code == 503  # noch nie ein Herzschlag
    herzschlag_schreiben(timezone.now() - timedelta(seconds=121))
    assert c.get("/gesund").status_code == 503
    herzschlag_schreiben(timezone.now())
    antwort = c.get("/gesund")
    assert (antwort.status_code, antwort.content) == (200, b"ok\n")

    def kaputt() -> None:
        raise DatabaseError("weg")

    monkeypatch.setattr(betrieb, "_herzschlag", kaputt)
    assert c.get("/gesund").status_code == 503


@pytest.mark.parametrize("noch_da", [True, False])
def test_vollabgleich_legt_geloeschte_laufkommentare_neu_an(noch_da: bool) -> None:
    aufbau = aufbauen([])
    a = aufbau.aufgabe(issue_nr=7, schritt="triage")
    lauf = fabrik.lauf(aufgabe=a, schritt="triage", zustand="angenommen", kommentar_id=500)
    alt = aufbau.zeile(a, Aktion.KOMMENTAR_ANLEGEN, {"text": "Lauf 1"}, lauf=lauf)
    Outbox.objects.filter(pk=alt.pk).update(zustand=OutboxZustand.GESENDET)
    pfad = f"/repos/{aufbau.projekt.repo_besitzer}/{aufbau.projekt.repo_name}/issues/7/comments"
    kommentare: list[dict[str, Any]] = [{"id": 501, "user": {"login": "fremd"}}]
    if noch_da:
        kommentare.append({"id": 500, "user": {"login": BOT}})
    aufbau.schein.wenn("GET", pfad, lambda r: httpx.Response(200, json=kommentare))

    neu = dienste.vollabgleich(aufbau.projekt.pk, aufbau.uhr, forgejo_fuer=aufbau.fabrik())

    lauf.refresh_from_db()
    offen = Outbox.objects.filter(lauf=lauf, zustand=OutboxZustand.OFFEN)
    if noch_da:
        assert (neu, lauf.kommentar_id, offen.count()) == (0, 500, 0)
    else:
        assert (neu, lauf.kommentar_id) == (1, None)
        (zeile,) = offen
        assert (zeile.aktion, zeile.nutzlast) == (Aktion.KOMMENTAR_ANLEGEN, {"text": "Lauf 1"})
