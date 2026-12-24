"""`ssh.prozess_roh` und `ssh.ausfuehren_roh`: rohe Standardausgabe für Dateiinhalte und Bündel.

Ergänzt 07 §3 um den Weg, auf dem Bytes, die kein Text sind, unverändert zurückkommen. Die
Fehlerausgabe bleibt getrennt und ist wie überall auf 1 MB begrenzt.
"""

import os
import tracemalloc
from pathlib import Path

import pytest

from schwabencode_kern import ssh
from schwabencode_kern.ssh import ausfuehren_roh, prozess_roh
from tests.hilfen.fernrechner import sitzung_ohne_verbindung

ROH = bytes(range(256)) * 3


def test_stdout_kommt_roh_und_getrennt_von_stderr() -> None:
    ergebnis = prozess_roh(
        ["sh", "-c", "cat; echo Hinweis >&2; exit 3"], eingabe=ROH, zeitlimit_s=30
    )
    assert ergebnis.stdout == ROH
    assert ergebnis.fehler == "Hinweis\n"
    assert ergebnis.exit_code == 3
    assert not ergebnis.zeitlimit_erreicht
    assert not ergebnis.abgeschnitten


def test_grenze_schneidet_ab_und_sagt_es() -> None:
    ergebnis = prozess_roh(["head", "-c", "100000", "/dev/zero"], zeitlimit_s=30, grenze=1000)
    assert ergebnis.stdout == b"\0" * 1000
    assert ergebnis.abgeschnitten
    genau = prozess_roh(["head", "-c", "1000", "/dev/zero"], zeitlimit_s=30, grenze=1000)
    assert not genau.abgeschnitten


def test_zeitlimit_beendet_den_prozess() -> None:
    ergebnis = prozess_roh(["sleep", "30"], zeitlimit_s=0.5)
    assert ergebnis.zeitlimit_erreicht
    assert ergebnis.exit_code == -1


@pytest.mark.parametrize(("code", "erreicht"), [(124, True), (137, True), (1, False)])
def test_exit_codes_von_timeout(code: int, erreicht: bool) -> None:
    ergebnis = prozess_roh(["sh", "-c", f"exit {code}"], zeitlimit_s=30, unter_timeout=True)
    assert ergebnis.zeitlimit_erreicht is erreicht


def test_ausfuehren_roh_ueber_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit einem ssh-Ersatz, der den fernen Befehl lokal ausführt und seine Argumente notiert."""
    programme = tmp_path / "bin"
    programme.mkdir()
    ersatz = programme / "ssh"
    ersatz.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$@" > "$SSH_NOTIZ"\n'
        'for a in "$@"; do letztes=$a; done\nexec sh -c "$letztes"\n',
        encoding="utf-8",
    )
    ersatz.chmod(0o755)
    notiz = tmp_path / "notiz"
    monkeypatch.setenv("PATH", f"{programme}:{os.environ['PATH']}")
    monkeypatch.setenv("SSH_NOTIZ", str(notiz))
    (tmp_path / "ziel").mkdir()
    (tmp_path / "ziel" / "daten.bin").write_bytes(ROH)
    ergebnis = ausfuehren_roh(
        sitzung_ohne_verbindung(tmp_path),
        ["cat", "--", "daten.bin"],
        zeitlimit_s=20,
        verzeichnis=str(tmp_path / "ziel"),
    )
    assert ergebnis.stdout == ROH
    argumente = notiz.read_text(encoding="utf-8").splitlines()
    assert argumente[:3] == ["-F", "/dev/null", "-i"]
    assert argumente[-1].startswith("timeout --signal=TERM --kill-after=10 20 sh -c ")


def test_rueckgabe_haelt_hoechstens_zwei_kopien_im_speicher() -> None:
    """Ein Bündel bis zur Grenze (256 MiB) liegt beim Zurückgeben nicht dreifach im Speicher.

    Gemessen mit `tracemalloc`: gesammelte Ausgabe plus das zurückgegebene `bytes`, mehr nicht.
    """
    groesse = 32 * 1_048_576
    tracemalloc.start()
    try:
        ergebnis = prozess_roh(["head", "-c", str(groesse), "/dev/zero"], zeitlimit_s=60)
        _, spitze = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(ergebnis.stdout) == groesse
    assert spitze < 2.5 * groesse, f"Spitze {spitze / groesse:.2f}-fach"


def test_grenze_ist_256_mib() -> None:
    assert ssh.ROH_GRENZE == 256 * 1024 * 1024
