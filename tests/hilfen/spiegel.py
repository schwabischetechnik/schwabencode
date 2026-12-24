"""Ein lokaler Ursprung samt Spiegel für die Bündel- und Vertragstests (docs/spec/07 Abschnitt 2).

Der Ursprung ist ein nacktes Repository unter `<ordner>/forgejo/besitzer/repo.git`, `basis_url`
zeigt als `file://` darauf. Der Spiegel entsteht mit `spiegel_aktualisieren` wie im Betrieb, also
mit dem Code-Schlüssel in der Umgebung des Abrufs. So können die Vertragstests prüfen, dass der
Schlüssel nie bis in einen Arbeitsplatz gelangt.
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from schwabencode_kern.arbeitsplatz import GIT_WARTUNG_IM_VORDERGRUND
from schwabencode_kern.git import GitZugang, spiegel_aktualisieren

# Testwert ohne Herstellervorsilbe (A302).
CODE_SCHLUESSEL = "CODESCHLUESSEL-NUR-FUER-TESTS-0517"


def git_roh(ordner: Path, *argumente: str, eingabe: bytes | None = None) -> bytes:
    umgebung = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(ordner.parent),
        **GIT_WARTUNG_IM_VORDERGRUND,  # keine verwaisten Wartungsprozesse (A297)
    }
    lauf = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *argumente],
        cwd=ordner,
        env=umgebung,
        input=eingabe,
        capture_output=True,
        check=True,
    )
    return lauf.stdout


def git_text(ordner: Path, *argumente: str) -> str:
    return git_roh(ordner, *argumente).decode("utf-8").strip()


@dataclass
class Ursprung:
    ordner: Path
    zugang: GitZugang

    @property
    def arbeit(self) -> Path:
        return self.ordner / "arbeit"

    def commit(self, pfad: str, inhalt: str, zweig: str = "main") -> str:
        """Ein Commit im Ursprung, danach ist der Spiegel aktualisiert."""
        if git_text(self.arbeit, "branch", "--show-current") != zweig:
            git_roh(self.arbeit, "checkout", "-q", "-B", zweig)
        datei = self.arbeit / pfad
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text(inhalt, encoding="utf-8")
        git_roh(self.arbeit, "add", "-A")
        git_roh(self.arbeit, "commit", "-q", "-m", f"{pfad} geändert")
        git_roh(self.arbeit, "push", "-q", "origin", zweig)
        spiegel_aktualisieren(self.zugang)
        return git_text(self.arbeit, "rev-parse", "HEAD")

    def spiegel_ref(self, ref: str) -> str:
        return git_text(self.zugang.spiegel, "rev-parse", ref)


def ursprung_anlegen(ordner: Path, projekt_id: str = "p1") -> Ursprung:
    """Ursprung mit einem ersten Commit auf `main` und einem frischen Spiegel."""
    fern = ordner / "forgejo" / "besitzer" / "repo.git"
    fern.mkdir(parents=True)
    git_roh(fern, "init", "-q", "--bare", "-b", "main")
    # Wartung nach push im Vordergrund (A297): Der receive-pack eines `file://`-Ursprungs bekommt
    # GIT_CONFIG_* nicht mit (git `local_repo_env`), deshalb in der Repo-Konfiguration.
    git_roh(fern, "config", "maintenance.autoDetach", "false")
    git_roh(fern, "config", "gc.autoDetach", "false")
    git_roh(ordner, "clone", "-q", str(fern), "arbeit")
    git_roh(ordner / "arbeit", "checkout", "-q", "-b", "main")
    zugang = GitZugang(
        datenverzeichnis=ordner / "daten",
        projekt_id=projekt_id,
        basis_url=f"file://{ordner}/forgejo",
        besitzer="besitzer",
        repo="repo",
        bot_name="bot",
        schluessel=CODE_SCHLUESSEL,
        hauptzweig="main",
        test_erlaubt_file=True,
    )
    ursprung = Ursprung(ordner, zugang)
    ursprung.commit("README.md", "Hallo\n")
    return ursprung
