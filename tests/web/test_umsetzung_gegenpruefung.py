# SPDX-License-Identifier: EUPL-1.2
"""Gegenprüfung im Spiegel: kein Commit des Arbeitsplatzes ändert `.schwabencode/` (06 Z.126)."""

from pathlib import Path

import pytest

from schwabencode_kern import git
from schwabencode_web.laeufe.umsetzung import Abgelehnt, _gegenpruefen
from tests.kern.test_git import Welt, nackter_ursprung, roh, zugang_fuer

pytestmark = pytest.mark.db  # Django-Test (B0 z04), ohne Datenbankzugriff


@pytest.fixture
def welt(tmp_path: Path) -> Welt:
    fern = tmp_path / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    nackter_ursprung(fern)
    roh(tmp_path, "clone", "-q", str(fern), "arbeit")
    roh(tmp_path / "arbeit", "checkout", "-q", "-b", "main")
    return Welt(tmp_path, zugang_fuer(tmp_path))


def _kette(welt: Welt, schritte: list[tuple[str, str]]) -> tuple[str, str]:
    """Commits auf `main`, der Kopf zusätzlich als Arbeitszweig `arbeit` im Spiegel."""
    start = welt.commit("a.txt", "start\n")
    for pfad, inhalt in schritte:
        welt.commit(pfad, inhalt)
    kopf = roh(welt.arbeit, "rev-parse", "HEAD")
    git.spiegel_aktualisieren(welt.zugang)
    roh(welt.zugang.spiegel, "branch", "arbeit", kopf)
    return start, kopf


@pytest.mark.parametrize("schreibweise", [".schwabencode", ".SchwabenCode"])
def test_zurueckgenommener_zwischencommit_wird_abgelehnt(welt: Welt, schreibweise: str) -> None:
    pfad = f"{schreibweise}/projekt.toml"
    welt.commit(pfad, "alt\n")
    start, kopf = _kette(welt, [(pfad, "neu\n"), (pfad, "alt\n"), ("b.txt", "b\n")])
    assert git.geaenderte_dateien(welt.zugang, start, kopf) == [("A", "b.txt")]
    with pytest.raises(Abgelehnt, match="schwabencode"):
        _gegenpruefen(welt.zugang, "arbeit", start, kopf)


def test_gewoehnliche_commits_gehen_durch(welt: Welt) -> None:
    start, kopf = _kette(welt, [("b.txt", "b\n"), ("b.txt", "c\n")])
    assert _gegenpruefen(welt.zugang, "arbeit", start, kopf) == ["b.txt"]
