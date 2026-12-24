"""S07 Handeingriffe in Forgejo (12 §4 S7, 04 §9 „Abgleich“, plan-w5c-2 §3.2).

Eine Aufgabe steht mit Issue im Schritt `umsetzung` (Plan freigegeben, im Issue steht der
Plan-Bereich). Nacheinander greift jemand von Hand in Forgejo ein, danach läuft jeweils ein
Abgleich (`abgleich_einmal`) und die Outbox (`outbox_leeren`), beides mit der Schein-Uhr:
- Etikett: bert setzt `pausiert` und nimmt das Schrittetikett weg. Das Soll kommt zurück, ein
  Hinweis-Kommentar „… Eine Änderung von Hand wurde zurückgesetzt.“ steht im Issue;
- Bot-Kommentar: anna (Leitung, Admin im Repo) ändert den Text eines Laufkommentars. Der Text des
  Solls kommt zurück, der Maschinenblock mit;
- freier Kommentar: bert schreibt einen Kommentar. Es entsteht eine `Notiz` der Quelle `forgejo`,
  die Kette bleibt unberührt (kein Lauf, kein Schrittwechsel);
- Plan-Bereich: bert ändert den Plan im Issue und schreibt einen Absatz außerhalb der Marken. Der
  Plan-Bereich kommt zurück, der Absatz bleibt (04 §4, §9);
- Issue schließen: bert schließt das Issue. Die aktive Aufgabe wird `pausiert` (Grund
  `issue_geschlossen`), ein Hinweis-Kommentar nennt den Grund, das Etikett `pausiert` steht im
  Issue.
Das Schließen kommt zuletzt, weil eine pausierte Aufgabe den Rest nicht mehr prüfbar machte; die
Folge der Eingriffe ist sonst beliebig. Nach jedem Abgleich zeigt ein zweiter, dass der Stand
ruht: Er legt nichts mehr an.
"""

from typing import Any

import pytest

from schwabencode_kern import forgejo
from schwabencode_kern.kommentar import lesen as kommentar_lesen
from schwabencode_web.aufgaben.models import Aufgabe, Notiz, Schrittlauf
from schwabencode_web.forgejo.aufbereitung import HINWEIS_ISSUE_GESCHLOSSEN
from schwabencode_web.forgejo.models import Outbox
from schwabencode_web.projekte.models import Projekt
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    aufgabe_bis,
    forgejo_als,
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


def _repo(projekt: Projekt) -> str:
    return f"{projekt.repo_besitzer}/{projekt.repo_name}"


def _etiketten(testwerte: dict[str, Any], projekt: Projekt, nr: int | None) -> set[str]:
    with leser(testwerte) as f:
        antwort = f.get(f"/repos/{_repo(projekt)}/issues/{nr}/labels")
    assert antwort.status_code == 200, antwort.status_code
    return {str(e["name"]) for e in antwort.json()}


def _issue(testwerte: dict[str, Any], projekt: Projekt, nr: int | None) -> dict[str, Any]:
    with leser(testwerte) as f:
        antwort = f.get(f"/repos/{_repo(projekt)}/issues/{nr}")
    assert antwort.status_code == 200, antwort.status_code
    daten: dict[str, Any] = antwort.json()
    return daten


def _bot_kommentare(
    testwerte: dict[str, Any], projekt: Projekt, nr: int | None
) -> list[tuple[int, str, dict[str, Any]]]:
    """Die Kommentare des Bots im Issue: (Forgejo-ID, Text, Maschinenblock), nach ID."""
    bot = str(projekt.forgejo.einstellungen["bot_name"])
    erg = []
    for k in sorted(issue_kommentare(testwerte, projekt, nr), key=lambda k: int(k["id"])):
        if k["user"]["login"] == bot:
            block = kommentar_lesen(str(k["body"] or ""))
            assert block is not None, str(k["body"])[:200]
            erg.append((int(k["id"]), str(k["body"]), dict(block.daten)))
    return erg


def _hinweise(
    testwerte: dict[str, Any], projekt: Projekt, nr: int | None, art: str
) -> list[tuple[int, str]]:
    return [
        (kid, text)
        for kid, text, daten in _bot_kommentare(testwerte, projekt, nr)
        if daten.get("hinweis") == art
    ]


