# SPDX-License-Identifier: EUPL-1.2
"""Sperren in der Datenbank: die Aufgabe je Zustandswechsel (03 Z.245) und die Warteschlange
`deploy` mit einer Sperre je Umgebung (10 Z.91)."""

import threading
from typing import Any

import pytest
from asgiref.sync import async_to_sync
from django.db import OperationalError, connection, transaction
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.forgejo.dienste import RatenzeileDb, SystemUhr
from schwabencode_web.laeufe import tasks
from tests.hilfen import web_fabrik as fabrik

pytestmark = pytest.mark.db


@pytest.mark.django_db(transaction=True)
def test_gesperrte_aufgabe_wartet_auf_den_ersten() -> None:
    """Hält ein Ereignis die Aufgabe, kommt ein zweites nicht an ihr vorbei: es wartet, hier bis
    `lock_timeout`. Ohne `select_for_update` läse es die Zeile sofort."""
    a = fabrik.aufgabe()
    gesperrt, fertig = threading.Event(), threading.Event()

    def halten() -> None:
        try:
            with transaction.atomic():
                DjangoSpeicher(a.projekt).aufgabe_sperren(a.pk)
                gesperrt.set()
                fertig.wait(timeout=30)
        finally:
            connection.close()

    t = threading.Thread(target=halten)
    t.start()
    try:
        assert gesperrt.wait(timeout=30)
        with pytest.raises(OperationalError, match="lock"), transaction.atomic():
            with connection.cursor() as c:
                c.execute("SET LOCAL lock_timeout = '500ms'")
            DjangoSpeicher(a.projekt).aufgabe_sperren(a.pk)
        assert DjangoSpeicher(a.projekt).aufgabe_lesen(a.pk).id == a.pk  # Lesen ohne Sperre geht
    finally:
        fertig.set()
        t.join(timeout=30)
    with transaction.atomic():
        assert DjangoSpeicher(a.projekt).aufgabe_sperren(a.pk).id == a.pk  # danach frei


@pytest.mark.django_db
def test_deploys_derselben_umgebung_teilen_eine_sperre() -> None:
    projekt, anderes = fabrik.projekt(), fabrik.projekt()

    def lauf(p: object, schritt: str) -> int:
        return fabrik.lauf(aufgabe=fabrik.aufgabe(projekt=p), schritt=schritt, art="programm").pk

    int1, int2 = lauf(projekt, "deploy-integration"), lauf(projekt, "deploy-integration")
    live, fremd = lauf(projekt, "deploy-live"), lauf(anderes, "deploy-integration")
    pruefung = lauf(projekt, "pruefungen")
    for lauf_id in (int1, int2, live, fremd, pruefung):
        tasks.programm_einreihen(lauf_id)
    jobs = {
        j.args["lauf_id"]: (j.task_name, j.queue_name, j.lock)
        for j in ProcrastinateJob.objects.filter(status="todo")
    }
    deploy = "laeufe.deploy_lauf"
    assert jobs == {
        int1: (deploy, "deploy", f"deploy-umgebung-{projekt.pk}-integration"),
        int2: (deploy, "deploy", f"deploy-umgebung-{projekt.pk}-integration"),
        live: (deploy, "deploy", f"deploy-umgebung-{projekt.pk}-live"),
        fremd: (deploy, "deploy", f"deploy-umgebung-{anderes.pk}-integration"),
        pruefung: ("laeufe.programm_lauf", "standard", None),
    }


def _holen(worker: int) -> int | None:
    job = async_to_sync(tasks.app.job_manager.fetch_job)(queues=None, worker_id=worker)
    return None if job is None else job.id


