# SPDX-License-Identifier: EUPL-1.2
"""Jobs der App `laeufe` in der Warteschlange `ki` (06 §1, §6; A520–A522, A530).

- `ki_platz(schluessel)`: startet den nächsten wartenden KI-Lauf der LLM-Verbindung `schluessel`
  (`None` = ohne Verbindung), wenn Platz ist, und führt ihn aus. Eingereiht für jeden neuen
  KI-Lauf (Signal) und nach jedem beendeten Lauf. Ohne Procrastinate-`lock`: die Zählung macht
  `platz.lauf_waehlen` unter einer Advisory-Sperre der Transaktion.
- `ki_nachschub`: alle 30 Sekunden, reiht je Schlüssel mit wartenden Läufen höchstens einen
  `ki_platz` ein (`queueing_lock` `ki-platz-nachschub-<schluessel>`), für verlorene Jobs.

Hängende Jobs eines toten Workers, auch in `ki`, beendet `tote_jobs_beenden` (A530). Den toten
Lauf setzt der Wiederanlauf (A190) auf „Worker-Abbruch“.
"""

import logging
from typing import Any

from asgiref.sync import async_to_sync
from django.db import transaction
from procrastinate import exceptions
from procrastinate.contrib.django import app
from procrastinate.jobs import Status

from schwabencode_kern.schnittstellen import Uhr
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import dienst_fuer
from schwabencode_web.forgejo.dienste import SystemUhr
from schwabencode_web.laeufe import arbeitsplatz, bruecke, platz, programm

logger = logging.getLogger(__name__)

WARTESCHLANGE = "ki"
NACHSCHUB_SPERRE = "ki-nachschub"


def nachschub_sperre(schluessel: platz.Schluessel) -> str:
    return f"ki-platz-nachschub-{'ohne' if schluessel is None else schluessel}"


@app.task(name="laeufe.ki_platz", queue=WARTESCHLANGE)
def ki_platz(schluessel: platz.Schluessel) -> None:
    ki_platz_ausfuehren(schluessel)


def ki_platz_ausfuehren(schluessel: platz.Schluessel) -> int | None:
    """Wählt und startet einen Lauf, führt ihn aus und reiht danach den nächsten `ki_platz` ein.
    Ohne gestarteten Lauf endet der Job ohne Wirkung und reiht nichts ein."""
    lauf_id = platz.lauf_waehlen(schluessel)
    if lauf_id is None:
        return None
    try:
        bruecke.lauf_ausfuehren(lauf_id)
    finally:
        ki_platz_einreihen(schluessel)
    return lauf_id


@app.periodic(cron="* * * * * */30", periodic_id="ki_nachschub")
@app.task(name="laeufe.ki_nachschub", queue=WARTESCHLANGE, queueing_lock=NACHSCHUB_SPERRE)
def ki_nachschub(timestamp: int | None = None) -> None:
    nachschub_ausfuehren()


def nachschub_ausfuehren() -> None:
    for schluessel in platz.schluessel_mit_wartenden():
        try:
            with transaction.atomic():
                ki_platz.configure(queueing_lock=nachschub_sperre(schluessel)).defer(
                    schluessel=schluessel
                )
        except exceptions.AlreadyEnqueued:
            pass


def ki_platz_einreihen(schluessel: platz.Schluessel) -> None:
    with transaction.atomic():
        ki_platz.defer(schluessel=schluessel)


PROGRAMM_SCHLANGE = "standard"


def programm_sperre(lauf_id: int) -> str:
    return f"programm-lauf-{lauf_id}"


@app.task(name="laeufe.programm_lauf", queue=PROGRAMM_SCHLANGE)
def programm_lauf(lauf_id: int) -> None:
    """Ein Programmlauf (`pruefungen`, 08); ein anderer Zustand endet ohne Wirkung."""
    programm.ausfuehren(lauf_id)


DEPLOY_SCHLANGE = "deploy"


def deploy_sperre(projekt_id: int, schritt: str) -> str:
    """Eine Sperre je Umgebung (10 §4): Deploys auf dieselbe Umgebung laufen nacheinander."""
    return f"deploy-umgebung-{projekt_id}-{schritt.removeprefix('deploy-')}"


@app.task(name="laeufe.deploy_lauf", queue=DEPLOY_SCHLANGE)
def deploy_lauf(lauf_id: int) -> None:
    """Ein Deploy-Lauf (10 §4) in der Warteschlange `deploy`; sonst wie `programm_lauf`."""
    programm.ausfuehren(lauf_id)


def programm_einreihen(lauf_id: int) -> None:
    try:
        with transaction.atomic():
            x = m.Schrittlauf.objects.select_related("aufgabe").get(pk=lauf_id)
            if x.schritt in programm.DEPLOY:
                deploy_lauf.configure(
                    lock=deploy_sperre(x.aufgabe.projekt_id, x.schritt),
                    queueing_lock=programm_sperre(lauf_id),
                ).defer(lauf_id=lauf_id)
                return
            programm_lauf.configure(queueing_lock=programm_sperre(lauf_id)).defer(lauf_id=lauf_id)
    except exceptions.AlreadyEnqueued:
        pass


