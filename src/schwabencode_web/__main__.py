# SPDX-License-Identifier: EUPL-1.2
"""Einstiegspunkt `python -m schwabencode_web <web|worker|django-befehl …>` (A4), ohne die
HTTP-Befehle `runserver` und `testserver` von Django.

`web` führt die Vorbereitung aus 13 §1 aus und startet dann gunicorn mit dem Uvicorn-Worker
(01 §1, §5). `worker` wartet auf die Migrationen und startet dann den Procrastinate-Worker. Beide
prüfen vorher den Pfad der SSH-Steuerverbindung (B5a-2).
Jedes andere erste Argument geht an die Verwaltungsbefehle von Django (`migrate`, …), außer
`runserver` und `testserver`: Sie wären HTTP-Einstiege ohne den Schlagbaum aus `asgi.py` (01 §8),
der einzige HTTP-Einstieg ist `web`.
"""

import os
import sys
import time
from collections.abc import Callable, Sequence

EINSTELLUNGEN = "schwabencode_web.einstellungen"
WARTESCHLANGEN = ("ki", "deploy", "forgejo", "standard")
WORKER_GLEICHZEITIG = 8  # 13 §1, A463
# 01 §8: HTTP bedient nur `web`. Fester Text, er nennt kein Argument.
HTTP_BEFEHLE = ("runserver", "testserver")
HTTP_BEFEHL_VERWEIGERT = "Verweigert: Djangos HTTP-Server laufen nicht, HTTP bedient nur `web`."


def befehl(argumente: Sequence[str]) -> list[str]:
    """Die Befehlszeile, die für die Argumente ausgeführt wird."""
    if not argumente:
        raise SystemExit(
            "Aufruf: python -m schwabencode_web <web|worker|django-befehl …>"
            " (ohne runserver und testserver)"
        )
    art, *rest = argumente
    if art in HTTP_BEFEHLE:
        raise SystemExit(HTTP_BEFEHL_VERWEIGERT)
    if art == "web":
        return [
            "gunicorn",
            "schwabencode_web.asgi:application",
            "--worker-class",
            "uvicorn.workers.UvicornWorker",
            "--bind",
            ":8000",  # alle Schnittstellen im Container; keine IP im Quelltext (01 §6)
            *rest,
        ]
    if art == "worker":
        return [
            sys.executable,
            "-m",
            "django",
            "procrastinate",
            "worker",
            "--queues",
            ",".join(WARTESCHLANGEN),
            "--concurrency",  # 13 §1: 8 gleichzeitige Jobs; ohne Angabe nimmt Procrastinate 1
            str(WORKER_GLEICHZEITIG),
            *rest,
        ]
    return [sys.executable, "-m", "django", art, *rest]


# 13 §1 Schritt 4: `web` bereitet beim Start Datenbank, Cache-Tabelle und statische Dateien vor.
WEB_VORBEREITUNG: tuple[tuple[str, ...], ...] = (
    ("migrate", "--noinput"),
    ("createcachetable",),
    ("collectstatic", "--noinput"),
)


# 13 §1 Schritt 4: `worker` wartet, bis `web` migriert hat (A460).
MIGRATIONEN_TAKT_S = 2.0
MIGRATIONEN_GRENZE_S = 300.0


def startpruefung() -> None:
    """Passt der Socket der SSH-Steuerverbindung unter `TMPDIR` (B5a-2, A513, A459)? Sonst bricht
    der Start mit der Meldung des Kerns ab, statt erst beim ersten SSH-Lauf zu scheitern."""
    from schwabencode_kern import ssh

    try:
        ssh.steuerpfad_pruefen()
    except ssh.SshFehler as fehler:
        raise SystemExit(f"Start abgebrochen: {fehler}") from None


def offene_migrationen() -> int:
    """Zahl der noch nicht angewandten Migrationen aller Apps."""
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    ausfuehrer = MigrationExecutor(connection)
    return len(ausfuehrer.migration_plan(ausfuehrer.loader.graph.leaf_nodes()))


def auf_migrationen_warten(
    offen: Callable[[], int] = offene_migrationen,
    schlafen: Callable[[float], None] = time.sleep,
    uhr: Callable[[], float] = time.monotonic,
) -> None:
    """Wartet, bis keine Migration mehr offen ist. Eine noch nicht erreichbare Datenbank zählt als
    „noch nicht“. Nach `MIGRATIONEN_GRENZE_S` bricht der Start ab."""
    from django.db import DatabaseError

    ende = uhr() + MIGRATIONEN_GRENZE_S
    while True:
        try:
            if offen() == 0:
                return
        except DatabaseError:
            pass
        if uhr() >= ende:
            raise SystemExit(
                f"Start abgebrochen: Migrationen nach {MIGRATIONEN_GRENZE_S:.0f} s nicht durch"
            )
        schlafen(MIGRATIONEN_TAKT_S)


def wiederanlauf_einreihen() -> None:
    """03 Z.248: der Wiederanlauf auch beim Start des Workers; wartet er schon, genügt das."""
    from procrastinate import exceptions

    from schwabencode_web.laeufe import tasks

    try:
        tasks.wiederanlauf.defer()
    except exceptions.AlreadyEnqueued:
        pass


def main(argumente: Sequence[str]) -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", EINSTELLUNGEN)
    zeile = befehl(argumente)
    if argumente[0] in ("web", "worker"):
        startpruefung()
        import django

        django.setup()
    if argumente[0] == "web":
        from django.core.management import call_command

        for schritt in WEB_VORBEREITUNG:
            call_command(*schritt)
    if argumente[0] == "worker":
        auf_migrationen_warten()
        wiederanlauf_einreihen()
    os.execvp(zeile[0], zeile)


if __name__ == "__main__":
    main(sys.argv[1:])
