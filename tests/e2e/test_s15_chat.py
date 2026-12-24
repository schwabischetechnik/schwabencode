"""S15 Chat mit Lesen: Entwurf als Epic mit zwei Unteraufgaben (12 §4 S15, 05 §10.0, 04 §4).

Dieser Teil von S15 geht heute: bert legt über „Neue Aufgabe“ eine Aufgabe mit erster Nachricht
an, erzeugt den Entwurf, die Schein-KI antwortet mit dem Fall `epic`
(`tests/hilfen/schein/chat-entwurf/antwort.epic.json`), und bert nimmt ihn an. Erwartet werden das
Epic mit seinem Issue und der Checkliste, zwei Aufgaben mit je eigenem Issue im Schritt `triage`
(die erste ist die Aufgabe des Chats, die zweite entsteht mit übersprungenem `chat`, Grund „aus
Epic“) und der Sammelkommentar mit dem Chatverlauf im Issue der ersten.

NICHT GEPRÜFT, weil es im Produkt fehlt (Bericht zu S15): die Antwort der Schein-KI auf die
Nachricht mit Lesen einer Datei (`chat:nachricht`, protokollierte Werkzeugaufrufe) und der
SSE-Strom mit Stücken. `laeufe.platz.KENNUNGEN` kennt `chat:nachricht` nicht, und die Brücke
ruft die Arbeitsschleife nicht auf; es entsteht kein Lauf, den der Test ausführen könnte. Sobald
B4b das liefert, kommt der Teil als weiterer Test `test_S15_…` in diese Datei.

NICHT GEPRÜFT, weil es im Produkt fehlt (Bericht zu S15): die vollständige Checkliste. Nach der
Spec (04 §4) schreibt `issue_aendern` mit `epic` sie neu, sobald eine Unteraufgabe ihre `issue_nr`
bekommt. Im Code löst das nichts aus: `forgejo/dienste.py` setzt die `issue_nr` nur (Z.628/633),
und die Aufbereitung (`forgejo/aufbereitung.py:365`) läuft nur beim Anlegen des Epic-Issues.

Der Schein-Fall `epic` hängt am Text der Aufgabe (`SCHEIN-FALL:` in der ersten Zeile der
Beschreibung, 06 §2). Eine Aufgabe aus „Neue Aufgabe“ hat keine Beschreibung, und die Oberfläche
lässt keine zu; der Test setzt die Zeile darum an der Aufgabe selbst. Das ist die einzige Stelle,
an der der Test am Produkt vorbei schreibt.
"""

from typing import Any

import pytest
from django.urls import resolve

from schwabencode_kern.kommentar import lesen as kommentar_lesen
from schwabencode_web.aufgaben.models import Aufgabe, Epic, Schrittlauf
from schwabencode_web.projekte.models import Projekt
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    annehmen,
    instanzprofile_wie_nach_der_migration,
    issue_kommentare,
    jobs_abarbeiten,
    jobs_aufraeumen,
    leser,
    outbox_leeren,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

NACHRICHT = "Begrüßung und Abschied sollen den Namen nennen."
EPIC_TITEL = "Begrüßung und Abschied persönlich"
UNTERAUFGABEN = ("Begrüßung nennt den Namen", "Abschied nennt den Namen")


def _issue(testwerte: dict[str, Any], projekt: Projekt, nr: int | None) -> dict[str, Any]:
    with leser(testwerte) as f:
        antwort = f.get(f"/repos/{projekt.repo_besitzer}/{projekt.repo_name}/issues/{nr}")
    assert antwort.status_code == 200, antwort.status_code
    daten: dict[str, Any] = antwort.json()
    return daten


