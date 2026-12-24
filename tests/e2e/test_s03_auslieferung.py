"""Auslieferung (12 §4, 10): S3, S6 Live-Rechte, S11 PR-Sonderfälle, S12 gescheiterter Deploy.

Fall `s19` (Schein-KI, Klasse trivial, ohne Befunde) bis `pull-request`; das Projekt hat die
Umgebungen `int` und `live` auf `sshziel`, je mit eigenem Arbeitsverzeichnis. Den Merge macht
`anna` über die Forgejo-API, der Abgleich bemerkt ihn. `deploy.sh` und `smoke.sh` des
Testprojekts schreiben und prüfen dort die Datei `eingespielt`; `deploy_exit` und `smoke_exit` im
Arbeitsverzeichnis steuern den Fehlschlag (12 §3).
"""

import base64
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.test import Client

from schwabencode_kern import ssh
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_web.aufgaben.models import Aufgabe, Deployprotokoll, Schrittlauf
from schwabencode_web.projekte.models import Projekt, Umgebung, Verbindung
from schwabencode_web.projekte.verbindungen import ssh_verbindung
from tests.hilfen.e2e import (  # noqa: F401 (Fixtures)
    ScheinUhr,
    TlsWeiterleitung,
    abgleich_einmal,
    als,
    aufgabe_bis,
    forgejo_als,
    jobs_abarbeiten,
    jobs_aufraeumen,
    outbox_leeren,
    projekt_e2e,
    tls_weiterleitung,
    werte,
)

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def _ziel(projekt: Projekt, art: str) -> str:
    return f"/home/ziel/{projekt.kurz}-{art}"


def _auf_dem_ziel(projekt: Projekt, *argv: str) -> Befehlsergebnis:
    v = ssh_verbindung(projekt.sandbox)
    with ssh.sitzung(v, Path(settings.SC_DATENVERZEICHNIS)) as s:
        return ssh.ausfuehren(s, list(argv), zeitlimit_s=30)


def _live_verbindung(projekt: Projekt) -> Verbindung:
    """Live braucht eine eigene SSH-Verbindung (A1695); hier zum selben Testrechner wie die
    Sandbox, als zweite Zeile mit denselben Einstellungen und Geheimnissen."""
    sandbox = projekt.sandbox
    assert sandbox is not None
    return Verbindung.objects.create(
        name=f"{sandbox.name}-live",
        art=sandbox.art,
        einstellungen=sandbox.einstellungen,
        geheimnisse=bytes(sandbox.geheimnisse),
        zuletzt_geprueft_am=sandbox.zuletzt_geprueft_am,
        zuletzt_geprueft_ergebnis=sandbox.zuletzt_geprueft_ergebnis,
    )


def _umgebungen(anna: Client, projekt: Projekt) -> None:
    for art in ("int", "live"):
        p = f"umgebung-{art}"
        ssh_pk = _live_verbindung(projekt).pk if art == "live" else projekt.sandbox_id
        antwort = anna.post(
            f"/p/{projekt.kurz}/einrichtung/umgebung/{art}/",
            {
                f"{p}-ssh": str(ssh_pk),
                f"{p}-arbeitsverzeichnis": _ziel(projekt, art),
                f"{p}-erlaubte_befehle": "",
            },
        )
        assert antwort.status_code in (200, 302), antwort.content.decode()[-500:]
        assert Umgebung.objects.filter(projekt=projekt, art=art).exists(), art
        assert _auf_dem_ziel(projekt, "mkdir", "-p", _ziel(projekt, art)).exit_code == 0


def _repo(projekt: Projekt) -> str:
    return f"{projekt.repo_besitzer}/{projekt.repo_name}"


REPO = "werkstatt/testprojekt"
GEMERGT = ("rechner/__init__.py", "von_hand_merge.txt")  # was die Merges hier in `main` ändern


