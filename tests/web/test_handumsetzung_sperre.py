# SPDX-License-Identifier: EUPL-1.2
"""Sperrdatei im Spiegel während der Umsetzung von Hand (A747, A750; Plan W5c-2 §11.2).

Der Request schreibt in den Spiegel (fetch der Refs, `--prune`, CAS des Arbeitszweigs) ohne eigene
Sperre. Liegt eine Lockdatei von git, kommt eine verständliche Meldung oben, kein 500 und keine
halbe Änderung; nach dem Wegräumen gelingt derselbe POST. Jeder andere rohe git-Fehler wird zu
„Das Repository meldet einen Fehler …“ mit einem geschwärzten Eintrag im Protokoll.
"""

import logging
from pathlib import Path
from typing import Any

import pytest

from schwabencode_kern import git
from schwabencode_kern.pruefungen import geheimnisse
from schwabencode_web.aufgaben import handumsetzung
from tests.hilfen.spiegel import git_roh
from tests.web.handumsetzung_hilfen import Aufbau, aufbauen, zeile_von

pytestmark = pytest.mark.db

SPERRE = "Das Repository wird gerade von einem anderen Vorgang benutzt."
REPO_FEHLER = "Das Repository meldet einen Fehler, der Vorgang wurde nicht ausgeführt."


@pytest.fixture
def u(db: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Aufbau:
    return aufbauen(monkeypatch, tmp_path)


def _lockdatei(u: Aufbau, art: str) -> Path:
    """Legt die Lage an, in der git die Ref schreiben MUSS, und gibt den Pfad ihrer Lockdatei."""
    spiegel = Path(u.ursprung.zugang.spiegel)
    if art == "fetch":  # ein neuer Commit im Ursprung: fetch schreibt refs/remotes/origin/<zweig>
        git_roh(u.ursprung.arbeit, "checkout", "-q", "-B", u.zweig, f"origin/{u.zweig}")
        (u.ursprung.arbeit / "rechner").mkdir(exist_ok=True)
        (u.ursprung.arbeit / "rechner" / "f.py").write_text("f = 1\n", encoding="utf-8")
        git_roh(u.ursprung.arbeit, "add", "-A")
        git_roh(u.ursprung.arbeit, "commit", "-q", "-m", "ungeholt")
        git_roh(u.ursprung.arbeit, "push", "-q", "origin", u.zweig)
        return spiegel / "refs" / "remotes" / "origin" / f"{u.zweig}.lock"
    if art == "prune":  # ein Zweig verschwindet im Ursprung: --prune löscht seine Ref
        u.ursprung.commit("alt.md", "alt\n", zweig="weg")
        git_roh(u.ursprung.arbeit, "checkout", "-q", u.zweig)
        git_roh(u.ursprung.arbeit, "push", "-q", "origin", "--delete", "weg")
        return spiegel / "packed-refs.lock"
    if art == "config":  # spiegel_aktualisieren schreibt zuerst remote.origin.url
        return spiegel / "config.lock"
    return spiegel / "refs" / "heads" / f"{u.zweig}.lock"  # CAS des Arbeitszweigs


@pytest.mark.parametrize("art", ["fetch", "prune", "config", "arbeitszweig"])
def test_lockdatei_im_spiegel_gibt_meldung_ohne_500(u: Aufbau, art: str) -> None:
    commit = u.commit_auf_dem_zweig()
    lock = _lockdatei(u, art)
    if art == "fetch":
        commit = git_roh(u.ursprung.arbeit, "rev-parse", "HEAD").decode().strip()
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.touch()
    vorher = u.stand()
    antwort = u.senden(commit)
    inhalt = antwort.content.decode()
    assert antwort.status_code == 409, inhalt[-1500:]
    assert SPERRE in inhalt and 'role="alert"' in inhalt
    assert f'value="{commit}"' in inhalt  # die Eingabe bleibt stehen
    assert u.stand() == vorher  # keine halbe Änderung, der Arbeitszweig unverändert
    lock.unlink()
    assert u.senden(commit).status_code == 302
    assert zeile_von(u).kopf_commit == commit


def test_anderer_git_fehler_gibt_fehlermeldung_und_logeintrag(
    u: Aufbau, caplog: pytest.LogCaptureFixture
) -> None:
    """BV 13.12.2026: Ein kaputter Spiegel sieht nicht wie eine vorübergehende Sperre aus."""
    commit = u.commit_auf_dem_zweig()
    vorher = u.stand()
    kopf = Path(u.ursprung.zugang.spiegel) / "HEAD"
    gesichert = kopf.read_bytes()
    kopf.write_text("kaputt\n", encoding="utf-8")
    with caplog.at_level(logging.ERROR, logger=handumsetzung.__name__):
        antwort = u.senden(commit)
    inhalt = antwort.content.decode()
    assert antwort.status_code == 409, inhalt[-1500:]
    assert REPO_FEHLER in inhalt and SPERRE not in inhalt
    eintraege = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(eintraege) == 1 and "Traceback" in eintraege[0].getMessage()
    kopf.write_bytes(gesichert)
    assert u.stand() == vorher


WERT = "harmlos-wert-5c2b"


def test_git_fehler_in_der_pruefung_geht_nicht_ans_feld_und_wird_geschwaerzt(
    u: Aufbau, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Review W5c-2: Der Kern packt einen git-Fehler der Prüfung in „ließ sich nicht prüfen: …“.
    Er erscheint nicht am Feld (Serverpfade), sondern als Repo-Fehler; das Protokoll geht durch
    die Kernschwärzung (Anschluss über `bekannt=`, wie tests/web/test_w5d_fehler_melden.py)."""

    def kaputt(*_a: Any, **_k: Any) -> Any:
        raise git.GitFehler(f"fatal: unable to read /srv/spiegel/objects/ab: {WERT}")

    monkeypatch.setattr(git, "geaenderte_dateien", kaputt)
    monkeypatch.setattr(
        handumsetzung, "schwaerzen", lambda t: geheimnisse.schwaerzen(t, bekannt=(WERT,))
    )
    commit = u.commit_auf_dem_zweig()
    vorher = u.stand()
    with caplog.at_level(logging.ERROR, logger=handumsetzung.__name__):
        antwort = u.senden(commit)
    inhalt = antwort.content.decode()
    assert antwort.status_code == 409, inhalt[-1500:]
    assert REPO_FEHLER in inhalt and "/srv/spiegel" not in inhalt and WERT not in inhalt
    eintraege = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(eintraege) == 1 and "Traceback" in eintraege[0]
    assert WERT not in eintraege[0] and "[geschwärzt]" in eintraege[0]
    assert u.stand() == vorher


@pytest.mark.parametrize(
    ("text", "sperre"),
    [
        (
            "cannot lock ref 'refs/heads/x': Unable to create '/s/refs/heads/x.lock': File exists.",
            True,
        ),
        ("error: Unable to create '/s/packed-refs.lock': File exists.", True),
        ("fatal: Unable to create '/s/index.lock': Permission denied", False),
        ("cannot lock ref 'refs/heads/x': is at 1111111 but expected 2222222", False),
        ("error: could not lock config file config: File exists", True),
        ("error: could not lock config file config: Permission denied", False),
        ("fatal: not a git repository: '/s'", False),
        ("fatal: bad object 0123456789abcdef", False),
        ("Die Datei a.lockfile existiert", False),
    ],
)
def test_ist_sperre_erkennt_nur_lockdateien(text: str, sperre: bool) -> None:
    """A750: Positive und negative Fälle der einen Zuordnung über den git-Text."""
    assert handumsetzung._ist_sperre(text) is sperre