def test_S15_chat_entwurf_als_epic_mit_zwei_aufgaben(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    bert = als("bert", werte)
    clients = {"bert": bert}
    uhr = ScheinUhr()
    instanzprofile_wie_nach_der_migration()

    # --- Nachricht: Neue Aufgabe mit erster Nachricht, der Chat ist der Schritt ---
    antwort = bert.post(f"/p/{projekt.kurz}/neu/", {"nachricht": NACHRICHT})
    assert antwort.status_code == 302, antwort.status_code
    aufgabe_id = int(resolve(antwort["Location"]).kwargs["aufgabe_id"])
    a = Aufgabe.objects.get(pk=aufgabe_id)
    assert (a.schritt, a.issue_nr, a.epic_id) == ("chat", None, None)
    Aufgabe.objects.filter(pk=a.pk).update(beschreibung="SCHEIN-FALL: epic")  # siehe oben
    a.refresh_from_db()

    # --- Entwurf erzeugen: Schein-KI, Ergebnis wartet auf die Annahme durch bert ---
    antwort = bert.post(
        f"/p/{projekt.kurz}/a/{a.pk}/chat/",
        {"aktion": "entwurf", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.status_code
    jobs_abarbeiten()
    entwurf = Schrittlauf.objects.get(aufgabe=a, schritt="chat:entwurf")
    assert entwurf.zustand == "ergebnis", (entwurf.zustand, entwurf.fehler)
    assert entwurf.ausgabe is not None
    assert entwurf.ausgabe["art"] == "epic" and len(entwurf.ausgabe["unteraufgaben"]) == 2
    annehmen(clients, projekt, entwurf, "bert")
    jobs_abarbeiten()
    outbox_leeren(uhr)
    abgleich_einmal(projekt, uhr)

    # --- Epic mit Issue und Checkliste, zwei Aufgaben mit Issue im Schritt triage ---
    epic = Epic.objects.get(projekt=projekt)
    assert epic.titel == EPIC_TITEL and epic.issue_nr is not None
    aufgaben = list(Aufgabe.objects.filter(epic=epic).order_by("pk"))
    assert [x.titel for x in aufgaben] == list(UNTERAUFGABEN), [x.titel for x in aufgaben]
    assert aufgaben[0].pk == a.pk, "die Aufgabe des Chats ist die erste Unteraufgabe"
    assert {x.schritt for x in aufgaben} == {"triage"}, [x.schritt for x in aufgaben]
    nummern = [x.issue_nr for x in aufgaben]
    assert all(nummern) and len(set(nummern)) == 2 and epic.issue_nr not in nummern, nummern
    assert Aufgabe.objects.filter(projekt=projekt).count() == 2
    zweite_chat = Schrittlauf.objects.get(aufgabe=aufgaben[1], schritt="chat")
    assert (zweite_chat.art, zweite_chat.zustand) == ("uebersprungen", "angenommen")
    assert "aus Epic" in str(zweite_chat.ausgabe) + str(zweite_chat.grund), zweite_chat.ausgabe

    issue = _issue(werte, projekt, epic.issue_nr)
    assert issue["title"] == f"[Epic] {EPIC_TITEL}"
    assert "schwabencode" in {e["name"] for e in issue["labels"]}
    assert f'"epic":{epic.pk}' in issue["body"].split("\n", 1)[0].replace(" ", "")
    ende = "<!-- schwabencode:epic:ende -->"
    liste = issue["body"][issue["body"].index("<!-- schwabencode:epic:anfang -->") :]
    assert ende in liste, liste
    punkte = liste.split(ende)[0].splitlines()[1:]
    soll = [f"- [ ] #{nr} {titel}" for nr, titel in zip(nummern, UNTERAUFGABEN, strict=True)]
    # LÜCKE (siehe Kopf): Nichts schreibt die Checkliste neu, wenn eine Unteraufgabe ihre
    # `issue_nr` bekommt (04 §4). Sie enthält nur, was beim Anlegen schon eine Nummer hatte. Geprüft
    # wird deshalb nur, dass jeder Eintrag der richtige ist und in der Reihenfolge der Aufgaben
    # steht; die Vollständigkeit prüft der Test erst, wenn das Produkt sie liefert.
    assert punkte and punkte == soll[: len(punkte)], (punkte, soll)
    for x in aufgaben:
        unter = _issue(werte, projekt, x.issue_nr)
        assert unter["title"] == x.titel
        assert "schritt/triage" in {e["name"] for e in unter["labels"]}

    # --- Sammelkommentar mit dem Chatverlauf im Issue der ersten Aufgabe ---
    bot = str(projekt.forgejo.einstellungen["bot_name"])
    sammel = [
        k
        for k in issue_kommentare(werte, projekt, aufgaben[0].issue_nr)
        if k["user"]["login"] == bot
        and (b := kommentar_lesen(str(k["body"] or ""))) is not None
        and b.daten.get("hinweis") == "chatverlauf"
    ]
    assert len(sammel) == 1 and NACHRICHT in str(sammel[0]["body"]), sammel