@pytest.fixture(autouse=True)
def hauptzweig_zuruecksetzen(werte: dict[str, Any]) -> Iterator[None]:  # noqa: F811
    """Die Merges dieser Datei ändern `main` des gemeinsamen Test-Repos; ein späterer Fall `s19`
    fände seine Änderung dort schon vor (doppelte Funktion, Lint sperrt). Danach stellt die
    Fixture jede Datei aus `GEMERGT` auf den Stand vor dem Test zurück (Contents-API, nur im
    Test-Forgejo)."""
    with forgejo_als("anna", werte) as f:
        vorher = {}
        for pfad in GEMERGT:
            r = f.get(f"/repos/{REPO}/contents/{pfad}", params={"ref": "main"})
            vorher[pfad] = r.json()["content"] if r.status_code == 200 else None
    yield
    with forgejo_als("anna", werte) as f:
        for pfad, inhalt in vorher.items():
            r = f.get(f"/repos/{REPO}/contents/{pfad}", params={"ref": "main"})
            jetzt = r.json() if r.status_code == 200 else None
            if jetzt is None and inhalt is None:
                continue
            daten = {"message": "e2e: main zurücksetzen", "branch": "main"}
            if inhalt is None:
                assert jetzt is not None
                weg = f.request(
                    "DELETE", f"/repos/{REPO}/contents/{pfad}", json=daten | {"sha": jetzt["sha"]}
                )
                assert weg.status_code == 200, weg.text
            elif jetzt is None or jetzt["content"] != inhalt:
                daten |= {"content": inhalt}
                if jetzt is not None:
                    daten |= {"sha": jetzt["sha"]}
                methode = "PUT" if jetzt is not None else "POST"
                neu = f.request(methode, f"/repos/{REPO}/contents/{pfad}", json=daten)
                assert neu.status_code in (200, 201), neu.text


def _bis_pr(
    wert: dict[str, Any], w: Any, ca_pem: Any, projekt: Projekt | None = None
) -> tuple[Projekt, dict[str, Client], Aufgabe, ScheinUhr]:
    """Eine Aufgabe des Falls `s19` bis `pull-request`, der PR liegt in Forgejo."""
    if projekt is None:
        projekt = projekt_e2e(als("anna", wert), wert, w, ca_pem)
        _umgebungen(als("anna", wert), projekt)
    clients = {name: als(name, wert) for name in ("anna", "bert")}
    uhr = ScheinUhr()
    a = aufgabe_bis(clients, projekt, "plan-freigabe", wert, uhr, fall="s19")
    antwort = clients["anna"].post(
        f"/p/{projekt.kurz}/a/{a.pk}/schritt/plan-freigabe/",
        {"aktion": "freigeben", "erwartete_version": str(a.version)},
    )
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten(runden=60)
    outbox_leeren(uhr)
    a = Aufgabe.objects.get(pk=a.pk)
    laeufe = [(x.schritt, x.art, x.zustand) for x in Schrittlauf.objects.filter(aufgabe=a)]
    assert a.schritt == "pull-request" and a.pr_nr is not None, laeufe
    with forgejo_als("bert", wert) as f:
        pr = f.get(f"/repos/{_repo(projekt)}/pulls/{a.pr_nr}").json()
    assert pr["head"]["ref"] == a.zweig and pr["head"]["sha"] == a.kopf_commit, pr["head"]
    assert pr["body"].startswith(f"Bezug: #{a.issue_nr}") and "Closes" not in pr["body"]
    return projekt, clients, a, uhr


def pr_mergen(wert: dict[str, Any], projekt: Projekt, nr: int | None) -> None:
    """anna mergt PR `nr` in Forgejo. Solange Forgejo die Mergebarkeit noch prüft, antwortet es
    mit 405 „Please try again later“; dann bis zu zehnmal je eine Sekunde später erneut."""
    with forgejo_als("anna", wert) as f:
        for _ in range(10):
            antwort = f.post(f"/repos/{_repo(projekt)}/pulls/{nr}/merge", json={"Do": "merge"})
            if antwort.status_code != 405 or "try again later" not in antwort.text:
                break
            time.sleep(1)
    assert antwort.status_code == 200, antwort.text


def _mergen(wert: dict[str, Any], projekt: Projekt, a: Aufgabe, uhr: ScheinUhr) -> Aufgabe:
    pr_mergen(wert, projekt, a.pr_nr)
    abgleich_einmal(projekt, uhr)
    jobs_abarbeiten()
    outbox_leeren(uhr)
    neu = Aufgabe.objects.get(pk=a.pk)
    assert neu.schritt == "deploy-integration" and len(neu.merge_commit) == 40, (
        neu.schritt,
        neu.zustand,
        neu.merge_commit,
    )
    return neu


def _ausloesen(c: Client, projekt: Projekt, a: Aufgabe, kennung: str, **daten: str) -> Any:
    url = f"/p/{projekt.kurz}/a/{a.pk}/schritt/{kennung}/"
    return c.post(url, {"erwartete_version": str(a.version), **daten})


def _deploys(a: Aufgabe, kennung: str) -> list[Schrittlauf]:
    return list(Schrittlauf.objects.filter(aufgabe=a, schritt=kennung).order_by("nummer"))


