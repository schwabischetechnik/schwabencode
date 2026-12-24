# SPDX-License-Identifier: EUPL-1.2
"""Die Datenbankverbindungen der synchronen Jobs im Worker: Obergrenze und Alterung (A542).

Synchrone Jobs laufen in den Pool-Threads von asgiref (A540), und Django öffnet je Thread eine
eigene Verbindung. Ohne Request-Zyklus schließt sie niemand. Das übernimmt die Middleware
`close_db_connections` der `DjangoApp` von Procrastinate vor und nach jedem Job, an genau einer
Stelle. Die Tests laufen über den echten Worker, mit einem Konnektor im Speicher. Die Gegenprobe mit
einer nackten `procrastinate.App` zeigt, dass die Messung den Unterschied sieht.
"""

import asyncio
import inspect
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import procrastinate
import psycopg
import pytest
from django.db import connection
from procrastinate.contrib.django import DjangoApp, db_cleanup
from procrastinate.contrib.django import app as echte_app
from procrastinate.testing import InMemoryConnector

from schwabencode_web.__main__ import WORKER_GLEICHZEITIG as GLEICHZEITIG
from schwabencode_web.aufgaben import tasks as aufgaben_tasks
from schwabencode_web.aufgaben import zweig
from schwabencode_web.forgejo import dienste
from schwabencode_web.forgejo import tasks as forgejo_tasks
from schwabencode_web.laeufe import platz
from schwabencode_web.laeufe import tasks as laeufe_tasks
from schwabencode_web.projekte import einrichtung
from schwabencode_web.projekte import tasks as projekte_tasks

pytestmark = [pytest.mark.db, pytest.mark.django_db(transaction=True)]

# Der Standard-ThreadPool der Schleife, den asgiref mit `thread_sensitive=False` nimmt (A540, A542).
POOL = min(32, (os.process_cpu_count() or 1) + 4)
FRIST_S = 5.0

AppFabrik = Callable[[], procrastinate.App]


def _django_app() -> procrastinate.App:
    return DjangoApp(connector=InMemoryConnector())


def _nackte_app() -> procrastinate.App:
    return procrastinate.App(connector=InMemoryConnector())


def _zaehler() -> psycopg.Connection[Any]:
    """Eine eigene Verbindung zur Testdatenbank, die sich beim Zählen selbst ausnimmt."""
    s = connection.settings_dict
    teile = {
        "dbname": s["NAME"],
        "user": s["USER"],
        "password": s["PASSWORD"],
        "host": s["HOST"],
        "port": s["PORT"],
    }
    return psycopg.connect(autocommit=True, **{k: v for k, v in teile.items() if v})


# Nur Verbindungen von Clients: ein Autovacuum-Worker auf der Testdatenbank zählt nicht mit.
VERBUNDEN = (
    "SELECT {was} FROM pg_stat_activity WHERE datname = current_database() "
    "AND backend_type = 'client backend' AND pid <> {ohne}"
)


def _aktive(zaehler: psycopg.Connection[Any]) -> set[int]:
    sql = VERBUNDEN.format(was="pid", ohne="pg_backend_pid()")
    return {pid for (pid,) in zaehler.execute(sql).fetchall()}


def _warten_bis_weg(
    zaehler: psycopg.Connection[Any], pids: set[int], frist: float = FRIST_S
) -> set[int]:
    """Die pids aus `pids`, die nach der Frist noch verbunden sind. Ein Backend verlässt
    `pg_stat_activity` erst kurz nach dem Schließen auf der Client-Seite."""
    ende = time.monotonic() + frist
    while (uebrig := pids & _aktive(zaehler)) and time.monotonic() < ende:
        time.sleep(0.05)
    return uebrig


def _beenden(zaehler: psycopg.Connection[Any], pids: set[int]) -> None:
    """Liegen gebliebene Verbindungen der Gegenprobe beenden, damit die Testdatenbank frei wird."""
    for pid in pids:
        zaehler.execute("SELECT pg_terminate_backend(%s)", [pid])
    _warten_bis_weg(zaehler, pids)


async def _worker(app: procrastinate.App, gleichzeitig: int) -> None:
    await app.run_worker_async(
        concurrency=gleichzeitig, wait=False, install_signal_handlers=False, listen_notify=False
    )


class _Messung:
    def __init__(self) -> None:
        self.vorher: set[int] = set()
        self.nachher: set[int] = set()
        self.jobs: list[tuple[int, int, int]] = []  # (Thread, pid, verbundene Backends)

    @property
    def pids(self) -> set[int]:
        return {pid for _, pid, _ in self.jobs}

    @property
    def threads(self) -> set[int]:
        return {t for t, _, _ in self.jobs}

    @property
    def hoechststand(self) -> int:
        return max(n for _, _, n in self.jobs)


