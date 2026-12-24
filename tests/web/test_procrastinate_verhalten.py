"""Prüfung der gepinnten Procrastinate-Version gegen 06 §1 und 10 §4 (Vorgabe aus 13 §1).

Ohne Django, nur mit dem Konnektor von Procrastinate gegen die Test-PostgreSQL (Marke `db`).
Jeder Test arbeitet in einem eigenen, frischen PostgreSQL-Schema und räumt es danach weg.
"""

import asyncio
import os
import uuid

import procrastinate
import psycopg
import pytest
from procrastinate import exceptions

pytestmark = pytest.mark.db

DB_URL = os.environ.get("SC_DB_URL", "postgres://schwabencode@db/schwabencode")
WARTESCHLANGEN = ["ki", "deploy", "forgejo", "standard"]


class Umgebung:
    """Eine App in einem eigenen Schema, dazu Zähler für gleichzeitige Läufe."""

    def __init__(self, schema: str) -> None:
        self.schema = schema
        self.app = procrastinate.App(
            connector=procrastinate.PsycopgConnector(
                conninfo=DB_URL, kwargs={"options": f"-c search_path={schema}"}
            )
        )
        self.laufend = 0
        self.hoechstens = 0
        self.fertig: list[str] = []

    async def arbeit(self, name: str, dauer: float = 0.4) -> None:
        self.laufend += 1
        self.hoechstens = max(self.hoechstens, self.laufend)
        await asyncio.sleep(dauer)
        self.laufend -= 1
        self.fertig.append(name)

    async def worker(self, **optionen) -> None:
        await self.app.run_worker_async(
            wait=False, install_signal_handlers=False, listen_notify=False, **optionen
        )


def _schema_anlegen(schema: str) -> None:
    with psycopg.connect(DB_URL, autocommit=True) as verbindung:
        verbindung.execute(f'CREATE SCHEMA "{schema}"')


def _schema_loeschen(schema: str) -> None:
    with psycopg.connect(DB_URL, autocommit=True) as verbindung:
        verbindung.execute(f'DROP SCHEMA "{schema}" CASCADE')


@pytest.fixture
def umgebung():
    schema = "proc_" + uuid.uuid4().hex[:12]
    _schema_anlegen(schema)
    try:
        yield Umgebung(schema)
    finally:
        _schema_loeschen(schema)


async def _vorbereiten(u: Umgebung) -> None:
    await u.app.open_async()
    await u.app.schema_manager.apply_schema_async()


def test_zeilensperre_skip_locked_im_abruf(umgebung: Umgebung) -> None:
    """Die Abruffunktion von Procrastinate wählt Aufträge mit `FOR UPDATE … SKIP LOCKED`."""

    async def lauf() -> str:
        await _vorbereiten(umgebung)
        try:
            zeile = await umgebung.app.connector.execute_query_one_async(
                "SELECT pg_get_functiondef(p.oid) AS text FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = %(schema)s AND p.proname = 'procrastinate_fetch_job_v2'",
                schema=umgebung.schema,
            )
            return zeile["text"]
        finally:
            await umgebung.app.close_async()

    text = asyncio.run(lauf())
    assert "FOR UPDATE OF jobs SKIP LOCKED" in text


def test_worker_fuehrt_acht_auftraege_gleichzeitig_aus(umgebung: Umgebung) -> None:
    """Mit `concurrency=8` laufen genau acht Aufträge nebeneinander, nicht mehr."""

    @umgebung.app.task(queue="standard", name="parallel")
    async def parallel(nummer: int) -> None:
        await umgebung.arbeit(str(nummer))

    async def lauf() -> None:
        await _vorbereiten(umgebung)
        try:
            for nummer in range(16):
                await parallel.defer_async(nummer=nummer)
            await umgebung.worker(concurrency=8, queues=WARTESCHLANGEN)
        finally:
            await umgebung.app.close_async()

    asyncio.run(lauf())
    assert len(umgebung.fertig) == 16
    assert umgebung.hoechstens == 8


def test_sperre_je_schluessel_serialisiert_nur_gleiche_schluessel(umgebung: Umgebung) -> None:
    """`lock` (10 §4, je Umgebung): gleiche Schlüssel nacheinander, andere parallel."""

    @umgebung.app.task(queue="deploy", name="mit_sperre")
    async def mit_sperre(nummer: int) -> None:
        await umgebung.arbeit(str(nummer))

    async def lauf(schluessel: list[str], schema_anlegen: bool) -> None:
        if schema_anlegen:
            await _vorbereiten(umgebung)
        else:
            await umgebung.app.open_async()
        try:
            for nummer, wert in enumerate(schluessel):
                await mit_sperre.configure(lock=wert).defer_async(nummer=nummer)
            # Mit wait=False endet der Worker, sobald nichts Abrufbares da ist, auch wenn
            # gesperrte Aufträge übrig sind. Darum so lange neu starten, bis alles durch ist.
            for _ in range(len(schluessel) + 1):
                await umgebung.worker(concurrency=8, queues=WARTESCHLANGEN)
                if len(umgebung.fertig) == len(schluessel):
                    break
        finally:
            await umgebung.app.close_async()

    asyncio.run(lauf(["int"] * 4, schema_anlegen=True))
    assert len(umgebung.fertig) == 4
    assert umgebung.hoechstens == 1

    umgebung.hoechstens = 0
    umgebung.fertig.clear()
    asyncio.run(lauf(["int", "live", "dev", "test"], schema_anlegen=False))
    assert len(umgebung.fertig) == 4
    assert umgebung.hoechstens > 1


def test_einreihungssperre_lehnt_doppelten_wartenden_auftrag_ab(umgebung: Umgebung) -> None:
    """`queueing_lock`: ein zweiter wartender Auftrag mit gleichem Schlüssel wird abgelehnt."""

    @umgebung.app.task(queue="forgejo", name="einmalig")
    async def einmalig() -> None:
        umgebung.fertig.append("lauf")

    async def lauf() -> int:
        await _vorbereiten(umgebung)
        try:
            await einmalig.configure(queueing_lock="abgleich").defer_async()
            abgelehnt = 0
            try:
                await einmalig.configure(queueing_lock="abgleich").defer_async()
            except exceptions.AlreadyEnqueued:
                abgelehnt += 1
            await umgebung.worker(concurrency=8, queues=WARTESCHLANGEN)
            return abgelehnt
        finally:
            await umgebung.app.close_async()

    assert asyncio.run(lauf()) == 1
    assert umgebung.fertig == ["lauf"]


def test_worker_arbeitet_nur_die_genannten_warteschlangen_ab(umgebung: Umgebung) -> None:
    """Ein Worker für `ki` fasst Aufträge der Warteschlange `deploy` nicht an."""

    @umgebung.app.task(queue="ki", name="ki_auftrag")
    async def ki_auftrag() -> None:
        umgebung.fertig.append("ki")

    @umgebung.app.task(queue="deploy", name="deploy_auftrag")
    async def deploy_auftrag() -> None:
        umgebung.fertig.append("deploy")

    async def lauf() -> None:
        await _vorbereiten(umgebung)
        try:
            await ki_auftrag.defer_async()
            await deploy_auftrag.defer_async()
            await umgebung.worker(concurrency=8, queues=["ki"])
        finally:
            await umgebung.app.close_async()

    asyncio.run(lauf())
    assert umgebung.fertig == ["ki"]
