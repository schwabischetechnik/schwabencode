"""S10 Worker-Abbruch, nachgestellt (12 §4, 03 Z.248): Ein KI-Lauf steht auf `laeuft`, sein
`begonnen_am` liegt mehr als Zeitlimit plus 120 Sekunden zurück, als wäre der Worker mitten im Lauf
gestorben. Der Wiederanlauf-Job setzt ihn auf `fehlgeschlagen` („Worker-Abbruch“) und legt die
Wiederholung an; die läuft mit der Schein-KI durch. Im Issue steht kein Kommentar doppelt.
"""

import re
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.urls import resolve
from django.utils import timezone

from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.laeufe import tasks as laeufe_tasks
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    forgejo_als,
    instanzprofile_wie_nach_der_migration,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_abbrechen,
    jobs_aufraeumen,
    outbox_leeren,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

TRIAGE_ZEITLIMIT_S = 600  # schritte/triage/schritt.toml


def test_S10_worker_abbruch_und_wiederholung(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    bert = als("bert", werte)
    uhr = ScheinUhr()
    instanzprofile_wie_nach_der_migration()
    repo = f"{projekt.repo_besitzer}/{projekt.repo_name}"
    with forgejo_als("bert", werte) as f:
        antwort = f.post(
            f"/repos/{repo}/issues",
            json={"title": f"e2e S10 {uuid.uuid4().hex[:6]}", "body": "SCHEIN-FALL: testprojekt"},
        )
        assert antwort.status_code == 201, antwort.text
        nr = int(antwort.json()["number"])
    ort = bert.post(f"/p/{projekt.kurz}/aus-issue/", {"nr": str(nr), "aktion": "uebernehmen"})
    assert ort.status_code == 302, ort.content.decode()[-800:]
    a = Aufgabe.objects.get(pk=int(resolve(ort["Location"]).kwargs["aufgabe_id"]))

    # Der Worker hat den Lauf begonnen und ist dann gestorben: der eingereihte Job ist weg.
    jobs_abbrechen()
    tot = Schrittlauf.objects.get(aufgabe=a, schritt="triage", zustand="wartend")
    Schrittlauf.objects.filter(pk=tot.pk).update(
        zustand="laeuft",
        begonnen_am=timezone.now() - timedelta(seconds=TRIAGE_ZEITLIMIT_S + 121),
    )

    assert laeufe_tasks.wiederanlauf_ausfuehren() == [tot.pk]
    tot.refresh_from_db()
    assert (tot.zustand, tot.fehler) == ("fehlgeschlagen", "Worker-Abbruch")
    jobs_abarbeiten()  # die Wiederholung über `laeufe.ki_platz`, mit der Schein-KI

    laeufe = list(Schrittlauf.objects.filter(aufgabe=a, schritt="triage").order_by("nummer"))
    assert [(x.zustand, x.grund[:12]) for x in laeufe] == [
        ("fehlgeschlagen", ""),
        ("ergebnis", "Wiederholung"),
    ], [(x.zustand, x.grund, x.fehler) for x in laeufe]
    assert laeufe_tasks.wiederanlauf_ausfuehren() == []

    outbox_leeren(uhr)
    abgleich_einmal(projekt, uhr)
    texte = [k["body"] for k in issue_kommentare(werte, projekt, nr)]
    marken = [m for t in texte for m in re.findall(r'"zeile":(\d+)', t)]
    assert marken and len(marken) == len(set(marken)), texte  # kein Block doppelt
