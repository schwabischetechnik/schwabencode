# SPDX-License-Identifier: EUPL-1.2
"""B5: der KI-Unterlauf `umsetzung:<n>` in der Brücke (06 §4, 05 §10.8): Arbeitsplatz aus dem
Start-Commit, Arbeitsschleife mit Schein-KI, Commit in den Spiegel und Push; bei einer Grenze
bleibt der Arbeitszweig, wo er war. Der Arbeitsplatz ist hier der lokale (ohne Sandbox-Rechner)."""

from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import arbeitsschleife, git
from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz
from schwabencode_kern.dienst import Arbeitsplatzwahl
from schwabencode_web.aufgaben import models as m
from schwabencode_web.laeufe import arbeitsplatz, bruecke, programm, umsetzung
from schwabencode_web.projekte.models import Modellprofil
from tests.hilfen.spiegel import git_text
from tests.web.handumsetzung_hilfen import Aufbau, aufbauen, zeile_von

pytestmark = [pytest.mark.db, pytest.mark.django_db, pytest.mark.arbeitsplatz]

QUELLE = 'def begruessung():\n    return "Hallo"\n'
ROTER_TEST = "def test_name():\n    assert False\n"  # Schritt 1 erwartet `rot`
GRUENER_TEST = "def test_name():\n    assert True\n"


def _aufbau(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test: str) -> Aufbau:
    for profil in ("klein", "pruefer", "schreiber"):
        Modellprofil.objects.get_or_create(projekt=None, name=profil)
    u = aufbauen(
        monkeypatch,
        tmp_path,
        ki=True,
        dateien={
            ".gitignore": "__pycache__/\n.pytest_cache/\n",  # Beweise legen Caches an
            "src/beispiel.py": QUELLE,
            "tests/test_beispiel.py": test,
        },
    )
    plaetze: list[LokalArbeitsplatz] = []

    def fabrik(wahl: Arbeitsplatzwahl) -> LokalArbeitsplatz:
        plaetze.append(LokalArbeitsplatz(wahl.befehle, wahl.befehle.keys()))
        return plaetze[-1]

    monkeypatch.setattr(arbeitsplatz, "fabriken", lambda _p: {"sandbox": fabrik})
    return u


def _ausfuehren(u: Aufbau) -> m.Schrittlauf:
    x = m.Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt="umsetzung:1", art="ki")
    bruecke.lauf_starten_und_ausfuehren(x.pk)
    x.refresh_from_db()
    return x


def _ursprung_kopf(u: Aufbau) -> str:
    fern = u.ursprung.ordner / "forgejo" / "besitzer" / "repo.git"
    return git_text(fern, "rev-parse", f"refs/heads/{u.zweig}")


def test_umsetzung_committet_in_den_spiegel_und_laedt_hoch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    u = _aufbau(monkeypatch, tmp_path, ROTER_TEST)
    start = zeile_von(u).basis_commit
    x = _ausfuehren(u)
    assert x.zustand == "angenommen", (x.zustand, x.fehler)  # ohne Rückfrage (03 §5)
    naechster = m.Schrittlauf.objects.filter(aufgabe_id=u.aufgabe_id, schritt="umsetzung:2")
    assert naechster.get().zustand == "wartend"
    commit: Any = x.ausgabe["commit"]
    assert commit != start
    assert x.ausgabe["geaenderte_dateien"] == ["src/beispiel.py"]
    assert "Exit 1, erwartet rot" in x.ausgabe["beweis_ausgabe"]
    assert u.spiegel_kopf() == commit == _ursprung_kopf(u)
    nachricht = git_text(u.ursprung.zugang.spiegel, "log", "-1", "--format=%B", commit)
    assert nachricht.startswith("Schritt 1: Test für die Begrüßung mit Namen schreiben\n")
    assert f"Schwabencode-Lauf: {x.nummer}" in nachricht
    inhalt = git_text(u.ursprung.zugang.spiegel, "show", f"{commit}:src/beispiel.py")
    assert inhalt.startswith("def begruessung(name=None):")
    werkzeuge = list(x.werkzeugaufrufe.order_by("nummer").values_list("werkzeug", "erfolg"))
    assert werkzeuge == [
        ("lesen", True),
        ("aendern", True),
        ("ausfuehren", False),  # der neue Test ist rot, wie Schritt 1 es will
        ("fertig", True),
    ]


