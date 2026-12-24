"""`werkzeuge/abnahme.sh`: ein unsauberer Start oder ein anderer Kopf nach dem Lauf ist rot."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from schwabencode_kern.arbeitsplatz import GIT_WARTUNG_IM_VORDERGRUND

WURZEL = Path(__file__).resolve().parents[2]


def _git(wo: Path, *args: str) -> str:
    kommando = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args]
    umgebung = {**os.environ, **GIT_WARTUNG_IM_VORDERGRUND}  # keine Waisen (A297)
    return subprocess.run(
        kommando, cwd=wo, env=umgebung, check=True, capture_output=True, text=True
    ).stdout


def _lauf(tmp_path: Path, *, unsauber: bool, neuer_kopf: bool) -> str:
    """Skript in einem Wegwerf-Repo mit Attrappen für `make` und `docker`; liefert das Protokoll."""
    (tmp_path / "werkzeuge").mkdir()
    shutil.copy(WURZEL / "werkzeuge" / "abnahme.sh", tmp_path / "werkzeuge" / "abnahme.sh")
    bin_ = tmp_path / "attrappen"
    bin_.mkdir()
    for name in ("make", "docker"):
        attrappe = bin_ / name
        if name == "make" and neuer_kopf:
            attrappe.write_text(
                "#!/bin/sh\n"
                f"cd '{tmp_path}' && echo x >> neu.txt && git add neu.txt\n"
                "git -c user.name=t -c user.email=t@example.org commit -q -m neu\n"
            )
        else:
            attrappe.write_text("#!/bin/sh\nexit 0\n")
        attrappe.chmod(0o755)
    (tmp_path / ".gitignore").write_text("attrappen/\nbelege/\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "start")
    if unsauber:
        (tmp_path / "lose.txt").write_text("nicht eingecheckt\n")
    # Die Attrappe `make` committet echt: Wartung im Vordergrund (A297).
    umgebung = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", **GIT_WARTUNG_IM_VORDERGRUND}
    umgebung.pop("BELEGORDNER", None)
    lauf = subprocess.run(
        ["bash", "werkzeuge/abnahme.sh", "B0", str(tmp_path / "belege")],
        cwd=tmp_path,
        env=umgebung,
        capture_output=True,
        text=True,
        check=False,
    )
    return lauf.stdout


@pytest.mark.parametrize(
    ("unsauber", "neuer_kopf", "sauber"),
    [(False, False, 1), (True, False, 0), (False, True, 0)],
    ids=["sauber", "unsauberer-start", "kopf-geaendert"],
)
def test_abnahme_prueft_start_und_kopf(
    tmp_path: Path, unsauber: bool, neuer_kopf: bool, sauber: int
) -> None:
    ausgabe = _lauf(tmp_path, unsauber=unsauber, neuer_kopf=neuer_kopf)
    assert f"baum_sauber={sauber}" in ausgabe, ausgabe
    assert "Vor dem Lauf: git rev-parse HEAD:" in ausgabe
