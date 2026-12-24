"""S04 Bekannter Fehler (12 §4, Verifikation aus dem Konzept): Prüfkette mit Schein-KI.

Die Aufgabe trägt den Schein-Fall `s04` (06 §2). Der Plan hat einen Schritt am Testprojekt
`rechner`: `summe_bis(n)`. Die Folge der Umsetzung baut einen Zählfehler ein
(`range(1, n)`), die Tests bestehen trotzdem. Das Diff-Review (Frage `wirkung`, Durchgang 1)
meldet ihn mit einer Programmprüfung. Geprüft wird:
- der Befund wird in Schritt 12 `belegt`, die Aufgabe springt nach `umsetzung:n1`;
- der zweite Durchgang behebt den Fehler, der Befund wird `behoben`;
- die Aufgabe erreicht `pull-request`;
- im Issue stehen die Kommentare beider Durchgänge.
"""

from typing import Any

import pytest

from schwabencode_web.aufgaben.models import Aufgabe, Befund, Schrittlauf
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    aufgabe_bis,
    forgejo_als,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_aufraeumen,
    outbox_leeren,
    projekt_e2e,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_S04_bekannter_fehler(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()
    a = aufgabe_bis(clients, projekt, "plan-freigabe", werte, uhr, fall="s04")
    antwort = clients["anna"].post(
        f"/p/{projekt.kurz}/a/{a.pk}/schritt/plan-freigabe/",
        {"aktion": "freigeben", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten(runden=80)

    a = Aufgabe.objects.get(pk=a.pk)
    laeufe = list(Schrittlauf.objects.filter(aufgabe=a).order_by("nummer"))
    uebersicht = [(x.schritt, x.runde, x.zustand) for x in laeufe]
    assert a.schritt == "pull-request", uebersicht
    assert a.durchgang == 2, uebersicht
    for kennung, runde in (("umsetzung:1", 1), ("befunde", 1), ("umsetzung:n1", 2), ("befunde", 2)):
        x = next((x for x in laeufe if (x.schritt, x.runde) == (kennung, runde)), None)
        assert x is not None and x.zustand == "angenommen", (kennung, runde, uebersicht)

    # Der Befund des Diff-Reviews: in Durchgang 1 belegt (Programmprüfung), danach behoben.
    [fehler] = Befund.objects.filter(aufgabe=a, titel="summe_bis lässt n weg")
    assert (fehler.runde, fehler.status, fehler.quelle) == (1, "behoben", "diff-review:1")
    assert fehler.beleg and fehler.beleg["ergebnis"]["ergebnis"] == "trifft_zu", fehler.beleg
    erster = next(x for x in laeufe if (x.schritt, x.runde) == ("befunde", 1))
    assert erster.ausgabe["belegt"] == 1, erster.ausgabe

    # Der zweite Durchgang hat den Zählfehler im Arbeitszweig behoben.
    repo = f"{projekt.repo_besitzer}/{projekt.repo_name}"
    with forgejo_als("bert", werte) as f:
        datei = f.get(f"/repos/{repo}/raw/rechner/__init__.py", params={"ref": a.zweig})
    assert datei.status_code == 200, datei.text[:300]
    assert "range(1, n + 1)" in datei.text and "range(1, n))" not in datei.text

    # Kommentare beider Durchgänge im Issue (je ein Kommentar der beiden `befunde`-Läufe).
    outbox_leeren(uhr)
    texte = [k["body"] for k in issue_kommentare(werte, projekt, a.issue_nr)]
    befunde_kommentare = [t for t in texte if '"schritt":"befunde"' in t.replace(" ", "")]
    assert len(befunde_kommentare) >= 2, len(texte)
