# SPDX-License-Identifier: EUPL-1.2
"""Handlungen eines Menschen am Forgejo-Ausgang (04 §6, 09 §3).

`erneut_senden`: Eine gescheiterte Outbox-Zeile wird wieder `offen`, `versuche` 0 und sofort
fällig. Nach dem Commit wird `outbox_senden` eingereiht. Eine gescheiterte `issue_anlegen` gibt
damit den Weg frei, und die wartenden Zeilen der Aufgabe folgen in ihrer Reihenfolge (A674 Fall b).
Eine nach dem Scheitern pausierte Aufgabe bleibt pausiert; fortgesetzt wird sie wie jede Pause
(A647). `forgejo/dienste.py` bleibt dafür unverändert.
"""

from typing import Any

from django.db import transaction

from schwabencode_kern.rollen import Aktion
from schwabencode_kern.schnittstellen import Uhr
from schwabencode_web import rechte
from schwabencode_web.forgejo.models import Aktion as OutboxAktion
from schwabencode_web.forgejo.models import Outbox, OutboxZustand
from schwabencode_web.forgejo.tasks import outbox_senden_einreihen


class NichtGescheitert(Exception):
    """Die Zeile ist nicht `gescheitert`: erneut senden geht nur bei gescheiterten Zeilen."""


class Ueberholt(NichtGescheitert):
    """Eine jüngere Zeile derselben Aufgabe setzt denselben Stand (Etiketten, Beschreibung, offen
    oder geschlossen) schon: Die alte erneut zu senden, schriebe einen veralteten Stand, den der
    Abgleich als Änderung von Hand zurücksetzen würde (Soll = jüngste nicht gescheiterte Zeile)."""


# Zeilen, die einen Stand des Issues setzen statt etwas hinzuzufügen; Kommentare und issue_anlegen
# überholt keine jüngere Zeile.
STANDZEILEN = (
    OutboxAktion.ETIKETTEN_SETZEN,
    OutboxAktion.ISSUE_AENDERN,
    OutboxAktion.ISSUE_SCHLIESSEN,
    OutboxAktion.ISSUE_OEFFNEN,
)
OFFEN_ODER_ZU = (OutboxAktion.ISSUE_SCHLIESSEN, OutboxAktion.ISSUE_OEFFNEN)


def _ueberholt(zeile: Outbox) -> bool:
    if zeile.aktion not in STANDZEILEN or zeile.aufgabe_id is None:
        return False
    gleiche = OFFEN_ODER_ZU if zeile.aktion in OFFEN_ODER_ZU else (zeile.aktion,)
    juengere = Outbox.objects.filter(
        aufgabe_id=zeile.aufgabe_id, folge__gt=zeile.folge, aktion__in=gleiche
    ).exclude(zustand=OutboxZustand.GESCHEITERT)
    return juengere.exists()


def erneut_senden(nutzer: Any, zeile_id: int, uhr: Uhr) -> Outbox:
    """Prüft das Recht selbst (09 §3: die Prüfung nur in der Ansicht genügt nicht)."""
    with transaction.atomic():
        zeile = (
            Outbox.objects.select_for_update(of=("self",))
            .select_related("projekt")
            .get(pk=zeile_id)
        )
        rechte.verlangen(nutzer, zeile.projekt, Aktion.OUTBOX_ERNEUT_SENDEN)
        if zeile.zustand != OutboxZustand.GESCHEITERT:
            raise NichtGescheitert(zeile.zustand)
        if _ueberholt(zeile):
            raise Ueberholt(zeile.aktion)
        zeile.zustand = OutboxZustand.OFFEN
        zeile.versuche = 0
        zeile.naechster_versuch_am = uhr.jetzt()
        zeile.letzter_fehler = ""
        zeile.save(
            update_fields=[
                "zustand",
                "versuche",
                "naechster_versuch_am",
                "letzter_fehler",
                "geaendert_am",
            ]
        )
        # Wie `dienste.outbox_anlegen`: Ein Fehler beim Einreihen nimmt die Zeile nicht zurück,
        # der Takt alle 30 Sekunden sendet sie ohnehin.
        transaction.on_commit(outbox_senden_einreihen, robust=True)
    return zeile
