"""B7: Befehlszeile des Deploys (10 §2), Tatsachen vor dem Ereignis (A431), Vorprüfung des Laufs,
keine Wiederholung eines Deploys durch das Programm (R2, 10 §5)."""

import shlex
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from schwabencode_kern import deploy
from schwabencode_kern.dienst import Abgelehnt, Akteur
from schwabencode_kern.zustand import AufgabeZustand, LaufArt, LaufZustand, Rolle
from tests.hilfen.uhr import BEGINN
from tests.kern.test_dienst_szenarien import (
    ENTW,
    LEITUNG,
    MERGE,
    _bei,
    _deploy_bereit,
    _lauf,
    _neu,
)

C = "a" * 40


def test_skript_zeile_maskiert_jeden_teil() -> None:
    zeile = deploy.skript_zeile("/srv/a b;rm -rf ~", 7, "web$(id)", "live", C, 1800)
    teile = shlex.split(zeile)
    assert teile[:4] == ["timeout", "--signal=TERM", "--kill-after=30", "1800"]
    assert teile[4:7] == ["sh", "-c", deploy._SKRIPT_AUFRUF]
    assert teile[7:] == ["sh", "/srv/a b;rm -rf ~", "7", "web$(id)", "live", C]


@pytest.mark.parametrize(
    ("verzeichnis", "umgebung", "commit"),
    [
        ("/srv/x", "live", "a" * 39),  # kein voller Commit
        ("/srv/x", "live", "A" * 40),  # nur Kleinbuchstaben
        ("/srv/x", "live", C + "\n"),
        ("/srv/x", "dev", C),  # dev nur für das Programm (09 §2 Z.61)
        ("srv/x", "int", C),  # relativ
    ],
)
def test_skript_zeile_lehnt_ab(verzeichnis: str, umgebung: str, commit: str) -> None:
    with pytest.raises(ValueError):
        deploy.skript_zeile(verzeichnis, 7, "web", umgebung, commit, 1800)


GRUND = deploy.Tatsachen(
    umgebung="int",
    merge_commit=MERGE,
    stand_commit="",
    merge_im_hauptzweig=True,
    deploy_sh_vorhanden=True,
    stand_ist_vorfahre=True,
    ssh_test_ok=True,
    ssh_test_zeit=BEGINN,
)


LIVE = replace(GRUND, umgebung="live")


def _tatsachen(**kw: Any) -> deploy.Tatsachen:
    return replace(GRUND, **kw)


def _live_laeuft(d: Any, sp: Any) -> tuple[Any, Any]:
    a = _bei(sp, "deploy-live", kopf_commit="k" * 40, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit="k" * 40)
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=LIVE)
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    return a, lauf


def test_tatsachen_einer_anderen_umgebung_gelten_nicht() -> None:
    """Diff-Review B7 (4): eine Seite für int löst bei Live nichts aus (Bestätigung entfiele)."""
    d, sp = _neu()
    a, _lauf_live = _live_laeuft(d, sp)
    with pytest.raises(Abgelehnt, match="Stand hat sich"):
        d.deploy_vorpruefen(LEITUNG, a.id, GRUND)


@pytest.mark.parametrize("wie", ["abgebrochen", "pausiert", "ueberholt"])
def test_nachpruefung_nur_fuer_einen_lauf_der_noch_gilt(wie: str) -> None:
    """Diff-Review B7 (1): abgebrochen, pausiert, überholt: der Worker spielt nichts ein."""
    d, sp = _neu()
    a, lauf = _live_laeuft(d, sp)
    assert all(p.bestanden for p in d.deploy_vorpruefen(LEITUNG, a.id, LIVE, ohne_lauf=lauf.id))
    if wie == "abgebrochen":
        sp.lauf_aendern(replace(lauf, zustand=LaufZustand.ABGEBROCHEN))
    elif wie == "pausiert":
        sp.aufgaben[a.id] = replace(sp.aufgaben[a.id], zustand=AufgabeZustand.PAUSIERT)
    else:
        sp.aufgaben[a.id] = replace(sp.aufgaben[a.id], schritt="rueckblick")
    with pytest.raises(Abgelehnt):
        d.deploy_vorpruefen(LEITUNG, a.id, LIVE, ohne_lauf=lauf.id)


