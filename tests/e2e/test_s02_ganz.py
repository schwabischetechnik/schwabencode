"""S2 Hauptkette von Hand, ganz (12 §4 S2): Teil a bis `audit` (test_s02a_hand), dann jede
Station, die die Art `mensch` erlaubt, über das Handformular (audit je Ebene, diff-review), die
Programmschritte 12 bis 15 über das Programm, der Merge durch `anna` in Forgejo, beide Deploys über
die Deploy-Seite, `rueckblick` von Hand. Nach jedem Schritt die Kommentar- und Etikettprüfung aus
S2a; am Ende ist das Issue geschlossen."""

from typing import Any

import pytest

from schwabencode_web.aufgaben.models import Aufgabe, Schrittlauf
from schwabencode_web.aufgaben.speicher import DjangoSpeicher, dienst_fuer
from tests.e2e.test_s02a_hand import (
    ENDZUSTAENDE,
    _belegen,
    _nachziehen,
    _repo,
    fremde_zweige,  # noqa: F401 (Fixture)
    hand_bis_audit,
)
from tests.e2e.test_s03_auslieferung import (
    _auf_dem_ziel,
    _ausloesen,
    _umgebungen,
    _ziel,
    pr_mergen,
)
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    TlsWeiterleitung,
    als,
    hand_einreichen,
    handausgabe,
    jobs_aufraeumen,
    leser,
    ssh_zaehlung,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
LEER = {"befunde": [], "nicht_geprueft": []}


def test_S02_ganz_von_hand(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
    fremde_zweige: list[tuple[str, str]],  # noqa: F811 (importierte Fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anna_vorher = als("anna", werte)
    projekt, clients, a, uhr = hand_bis_audit(
        tls_weiterleitung,
        werte,
        fremde_zweige,
        monkeypatch,
        vorher=lambda p: _umgebungen(anna_vorher, p),
    )
    bert, anna = clients["bert"], clients["anna"]
    aufgabe_id = a.pk

    # --- 10, 11: je Unterlauf das Handformular; 12 befunde läuft als Programm ---
    for _ in range(12):
        if a.schritt not in ("audit", "diff-review"):
            break
        offen = dienst_fuer(projekt).offene_unterlaeufe(DjangoSpeicher(projekt).aufgabe_lesen(a.pk))
        assert offen, (a.schritt, offen)
        hand_einreichen(bert, projekt, a, kennung=offen[0], ausgabe=LEER)
        _nachziehen(projekt, uhr)
        a = _belegen(werte, projekt, aufgabe_id)
    laeufe = [(x.schritt, x.art, x.zustand) for x in Schrittlauf.objects.filter(aufgabe=a)]
    assert a.schritt == "pull-request" and a.pr_nr is not None, laeufe
    assert ("befunde", "programm", "angenommen") in laeufe, laeufe

    # --- 13 pull-request: Merge durch anna in Forgejo, der Abgleich bemerkt ihn ---
    pr_mergen(werte, projekt, a.pr_nr)
    # Der Abgleich nimmt den Lauf an; dessen geänderter Kommentar geht erst im zweiten Durchgang
    # durch die Outbox (`_nachziehen` leert sie vor dem Abgleich).
    _nachziehen(projekt, uhr)
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)
    assert a.schritt == "deploy-integration" and a.merge_commit, (a.schritt, a.merge_commit)

    # --- 14, 15: über die Deploy-Seite (bert auf int, anna mit Bestätigung auf live) ---
    assert _ausloesen(bert, projekt, a, "deploy-integration").status_code == 302
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)
    assert a.schritt == "deploy-live", a.schritt
    antwort = _ausloesen(anna, projekt, a, "deploy-live", bestaetigung=projekt.kurz)
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    _nachziehen(projekt, uhr)
    a = _belegen(werte, projekt, aufgabe_id)
    marke = _auf_dem_ziel(projekt, "cat", f"{_ziel(projekt, 'live')}/eingespielt")
    assert marke.ausgabe.strip() == f"live {a.merge_commit}", marke.ausgabe

    # --- 16 rueckblick von Hand, dann Abschluss: Issue geschlossen ---
    assert a.schritt == "rueckblick", a.schritt
    hand_einreichen(bert, projekt, a, ausgabe=handausgabe(projekt, a))
    _nachziehen(projekt, uhr)
    a = Aufgabe.objects.get(pk=aufgabe_id)
    assert a.zustand == "abgeschlossen", (a.schritt, a.zustand)
    offen_laeufe = Schrittlauf.objects.filter(aufgabe=a).exclude(zustand__in=ENDZUSTAENDE)
    assert not offen_laeufe.exists(), list(offen_laeufe.values_list("schritt", "zustand"))
    with leser(werte) as f:
        issue = f.get(f"/repos/{_repo(projekt)}/issues/{a.issue_nr}").json()
    assert issue["state"] == "closed", issue["state"]
