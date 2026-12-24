"""S05 Plan-Review mit belegtem Befund und offener Entscheidung (12 §4 S5, 03 §3 und §5).

Die Wege tragen die Nummern aus 03 §3: 4 `plan-review`, 5 `entscheidungen`, 6 `plankorrektur`,
7 `plan-freigabe`. Der Ablauf geht 4 → 5 → 6 → 4 → 5 → 7 und danach mit einer Zurückweisung der
Freigabe zurück zu 6. Die Aufgabe trägt den Schein-Fall `s05` (06 §2); er gilt für jede Antwort
der Schein-KI unter `tests/hilfen/schein/<schritt>/`, die eine Datei `….s05.json` hat:
- erkundung: wie `testprojekt`, die Treffer liegen im Testprojekt (A812);
- planentwurf: ein Plan mit der Behauptung „README.md ist vorhanden“ (das Testprojekt hat keine,
  der Plan-Review belegt den Befund `falsche_behauptung` selbst) und einer offenen Entscheidung;
- plankorrektur: der Plan ohne die falsche Behauptung und ohne die offene Entscheidung, mit den
  Anlässen des Befunds, der Entscheidung und der Zurückweisung.
Der Plan-Review selbst hat nur die Standardantworten: ein nicht belegter Befund (`vermutet`) des
Radius sperrt nicht.

Runde 1: Der Plan-Review belegt den Befund, der Plan hat eine offene Entscheidung. anna (Leitung)
antwortet über die Seite „Entscheidungen“; die Schein-KI korrigiert den Plan, `plan_runde` wird 2.
Runde 2: Der Befund ist weg (Behauptung stimmt, `plan_runde` 2), keine offene Entscheidung: das
Programm übergeht `entscheidungen`, der Plan geht an die Freigabe (5 → 7, nicht 5 → 6). Dann weist
anna die Freigabe mit Grund zurück: `plan_grenze` = `plan_runde` + 2, der Weg führt zu 6, und der
Grund steht als Anlass in der Plankorrektur. Danach folgt wieder ein Plan-Review.
"""

from typing import Any

import pytest

from schwabencode_kern.zustand import grundkennung
from schwabencode_web.aufgaben.models import Aufgabe, BefundStatus, Schrittlauf
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    aufgabe_bis,
    jobs_abarbeiten,
    jobs_aufraeumen,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

# Der Fingerabdruck des Befunds `falsche_behauptung` zur Behauptung „README.md ist vorhanden“
# (05 §6: gruppe|datei|anker|art); er steht auch als Anlass in der Schein-plankorrektur.
FINGERABDRUCK = "6558016abaf8159d"
GRUND = "Der Aufrufer fehlt im Plan."


def _json(wert: Any) -> Any:
    """Ein JSON-Feld der Datenbank, das im Ablauf nicht leer sein darf (für den Typprüfer)."""
    assert wert is not None
    return wert


def _wege(a: Aufgabe) -> list[tuple[str, int, str, str]]:
    """Die Läufe der Planung in der Reihenfolge ihrer Nummer: (Schritt, Runde, Art, Zustand)."""
    return [
        (x.schritt, x.runde, x.art, x.zustand)
        for x in Schrittlauf.objects.filter(aufgabe=a).order_by("nummer")
        if grundkennung(x.schritt) in ("plan-review", "entscheidungen", "plankorrektur")
    ]


def _plan_befunde(a: Aufgabe, runde: int) -> list[tuple[str, str, str]]:
    return list(
        a.befunde.filter(runde=runde).order_by("pk").values_list("fingerabdruck", "art", "status")
    )


