# SPDX-License-Identifier: EUPL-1.2
"""Jobs der App `forgejo` in der Warteschlange `forgejo` (01 §4, 04 §6, §9).

- `outbox_senden`: nach jedem Commit mit neuen Outbox-Zeilen und alle 30 Sekunden. Es läuft nie
  mehr als einer zugleich (`lock`), und es wartet höchstens einer (`queueing_lock`).
- `abgleich(projekt_id)`: je Projekt höchstens einer wartend und einer laufend.
- `abgleich_planen`: alle 10 Sekunden; reiht die Projekte ein, deren Abgleich nach
  `SC_ABGLEICH_TAKT_S` fällig ist (A432).

Ein schon wartender Job (`AlreadyEnqueued`) ist kein Fehler: Er sendet bzw. gleicht ohnehin ab.
"""

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from procrastinate import exceptions
from procrastinate.contrib.django import app

from schwabencode_web.forgejo import dienste
from schwabencode_web.projekte.models import Projekt

WARTESCHLANGE = "forgejo"
SENDEN_SPERRE = "forgejo-outbox"


@app.periodic(cron="* * * * * */30", periodic_id="outbox_senden")
@app.task(
    name="forgejo.outbox_senden",
    queue=WARTESCHLANGE,
    lock=SENDEN_SPERRE,
    queueing_lock=SENDEN_SPERRE,
)
def outbox_senden(timestamp: int | None = None) -> None:
    dienste.outbox_senden_einmal(dienste.SystemUhr())


@app.task(name="forgejo.abgleich", queue=WARTESCHLANGE)
def abgleich(projekt_id: int) -> None:
    dienste.abgleich(projekt_id, dienste.SystemUhr())


@app.periodic(cron="* * * * * */10", periodic_id="abgleich_planen")
@app.task(
    name="forgejo.abgleich_planen",
    queue=WARTESCHLANGE,
    queueing_lock="forgejo-abgleich-planen",
)
def abgleich_planen(timestamp: int | None = None) -> None:
    for projekt_id in dienste.faellige_abgleiche(timezone.now(), settings.SC_ABGLEICH_TAKT_S):
        abgleich_einreihen(projekt_id)


@app.periodic(cron="23 3 * * *", periodic_id="vollabgleich")
@app.task(name="forgejo.vollabgleich", queue=WARTESCHLANGE, queueing_lock="forgejo-vollabgleich")
def vollabgleich(timestamp: int | None = None) -> None:
    """04 Z.201: einmal am Tag je Projekt, nacheinander."""
    for projekt_id in Projekt.objects.filter(aktiv=True).values_list("pk", flat=True):
        dienste.vollabgleich(projekt_id, dienste.SystemUhr())


def outbox_senden_einreihen() -> None:
    """Reiht `outbox_senden` ein. Der Savepoint hält eine umgebende Transaktion benutzbar, wenn
    die Datenbank den zweiten wartenden Job ablehnt."""
    try:
        with transaction.atomic():
            outbox_senden.defer()
    except exceptions.AlreadyEnqueued:
        pass


def abgleich_einreihen(projekt_id: int) -> None:
    sperre = f"forgejo-abgleich-{projekt_id}"
    try:
        with transaction.atomic():
            abgleich.configure(lock=sperre, queueing_lock=sperre).defer(projekt_id=projekt_id)
    except exceptions.AlreadyEnqueued:
        pass
