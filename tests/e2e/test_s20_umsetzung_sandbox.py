"""S20 Umsetzung in der Sandbox (12 §4): Schritte 8 und 9 mit der Schein-KI auf sshziel.

Die Aufgabe trägt den Schein-Fall `s20` (06 §2): der Plan hat zwei Schritte am Testprojekt
`rechner` (erst ein roter Test für `teilen`, dann die Funktion), die Umsetzung je Unterlauf eine
eigene Folge (`folge.s20.<n>.json`). Geprüft wird:
- das vorbereitete Abbild wird einmal gebaut und von den folgenden Läufen wiederverwendet;
- je Planschritt ein Commit im Spiegel und in Forgejo, mit der Nachricht aus 05 §10.8;
- Schritt 9 läuft im Arbeitsplatz auf `kopf_commit`, die sperrenden Befehle bestehen;
- jeder Werkzeugaufruf steht als Zeile am Lauf.
Fall `ungueltig` und die Grenze `max_runden` prüfen tests/kern/test_arbeitsschleife_lauf.py und
tests/web/test_laeufe_umsetzung.py (Grenze → `fehlgeschlagen`, Arbeitszweig unverändert).
"""

from typing import Any

import pytest

from schwabencode_kern import arbeitsplatz as kern_arbeitsplatz
from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    als,
    aufgabe_bis,
    forgejo_als,
    jobs_abarbeiten,
    jobs_aufraeumen,
    projekt_e2e,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_S20_umsetzung_in_der_sandbox(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()
    befehle: list[list[str]] = []
    echt = kern_arbeitsplatz.ssh.ausfuehren

    def mitschreiben(sitzung: Any, argv: list[str], *rest: Any, **kw: Any) -> Any:
        befehle.append(list(argv))
        return echt(sitzung, argv, *rest, **kw)

    monkeypatch.setattr(kern_arbeitsplatz.ssh, "ausfuehren", mitschreiben)

    a = aufgabe_bis(clients, projekt, "plan-freigabe", werte, uhr, fall="s20")
    antwort = clients["anna"].post(
        f"/p/{projekt.kurz}/a/{a.pk}/schritt/plan-freigabe/",
        {"aktion": "freigeben", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten()

    a = Aufgabe.objects.get(pk=a.pk)
    laeufe = {x.schritt: x for x in Schrittlauf.objects.filter(aufgabe=a).order_by("nummer")}
    for kennung in ("umsetzung:1", "umsetzung:2", "pruefungen"):
        x = laeufe.get(kennung)
        assert x is not None and x.zustand == "angenommen", (
            kennung,
            x and x.zustand,
            x and x.fehler,
        )
    eins, zwei = laeufe["umsetzung:1"].ausgabe, laeufe["umsetzung:2"].ausgabe
    assert eins["geaenderte_dateien"] == ["tests/test_rechner.py"]
    assert zwei["geaenderte_dateien"] == ["rechner/__init__.py"]
    assert "erwartet rot" in eins["beweis_ausgabe"] and "Exit 0" in zwei["beweis_ausgabe"]
    assert a.kopf_commit == zwei["commit"] != eins["commit"]

    # Commits je Planschritt in Forgejo, der Kopf des Arbeitszweigs ist `kopf_commit`.
    repo = f"{projekt.repo_besitzer}/{projekt.repo_name}"
    with forgejo_als("bert", werte) as f:
        zweig = f.get(f"/repos/{repo}/branches/{a.zweig}")
        assert zweig.status_code == 200, zweig.text
        assert zweig.json()["commit"]["id"] == a.kopf_commit
        commits = f.get(f"/repos/{repo}/commits", params={"sha": a.zweig, "limit": 3}).json()
    nachrichten = [c["commit"]["message"] for c in commits[:2]]
    assert nachrichten[0].startswith("Schritt 2: Teilen ergänzen\n")
    assert nachrichten[1].startswith("Schritt 1: Test für das Teilen schreiben\n")
    assert f"Schwabencode-Aufgabe: #{a.issue_nr}" in nachrichten[0]

    # Schritt 9 auf dem Kopf: die sperrenden Befehle bestehen.
    pruefung = laeufe["pruefungen"].ausgabe
    assert pruefung["commit"] == a.kopf_commit
    sperrend = {p["name"]: p["bestanden"] for p in pruefung["pruefungen"] if p["art"] == "befehl"}
    assert sperrend == {"test": True, "lint": True}, pruefung["pruefungen"]
    assert pruefung["bestanden"] is True

    # Das Abbild entstand einmal (`commit`), drei Läufe fanden es vor (`image inspect`/`exists`).
    gebaut = [b for b in befehle if b[1:2] == ["commit"]]
    gefragt = [b for b in befehle if b[1:3] in (["image", "inspect"], ["image", "exists"])]
    assert len(gebaut) == 1, gebaut
    assert len(gefragt) >= 4, gefragt  # vor und nach dem Bau, dann je Lauf einmal

    werkzeuge = list(
        laeufe["umsetzung:2"].werkzeugaufrufe.order_by("nummer").values_list("werkzeug", "erfolg")
    )
    assert werkzeuge == [("lesen", True), ("aendern", True), ("ausfuehren", True), ("fertig", True)]