@app.periodic(cron="* * * * * */30", periodic_id="programm_nachschub")
@app.task(
    name="laeufe.programm_nachschub", queue=PROGRAMM_SCHLANGE, queueing_lock="programm-nachschub"
)
def programm_nachschub(timestamp: int | None = None) -> None:
    """Für verlorene Jobs (wie `ki_nachschub`): je wartendem Programmlauf höchstens ein Job."""
    wartend = m.Schrittlauf.objects.filter(
        art=m.LaufArt.PROGRAMM, zustand=m.LaufZustand.WARTEND, schritt__in=programm.SCHRITTE
    ).values_list("pk", flat=True)
    for lauf_id in wartend:
        programm_einreihen(lauf_id)


@app.periodic(cron="*/5 * * * *", periodic_id="wiederanlauf")
@app.task(name="laeufe.wiederanlauf", queue=PROGRAMM_SCHLANGE, queueing_lock="laeufe-wiederanlauf")
def wiederanlauf(timestamp: int | None = None) -> None:
    """03 Z.248: beim Start des Workers (`__main__`) und alle 5 Minuten."""
    tote_jobs_beenden()
    wiederanlauf_ausfuehren()


# Ein Worker schreibt alle 10 s seinen Herzschlag (Vorgabe von Procrastinate).
HERZSCHLAG_TOT_S = 60


def tote_jobs_beenden() -> list[int]:
    """Jobs eines toten Workers (kein Herzschlag seit `HERZSCHLAG_TOT_S`) bleiben `doing` und
    halten ihren `lock`, etwa `forgejo-outbox` für die ganze Instanz oder die Sperre einer
    Umgebung. Sie werden `failed`, nicht wiederholt: kein Deploy läuft ein zweites Mal (R2).
    Den Lauf selbst setzt `wiederanlauf_ausfuehren` auf „Worker-Abbruch“, was noch wartet,
    reihen Nachschub und Takt neu ein."""
    beendet: list[int] = []
    try:
        jobs = async_to_sync(app.job_manager.get_stalled_jobs)(
            seconds_since_heartbeat=HERZSCHLAG_TOT_S
        )
        for job in jobs:
            async_to_sync(app.job_manager.finish_job)(job, status=Status.FAILED, delete_job=False)
            logger.warning("Job %s (%s) eines toten Workers beendet", job.id, job.task_name)
            if job.id is not None:
                beendet.append(job.id)
    except Exception:
        logger.exception("Hängende Jobs ließen sich nicht beenden")
    return beendet


def wiederanlauf_ausfuehren(uhr: Uhr | None = None) -> list[int]:
    """Je Aufgabe mit laufendem KI- oder Programmlauf `Dienst.worker_abbruch`; ein Fehler einer
    Aufgabe hält die anderen nicht auf. Danach reihen KI- und Programmnachschub die neuen Läufe
    ein (das Signal tut es schon beim Anlegen)."""
    jetzt = (uhr or SystemUhr()).jetzt()
    aufgaben = (
        m.Schrittlauf.objects.filter(
            zustand=m.LaufZustand.LAEUFT, art__in=(m.LaufArt.KI, m.LaufArt.PROGRAMM)
        )
        .values_list("aufgabe_id", flat=True)
        .distinct()
    )
    abgebrochen: list[int] = []
    for aufgabe in m.Aufgabe.objects.filter(pk__in=list(aufgaben)).select_related("projekt"):
        try:
            with transaction.atomic():
                abgebrochen += dienst_fuer(aufgabe.projekt).worker_abbruch(aufgabe.pk, jetzt)
        except Exception:
            logger.exception("Wiederanlauf der Aufgabe %s gescheitert", aufgabe.pk)
    return abgebrochen


@app.periodic(cron="* * * * * */30", periodic_id="herzschlag")
@app.task(name="laeufe.herzschlag", queue=PROGRAMM_SCHLANGE, queueing_lock="laeufe-herzschlag")
def herzschlag(timestamp: int | None = None) -> None:
    """02 §5: die Zeile `Herzschlag`, alle 30 Sekunden (Seite „Betrieb“, später `/gesund`)."""
    from schwabencode_web.uebersicht.betrieb import herzschlag_schreiben

    herzschlag_schreiben(SystemUhr().jetzt())


@app.periodic(cron="17 * * * *", periodic_id="container_aufraeumen")
@app.task(
    name="laeufe.container_aufraeumen",
    queue=PROGRAMM_SCHLANGE,
    queueing_lock="container-aufraeumen",
)
def container_aufraeumen(timestamp: int | None = None) -> None:
    """07 Z.111: stündlich die Laufcontainer ohne laufenden Lauf entfernen."""
    arbeitsplatz.aufraeumen()


def bei_neuem_lauf(sender: Any, instance: m.Schrittlauf, created: bool, **kw: Any) -> None:
    """`post_save` auf `Schrittlauf`: ein neuer wartender KI-Lauf der Positivliste reiht nach dem
    Commit einen `ki_platz` ein (06 §1). `robust`: ein Fehler beim Einreihen kippt die schon
    festgeschriebene Handlung nicht; der Nachschub holt den Lauf (wie forgejo/dienste.py)."""
    if not created or instance.zustand != m.LaufZustand.WARTEND:
        return
    if instance.art == m.LaufArt.PROGRAMM and instance.schritt in programm.SCHRITTE:
        lauf_id = instance.pk
        transaction.on_commit(lambda: programm_einreihen(lauf_id), robust=True)
        return
    if instance.art != m.LaufArt.KI:
        return
    if not platz.ist_ki_weg(instance.schritt):
        return
    schluessel = platz.schluessel_fuer(instance)
    transaction.on_commit(lambda: ki_platz_einreihen(schluessel), robust=True)
