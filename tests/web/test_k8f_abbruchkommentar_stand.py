# SPDX-License-Identifier: EUPL-1.2
"""K8f am echten Speicher (Codex K8e Befund 1): Der Kommentar eines Laufs, der beim Verlassen des
Schritts abgebrochen wird, trägt den Stand NACH der Wirkung (04 Z.122: „der Stand der Aufgabe nach
der Wirkung dieses Laufs“). Die Wiederherstellung liest den jüngsten Kommentar mit `stand`
(04 Z.214). Gegen PostgreSQL."""

from datetime import UTC, datetime
from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern.dienst import Akteur, Dienst
from schwabencode_kern.kette import Aufgabe
from schwabencode_kern.zustand import LaufArt, LaufZustand, Rolle
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.ausgabe import voll

pytestmark = pytest.mark.db

LEITUNG = Akteur(Rolle.LEITUNG)
ANNA = "anna"
JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


class FesteUhr:
    def jetzt(self) -> datetime:
        return JETZT

    def schlafen(self, sekunden: float) -> None:
        return None


@pytest.fixture
def sp(db: None) -> DjangoSpeicher:
    p = fabrik.projekt(eingerichtet_am=timezone.now())
    fabrik.nutzer(ANNA)
    return DjangoSpeicher(p, FesteUhr())


def _kern(schluessel: str) -> dict[str, Any]:
    zeile = Outbox.objects.get(nutzlast__kern__schluessel=schluessel)
    kern: dict[str, Any] = zeile.nutzlast["kern"]
    return kern


def test_abbruchkommentar_traegt_den_neuen_stand(sp: DjangoSpeicher) -> None:
    """Triage-Ergebnis mit neuer Sperrliste, ein zweiter Triage-Lauf wartet, annehmen: Der
    Abbruchkommentar des zweiten Laufs ist der jüngste angelegte Kommentar und trägt die neue
    Sperrliste."""
    d = Dienst(sp, projekt_kurz=sp.projektzeile.kurz, ki_wege=frozenset({"triage"}))
    a = sp.aufgabe_neu(
        Aufgabe(id=0, schritt="triage", issue_nr=5, angelegt_von=ANNA, projekt=sp.projektzeile.kurz)
    )
    assert a.sperrliste == ()
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, ANNA, modellprofil="klein")
    erst = sp.laeufe(a.id)[-1]
    assert d.lauf_begonnen(a.id, erst.id, JETZT)
    d.lauf_ergebnis(a.id, erst.id, voll("triage", sperrliste=["datenbank"]))
    d.lauf_starten(LEITUNG, a.id, LaufArt.KI, ANNA, modellprofil="klein")
    zweit = sp.laeufe(a.id)[-1]
    assert zweit.zustand is LaufZustand.WARTEND

    d.annehmen(LEITUNG, a.id, erst.id, nutzer=ANNA)

    assert sp.aufgabe_sperren(a.id).sperrliste == ("datenbank",)
    abbruch = _kern(f"kommentar:{zweit.id}:abgebrochen")
    assert abbruch["zustand"] == LaufZustand.ABGEBROCHEN
    assert abbruch["stand"]["sperrliste"] == ["datenbank"]
    angelegt = Outbox.objects.filter(
        aktion="kommentar_anlegen", nutzlast__kern__stand__isnull=False
    ).order_by("id")
    letzte = angelegt.last()
    assert letzte is not None
    assert letzte.nutzlast["kern"]["schluessel"] == f"kommentar:{zweit.id}:abgebrochen"