@pytest.mark.django_db
def test_job_eines_toten_workers_gibt_seine_sperre_frei() -> None:
    """Ein toter Worker hinterlässt `doing`; dessen `lock` hielte jeden späteren Job derselben
    Umgebung auf. Der Wiederanlauf beendet ihn als `failed`, ein lebender bleibt unberührt."""
    projekt = fabrik.projekt()
    erst, dann = (
        fabrik.lauf(aufgabe=fabrik.aufgabe(projekt=projekt), schritt="deploy-live", art="programm")
        for _ in range(2)
    )
    tasks.programm_einreihen(erst.pk)
    tot = async_to_sync(tasks.app.job_manager.register_worker)()
    haengt = _holen(tot)
    assert haengt is not None
    tasks.programm_einreihen(dann.pk)
    lebt = async_to_sync(tasks.app.job_manager.register_worker)()
    assert _holen(lebt) is None  # dieselbe Umgebung: gesperrt
    assert tasks.tote_jobs_beenden() == []  # beide Worker leben
    with connection.cursor() as c:
        c.execute(
            "UPDATE procrastinate_workers SET last_heartbeat = NOW() - INTERVAL '2 minutes'"
            " WHERE id = %s",
            [tot],
        )
    assert tasks.tote_jobs_beenden() == [haengt]
    assert ProcrastinateJob.objects.get(pk=haengt).status == "failed"
    assert _holen(lebt) is not None  # die Sperre ist frei
    assert tasks.tote_jobs_beenden() == []  # der lebende bleibt `doing`


@pytest.mark.django_db(transaction=True)
def test_ratenzeile_ist_zwischen_prozessen_gesperrt() -> None:
    """04 §7: `marke_nehmen` sperrt die Zeile `Ratenstand`, web und worker teilen den Eimer. Hält
    einer die Zeile, wartet der andere; ohne `select_for_update` nähmen beide vom selben Stand."""
    uhr = SystemUhr()
    RatenzeileDb(None, uhr).aendern(lambda z: (z, None))  # Zeile anlegen
    gesperrt, fertig = threading.Event(), threading.Event()

    def halten(z: Any) -> tuple[Any, None]:
        gesperrt.set()
        fertig.wait(timeout=30)
        return z, None

    def faden() -> None:
        try:
            RatenzeileDb(None, uhr).aendern(halten)
        finally:
            connection.close()

    t = threading.Thread(target=faden)
    t.start()
    try:
        assert gesperrt.wait(timeout=30)
        with pytest.raises(OperationalError, match="lock"), transaction.atomic():
            with connection.cursor() as c:
                c.execute("SET LOCAL lock_timeout = '500ms'")
            RatenzeileDb(None, uhr).aendern(lambda z: (z, None))
    finally:
        fertig.set()
        t.join(timeout=30)
    assert RatenzeileDb(None, uhr).aendern(lambda z: (z, "frei")) == "frei"


@pytest.mark.django_db(transaction=True)
def test_umgebung_ist_beim_ausloesen_gesperrt() -> None:
    """A1692: Hält ein Ereignis die Umgebung `int`, wartet ein zweites Auslösen dorthin; `live`
    desselben Projekts bleibt frei."""
    from schwabencode_web.projekte.models import Umgebung

    p = fabrik.projekt()
    for art in ("int", "live"):
        Umgebung.objects.create(
            projekt=p, art=art, ssh=fabrik.verbindung("ssh"), arbeitsverzeichnis="/srv/app"
        )
    gesperrt, fertig = threading.Event(), threading.Event()

    def halten() -> None:
        try:
            with transaction.atomic():
                DjangoSpeicher(p).umgebung_sperren("int")
                gesperrt.set()
                fertig.wait(timeout=30)
        finally:
            connection.close()

    t = threading.Thread(target=halten)
    t.start()
    try:
        assert gesperrt.wait(timeout=30)
        with pytest.raises(OperationalError, match="lock"), transaction.atomic():
            with connection.cursor() as c:
                c.execute("SET LOCAL lock_timeout = '500ms'")
            DjangoSpeicher(p).umgebung_sperren("int")
        with transaction.atomic():
            DjangoSpeicher(p).umgebung_sperren("live")
    finally:
        fertig.set()
        t.join(timeout=30)