def _viele_jobs(fabrik: AppFabrik, anzahl: int, warten: bool) -> _Messung:
    """Messung (a): `anzahl` Jobs über den Worker mit 8 Plätzen. Gezählt wird nachher noch in
    derselben Schleife, solange die Pool-Threads leben. Mit dem Ende der Schleife sterben sie, und
    der GC räumte ihre Verbindungen ab, was das Liegenbleiben verdecken würde."""
    app = fabrik()
    messung = _Messung()
    zaehler = _zaehler()
    eigene_pid = zaehler.info.backend_pid

    @app.task(queue="standard", name="messung_a")
    def arbeit(nr: int) -> None:
        with connection.cursor() as c:
            c.execute("SELECT pg_backend_pid(), pg_sleep(0.05)")
            pid = c.fetchone()[0]
            c.execute(VERBUNDEN.format(was="count(*)", ohne="%s"), [eigene_pid])
            n = c.fetchone()[0]
        messung.jobs.append((threading.get_ident(), pid, n))

    async def lauf() -> None:
        await app.open_async()
        try:
            for nr in range(anzahl):
                await arbeit.defer_async(nr=nr)
            await _worker(app, GLEICHZEITIG)
            if warten:
                _warten_bis_weg(zaehler, messung.pids)
            else:
                time.sleep(0.3)
            messung.nachher = _aktive(zaehler)
        finally:
            _beenden(zaehler, messung.pids)
            await app.close_async()

    try:
        messung.vorher = _aktive(zaehler)
        asyncio.run(lauf())
    finally:
        zaehler.close()
    assert len(messung.jobs) == anzahl
    return messung


def _bericht(art: str, m: _Messung) -> None:
    """Die Messwerte für A542, sichtbar mit `pytest -rP`."""
    print(
        f"Messung (a) {art}: Pool {POOL}, Jobs {len(m.jobs)}, Threads {len(m.threads)}, "
        f"vorher {len(m.vorher)}, Höchststand {m.hoechststand}, nachher {len(m.nachher)}, "
        f"davon Job-Verbindungen {len(m.pids & m.nachher)}"
    )


def test_obergrenze_der_verbindungen_ueber_viele_jobs() -> None:
    """(a) Mit `DjangoApp`: höchstens Poolgröße Verbindungen zugleich, nachher keine mehr offen."""
    m = _viele_jobs(_django_app, 3 * POOL, warten=True)
    _bericht("DjangoApp", m)

    assert len(m.threads) <= POOL
    assert m.hoechststand <= len(m.vorher) + POOL, (m.hoechststand, len(m.vorher), POOL)
    assert not m.pids & m.nachher, "eine Job-Verbindung ist nach dem Lauf noch offen"
    assert m.nachher <= m.vorher


def test_gegenprobe_ohne_middleware_bleiben_verbindungen_liegen() -> None:
    """(a) Gegenprobe ohne Middleware: Die Obergrenze hält schon der Pool, aber die Verbindungen
    der Pool-Threads bleiben nach dem Lauf offen. Diesen Unterschied macht die Middleware."""
    m = _viele_jobs(_nackte_app, 3 * POOL, warten=False)
    _bericht("nackte App", m)

    liegen = m.pids & m.nachher
    assert liegen, "ohne Middleware müsste eine Verbindung liegen bleiben"
    assert len(liegen) <= len(m.threads) <= POOL


Ergebnis = tuple[int, int | None, BaseException | None]  # (Thread, pid, Fehler)


