"""S06a Rechte (12 §4 S6 erster Teil, plan-w5c-2 §3.2, A744, A746).

Eine Aufgabe steht mit Issue in `plan-freigabe`, über die Seiten dorthin gebracht
(`aufgabe_bis`). Dann versuchen drei Nutzer ohne das nötige Recht eine Handlung:
- bert (Entwickler) sendet die Plan-Freigabe: 403;
- lea (Leser) reicht ein Handergebnis ein (A744: „lea startet einen Lauf“): 403;
- fremd (angemeldet, kein Mitglied) ruft das Projekt auf: 404.
Danach ist nichts geschehen: Zustand und Version der Aufgabe, Läufe, Outbox, Jobs, Kommentare im
Issue und die Bytes zu Forgejo über die Weiterleitung sind unverändert. „Kein SSH-Aufruf“ ist
durch „kein Job, kein Lauf“ belegt (Ersatzbeleg A746): SSH geht nur aus Jobs und Läufen.
"""

from typing import Any

import pytest
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_web.aufgaben import schrittformulare as sf
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.forgejo.models import Outbox
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    aufgabe_bis,
    beispielausgabe,
    issue_kommentare,
    jobs_aufraeumen,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def _stand(aufgabe_id: int, testwerte: dict[str, Any], bytes_hin: int) -> dict[str, Any]:
    a = Aufgabe.objects.get(pk=aufgabe_id)
    return {
        "aufgabe": (a.schritt, a.zustand, a.version),
        "laeufe": Schrittlauf.objects.filter(aufgabe=a).count(),
        "outbox": sorted(Outbox.objects.values_list("pk", "zustand", "versuche")),
        "jobs": sorted(ProcrastinateJob.objects.values_list("id", "status")),
        "kommentare": [k["id"] for k in issue_kommentare(testwerte, a.projekt, a.issue_nr)],
        "bytes_hin": bytes_hin,
    }


def test_S06a_rechte(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert", "lea", "fremd")}
    uhr = ScheinUhr()
    a = aufgabe_bis(clients, projekt, "plan-freigabe", werte, uhr)
    assert a.issue_nr is not None
    vorher = _stand(a.pk, werte, w.bytes_hin)
    assert vorher["kommentare"], "die Läufe bis zur Freigabe stehen als Kommentare im Issue"
    assert not [j for j in vorher["jobs"] if j[1] in ("todo", "doing")]
    basis = f"/p/{projekt.kurz}/a/{a.pk}"

    # bert (Entwickler) gibt den Plan frei: nötig ist Leitung (P+).
    antwort = clients["bert"].post(
        f"{basis}/schritt/plan-freigabe/", {"erwartete_version": str(a.version)}
    )
    assert antwort.status_code == 403, antwort.status_code

    # lea (Leser) reicht ein Handergebnis ein: nötig ist Entwickler (E+). Das Formular des
    # Schritts, der nach einer Zurückweisung käme, mit seiner Beispielausgabe (ANNAHME im Bericht).
    kennung = "plankorrektur"
    daten: dict[str, Any] = dict(
        sf.formdaten(sf.formschema_fuer(kennung), beispielausgabe(kennung))
    )
    daten["erwartete_version"] = str(a.version)
    antwort = clients["lea"].post(f"{basis}/schritt/{kennung}/hand/", daten)
    assert antwort.status_code == 403, antwort.status_code
    # Gegenprobe: bert (E+) kommt mit demselben Formular am Recht vorbei und wird erst vom Schritt
    # abgewiesen (409 „nicht dran“). Die 403 von lea kommt also vom Recht.
    antwort = clients["bert"].post(f"{basis}/schritt/{kennung}/hand/", daten)
    assert antwort.status_code == 409, antwort.status_code

    # fremd ist angemeldet, aber kein Mitglied: Das Projekt gibt es für ihn nicht.
    assert clients["fremd"].get(f"/p/{projekt.kurz}/").status_code == 404
    assert clients["fremd"].get(f"{basis}/").status_code == 404
    # Gegenprobe: lea (Leser, Mitglied) sieht dieselben Seiten.
    assert clients["lea"].get(f"/p/{projekt.kurz}/").status_code == 200
    assert clients["lea"].get(f"{basis}/").status_code == 200

    nachher = _stand(a.pk, werte, w.bytes_hin)
    assert nachher == vorher

    # Gegenprobe: Dieselbe Freigabe mit derselben Version nimmt anna (Leitung) an. Die 403 von
    # bert kommt also vom Recht, nicht von Adresse, Version oder Formular.
    antwort = clients["anna"].post(
        f"{basis}/schritt/plan-freigabe/", {"erwartete_version": str(a.version)}
    )
    assert antwort.status_code == 302, antwort.status_code
    assert Aufgabe.objects.get(pk=a.pk).schritt == "umsetzung"
