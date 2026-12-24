"""Rauchtest des Gerüsts der Ende-zu-Ende-Abläufe (tests/hilfen/e2e.py, plan-w5c-2 §3.1).

Kein S-Name: läuft mit `make e2e`, nicht in der Auswahl `-k` einer Baustufe. Belegt, dass
`als`, `projekt_e2e` und `jobs_abarbeiten` gegen das Test-Forgejo ein eingerichtetes Projekt
liefern: über die Seiten angelegt, über die TLS-Weiterleitung geprüft, mit allen Etiketten.
"""

from typing import Any

import pytest
from procrastinate.contrib.django.models import ProcrastinateJob

from schwabencode_kern import forgejo
from schwabencode_web.forgejo import dienste
from schwabencode_web.konten.models import Nutzer
from schwabencode_web.projekte.models import Rolle
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    etiketten_im_repo,
    jobs_abarbeiten,
    jobs_aufraeumen,
    outbox_leeren,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_projekt_e2e_richtet_das_testprojekt_ein(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    assert projekt.eingerichtet_am is not None
    assert projekt.forgejo.einstellungen["basis_url"] == w.adresse
    assert w.bytes_hin > 0, "Forgejo wurde über die TLS-Weiterleitung erreicht"
    rollen = dict(Rolle.objects.filter(projekt=projekt).values_list("nutzer__username", "rolle"))
    assert rollen == {"anna": "leitung", "bert": "entwickler", "lea": "leser"}
    for name in ("anna", "bert", "lea"):
        nutzer = Nutzer.objects.get(username=name)
        assert nutzer.forgejo_id == werte["nutzer"][name]["id"]
        assert nutzer.ist_instanz_admin is (name == "anna")
    assert not ProcrastinateJob.objects.filter(status="todo").exists()
    assert jobs_abarbeiten() == {}
    uhr = ScheinUhr()
    assert outbox_leeren(uhr) == [], "nach der Einrichtung ist nichts zu senden"
    # Zweimal: `takt_s=0` lässt den zweiten Lauf zu, er fragt ab `zuletzt_am - 120 s`.
    assert abgleich_einmal(projekt, uhr) == dienste.FERTIG
    assert abgleich_einmal(projekt, uhr) == dienste.FERTIG
    fehlend = set(forgejo.ETIKETT_FARBEN) - etiketten_im_repo(werte, "werkstatt/testprojekt")
    assert not fehlend, f"Etiketten fehlen in Forgejo: {sorted(fehlend)}"
