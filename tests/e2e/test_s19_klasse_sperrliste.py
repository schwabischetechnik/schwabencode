"""S19 Klasse `trivial` und Sperrliste (12 §4, 03 §7) mit Schein-KI auf dem Testprojekt.

- `test_S19a_trivial_ueberspringt`: Fall `s19`, die Triage sagt `trivial`. Erkundung (2),
  Plan-Review (4) und Diff-Review (11) überspringt das Programm, das Audit hat nur `logik` und
  `slop`; die Aufgabe erreicht `pull-request`.
- `test_S19b_sperrliste`: Fall `s19m`, ebenfalls `trivial`, aber der Diff legt eine Datei unter
  `migrations/` an. Schritt 9 ergänzt die Sperrliste (`datenbank`), die Klasse steigt auf `gross`.
  Das Audit läuft hier von Hand (alle sechs Ebenen); `anna` (Leitung) versucht es zu überspringen
  und wird abgelehnt. Danach laufen beide Arme des Diff-Reviews (R6).
"""

from typing import Any

import pytest

from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.laeufe import platz
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    aufgabe_bis,
    hand_einreichen,
    jobs_abarbeiten,
    jobs_aufraeumen,
    projekt_e2e,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
EBENEN = ("db", "logik", "effizienz", "redundanz", "security", "slop")


def _bis_umsetzung(wert: dict[str, Any], w: Any, ca_pem: Any, fall: str) -> tuple[Any, Any, Any]:
    projekt = projekt_e2e(als("anna", wert), wert, w, ca_pem)
    clients = {name: als(name, wert) for name in ("anna", "bert")}
    a = aufgabe_bis(clients, projekt, "plan-freigabe", wert, ScheinUhr(), fall=fall)
    assert a.klasse == "trivial"
    antwort = clients["anna"].post(
        f"/p/{projekt.kurz}/a/{a.pk}/schritt/plan-freigabe/",
        {"aktion": "freigeben", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten(runden=60)
    return projekt, clients, Aufgabe.objects.get(pk=a.pk)


def _laeufe(a: Aufgabe) -> list[Schrittlauf]:
    return list(Schrittlauf.objects.filter(aufgabe=a).order_by("nummer"))


def test_S19a_trivial_ueberspringt(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    _, _, a = _bis_umsetzung(werte, w, ca_pem, "s19")
    laeufe = _laeufe(a)
    uebersicht = [(x.schritt, x.art, x.zustand) for x in laeufe]
    assert a.schritt == "pull-request", uebersicht
    for schritt in ("erkundung", "plan-review", "diff-review"):
        arten = {x.art for x in laeufe if x.schritt.partition(":")[0] == schritt}
        assert arten == {"uebersprungen"}, (schritt, uebersicht)
    audits = sorted(x.schritt for x in laeufe if x.schritt.startswith("audit:"))
    assert audits == ["audit:logik", "audit:slop"], uebersicht


def test_S19b_sperrliste(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w, ca_pem = tls_weiterleitung
    # Das Audit ohne KI-Weg: die Aufgabe hält in `audit`, die Ebenen gehen von Hand. Die
    # Handkennungen `audit:<ebene>` bleiben gültig (nur die Positivliste kennt sie nicht).
    mit_ki = platz._Positivliste.__contains__

    def ohne_audit(liste: Any, schritt: object) -> bool:
        return not str(schritt).startswith("audit:") and mit_ki(liste, schritt)

    monkeypatch.setattr(platz._Positivliste, "__contains__", ohne_audit)
    projekt, clients, a = _bis_umsetzung(werte, w, ca_pem, "s19m")
    uebersicht = [(x.schritt, x.art, x.zustand) for x in _laeufe(a)]
    assert a.schritt == "audit", uebersicht
    assert a.klasse == "gross" and "datenbank" in a.sperrliste, (a.klasse, a.sperrliste)

    antwort = clients["anna"].post(
        f"/p/{projekt.kurz}/a/{a.pk}/schritt/ueberspringen/",
        {"grund": "eilt", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 409 and "Sperrliste" in antwort.content.decode()
    assert Aufgabe.objects.get(pk=a.pk).version == a.version  # kein Zustandswechsel

    for ebene in EBENEN:
        a = Aufgabe.objects.get(pk=a.pk)
        leer = {"befunde": [], "nicht_geprueft": []}
        hand_einreichen(clients["bert"], projekt, a, kennung=f"audit:{ebene}", ausgabe=leer)
    jobs_abarbeiten(runden=60)

    a = Aufgabe.objects.get(pk=a.pk)
    laeufe = _laeufe(a)
    uebersicht = [(x.schritt, x.art, x.zustand) for x in laeufe]
    arme = {x.schritt: x for x in laeufe if x.schritt.startswith("diff-review:")}
    assert set(arme) == {"diff-review:1", "diff-review:2"}, uebersicht
    assert all(x.art == "ki" and x.zustand == "angenommen" for x in arme.values()), uebersicht
    assert a.schritt == "pull-request", uebersicht