def _zwei_jobs_im_selben_thread(
    fabrik: AppFabrik, beenden: bool = True, pause_s: float = 0.0
) -> tuple[list[Ergebnis], bool]:
    """Messung (b): Job 1, dann beendet der Server dessen Verbindung (`pg_terminate_backend`,
    mit `beenden`), nach `pause_s` dann Job 2 im selben Thread (Pool mit einem Thread).
    Zurück kommen die Ergebnisse und ob die Verbindung von Job 1 danach noch offen war."""
    app = fabrik()
    zaehler = _zaehler()
    ergebnisse: list[Ergebnis] = []
    lebte: list[bool] = []  # war die Verbindung von Job 1 vor dem Beenden noch offen?

    @app.task(queue="standard", name="messung_b")
    def arbeit() -> None:
        try:
            with connection.cursor() as c:
                c.execute("SELECT pg_backend_pid()")
                ergebnisse.append((threading.get_ident(), c.fetchone()[0], None))
        except Exception as e:  # der Test wertet den Fehler aus
            ergebnisse.append((threading.get_ident(), None, e))

    async def lauf() -> None:
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
        await app.open_async()
        try:
            await arbeit.defer_async()
            await _worker(app, 1)
            pid = ergebnisse[0][1]
            assert pid is not None
            # Abfragen statt eines Schnappschusses: ein eben geschlossenes Backend braucht kurz.
            lebte.append(bool(_warten_bis_weg(zaehler, {pid}, frist=1.0)))
            if beenden:
                zaehler.execute("SELECT pg_terminate_backend(%s)", [pid])
                assert not _warten_bis_weg(zaehler, {pid})
            time.sleep(pause_s)
            await arbeit.defer_async()
            await _worker(app, 1)
        finally:
            _beenden(zaehler, {pid for _, pid, _ in ergebnisse if pid is not None})
            await app.close_async()

    try:
        asyncio.run(lauf())
    finally:
        zaehler.close()
    assert len(ergebnisse) == 2 and ergebnisse[0][0] == ergebnisse[1][0], "nicht derselbe Thread"
    print(
        f"Messung (b) {type(app).__name__}, CONN_MAX_AGE "
        f"{connection.settings_dict['CONN_MAX_AGE']}, Gesundheitsprüfung "
        f"{connection.settings_dict['CONN_HEALTH_CHECKS']}, offen vor dem Beenden {lebte[0]}: "
        f"{[(pid, repr(f)) for _, pid, f in ergebnisse]}"
    )
    return ergebnisse, lebte[0]


def test_beendete_verbindung_im_selben_thread_wird_erneuert() -> None:
    """(b) Mit `DjangoApp` und den Einstellungen des Produkts (CONN_MAX_AGE 0) läuft der nächste
    Job im selben Thread auf einer neuen Verbindung. Die alte ist schon nach Job 1 geschlossen."""
    [(_, pid1, _), (_, pid2, fehler2)], lebte = _zwei_jobs_im_selben_thread(_django_app)

    assert not lebte
    assert fehler2 is None, fehler2
    assert pid2 is not None and pid2 != pid1


def _tot(fehler: BaseException | None) -> bool:
    return type(fehler).__name__ in {"OperationalError", "InterfaceError"}


def test_gegenprobe_ohne_middleware_scheitert_der_naechste_job() -> None:
    """(b) Gegenprobe ohne Middleware: Der nächste Job im selben Thread trifft die tote
    Verbindung."""
    [_, (_, pid2, fehler2)], lebte = _zwei_jobs_im_selben_thread(_nackte_app)

    assert lebte
    assert pid2 is None and _tot(fehler2), repr(fehler2)


@pytest.mark.parametrize("gesundheit", [True, False])
def test_dauerverbindung_braucht_die_gesundheitspruefung(
    monkeypatch: pytest.MonkeyPatch, gesundheit: bool
) -> None:
    """(b) Eine Dauerverbindung (CONN_MAX_AGE > 0) überlebt den Job. Die Middleware schaltet nach
    dem Job Djangos Gesundheitsprüfung für die nächste Nutzung scharf, die aber nur mit
    CONN_HEALTH_CHECKS greift. Ohne sie trifft der nächste Job die tote Verbindung. Wer
    CONN_MAX_AGE setzt, setzt deshalb auch CONN_HEALTH_CHECKS (A542)."""
    monkeypatch.setitem(connection.settings_dict, "CONN_MAX_AGE", 60)
    monkeypatch.setitem(connection.settings_dict, "CONN_HEALTH_CHECKS", gesundheit)

    [(_, pid1, _), (_, pid2, fehler2)], lebte = _zwei_jobs_im_selben_thread(_django_app)

    assert lebte, "die Dauerverbindung muss Job 1 überleben"
    if gesundheit:
        assert fehler2 is None, fehler2
        assert pid2 is not None and pid2 != pid1
    else:
        assert pid2 is None and _tot(fehler2), repr(fehler2)


