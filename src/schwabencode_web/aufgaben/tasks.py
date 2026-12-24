# SPDX-License-Identifier: EUPL-1.2
"""Jobs der App `aufgaben` in der Warteschlange `standard` (01 §4).

- `zweig_vorbereiten(aufgabe_id)`: Arbeitszweig nach der Freigabe (03 Z.122). Eingereiht vom
  Speicher in derselben Transaktion, in der die Freigabe `zweig` setzt (A692). `queueing_lock`
  je Aufgabe (höchstens einer wartend), `lock` je Spiegel des Projekts: Zwei Jobs desselben
  Projekts schreiben nie zugleich in ein bare-Repo. Vorübergehende Fehler (Netz, Sperre des
  Schutzschalters, git) werden mit wachsendem Abstand wiederholt, eine Ablehnung nicht (A696).
"""

from django.db import transaction
from procrastinate import RetryStrategy, exceptions
from procrastinate.contrib.django import app

from schwabencode_kern import forgejo, git
from schwabencode_web.aufgaben import zweig

WARTESCHLANGE = "standard"
WIEDERHOLUNG = RetryStrategy(
    max_attempts=6,
    exponential_wait=10,
    retry_exceptions={git.GitFehler, forgejo.Voruebergehend, forgejo.Gesperrt},
)


@app.task(name="aufgaben.zweig_vorbereiten", queue=WARTESCHLANGE, retry=WIEDERHOLUNG)
def zweig_vorbereiten(aufgabe_id: int) -> None:
    zweig.vorbereiten(aufgabe_id)


def spiegel_sperre(projekt_id: int) -> str:
    return f"spiegel-{projekt_id}"


def zweig_vorbereiten_einreihen(aufgabe_id: int, projekt_id: int) -> None:
    """In der laufenden Transaktion. Der Savepoint hält sie benutzbar, wenn die Datenbank einen
    zweiten wartenden Job ablehnt; der wartende bereitet ohnehin vor."""
    try:
        with transaction.atomic():
            zweig_vorbereiten.configure(
                lock=spiegel_sperre(projekt_id),
                queueing_lock=f"zweig-vorbereiten-{aufgabe_id}",
            ).defer(aufgabe_id=aufgabe_id)
    except exceptions.AlreadyEnqueued:
        pass
