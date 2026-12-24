"""Start von `web` und `worker` (13 §1, A417): Prüfung des ControlPath (B5a-2), Warten auf die
Migrationen und die Einstellungen hinter einem Proxy (A418). Annahmen A459 bis A462."""

import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import OperationalError
from django.test import override_settings

from schwabencode_kern import ssh
from schwabencode_web import __main__ as start
from schwabencode_web import einstellungen

pytestmark = pytest.mark.db


class Aufrufe:
    def __init__(self) -> None:
        self.exec: list[list[str]] = []
        self.befehle: list[tuple[str, ...]] = []
        self.wiederanlauf = 0


@pytest.fixture
def aufrufe(monkeypatch: pytest.MonkeyPatch) -> Aufrufe:
    a = Aufrufe()
    monkeypatch.setattr(start.os, "execvp", lambda datei, zeile: a.exec.append(list(zeile)))
    monkeypatch.setattr(
        "django.core.management.call_command", lambda *schritt: a.befehle.append(schritt)
    )
    monkeypatch.setattr(start, "auf_migrationen_warten", lambda: None)

    def einreihen() -> None:
        a.wiederanlauf += 1

    monkeypatch.setattr(start, "wiederanlauf_einreihen", einreihen)
    return a


# --- ControlPath (B5a-2) -----------------------------------------------------------------------


@pytest.mark.parametrize("art", ["web", "worker"])
def test_zu_langer_steuerpfad_bricht_den_start_ab(
    art: str, aufrufe: Aufrufe, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", "/" + "t" * 120)  # gettempdir() liefert diesen Wert
    with pytest.raises(SystemExit) as abbruch:
        start.main([art])
    meldung = str(abbruch.value.code)
    assert meldung.startswith("Start abgebrochen: ") and "TMPDIR" in meldung
    assert aufrufe.exec == [] and aufrufe.befehle == []


@pytest.mark.parametrize("art", ["web", "worker"])
def test_passender_steuerpfad_startet(art: str, aufrufe: Aufrufe) -> None:
    start.main([art])
    assert aufrufe.exec == [start.befehl([art])]
    assert aufrufe.wiederanlauf == (
        art == "worker"
    )  # B5: nur der Worker reiht den Wiederanlauf ein


def test_verwaltungsbefehle_pruefen_den_steuerpfad_nicht(
    aufrufe: Aufrufe, monkeypatch: pytest.MonkeyPatch
) -> None:
    def nie() -> Path:
        raise AssertionError("nur web und worker")

    monkeypatch.setattr(ssh, "steuerpfad_pruefen", nie)
    start.main(["migrate"])
    assert aufrufe.exec == [start.befehl(["migrate"])]


def test_web_bereitet_nach_der_pruefung_vor(aufrufe: Aufrufe) -> None:
    start.main(["web"])
    assert aufrufe.befehle == list(start.WEB_VORBEREITUNG)


def test_worker_mit_acht_gleichzeitigen_jobs() -> None:
    """13 §1: ein Prozess mit 8 gleichzeitigen Jobs; Procrastinate nimmt ohne Angabe 1 (A463)."""
    zeile = start.befehl(["worker"])
    assert zeile[zeile.index("--concurrency") + 1] == "8"


# --- Worker wartet auf die Migrationen ---------------------------------------------------------


class Uhr:
    def __init__(self) -> None:
        self.jetzt = 0.0
        self.schlaefe: list[float] = []

    def __call__(self) -> float:
        return self.jetzt

    def schlafen(self, s: float) -> None:
        self.schlaefe.append(s)
        self.jetzt += s


def _zaehler(werte: list[int | Exception]) -> Callable[[], int]:
    folge = iter(werte)

    def offen() -> int:
        wert = next(folge)
        if isinstance(wert, Exception):
            raise wert
        return wert

    return offen


def test_worker_wartet_bis_keine_migration_offen_ist() -> None:
    uhr = Uhr()
    start.auf_migrationen_warten(_zaehler([3, 1, 0]), uhr.schlafen, uhr)
    assert uhr.schlaefe == [start.MIGRATIONEN_TAKT_S] * 2


def test_datenbank_nicht_erreichbar_zaehlt_als_warten() -> None:
    uhr = Uhr()
    start.auf_migrationen_warten(_zaehler([OperationalError("weg"), 0]), uhr.schlafen, uhr)
    assert len(uhr.schlaefe) == 1


def test_worker_bricht_nach_der_grenze_ab() -> None:
    uhr = Uhr()
    with pytest.raises(SystemExit, match="Start abgebrochen: .*Migrationen"):
        start.auf_migrationen_warten(lambda: 2, uhr.schlafen, uhr)
    assert uhr.jetzt >= start.MIGRATIONEN_GRENZE_S


@pytest.mark.django_db
def test_gegen_die_test_datenbank_ist_nichts_offen() -> None:
    assert start.offene_migrationen() == 0


@pytest.mark.django_db
def test_worker_startet_erst_nach_dem_warten(monkeypatch: pytest.MonkeyPatch) -> None:
    folge: list[str] = []
    monkeypatch.setattr(start.os, "execvp", lambda datei, zeile: folge.append("exec"))
    monkeypatch.setattr(start, "auf_migrationen_warten", lambda: folge.append("warten"))
    start.main(["worker"])
    assert folge == ["warten", "exec"]


# --- Hinter einem Proxy (A418) -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("basis", "kopf", "erwartet"),
    [
        ("https://sc.example.org", "X-Forwarded-For", ("HTTP_X_FORWARDED_PROTO", "https")),
        ("HTTPS://sc.example.org", "X-Real-IP", ("HTTP_X_FORWARDED_PROTO", "https")),
        ("https://sc.example.org", "", None),  # kein Proxy erklärt
        ("http://sc.example.org", "X-Forwarded-For", None),  # ohne TLS nichts zu vertrauen
    ],
)
def test_proxy_ssl_kopf(basis: str, kopf: str, erwartet: tuple[str, str] | None) -> None:
    assert einstellungen.proxy_ssl_kopf(basis, kopf) == erwartet


def test_proxy_ssl_kopf_in_den_einstellungen() -> None:
    assert settings.SECURE_PROXY_SSL_HEADER == einstellungen.proxy_ssl_kopf(
        settings.SC_BASIS_URL, settings.SC_PROXY_ADRESSKOPF
    )


# --- Statische Dateien (13 §1 Schritt 4) -------------------------------------------------------


def test_collectstatic_sammelt_htmx(tmp_path: Path) -> None:
    with override_settings(STATIC_ROOT=str(tmp_path)):  # setzt auch den Speicher zurück
        call_command("collectstatic", "--noinput", verbosity=0)
    assert (tmp_path / "htmx.min.js").is_file()