def test_S03_hauptkette_bis_live(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    w, ca_pem = tls_weiterleitung
    projekt, clients, a, uhr = _bis_pr(werte, w, ca_pem)
    a = _mergen(werte, projekt, a, uhr)

    seite = clients["bert"].get(f"/p/{projekt.kurz}/a/{a.pk}/schritt/deploy-integration/")
    assert seite.status_code == 200 and "v1_merge_im_hauptzweig" in seite.content.decode()
    antwort = _ausloesen(clients["bert"], projekt, a, "deploy-integration")
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten()
    (x,) = _deploys(a, "deploy-integration")
    assert x.zustand == "angenommen", (x.zustand, x.fehler, x.ausgabe)

    a = Aufgabe.objects.get(pk=a.pk)
    assert a.schritt == "deploy-live", a.schritt
    antwort = _ausloesen(clients["anna"], projekt, a, "deploy-live", bestaetigung=projekt.kurz)
    assert antwort.status_code == 302, antwort.content.decode()[-800:]
    jobs_abarbeiten()
    outbox_leeren(uhr)
    (y,) = _deploys(a, "deploy-live")
    assert y.zustand == "angenommen", (y.zustand, y.fehler, y.ausgabe)
    assert (y.ausgabe["deploy_exit"], y.ausgabe["smoke_exit"]) == (0, 0)

    for art in ("int", "live"):
        marke = _auf_dem_ziel(projekt, "cat", f"{_ziel(projekt, art)}/eingespielt")
        assert marke.ausgabe.strip() == f"{art} {a.merge_commit}", marke.ausgabe
        u = Umgebung.objects.get(projekt=projekt, art=art)
        assert (u.stand_commit, u.smoke_gescheitert) == (a.merge_commit, False)
    protokolle = Deployprotokoll.objects.filter(aufgabe=a).values_list("skript", "exit_code")
    assert sorted(protokolle) == [("deploy", 0), ("deploy", 0), ("smoke", 0), ("smoke", 0)]

    # B8, Schritt 16: der Rückblick läuft mit KI und wird automatisch angenommen; danach ist die
    # Aufgabe abgeschlossen und das Issue geschlossen (03 Z.135).
    jobs_abarbeiten()
    outbox_leeren(uhr)
    a = Aufgabe.objects.get(pk=a.pk)
    rueck = Schrittlauf.objects.get(aufgabe=a, schritt="rueckblick")
    assert (rueck.art, rueck.zustand) == ("ki", "angenommen"), (rueck.zustand, rueck.fehler)
    assert rueck.ausgabe["vorschlaege"], rueck.ausgabe
    assert a.zustand == "abgeschlossen", (a.schritt, a.zustand)
    with forgejo_als("anna", werte) as f:
        issue = f.get(f"/repos/{_repo(projekt)}/issues/{a.issue_nr}").json()
    assert issue["state"] == "closed", issue["state"]


def test_S06_live_rechte(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    """`bert` (Entwickler) versucht Live: 403, kein Zustandswechsel, kein SSH-Aufruf (keine
    Markerdatei), kein Kommentar."""
    w, ca_pem = tls_weiterleitung
    projekt, clients, a, uhr = _bis_pr(werte, w, ca_pem)
    a = _mergen(werte, projekt, a, uhr)
    assert _ausloesen(clients["bert"], projekt, a, "deploy-integration").status_code == 302
    jobs_abarbeiten()
    outbox_leeren(uhr)
    a = Aufgabe.objects.get(pk=a.pk)
    assert a.schritt == "deploy-live"
    with forgejo_als("bert", werte) as f:
        vorher = len(f.get(f"/repos/{_repo(projekt)}/issues/{a.issue_nr}/comments").json())
    url = f"/p/{projekt.kurz}/a/{a.pk}/schritt/deploy-live/"
    assert clients["bert"].get(url).status_code == 403
    daten = {"bestaetigung": projekt.kurz}
    assert _ausloesen(clients["bert"], projekt, a, "deploy-live", **daten).status_code == 403
    jobs_abarbeiten()
    outbox_leeren(uhr)
    assert Aufgabe.objects.get(pk=a.pk).version == a.version
    assert _deploys(a, "deploy-live") == []
    marke = _auf_dem_ziel(projekt, "test", "-e", f"{_ziel(projekt, 'live')}/eingespielt")
    assert marke.exit_code == 1
    with forgejo_als("bert", werte) as f:
        nachher = len(f.get(f"/repos/{_repo(projekt)}/issues/{a.issue_nr}/comments").json())
    assert nachher == vorher


def test_S12_auslieferung_scheitert(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    """`deploy_exit` = 1: Lauf `fehlgeschlagen`, `stand_commit` bleibt. Dann `smoke_exit` = 1:
    `fehlgeschlagen`, `stand_commit` gesetzt und `smoke_gescheitert` (10 §4 Punkt 6)."""
    w, ca_pem = tls_weiterleitung
    projekt, clients, a, uhr = _bis_pr(werte, w, ca_pem)
    a = _mergen(werte, projekt, a, uhr)
    ziel = _ziel(projekt, "int")
    schreiben = 'printf 1 > "$1/$2"'
    assert _auf_dem_ziel(projekt, "sh", "-c", schreiben, "sh", ziel, "deploy_exit").exit_code == 0
    assert _ausloesen(clients["bert"], projekt, a, "deploy-integration").status_code == 302
    jobs_abarbeiten()
    (x,) = _deploys(a, "deploy-integration")
    assert x.zustand == "fehlgeschlagen" and "deploy_exit 1" in x.fehler, (x.zustand, x.fehler)
    u = Umgebung.objects.get(projekt=projekt, art="int")
    assert (u.stand_commit, u.smoke_gescheitert) == ("", False)

    assert _auf_dem_ziel(projekt, "rm", f"{ziel}/deploy_exit").exit_code == 0
    assert _auf_dem_ziel(projekt, "sh", "-c", schreiben, "sh", ziel, "smoke_exit").exit_code == 0
    a = Aufgabe.objects.get(pk=a.pk)
    assert a.schritt == "deploy-integration"
    assert _ausloesen(clients["bert"], projekt, a, "deploy-integration").status_code == 302
    jobs_abarbeiten()
    erster, zweiter = _deploys(a, "deploy-integration")
    assert zweiter.zustand == "fehlgeschlagen", (zweiter.zustand, zweiter.fehler)
    assert (zweiter.ausgabe["deploy_exit"], zweiter.ausgabe["smoke_exit"]) == (0, 1)
    u.refresh_from_db()
    assert (u.stand_commit, u.smoke_gescheitert) == (a.merge_commit, True)
    assert Aufgabe.objects.get(pk=a.pk).schritt == "deploy-integration"


def _datei_auf_dem_zweig(wert: dict[str, Any], projekt: Projekt, a: Aufgabe, pfad: str) -> None:
    inhalt = base64.b64encode(b"von Hand\n").decode()
    with forgejo_als("bert", wert) as f:
        antwort = f.post(
            f"/repos/{_repo(projekt)}/contents/{pfad}",
            json={"content": inhalt, "message": "von Hand", "branch": a.zweig},
        )
    assert antwort.status_code == 201, antwort.text


def test_S11_pr_sonderfaelle(
    tls_weiterleitung: TlsWeiterleitung,  # noqa: F811 (importierte Fixture)
    werte: dict[str, Any],  # noqa: F811 (importierte Fixture)
) -> None:
    """PR-Kopf von Hand geändert: zurück zu `pruefungen`. PR ohne Merge geschlossen: pausiert.
    Merge an der Anwendung vorbei (Kopf ungeprüft): pausiert mit Hinweis (03 §5)."""
    w, ca_pem = tls_weiterleitung
    projekt, _, kopf, uhr = _bis_pr(werte, w, ca_pem)
    _datei_auf_dem_zweig(werte, projekt, kopf, "von_hand_kopf.txt")
    abgleich_einmal(projekt, uhr)
    kopf = Aufgabe.objects.get(pk=kopf.pk)
    assert kopf.schritt == "pruefungen", (kopf.schritt, kopf.zustand)

    _, _, zu, uhr = _bis_pr(werte, w, ca_pem, projekt)
    with forgejo_als("bert", werte) as f:
        antwort = f.patch(f"/repos/{_repo(projekt)}/pulls/{zu.pr_nr}", json={"state": "closed"})
    assert antwort.status_code == 201, antwort.text
    abgleich_einmal(projekt, uhr)
    zu = Aufgabe.objects.get(pk=zu.pk)
    assert (zu.zustand, zu.pause_grund) == ("pausiert", "pr_geschlossen"), (
        zu.zustand,
        zu.pause_grund,
    )

    _, _, vorbei, uhr = _bis_pr(werte, w, ca_pem, projekt)
    _datei_auf_dem_zweig(werte, projekt, vorbei, "von_hand_merge.txt")
    pr_mergen(werte, projekt, vorbei.pr_nr)
    abgleich_einmal(projekt, uhr)
    vorbei = Aufgabe.objects.get(pk=vorbei.pk)
    assert vorbei.zustand == "pausiert" and len(vorbei.merge_commit) == 40, (
        vorbei.zustand,
        vorbei.pause_grund,
    )
