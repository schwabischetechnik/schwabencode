# SPDX-License-Identifier: EUPL-1.2
"""B7: Deploy-Seite (09 §4 „Deploy“, 10 §5) und Deploy-Lauf im Worker (10 §4) mit Schein-SSH.

Git, Spiegel und SSH sind Nähte (`auslieferung.tatsachen`, `git`, `ssh`): geprüft wird, wer
auslösen darf, dass der Lauf vor dem Einspielen erneut prüft, was in Protokoll und Umgebung landet
und dass kein Geheimnis im Protokoll steht."""

import shlex
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from django.utils import timezone

from schwabencode_kern import deploy, git, ssh
from schwabencode_kern.befund import BefundSatz
from schwabencode_kern.kette import Aufgabe as KernAufgabe
from schwabencode_kern.pruefungen.typen import Befehlsergebnis
from schwabencode_kern.zustand import LaufArt, LaufZustand
from schwabencode_web.aufgaben import handumsetzung
from schwabencode_web.aufgaben import models as m
from schwabencode_web.aufgaben.speicher import DjangoSpeicher
from schwabencode_web.laeufe import auslieferung, programm
from schwabencode_web.projekte import verbindungen
from schwabencode_web.projekte.geheimnisse import verschluesseln
from schwabencode_web.projekte.models import Rolle, Umgebung, Verbindung
from tests.hilfen.web_seiten import Besetzung, angemeldet
from tests.web.handlung_hilfen import aufgabe, bereit, lauf

pytestmark = [pytest.mark.db, pytest.mark.django_db]

KOPF = "b" * 40
MERGE = "c" * 40
GEHEIM = "wert-1a2b3c4d5e6f"
ZIEL = "/srv/ziel mit leer"


def _projekt(monkeypatch: pytest.MonkeyPatch) -> Besetzung:
    b = bereit(monkeypatch)
    v = Verbindung.objects.create(
        name="ssh-ziel", art="ssh", einstellungen={}, geheimnisse=verschluesseln({})
    )
    for art in ("int", "live"):
        Umgebung.objects.create(projekt=b.projekt, art=art, ssh=v, arbeitsverzeichnis=ZIEL)
    monkeypatch.setattr(
        auslieferung,
        "tatsachen",
        lambda _p, ka, art: deploy.Tatsachen(
            art,
            ka.merge_commit,
            Umgebung.objects.get(projekt=b.projekt, art=art).stand_commit,
            True,
            True,
            True,
            True,
            timezone.now(),
        ),
    )
    return b


def _bei_live(b: Besetzung, issue_nr: int = 42) -> KernAufgabe:
    a = aufgabe(b, "deploy-live", kopf_commit=KOPF, merge_commit=MERGE, issue_nr=issue_nr)
    lauf(b, a, "pruefungen", LaufZustand.ANGENOMMEN, LaufArt.PROGRAMM, commit=KOPF)
    lauf(b, a, "deploy-integration", LaufZustand.ANGENOMMEN, LaufArt.PROGRAMM, commit=MERGE)
    return a


def _laeufe(a: KernAufgabe, schritt: str) -> list[m.Schrittlauf]:
    return list(m.Schrittlauf.objects.filter(aufgabe_id=a.id, schritt=schritt).order_by("nummer"))


def test_live_ausloesen_nur_leitung_mit_bestaetigung(monkeypatch: pytest.MonkeyPatch) -> None:
    b = _projekt(monkeypatch)
    a = _bei_live(b)
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/deploy-live/"
    version = str(m.Aufgabe.objects.get(pk=a.id).version)
    daten = {"erwartete_version": version, "bestaetigung": b.projekt.kurz}
    entwickler = angemeldet(b.nutzer("entwickler"))
    assert entwickler.get(url).status_code == 403
    assert entwickler.post(url, daten).status_code == 403
    leitung = angemeldet(b.nutzer("leitung"))
    seite = leitung.get(url)
    assert seite.status_code == 200 and "v6_rolle" in seite.content.decode()
    assert leitung.post(url, daten | {"bestaetigung": "falsch"}).status_code == 400
    assert _laeufe(a, "deploy-live") == []
    antwort = leitung.post(url, daten)
    assert antwort.status_code == 302, antwort.content.decode()[-600:]
    (x,) = _laeufe(a, "deploy-live")
    assert (x.art, x.zustand, x.ausgeloest_von) == ("programm", "wartend", b.nutzer("leitung"))


