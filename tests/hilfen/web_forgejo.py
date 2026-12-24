"""Aufbau für die Tests der Forgejo-Dienste (W2): ein eingerichtetes Projekt mit verschlüsselter
Forgejo-Verbindung, ein Projekt-Admin, ein Instanz-Admin, ein Schein-Forgejo und eine feste Uhr.

Keine Anfrage verlässt den Prozess: `forgejo_fuer` bekommt immer den Schein-Transport.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import partial
from typing import Any

import httpx
import pytest

from schwabencode_kern import forgejo
from schwabencode_web.aufgaben.models import Aufgabe
from schwabencode_web.forgejo import dienste, uebergabe
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.geheimnisse import verschluesseln
from schwabencode_web.projekte.models import Projekt, Rolle, Verbindung
from tests.hilfen import web_fabrik as fabrik
from tests.hilfen.forgejo_schein import ScheinForgejo, seiten
from tests.hilfen.uhr import FestUhr

GEHEIMNISSE = {"kommentar_token": "kommentar-wert-zum-test", "code_token": "code-wert-zum-test"}
EINSTELLUNGEN = {"basis_url": "https://forgejo.example.org", "bot_name": "schwabencode-bot"}
BOT = "schwabencode-bot"
ETIKETTEN = [
    {"id": 1, "name": "schwabencode"},
    {"id": 2, "name": "kette/haupt"},
    {"id": 3, "name": "schritt/chat"},
    {"id": 4, "name": "pausiert"},
    {"id": 5, "name": "wartet-auf-mensch"},
]


def forgejo_verbindung(**einstellungen: Any) -> Verbindung:
    return fabrik.verbindung(
        "forgejo",
        einstellungen={**EINSTELLUNGEN, **einstellungen},
        geheimnisse=verschluesseln(GEHEIMNISSE),
    )


def antwort(
    status: int, daten: Any = None, **kopf: str
) -> Callable[[httpx.Request], httpx.Response]:
    return lambda r: httpx.Response(status, json=daten if daten is not None else {}, headers=kopf)


@dataclass
class Aufbau:
    uhr: FestUhr
    schein: ScheinForgejo
    projekt: Projekt
    projekt_admin: Nutzer
    instanz_admin: Nutzer
    ereignisse: list[forgejo.EreignisReaktion] = field(default_factory=list)

    def fabrik(self) -> Callable[[Verbindung], forgejo.Forgejo]:
        return partial(dienste.forgejo_fuer, uhr=self.uhr, transport=self.schein.transport())

    def senden(self) -> dienste.Versandbericht:
        return dienste.outbox_senden_einmal(self.uhr, forgejo_fuer=self.fabrik())

    def abgleich(self, projekt: Projekt | None = None) -> str:
        pk = (projekt or self.projekt).pk
        return dienste.abgleich(pk, self.uhr, forgejo_fuer=self.fabrik())

    def aufgabe(self, **werte: Any) -> Aufgabe:
        werte.setdefault("projekt", self.projekt)
        return fabrik.aufgabe(**werte)

    def zeile(self, aufgabe: Aufgabe, aktion: str, nutzlast: dict[str, Any], **kw: Any) -> Outbox:
        zeile = dienste.outbox_anlegen(
            projekt=aufgabe.projekt,
            aufgabe=aufgabe,
            aktion=aktion,
            nutzlast=nutzlast,
            jetzt=self.uhr.jetzt(),
            **kw,
        )
        assert zeile is not None
        return zeile

    def bis_faellig(self, zeile: Outbox) -> None:
        zeile.refresh_from_db()
        self.uhr.zeit = max(self.uhr.zeit, zeile.naechster_versuch_am)


def aufbauen(ereignisse: list[forgejo.EreignisReaktion]) -> Aufbau:
    """Projekt eingerichtet und aktiv; Forgejo kennt die Etiketten und legt Issue 7 an."""
    uhr = FestUhr()
    # Vorgabe für alle übrigen Anfragen: Erfolg mit einer Kommentar-ID (Kommentar anlegen).
    schein = ScheinForgejo(vorgabe=lambda r: httpx.Response(201, json={"id": 500}))
    projekt = fabrik.projekt(
        forgejo=forgejo_verbindung(), eingerichtet_am=uhr.jetzt() - timedelta(days=1)
    )
    projekt_admin = fabrik.nutzer()
    Rolle.objects.create(projekt=projekt, nutzer=projekt_admin, rolle="admin")
    Rolle.objects.create(projekt=projekt, nutzer=fabrik.nutzer(), rolle="entwickler")
    instanz_admin = fabrik.nutzer(ist_instanz_admin=True)
    pfad = f"/repos/{projekt.repo_besitzer}/{projekt.repo_name}"
    schein.wenn("GET", f"{pfad}/labels", seiten(ETIKETTEN))
    schein.wenn("POST", f"{pfad}/issues", antwort(201, {"number": 7, "id": 70}))
    schein.wenn("GET", f"{pfad}/issues", seiten([]))
    schein.wenn("GET", f"{pfad}/issues/comments", seiten([]))
    return Aufbau(uhr, schein, projekt, projekt_admin, instanz_admin, ereignisse)


def repo_pfad(projekt: Projekt) -> str:
    return f"/repos/{projekt.repo_besitzer}/{projekt.repo_name}"


def aufbau_mit_aufzeichnung(monkeypatch: pytest.MonkeyPatch) -> Aufbau:
    """Für die Fixture `aufbau` der Testdateien: die Übergabestelle an den Kern wird
    aufgezeichnet statt protokolliert (A420)."""
    ereignisse: list[forgejo.EreignisReaktion] = []
    monkeypatch.setattr(uebergabe, "ereignis_an_kern", ereignisse.append)
    return aufbauen(ereignisse)