def _plan_bereich(text: str) -> str:
    anfang = text.index(forgejo.PLAN_ANFANG)
    ende = text.index(forgejo.PLAN_ENDE, anfang) + len(forgejo.PLAN_ENDE)
    return text[anfang:ende]


def _ruht(projekt: Projekt, uhr: ScheinUhr) -> None:
    """Ein weiterer Abgleich nach der Korrektur legt nichts an: Der Stand in Forgejo ist das
    Soll, die Korrekturen selbst lösen keine neue aus."""
    vorher = list(Outbox.objects.order_by("pk").values_list("pk", "zustand"))
    abgleich_einmal(projekt, uhr)
    assert list(Outbox.objects.order_by("pk").values_list("pk", "zustand")) == vorher


def test_S07_handeingriffe_in_forgejo(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt = projekt_e2e(als("anna", werte), werte, w, ca_pem)
    clients = {name: als(name, werte) for name in ("anna", "bert")}
    uhr = ScheinUhr()
    a = aufgabe_bis(clients, projekt, "plan-freigabe", werte, uhr)
    nr = a.issue_nr
    assert nr is not None
    basis = f"/p/{projekt.kurz}/a/{a.pk}"
    antwort = clients["anna"].post(
        f"{basis}/schritt/plan-freigabe/", {"erwartete_version": str(a.version)}
    )
    assert antwort.status_code == 302, antwort.status_code
    jobs_abarbeiten()
    outbox_leeren(uhr)
    abgleich_einmal(projekt, uhr)
    a = Aufgabe.objects.get(pk=a.pk)
    assert (a.schritt, a.zustand) == ("umsetzung", "aktiv")

    # Das Soll, an dem jeder Eingriff gemessen wird.
    soll_etiketten = _etiketten(werte, projekt, nr)
    assert {"schwabencode", "schritt/umsetzung"} <= soll_etiketten, soll_etiketten
    soll_text = str(_issue(werte, projekt, nr)["body"])
    soll_plan = _plan_bereich(soll_text)
    laufkommentare = [
        (kid, text) for kid, text, daten in _bot_kommentare(werte, projekt, nr) if "lauf" in daten
    ]
    assert laufkommentare, "die Läufe bis zur Freigabe stehen als Kommentare im Issue"
    ziel_kommentar, soll_kommentar = laufkommentare[-1]
    laeufe_vorher = Schrittlauf.objects.filter(aufgabe=a).count()

    # --- Etikett ändern: Rücksetzung mit Hinweis-Kommentar ---
    assert not _hinweise(werte, projekt, nr, "etiketten")
    with forgejo_als("bert", werte) as f:
        falsch = sorted((soll_etiketten - {"schritt/umsetzung"}) | {"pausiert"})
        http = f.put(f"/repos/{_repo(projekt)}/issues/{nr}/labels", json={"labels": falsch})
    assert http.status_code == 200, f"Etiketten: {http.status_code} {http.text[:300]}"
    assert _etiketten(werte, projekt, nr) == set(falsch)
    abgleich_einmal(projekt, uhr)
    zeilen = list(
        Outbox.objects.filter(aufgabe=a, zustand="offen").values_list("aktion", flat=True)
    )
    assert sorted(zeilen) == ["etiketten_setzen", "kommentar_anlegen"], zeilen
    outbox_leeren(uhr)
    assert _etiketten(werte, projekt, nr) == soll_etiketten
    hinweise = _hinweise(werte, projekt, nr, "etiketten")
    assert len(hinweise) == 1 and forgejo.HINWEIS_ETIKETTEN in hinweise[0][1], hinweise
    _ruht(projekt, uhr)
    assert len(_hinweise(werte, projekt, nr, "etiketten")) == 1

    # --- Bot-Kommentar ändern: der Text des Solls kommt zurück ---
    with forgejo_als("anna", werte) as f:
        http = f.patch(
            f"/repos/{_repo(projekt)}/issues/comments/{ziel_kommentar}",
            json={"body": "Von Hand umgeschrieben."},
        )
    assert http.status_code == 200, f"Kommentar: {http.status_code} {http.text[:300]}"
    ist = {k["id"]: k["body"] for k in issue_kommentare(werte, projekt, nr)}
    assert ist[ziel_kommentar] == "Von Hand umgeschrieben."
    abgleich_einmal(projekt, uhr)
    zeilen = list(
        Outbox.objects.filter(aufgabe=a, zustand="offen").values_list("aktion", flat=True)
    )
    assert zeilen == ["kommentar_aendern"], zeilen
    outbox_leeren(uhr)
    ist = {k["id"]: k["body"] for k in issue_kommentare(werte, projekt, nr)}
    assert ist[ziel_kommentar] == soll_kommentar
    _ruht(projekt, uhr)

    # --- freier Kommentar: eine Notiz, keine Wirkung auf die Kette ---
    assert not Notiz.objects.filter(aufgabe=a, quelle="forgejo").exists()
    with forgejo_als("bert", werte) as f:
        http = f.post(
            f"/repos/{_repo(projekt)}/issues/{nr}/comments",
            json={"body": "Bitte auch den Abschied."},
        )
    assert http.status_code == 201, f"Kommentar: {http.status_code} {http.text[:300]}"
    kommentar_id = int(http.json()["id"])
    abgleich_einmal(projekt, uhr)
    notiz = Notiz.objects.get(aufgabe=a, quelle="forgejo")
    assert (notiz.forgejo_kommentar_id, notiz.autor_name, notiz.text) == (
        kommentar_id,
        "bert",
        "Bitte auch den Abschied.",
    )
    a = Aufgabe.objects.get(pk=a.pk)
    assert (a.schritt, a.zustand) == ("umsetzung", "aktiv")
    assert Schrittlauf.objects.filter(aufgabe=a).count() == laeufe_vorher
    assert not Outbox.objects.filter(aufgabe=a, zustand="offen").exists()
    _ruht(projekt, uhr)
    assert Notiz.objects.filter(aufgabe=a, quelle="forgejo").count() == 1

    # --- Plan-Bereich ändern: Plan kommt zurück, der Text außerhalb der Marken bleibt ---
    text = str(_issue(werte, projekt, nr)["body"])
    neu = text.replace(soll_plan, f"{forgejo.PLAN_ANFANG}\nPlan von Hand.\n{forgejo.PLAN_ENDE}")
    neu += "\n\nAbsatz von Hand außerhalb des Plans."
    assert neu != text
    with forgejo_als("bert", werte) as f:
        http = f.patch(f"/repos/{_repo(projekt)}/issues/{nr}", json={"body": neu})
    assert http.status_code == 201, f"Beschreibung: {http.status_code} {http.text[:300]}"
    abgleich_einmal(projekt, uhr)
    zeilen = list(
        Outbox.objects.filter(aufgabe=a, zustand="offen").values_list("aktion", flat=True)
    )
    assert zeilen == ["issue_aendern"], zeilen
    outbox_leeren(uhr)
    danach = str(_issue(werte, projekt, nr)["body"])
    assert _plan_bereich(danach) == soll_plan
    assert danach.endswith("Absatz von Hand außerhalb des Plans.")
    assert "Plan von Hand." not in danach
    _ruht(projekt, uhr)

    # --- Issue schließen: Aufgabe pausiert, Hinweis-Kommentar, Etikett `pausiert` ---
    with forgejo_als("bert", werte) as f:
        http = f.patch(f"/repos/{_repo(projekt)}/issues/{nr}", json={"state": "closed"})
    assert http.status_code == 201, f"Schließen: {http.status_code} {http.text[:300]}"
    assert _issue(werte, projekt, nr)["state"] == "closed"
    abgleich_einmal(projekt, uhr)
    a = Aufgabe.objects.get(pk=a.pk)
    assert (a.zustand, a.pause_grund) == ("pausiert", "issue_geschlossen"), (
        a.zustand,
        a.pause_grund,
    )
    assert a.schritt == "umsetzung"
    outbox_leeren(uhr)
    pausiert = _hinweise(werte, projekt, nr, "pausiert")
    assert len(pausiert) == 1 and HINWEIS_ISSUE_GESCHLOSSEN in pausiert[0][1], pausiert
    assert "pausiert" in _etiketten(werte, projekt, nr)
    assert _issue(werte, projekt, nr)["state"] == "closed", (
        "Schwabencode öffnet es nicht von selbst"
    )
    _ruht(projekt, uhr)
    assert len(_hinweise(werte, projekt, nr, "pausiert")) == 1