@pytest.fixture
def schein_ssh(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Skripte aus dem „Spiegel“ und SSH als Schein; `codes` steuert die Exit-Codes je Skript."""
    lage: dict[str, Any] = {"codes": {"deploy": 0, "smoke": 0}, "zeilen": [], "smoke_da": True}
    inhalt = {deploy.DEPLOY_SKRIPT: b"deploy", deploy.SMOKE_SKRIPT: b"smoke"}
    monkeypatch.setattr(handumsetzung, "zugang_fuer", lambda _p: object())
    monkeypatch.setattr(git, "datei_lesen", lambda _z, _c, pfad: inhalt[pfad])
    monkeypatch.setattr(
        git, "ist_datei", lambda _z, _c, pfad: pfad != deploy.SMOKE_SKRIPT or lage["smoke_da"]
    )
    monkeypatch.setattr(
        handumsetzung, "projektdatei", lambda _p, _z: SimpleNamespace(deploy_zeitlimit_s=1800)
    )
    monkeypatch.setattr(verbindungen, "ssh_verbindung", lambda _v: None)

    @contextmanager
    def sitzung(_v: Any, _d: Any) -> Iterator[str]:
        yield "sitzung"

    def ausfuehren_zeile(_s: str, zeile: str, eingabe: bytes, *, zeitlimit_s: int) -> Any:
        lage["zeilen"].append((zeile, eingabe, zeitlimit_s))
        code = lage["codes"][eingabe.decode()]
        return Befehlsergebnis(code, f"lief mit {GEHEIM}\n", 5, False)

    monkeypatch.setattr(ssh, "sitzung", sitzung)
    monkeypatch.setattr(ssh, "ausfuehren_zeile", ausfuehren_zeile)
    monkeypatch.setattr(programm, "projektgeheimnisse", lambda _p: (GEHEIM,))
    return lage


def _ausgeloest(b: Besetzung, a: KernAufgabe) -> m.Schrittlauf:
    from schwabencode_web.aufgaben.handlungsansichten import akteur
    from schwabencode_web.aufgaben.speicher import dienst_fuer

    leitung = b.nutzer("leitung")
    t = auslieferung.tatsachen(b.projekt, DjangoSpeicher(b.projekt).aufgabe_lesen(a.id), "live")
    dienst_fuer(b.projekt).deploy_ausloesen(
        akteur(leitung, b.projekt), a.id, leitung.username, tatsachen=t
    )
    (x,) = _laeufe(a, "deploy-live")
    return x


@pytest.mark.parametrize(
    ("codes", "smoke_da", "zustand", "stand", "smoke_gescheitert", "protokolle"),
    [
        ({"deploy": 0, "smoke": 0}, True, "angenommen", MERGE, False, ["deploy", "smoke"]),
        ({"deploy": 0, "smoke": 1}, True, "fehlgeschlagen", MERGE, True, ["deploy", "smoke"]),
        ({"deploy": 1, "smoke": 0}, True, "fehlgeschlagen", "", False, ["deploy"]),
        ({"deploy": 0, "smoke": 0}, False, "angenommen", MERGE, False, ["deploy", "smoke"]),
    ],
)
def test_deploy_lauf(
    monkeypatch: pytest.MonkeyPatch,
    schein_ssh: dict[str, Any],
    codes: dict[str, int],
    smoke_da: bool,
    zustand: str,
    stand: str,
    smoke_gescheitert: bool,
    protokolle: list[str],
) -> None:
    b = _projekt(monkeypatch)
    a = _bei_live(b)
    schein_ssh["codes"], schein_ssh["smoke_da"] = codes, smoke_da
    x = _ausgeloest(b, a)
    programm.ausfuehren(x.pk)
    x.refresh_from_db()
    assert x.zustand == zustand, (x.zustand, x.fehler, x.ausgabe)
    assert x.ausgabe["deploy_exit"] == codes["deploy"]
    u = Umgebung.objects.get(projekt=b.projekt, art="live")
    assert (u.stand_commit, u.smoke_gescheitert) == (stand, smoke_gescheitert)
    zeilen = m.Deployprotokoll.objects.filter(lauf=x).order_by("pk")
    assert [d.skript for d in zeilen] == protokolle
    assert all(GEHEIM not in d.ausgabe for d in zeilen)
    if not smoke_da:
        assert zeilen[1].ausgabe == auslieferung.KEIN_SMOKE and zeilen[1].exit_code is None
    zeile, eingabe, zeitlimit = schein_ssh["zeilen"][0]
    assert eingabe == b"deploy" and zeitlimit == 1800
    assert shlex.split(zeile)[-6:] == ["sh", ZIEL, "42", b.projekt.kurz, "live", MERGE]


def test_live_lauf_ohne_leitung_spielt_nichts_ein(
    monkeypatch: pytest.MonkeyPatch, schein_ssh: dict[str, Any]
) -> None:
    """10 §5: Der Lauf prüft mit dem auslösenden Menschen und seiner Rolle von jetzt. Wurde die
    Rolle seit dem Klick entzogen, oder fehlt der Mensch, läuft kein Skript."""
    b = _projekt(monkeypatch)
    a = _bei_live(b)
    x = _ausgeloest(b, a)
    Rolle.objects.filter(projekt=b.projekt, nutzer=b.nutzer("leitung")).update(rolle="entwickler")
    programm.ausfuehren(x.pk)
    x.refresh_from_db()
    assert x.zustand == "fehlgeschlagen" and schein_ssh["zeilen"] == []
    v6 = next(p for p in x.ausgabe["vorpruefungen"] if p["name"] == "v6_rolle")
    assert v6["bestanden"] is False
    # Ein Live-Lauf ohne auslösenden Menschen (kein Weg des Produkts legt ihn so an).
    ohne = _bei_live(b, issue_nr=43)
    y = lauf(
        b, ohne, "deploy-live", LaufZustand.WARTEND, LaufArt.PROGRAMM, eingabe={"commit": MERGE}
    )
    programm.ausfuehren(y.id)
    assert m.Schrittlauf.objects.get(pk=y.id).zustand == "fehlgeschlagen"
    assert schein_ssh["zeilen"] == [] and not m.Deployprotokoll.objects.exists()


def test_pr_text_nach_vorlage() -> None:
    plan = {"ziel": "Summe korrigieren", "schritte": [{"nr": 1, "ziel": "Grenze anpassen"}]}
    a = KernAufgabe(id=3, schritt="pull-request", issue_nr=9, plan=plan, sperrliste=())
    befunde: tuple[BefundSatz, ...] = ()
    text = auslieferung.pr_text(a, [], befunde, "https://sc.example.org/p/x/a/3/")
    assert text.startswith("Bezug: #9\n")
    assert "## Ziel\nSumme korrigieren" in text and "- 1. Grenze anpassen: –" in text
    assert "## Sperrliste\nnicht berührt" in text
    assert "[Verlauf in Schwabencode](https://sc.example.org/p/x/a/3/)" in text
    assert "Closes" not in text and "Fixes" not in text


def test_deaktivierter_instanz_admin_spielt_nichts_ein(
    monkeypatch: pytest.MonkeyPatch, schein_ssh: dict[str, Any]
) -> None:
    """Diff-Review B7 (2): ein deaktiviertes Konto hat keine Rolle, auch als Instanz-Admin nicht."""
    b = _projekt(monkeypatch)
    a = _bei_live(b)
    x = _ausgeloest(b, a)
    leitung = b.nutzer("leitung")
    leitung.ist_instanz_admin, leitung.is_active = True, False
    leitung.save(update_fields=["ist_instanz_admin", "is_active"])
    programm.ausfuehren(x.pk)
    x.refresh_from_db()
    assert x.zustand == "fehlgeschlagen" and schein_ssh["zeilen"] == []
    assert not m.Deployprotokoll.objects.exists()


def test_post_auf_eine_andere_umgebung_wird_abgewiesen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Diff-Review B7 (4): steht die Aufgabe in deploy-live, löst die int-Seite nichts aus (dort
    fehlte die Bestätigung mit der Kurzbezeichnung)."""
    b = _projekt(monkeypatch)
    a = _bei_live(b)
    c = angemeldet(b.nutzer("leitung"))
    version = m.Aufgabe.objects.get(pk=a.id).version
    url = f"/p/{b.projekt.kurz}/a/{a.id}/schritt/deploy-integration/"
    antwort = c.post(url, {"erwartete_version": str(version)})
    assert antwort.status_code == 409
    assert not _laeufe(a, "deploy-live")