def test_v5_wartende_anderer_aufgaben_nur_beim_ausloesen() -> None:
    """Diff-Review B7 (5): die Sperre je Umgebung reiht ein; in der Nachprüfung zählt nur, was
    läuft, sonst scheiterte jeder eingereihte Lauf."""
    d, sp = _neu()
    a, lauf = _live_laeuft(d, sp)
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], andere_deploys_wartend=True))

    def v5(ohne: int | None) -> bool:
        pr = d.deploy_vorpruefen(LEITUNG, a.id, LIVE, ohne_lauf=ohne)
        return next(p.bestanden for p in pr if p.name == "v5_kein_paralleler_deploy")

    assert v5(lauf.id) is True
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], andere_deploys_aktiv=True))
    assert v5(lauf.id) is False


def test_zeitlimit_des_projekts_hat_eine_obergrenze() -> None:
    """Diff-Review B7 (3): ein längeres Skript beendete der Wiederanlauf als Worker-Abbruch."""
    from schwabencode_kern import definition
    from tests.kern.test_paket_quellen import PROJEKT_TOML

    def lesen(s: int) -> Any:
        text = f"{PROJEKT_TOML}\n[deploy]\nzeitlimit_s = {s}\n"
        return definition.projektdatei_lesen(text, "dev_ssh")

    assert lesen(1800).fehler == ()
    assert [f.feld for f in lesen(1801).fehler] == ["deploy.zeitlimit_s"]
    schritt = definition.DEPLOY_ZEITLIMIT_HOECHSTENS + deploy.SMOKE_ZEITLIMIT_S + 2 * 60
    assert schritt <= 2400


def test_tatsachen_gelten_nur_fuer_ihren_stand() -> None:
    d, sp = _neu()
    a = _deploy_bereit(sp)
    # Die Datenbank allein kennt keine Git-Tatsachen: ohne sie sperrt V1.
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], merge_im_hauptzweig=False))
    with pytest.raises(Abgelehnt, match="Stand hat sich"):
        d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=_tatsachen(merge_commit=C))
    with pytest.raises(Abgelehnt, match="Stand hat sich"):
        d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=_tatsachen(stand_commit=C))
    assert [x.schritt for x in sp.laeufe(a.id)] == ["pruefungen", "pull-request"]
    d.deploy_ausloesen(LEITUNG, a.id, "anna", "bewusst zurück", tatsachen=_tatsachen())
    neu = sp.laeufe(a.id)[-1]
    assert (neu.schritt, neu.art, neu.grund) == (
        "deploy-integration",
        LaufArt.PROGRAMM,
        "bewusst zurück",
    )


def test_lauf_prueft_mit_dem_menschen_und_ohne_sich_selbst() -> None:
    d, sp = _neu()
    a = _bei(sp, "deploy-live", kopf_commit="k" * 40, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit="k" * 40)
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=LIVE)
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)

    def v(ak: Akteur | None, ohne: int | None) -> dict[str, bool]:
        pr = d.deploy_vorpruefen(ak, a.id, LIVE, ohne_lauf=ohne)
        return {p.name: p.bestanden for p in pr}

    assert all(v(LEITUNG, lauf.id).values())
    assert not v(LEITUNG, None)["v5_kein_paralleler_deploy"]  # der eigene Lauf zählte sonst mit
    assert not v(None, lauf.id)["v6_rolle"]  # Live ohne Menschen: nie
    assert not v(ENTW, lauf.id)["v6_rolle"]  # Rolle entzogen seit dem Klick
    assert not v(Akteur(Rolle.LESER), lauf.id)["v6_rolle"]