def test_S05_plan_review_befund_entscheidung_und_zurueckweisung(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    anna = clients["anna"]
    uhr = ScheinUhr()

    # --- 4 plan-review, Runde 1: belegter Befund und offene Entscheidung → 5 entscheidungen ---
    a = aufgabe_bis(clients, projekt, "entscheidungen", werte, uhr, fall="s05")
    basis = f"/p/{projekt.kurz}/a/{a.pk}"
    assert (a.schritt, a.plan_runde, a.plan_grenze) == ("entscheidungen", 1, 3)
    assert _wege(a) == [("plan-review", 1, "ki", "angenommen")], _wege(a)
    assert _plan_befunde(a, 1)[0] == (FINGERABDRUCK, "falsche_behauptung", BefundStatus.BELEGT)
    assert {s for _f, _a, s in _plan_befunde(a, 1)} == {BefundStatus.BELEGT, BefundStatus.VERMUTET}
    assert [e["nr"] for e in _json(a.plan_entwurf)["offene_entscheidungen"]] == [1]
    # Das Programm übergeht `entscheidungen` hier nicht: Die Seite wartet auf einen Menschen.
    assert not Schrittlauf.objects.filter(aufgabe=a, schritt="entscheidungen").exists()
    seite = anna.get(f"{basis}/schritt/entscheidungen/")
    assert seite.status_code == 200, seite.status_code
    assert "Soll der Name gekürzt werden?" in seite.content.decode()

    # --- 5 entscheidungen: anna antwortet; 6 plankorrektur (Schein-KI); 4 plan-review, Runde 2 ---
    antwort = anna.post(
        f"{basis}/schritt/entscheidungen/",
        {
            "wahl_1": "auf 40 Zeichen kürzen",
            "anmerkung_1": "",
            "erwartete_version": str(a.version),
        },
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten()
    a = Aufgabe.objects.get(pk=a.pk)
    assert _wege(a) == [
        ("plan-review", 1, "ki", "angenommen"),
        ("entscheidungen", 1, "mensch", "angenommen"),
        ("plankorrektur", 1, "ki", "angenommen"),
        ("plan-review", 2, "ki", "angenommen"),
        ("entscheidungen", 2, "uebersprungen", "angenommen"),
    ], _wege(a)
    entscheidung = Schrittlauf.objects.get(aufgabe=a, schritt="entscheidungen", runde=1)
    assert _json(entscheidung.ausgabe)["antworten"] == [
        {"nr": 1, "gewaehlt": "auf 40 Zeichen kürzen", "anmerkung": None}
    ]
    korrektur = Schrittlauf.objects.get(aufgabe=a, schritt="plankorrektur", runde=1)
    assert {x["anlass"] for x in _json(korrektur.ausgabe)["aenderungen"]} >= {
        "entscheidung:1",
        FINGERABDRUCK,
    }

    # --- Runde 2: kein Befund, keine offene Entscheidung → 5 → 7 plan-freigabe ---
    assert (a.schritt, a.plan_runde) == ("plan-freigabe", 2), (a.schritt, a.plan_runde)
    assert a.plan_entwurf == _json(korrektur.ausgabe)["plan"]
    assert _json(a.plan_entwurf)["offene_entscheidungen"] == []
    gesperrt = [f for f in _plan_befunde(a, 2) if f[2] == BefundStatus.BELEGT]
    assert gesperrt == [], gesperrt

    # --- 7 plan-freigabe: Zurückweisung mit Grund → 6 plankorrektur, plan_grenze = Runde + 2 ---
    antwort = anna.post(
        f"{basis}/schritt/plan-freigabe/",
        {"aktion": "zurueckweisen", "grund": GRUND, "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    angelegt = Aufgabe.objects.get(pk=a.pk)
    assert (angelegt.plan_runde, angelegt.plan_grenze) == (2, 4)
    assert angelegt.schritt == "plankorrektur", angelegt.schritt
    jobs_abarbeiten()
    a = Aufgabe.objects.get(pk=a.pk)
    laeufe = _wege(a)
    assert laeufe[5:] == [
        ("plankorrektur", 2, "ki", "angenommen"),
        ("plan-review", 3, "ki", "angenommen"),
        ("entscheidungen", 3, "uebersprungen", "angenommen"),
    ], laeufe
    # Der Rundenzähler steigt nur mit der Plankorrektur und übersteigt die Grenze nie (R10).
    assert (a.plan_runde, a.plan_grenze, a.schritt) == (3, 4, "plan-freigabe")
    zweite = Schrittlauf.objects.get(aufgabe=a, schritt="plankorrektur", runde=2)
    assert "zurueckweisung" in {x["anlass"] for x in _json(zweite.ausgabe)["aenderungen"]}
    assert GRUND in str(zweite.eingabe), "der Grund geht als Quelle `zurueckweisung` ins Paket"
