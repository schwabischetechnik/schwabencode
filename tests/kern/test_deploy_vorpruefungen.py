"""Vorprüfungen des Deploy-Gates (10 §3): je Zeile ein guter und ein schlechter Fall."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from schwabencode_kern import deploy
from schwabencode_kern.deploy import (
    DeployAufgabe,
    DeployLauf,
    DeployUmgebung,
    Projektdaten,
    Vorpruefung,
    gesperrt,
    vorpruefungen,
)
from schwabencode_kern.zustand import Rolle
from tests.hilfen.spec_tabelle import Zeile, faelle

JETZT = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
K, M, X = "a" * 40, "b" * 40, "c" * 40
AUFGABE = DeployAufgabe(kopf_commit=K, merge_commit=M)
INT = DeployUmgebung("int")
LIVE = DeployUmgebung("live")
LAEUFE = [
    DeployLauf("pruefungen", "angenommen", commit=K),
    DeployLauf("deploy-integration", "angenommen", commit=M, umgebung="int"),
]
GUT = Projektdaten(
    jetzt=JETZT,
    merge_im_hauptzweig=True,
    deploy_sh_vorhanden=True,
    ssh_test_ok=True,
    ssh_test_zeit=JETZT - timedelta(hours=1),
    rolle=Rolle.LEITUNG,
)


def _alle(
    a: DeployAufgabe = AUFGABE,
    u: DeployUmgebung = LIVE,
    laeufe: Sequence[DeployLauf] = LAEUFE,
    p: Projektdaten = GUT,
) -> dict[str, Vorpruefung]:
    return {x.name: x for x in vorpruefungen(a, u, list(laeufe), p)}


def _nicht(v: Vorpruefung, sperrend: bool = True) -> None:
    assert not v.bestanden
    assert v.sperrend is sperrend
    assert v.text


def test_alles_gut_auf_live_und_int() -> None:
    for u in (INT, LIVE):
        liste = vorpruefungen(AUFGABE, u, LAEUFE, GUT)
        assert all(x.bestanden for x in liste), [x for x in liste if not x.bestanden]
        assert not gesperrt(liste)
    assert len(vorpruefungen(AUFGABE, INT, LAEUFE, GUT)) == 9
    assert len(vorpruefungen(AUFGABE, LIVE, LAEUFE, GUT)) == 10


def test_dev_hat_kein_deploy() -> None:
    with pytest.raises(ValueError):
        vorpruefungen(AUFGABE, DeployUmgebung("dev"), LAEUFE, GUT)


def _v1() -> None:
    _nicht(_alle(p=replace(GUT, merge_im_hauptzweig=False))["v1_merge_im_hauptzweig"])
    _nicht(_alle(a=replace(AUFGABE, merge_commit=""))["v1_merge_im_hauptzweig"])


def _v2() -> None:
    _nicht(_alle(laeufe=[LAEUFE[1]])["v2_pruefungen_angenommen"])
    anderer = [DeployLauf("pruefungen", "angenommen", commit=X), LAEUFE[1]]
    _nicht(_alle(laeufe=anderer)["v2_pruefungen_angenommen"])
    offen = [DeployLauf("pruefungen", "zurueckgewiesen", commit=K), LAEUFE[1]]
    _nicht(_alle(laeufe=offen)["v2_pruefungen_angenommen"])
    _nicht(_alle(a=replace(AUFGABE, merge_commit=""))["v2_pruefungen_angenommen"])


def _v3() -> None:
    _nicht(_alle(p=replace(GUT, deploy_sh_vorhanden=False))["v3_deploy_skript"])


def _v4() -> None:
    _nicht(_alle(p=replace(GUT, ssh_test_ok=False))["v4_ssh_getestet"])
    _nicht(_alle(p=replace(GUT, ssh_test_zeit=None))["v4_ssh_getestet"])
    alt = replace(GUT, ssh_test_zeit=JETZT - timedelta(hours=24))
    _nicht(_alle(p=alt)["v4_ssh_getestet"])
    knapp = replace(GUT, ssh_test_zeit=JETZT - timedelta(hours=23, minutes=59))
    assert _alle(p=knapp)["v4_ssh_getestet"].bestanden


def _v5() -> None:
    for zustand in ("wartend", "laeuft"):
        _v5_zustand(zustand)


def _v5_zustand(zustand: str) -> None:
    fremd = DeployLauf("deploy-live", zustand, umgebung="live")
    _nicht(_alle(laeufe=[*LAEUFE, fremd])["v5_kein_paralleler_deploy"])
    andere_umgebung = DeployLauf("deploy-integration", zustand, umgebung="int")
    assert _alle(laeufe=[*LAEUFE, andere_umgebung])["v5_kein_paralleler_deploy"].bestanden
    fertig = DeployLauf("deploy-live", "angenommen", umgebung="live")
    assert _alle(laeufe=[*LAEUFE, fertig])["v5_kein_paralleler_deploy"].bestanden


def _v6() -> None:
    _v6_rollen()
    _v6_automatik_nur_fuer_int()


def _v6_rollen() -> None:
    faelle = [
        (INT, Rolle.ENTWICKLER, True),
        (INT, Rolle.LESER, False),
        (INT, None, False),
        (LIVE, Rolle.ENTWICKLER, False),
        (LIVE, Rolle.LEITUNG, True),
        (LIVE, Rolle.ADMIN, True),
    ]
    for u, rolle, ok in faelle:
        assert _alle(u=u, p=replace(GUT, rolle=rolle))["v6_rolle"].bestanden is ok


def _v6_automatik_nur_fuer_int() -> None:
    auto = replace(GUT, rolle=None, automatisch_int=True)
    assert _alle(u=INT, p=auto)["v6_rolle"].bestanden
    _nicht(_alle(u=LIVE, p=auto)["v6_rolle"])


def _v7() -> None:
    _v7_hauptfall()
    _v7_nur_live()


def _v7_hauptfall() -> None:
    ohne_int = [LAEUFE[0]]
    name = "v7_integration_zuerst"
    _nicht(_alle(laeufe=ohne_int)[name])
    anderer = [LAEUFE[0], DeployLauf("deploy-integration", "angenommen", commit=X)]
    _nicht(_alle(laeufe=anderer)[name])
    # nicht sperrend: Projekt ohne int, oder Schritt mit Grund übersprungen
    _nicht(_alle(laeufe=ohne_int, p=replace(GUT, hat_int_umgebung=False))[name], False)
    skip = [
        LAEUFE[0],
        DeployLauf("deploy-integration", "angenommen", art="uebersprungen", grund="Eilt"),
    ]
    v = _alle(laeufe=skip)[name]
    _nicht(v, False)
    assert "Eilt" in v.text


def _v7_nur_live() -> None:
    assert "v7_integration_zuerst" not in _alle(u=INT, laeufe=[LAEUFE[0]])


def _v8() -> None:
    _nicht(_alle(p=replace(GUT, gescheiterte_outbox=2))["v8_outbox"], False)
    assert not gesperrt(vorpruefungen(AUFGABE, INT, LAEUFE, replace(GUT, gescheiterte_outbox=2)))


def _v9() -> None:
    for kategorie in ("deploy", "schwabencode"):
        _v9_kategorie(kategorie)


def _v9_kategorie(kategorie: str) -> None:
    a = replace(AUFGABE, sperrliste=("datenbank", kategorie))
    _nicht(_alle(a=a)["v9_sperrliste"], False)
    assert not gesperrt(vorpruefungen(a, LIVE, LAEUFE, GUT))
    assert _alle(a=replace(AUFGABE, sperrliste=("datenbank",)))["v9_sperrliste"].bestanden


def _v10() -> None:
    name = "v10_kein_neuerer_stand"
    neuer = DeployUmgebung("live", stand_commit=X)
    zurueck = replace(GUT, stand_ist_vorfahre=False)
    _nicht(_alle(u=neuer, p=zurueck)[name])
    assert _alle(u=neuer)[name].bestanden
    assert _alle(u=LIVE, p=zurueck)[name].bestanden
    ueber = replace(zurueck, stand_uebersteuert=True)
    _nicht(_alle(u=neuer, p=ueber)[name], False)
    assert not gesperrt(vorpruefungen(AUFGABE, neuer, LAEUFE, ueber))


PRUEFUNGEN = {
    "V1": _v1, "V2": _v2, "V3": _v3, "V4": _v4, "V5": _v5,
    "V6": _v6, "V7": _v7, "V8": _v8, "V9": _v9, "V10": _v10,
}  # fmt: skip


@pytest.mark.parametrize("zeile", faelle("10-deploy.md", "## 3. Vorprüfungen"))
def test_vorpruefung(zeile: Zeile) -> None:
    """Jede Zeile V1 bis V10 der Tabelle 10 §3: Fälle, die bestehen, und solche, die nicht."""
    PRUEFUNGEN[zeile.name]()


def test_gesperrt_nur_bei_sperrender_nicht_bestandener() -> None:
    assert not gesperrt([])
    assert not gesperrt([Vorpruefung("x", False, False, "w")])
    assert gesperrt([Vorpruefung("x", False, True, "s")])
    assert not gesperrt([Vorpruefung("x", True, True, "ok")])
    assert deploy.SSH_TEST_GUELTIG == timedelta(hours=24)