def test_uebersteuern_gilt_nur_mit_dem_recht() -> None:
    d, sp = _neu()
    a = _deploy_bereit(sp)
    t = _tatsachen(stand_commit=C, stand_ist_vorfahre=False)
    sp.deploy = (replace(sp.deploy[0], stand_commit=C), sp.deploy[1])

    def v10(ak: Akteur) -> deploy.Vorpruefung:
        pr = d.deploy_vorpruefen(ak, a.id, t, uebersteuert=True)
        return next(p for p in pr if p.name == "v10_kein_neuerer_stand")

    assert v10(LEITUNG).sperrend is False
    assert v10(ENTW).sperrend is True


@pytest.mark.parametrize("schritt", ["deploy-integration", "deploy-live"])
def test_deploy_wird_nie_vom_programm_wiederholt(schritt: str) -> None:
    d, sp = _neu()
    a = _bei(sp, schritt, kopf_commit="k" * 40, merge_commit=MERGE)
    lauf = _lauf(sp, a, schritt, LaufArt.PROGRAMM, LaufZustand.FEHLGESCHLAGEN)
    with pytest.raises(Abgelehnt, match="nur ein Mensch"):
        d.lauf_wiederholen(a.id, lauf.id)
    assert len(sp.laeufe(a.id)) == 1
    definition = d.definition(schritt)
    assert definition is not None and definition.lauf.wiederholungen == 0


def test_worker_abbruch_legt_keinen_deploy_ohne_menschen_an() -> None:
    """Plan-Review B7 (1): der Wiederanlauf wiederholt nach Zeitüberschreitung, nie einen Deploy."""
    d, sp = _neu()
    a = _bei(sp, "deploy-live", kopf_commit="k" * 40, merge_commit=MERGE)
    _lauf(sp, a, "pruefungen", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit="k" * 40)
    _lauf(sp, a, "deploy-integration", LaufArt.PROGRAMM, LaufZustand.ANGENOMMEN, commit=MERGE)
    d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=LIVE)
    lauf = sp.laeufe(a.id)[-1]
    d.lauf_begonnen(a.id, lauf.id, BEGINN)
    definition = d.definition("deploy-live")
    assert definition is not None and definition.lauf.zeitlimit_s >= 1800 + 300 + 60
    spaeter = BEGINN + timedelta(seconds=definition.lauf.zeitlimit_s * 2)
    assert d.worker_abbruch(a.id, spaeter) == (lauf.id,)
    live = [x for x in sp.laeufe(a.id) if x.schritt == "deploy-live"]
    assert [x.zustand for x in live] == [LaufZustand.FEHLGESCHLAGEN]


def test_v5_sieht_deploys_anderer_aufgaben() -> None:
    d, sp = _neu()
    a = _deploy_bereit(sp)
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], andere_deploys_aktiv=True))
    with pytest.raises(Abgelehnt, match="läuft schon ein Deploy"):
        d.deploy_ausloesen(LEITUNG, a.id, "anna", tatsachen=GRUND)


def test_v6_automatisch_nur_ohne_menschen() -> None:
    d, sp = _neu()
    a = _deploy_bereit(sp)
    sp.deploy = (sp.deploy[0], replace(sp.deploy[1], automatisch_int=True))

    def v6(ak: Akteur | None) -> bool:
        pr = d.deploy_vorpruefen(ak, a.id, GRUND)
        return next(p.bestanden for p in pr if p.name == "v6_rolle")

    assert v6(None) is True  # der Lauf, den das Programm selbst anlegt
    assert v6(Akteur(Rolle.LESER)) is False


def test_lesbarer_teil_fuer_pr_und_deploy() -> None:
    from schwabencode_kern import kommentar

    pr = kommentar.lesbar("pull-request", {"pr_nr": 4, "pr_url": "u", "kopf_commit": C})
    assert "[#4](u)" in pr and C in pr
    d = {
        "umgebung": "live",
        "commit": C,
        "vorpruefungen": [{"name": "v1", "bestanden": True, "sperrend": True, "text": ""}],
        "deploy_exit": 0,
        "smoke_exit": None,
        "bestanden": True,
    }
    text = kommentar.lesbar("deploy-live", d)
    assert "deploy.sh 0" in text and "smoke.sh –" in text and "`v1`: bestanden" in text
