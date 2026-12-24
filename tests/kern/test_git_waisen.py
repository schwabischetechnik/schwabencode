"""git hinterlässt keine verwaisten Hintergrundprozesse (Punkt 0 aus K8).

git 2.47 startet nach `commit`, `fetch` und `push` eine losgelöste `git maintenance run --auto`.
Losgelöst heißt, dass sie keinem Aufrufer gehört. Im Container wird sie zum Kind von PID 1, und
ein Python-Prozess als PID 1 sammelt sie nie ein: Die Zombies häufen sich, bis keine Prozesse
mehr starten.

Die Messung hängt nicht davon ab, ob der Container mit `init` läuft. Der Testprozess erklärt
sich dafür mit `PR_SET_CHILD_SUBREAPER` zum Auffänger, so landen die Waisen bei ihm statt bei
PID 1. Danach zählt der Test alle Prozesse, deren Eltern er ist. Ein ordentlich abgewarteter
Aufruf hinterlässt keinen. Zum Schluss sammelt der Test alles ein und gibt die Rolle wieder ab.
"""

import ctypes
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from schwabencode_kern import git as git_modul
from schwabencode_kern.arbeitsplatz import LokalArbeitsplatz
from schwabencode_kern.git import (
    buendel_erzeugen,
    hochladen,
    spiegel_aktualisieren,
    zweig_anlegen,
)
from tests.kern.test_git import Welt, nackter_ursprung, roh, zugang_fuer

PR_SET_CHILD_SUBREAPER = 36
# Die losgelöste Wartung hängt schon beim Auffänger, wenn der git-Aufruf zurückkehrt; die
# Wartezeit ist nur Reserve.
_NACHLAUF_S = 0.5


def _kinder() -> list[tuple[int, str, str]]:
    """(PID, Name, Zustand) aller Prozesse, deren Eltern dieser Prozess ist."""
    eigen = os.getpid()
    gefunden = []
    for eintrag in Path("/proc").iterdir():
        if not eintrag.name.isdigit():
            continue
        try:
            stat = (eintrag / "stat").read_text()
        except OSError:
            continue
        name = stat[stat.index("(") + 1 : stat.rindex(")")]
        zustand, eltern = stat[stat.rindex(")") + 2 :].split()[:2]
        if int(eltern) == eigen:
            gefunden.append((int(eintrag.name), name, zustand))
    return gefunden


def _einsammeln() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


@contextmanager
def _auffaenger() -> Iterator[list[tuple[int, str, str]]]:
    """Fängt die Waisen der Aufrufe im Block auf. Die Liste füllt sich beim Verlassen."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        pytest.skip(f"prctl(PR_SET_CHILD_SUBREAPER) nicht möglich: errno {ctypes.get_errno()}")
    waisen: list[tuple[int, str, str]] = []
    try:
        _einsammeln()
        assert _kinder() == [], "Vor dem Block hat der Testprozess schon Kinder"
        yield waisen
        ende = time.monotonic() + _NACHLAUF_S
        while time.monotonic() < ende and not _kinder():
            time.sleep(0.1)
        waisen.extend(_kinder())
    finally:
        libc.prctl(PR_SET_CHILD_SUBREAPER, 0, 0, 0, 0)
        # Eine noch laufende Wartung zu Ende kommen lassen, damit nichts über den Test hinaus lebt.
        ende = time.monotonic() + 30
        while time.monotonic() < ende and any(z != "Z" for _, _, z in _kinder()):
            time.sleep(0.1)
        _einsammeln()


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    fern = tmp_path / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(tmp_path, "clone", "-q", str(fern), "arbeit")
    roh(tmp_path / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(tmp_path, zugang_fuer(tmp_path))


def _beachtet(schritte: Callable[[], None]) -> list[tuple[int, str, str]]:
    with _auffaenger() as waisen:
        schritte()
    return waisen


def test_testhelfer_roh_hinterlaesst_keine_waisen(welt: Welt) -> None:
    """commit und push über den Testhelfer, wie jede Fixture mit echtem Repo."""

    def schritte() -> None:
        for i in range(3):
            welt.commit("a.txt", f"{i}\n")

    assert _beachtet(schritte) == []


def test_git_modul_hinterlaesst_keine_waisen(welt: Welt) -> None:
    """fetch (Spiegel), Bündel einspielen und push über git.py, wie im Worker."""
    welt.commit("a.txt", "eins\n")
    basis = welt.commit("a.txt", "zwei\n")
    spiegel_aktualisieren(welt.zugang)
    zweig_anlegen(welt.zugang, "aufgabe-1", basis)

    def schritte() -> None:
        welt.neuer_zweig("aufgabe-1", basis)
        for i in range(3):
            welt.commit("b.txt", f"{i}\n", zweig="aufgabe-1")
        spiegel_aktualisieren(welt.zugang)
        git_modul.zweig_abholen(welt.zugang, "aufgabe-1", basis)
        hochladen(welt.zugang, "aufgabe-1")

    # Der Testhelfer roh ist im ersten Test abgedeckt; hier zählt auch er mit.
    assert _beachtet(schritte) == []


def test_lokaler_arbeitsplatz_hinterlaesst_keine_waisen(welt: Welt) -> None:
    """`aufbauen` holt ein Bündel per fetch in den lokalen Arbeitsplatz."""
    basis = welt.commit("a.txt", "eins\n")
    spiegel_aktualisieren(welt.zugang)
    zweig_anlegen(welt.zugang, "aufgabe-1", basis)
    buendel = buendel_erzeugen(welt.zugang, "aufgabe-1")
    platz = LokalArbeitsplatz({}, set())
    try:
        assert _beachtet(lambda: platz.aufbauen(buendel, "aufgabe-1", basis)) == []
    finally:
        platz.abbauen()
