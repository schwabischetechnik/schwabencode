"""07 §5 `aufbauen` für Dev-SSH: Reste eines abgebrochenen Laufs und eine fehlende Basis.

Wie in `test_arbeitsplatz_vertrag_lokal.py` steht ein ssh-Ersatz im Suchpfad, der den fernen
Befehl lokal in einer Shell ausführt; git läuft echt. Ein abgebrochener `git clone` hinterlässt
ein Verzeichnis ohne Repository oder mit einem leeren; beides muss der nächste Aufbau heilen,
ohne ein umgebendes Repository anzufassen.
"""

import os
from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import GIT_WARTUNG_IM_VORDERGRUND, SshArbeitsplatz
from schwabencode_kern.git import buendel_erzeugen, zweig_anlegen
from tests.hilfen.fernrechner import sitzung_ohne_verbindung
from tests.hilfen.spiegel import Ursprung, git_roh, git_text, ursprung_anlegen
from tests.kern.test_arbeitsplatz_vertrag_lokal import SSH_ERSATZ

ZWEIG = "sc/aufgabe-1"


@pytest.fixture(autouse=True)
def ssh_ersatz(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    programme = tmp_path / "bin"
    programme.mkdir()
    (programme / "ssh").write_text(SSH_ERSATZ, encoding="utf-8")
    (programme / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programme}:{os.environ['PATH']}")
    # Der Ersatz startet git hier mit der Umgebung von pytest: Wartung im Vordergrund (A297).
    for name, wert in GIT_WARTUNG_IM_VORDERGRUND.items():
        monkeypatch.setenv(name, wert)


@pytest.fixture
def ursprung(tmp_path: Path) -> Ursprung:
    ursprung = ursprung_anlegen(tmp_path / "ursprung")
    kopf = ursprung.commit("rechner.py", "x = 1\n")
    zweig_anlegen(ursprung.zugang, ZWEIG, kopf)
    return ursprung


def _aufbauen(tmp_path: Path, ursprung: Ursprung, basis: Path) -> SshArbeitsplatz:
    platz = SshArbeitsplatz(sitzung_ohne_verbindung(tmp_path), str(basis), 1, {}, ())
    kopf = ursprung.spiegel_ref(f"refs/heads/{ZWEIG}")
    platz.aufbauen(buendel_erzeugen(ursprung.zugang, ZWEIG), ZWEIG, kopf)
    assert git_text(Path(platz.verzeichnis), "rev-parse", "HEAD") == kopf
    assert (Path(platz.verzeichnis) / "rechner.py").read_text(encoding="utf-8") == "x = 1\n"
    return platz


def _aeusseres_repo(ordner: Path) -> str:
    """Ein Repository um die Basis herum, wie ein Heimverzeichnis unter git."""
    ordner.mkdir()
    git_roh(ordner, "init", "-q", "-b", "haupt")
    (ordner / "notiz.txt").write_text("bleibt\n", encoding="utf-8")
    git_roh(ordner, "add", "-A")
    git_roh(ordner, "commit", "-q", "-m", "aussen")
    return git_text(ordner, "rev-parse", "HEAD")


@pytest.mark.parametrize("rest", ["leer", "leeres_git"])
def test_abgebrochener_klon_wird_geheilt(tmp_path: Path, ursprung: Ursprung, rest: str) -> None:
    aussen = tmp_path / "heim"
    aussen_kopf = _aeusseres_repo(aussen)
    basis = aussen / "dev"
    verzeichnis = basis / "sc-1"
    verzeichnis.mkdir(parents=True)
    if rest == "leeres_git":
        git_roh(verzeichnis, "init", "-q")  # Klon nach `init` abgebrochen, noch ohne Commit
    else:
        (verzeichnis / "halb.txt").write_text("Rest\n", encoding="utf-8")
    _aufbauen(tmp_path, ursprung, basis)
    assert git_text(aussen, "rev-parse", "HEAD") == aussen_kopf
    assert git_text(aussen, "branch", "--list", ZWEIG) == ""
    assert not (aussen / ".git" / "FETCH_HEAD").exists()


def test_vorhandenes_verzeichnis_folgt_dem_neuen_stand(tmp_path: Path, ursprung: Ursprung) -> None:
    basis = tmp_path / "dev"
    basis.mkdir()
    platz = _aufbauen(tmp_path, ursprung, basis)
    (Path(platz.verzeichnis) / "liegen.txt").write_text("vom Lauf\n", encoding="utf-8")
    neu = ursprung.commit("rechner.py", "x = 2\n", zweig=ZWEIG)
    git_roh(ursprung.zugang.spiegel, "branch", "-f", ZWEIG, neu)
    platz.aufbauen(buendel_erzeugen(ursprung.zugang, ZWEIG), ZWEIG, neu)
    assert git_text(Path(platz.verzeichnis), "rev-parse", "HEAD") == neu
    assert not (Path(platz.verzeichnis) / "liegen.txt").exists()


def test_fehlende_basis_wird_angelegt(tmp_path: Path, ursprung: Ursprung) -> None:
    _aufbauen(tmp_path, ursprung, tmp_path / "noch" / "nicht" / "da")