def test_veraltete_dauerverbindung_wird_vor_dem_job_geschlossen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(b) Das Schließen VOR dem Job, getrennt gemessen: Die Dauerverbindung (CONN_MAX_AGE 1)
    überlebt Job 1 und veraltet in der Pause. Nur `close_old_connections()` vor Job 2 schließt sie.
    Ohne diesen Aufruf liefe Job 2 auf derselben pid."""
    monkeypatch.setitem(connection.settings_dict, "CONN_MAX_AGE", 1)

    [(_, pid1, _), (_, pid2, fehler2)], lebte = _zwei_jobs_im_selben_thread(
        _django_app, beenden=False, pause_s=1.2
    )

    assert lebte, "die Dauerverbindung muss Job 1 überleben"
    assert fehler2 is None, fehler2
    assert pid2 is not None and pid2 != pid1


EIGENE_JOBS = {
    "laeufe.ki_platz",
    "laeufe.ki_nachschub",
    "laeufe.programm_lauf",
    "laeufe.deploy_lauf",
    "laeufe.herzschlag",
    "laeufe.programm_nachschub",
    "laeufe.wiederanlauf",
    "laeufe.container_aufraeumen",
    "forgejo.outbox_senden",
    "forgejo.abgleich",
    "forgejo.abgleich_planen",
    "forgejo.vollabgleich",
    "projekte.einrichten",
    "aufgaben.zweig_vorbereiten",
}


def test_jeder_eigene_job_laeuft_ueber_die_aufraeum_middleware(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Alle Jobs kommen aus EINER App, der von `procrastinate.contrib.django`, und sind synchron.
    Ein Job aus jeder tasks.py läuft über den Worker dieser echten App, und danach ist die
    Verbindung seines Pool-Threads geschlossen. Das prüft das Verhalten und nicht nur die
    Liste. Ein Update, das die Middleware umbenennt oder anders einhängt, fällt hier auf."""
    assert (
        laeufe_tasks.app
        is forgejo_tasks.app
        is projekte_tasks.app
        is aufgaben_tasks.app
        is echte_app
    )
    eigene = {
        name: t
        for name, t in echte_app.tasks.items()
        if getattr(t.func, "__module__", "").startswith("schwabencode_web.")
    }
    assert set(eigene) == EIGENE_JOBS
    asynchron = [n for n, t in eigene.items() if inspect.iscoroutinefunction(t.func)]
    assert not asynchron, f"async-Job ohne Prüfung von close_db_connections_async: {asynchron}"
    # Diagnose, nicht der Beweis: wo die Middleware heute hängt (procrastinate 3.12.0).
    assert db_cleanup.close_db_connections in echte_app.worker_defaults.get("task_middleware", [])

    sonden: list[tuple[str, int]] = []

    def sonde(herkunft: str, rueckgabe: Any) -> Callable[..., Any]:
        def ersatz(*args: Any, **kw: Any) -> Any:
            with connection.cursor() as c:
                c.execute("SELECT pg_backend_pid()")
                sonden.append((herkunft, c.fetchone()[0]))
            return rueckgabe

        return ersatz

    monkeypatch.setattr(platz, "schluessel_mit_wartenden", sonde("laeufe", set()))
    monkeypatch.setattr(dienste, "faellige_abgleiche", sonde("forgejo", []))
    monkeypatch.setattr(dienste, "outbox_senden_einmal", sonde("forgejo-outbox", None))
    monkeypatch.setattr(einrichtung, "lauf_ausfuehren", sonde("projekte", None))
    monkeypatch.setattr(zweig, "vorbereiten", sonde("aufgaben", None))
    zaehler = _zaehler()

    jobs = [
        (laeufe_tasks.ki_nachschub, {}),
        (forgejo_tasks.abgleich_planen, {}),
        (projekte_tasks.einrichten, {"lauf_id": 0}),
        (aufgaben_tasks.zweig_vorbereiten, {"aufgabe_id": 0}),
    ]
    offen: dict[str, set[int]] = {}

    async def lauf() -> None:
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
        try:
            with echte_app.replace_connector(InMemoryConnector()):
                # Je Job eine eigene Runde: Sonst schlösse das Aufräumen VOR dem nächsten Job
                # die Verbindung des vorigen, und nur der letzte Job wäre geprüft.
                for job, argumente in jobs:
                    schon = len(sonden)
                    await job.defer_async(**argumente)
                    await _worker(echte_app, 1)
                    assert len(sonden) > schon, f"{job.name} hat die Datenbank nicht berührt"
                    offen[job.name] = _warten_bis_weg(zaehler, {p for _, p in sonden[schon:]})
        finally:
            _beenden(zaehler, {pid for _, pid in sonden})

    try:
        asyncio.run(lauf())
    finally:
        zaehler.close()
    assert {"laeufe", "forgejo", "projekte"} <= {h for h, _ in sonden}, sonden
    assert len(offen) == len(jobs) and not any(offen.values()), f"noch offen: {offen}"