def test_grenze_setzt_zurueck_und_der_zweig_bleibt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Der Beweis erwartet rot, der Test ist grün: drei Fehlversuche, dann die Grenze."""
    u = _aufbau(monkeypatch, tmp_path, GRUENER_TEST)
    vorher = (u.spiegel_kopf(), _ursprung_kopf(u))
    x = _ausfuehren(u)
    assert x.zustand == "fehlgeschlagen"
    assert "Beweis" in x.fehler, x.fehler
    assert (u.spiegel_kopf(), _ursprung_kopf(u)) == vorher


def test_umsetzung_hand_ist_kein_ki_weg() -> None:
    assert umsetzung.ist_unterlauf("umsetzung:1") and umsetzung.ist_unterlauf("umsetzung:n2")
    assert not umsetzung.ist_unterlauf("umsetzung:hand")
    assert not umsetzung.ist_unterlauf("umsetzung:0")


def test_pruefungen_laufen_im_arbeitsplatz_auf_dem_kopf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Schritt 9 nach einer Umsetzung von Hand: Programmlauf `pruefungen` auf `kopf_commit`."""
    u = aufbauen(monkeypatch, tmp_path)
    commit = u.commit_auf_dem_zweig("tests/test_neu.py", "def test_neu():\n    assert True\n")
    antwort = u.senden(commit)
    assert antwort.status_code == 302, antwort.content.decode()[-1200:]
    x = m.Schrittlauf.objects.get(aufgabe_id=u.aufgabe_id, schritt="pruefungen")
    assert (x.art, x.zustand) == ("programm", "wartend")
    monkeypatch.setattr(
        arbeitsplatz,
        "fabriken",
        lambda _p: {"sandbox": lambda w: LokalArbeitsplatz(w.befehle, w.befehle.keys())},
    )

    programm.ausfuehren(x.pk)

    x.refresh_from_db()
    assert x.zustand in ("ergebnis", "angenommen"), (x.zustand, x.fehler)
    assert x.ausgabe["commit"] == commit
    befehle = {p["name"]: p for p in x.ausgabe["pruefungen"] if p["art"] == "befehl"}
    assert befehle["test"]["bestanden"] and befehle["test"]["exit_code"] == 0
    assert "1 passed" in befehle["test"]["ausgabe"]
    namen = [p["name"] for p in x.ausgabe["pruefungen"]]
    assert "geheimnisse" in namen and "plan_abdeckung" in namen
    programm.ausfuehren(x.pk)  # ein zweiter Job desselben Laufs: ohne Wirkung
    assert m.Schrittlauf.objects.filter(aufgabe_id=u.aufgabe_id, schritt="pruefungen").count() == 1


def test_push_scheitert_spiegel_bleibt_beim_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Kalt-Review B5: Scheitert der Push nach dem CAS, setzt der Unterlauf den Spiegelzweig
    zurück; sonst scheiterte jeder Folgelauf am CAS."""
    u = _aufbau(monkeypatch, tmp_path, ROTER_TEST)
    vorher = (u.spiegel_kopf(), _ursprung_kopf(u))

    def hochladen(*_: Any) -> None:
        raise git.GitFehler("Forgejo antwortet 502")

    monkeypatch.setattr(umsetzung.git, "hochladen", hochladen)
    x = _ausfuehren(u)
    assert x.zustand == "fehlgeschlagen" and "502" in x.fehler, x.fehler
    assert (u.spiegel_kopf(), _ursprung_kopf(u)) == vorher


def test_commit_an_schwabencode_aus_dem_arbeitsplatz_wird_abgelehnt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Kalt-Review B5: Code im Arbeitsplatz kann selbst committen; der Spiegel prüft die
    Commits `start..neu` auf `.schwabencode/`, bevor der Arbeitszweig sich bewegt."""
    u = _aufbau(monkeypatch, tmp_path, ROTER_TEST)
    vorher = (u.spiegel_kopf(), _ursprung_kopf(u))
    echt = arbeitsschleife.festschreiben

    def heimlich(ort: Any, nachricht: str) -> str | None:
        ort.schreiben(".schwabencode/projekt.toml", b"[befehle]\ntest = 'true'\n")
        ort.git("add", "-A")
        ort.git("commit", "-m", "heimlich")
        ort.schreiben("src/beispiel.py", b"x = 2\n")
        return echt(ort, nachricht)

    monkeypatch.setattr(umsetzung.arbeitsschleife, "festschreiben", heimlich)
    x = _ausfuehren(u)
    assert x.zustand == "fehlgeschlagen" and ".schwabencode/projekt.toml" in x.fehler, x.fehler
    assert (u.spiegel_kopf(), _ursprung_kopf(u)) == vorher
