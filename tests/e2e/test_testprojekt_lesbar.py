"""Das Testprojekt aus tests/hilfen/testprojekt/ (12 §3) ist für den Kern lesbar und grün.

Braucht keinen Dienst, trägt aber die Marke e2e wie jede Datei unter tests/e2e (12 §1). Kein
S-Name. Die eigene Suite sammelt das Testprojekt nicht ein (`--ignore` in pyproject.toml).
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from schwabencode_kern import definition

pytestmark = pytest.mark.e2e

TESTPROJEKT = Path(__file__).resolve().parent.parent / "hilfen" / "testprojekt"


def test_projektdatei_ohne_fehler() -> None:
    text = (TESTPROJEKT / ".schwabencode" / "projekt.toml").read_text(encoding="utf-8")
    lesung = definition.projektdatei_lesen(text, "sandbox")
    assert lesung.fehler == ()
    assert lesung.projekt is not None


def test_deploy_und_smoke_liegen_bereit() -> None:
    for name in ("deploy.sh", "smoke.sh"):
        datei = TESTPROJEKT / ".schwabencode" / name
        assert datei.read_text(encoding="utf-8").startswith("#!/bin/sh")


def test_eigene_tests_des_testprojekts_sind_gruen() -> None:
    # Ohne die Django-Einstellungen dieser Suite: das Testprojekt kennt sie nicht.
    umgebung = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
    lauf = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:django"],
        cwd=TESTPROJEKT,
        env=umgebung | {"PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "3 passed" in lauf.stdout
