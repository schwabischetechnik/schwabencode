# SPDX-License-Identifier: EUPL-1.2
"""Protokollierung (01 §9): Die Logzeilen gehen nach stdout, nicht nach stderr (A1150).

Ein Kindprozess spielt die echte Konfiguration mit `dictConfig(settings.LOGGING)` ein, wie
Django es beim Start von `web` und `worker` tut, und schreibt eine Logzeile. Geprüft werden die
Bytes auf seinem stdout und stderr. Der Logging-Zustand des pytest-Prozesses bleibt unberührt."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings

# 12 §1: Jede Datei in `tests/web/` trägt die Marke `db`. Die Datenbank selbst braucht der Test
# nicht, die Marke allein gibt sie auch nicht frei (A1120).
pytestmark = pytest.mark.db

WURZEL = Path(__file__).resolve().parents[2]
MARKER = "sc-probe-log-stdout-a1150"

KIND = f"""
import logging
import logging.config

from django.conf import settings

logging.config.dictConfig(settings.LOGGING)
logging.getLogger("schwabencode_web.probe").warning("{MARKER}")
"""


def test_logzeile_steht_auf_stdout() -> None:
    # Der Suchpfad aus `pyproject.toml` gilt nur für pytest selbst, nicht für das Kind. `src` des
    # Baums steht deshalb vorne, damit der Test auch außerhalb des Containers läuft.
    suchpfad = [str(WURZEL / "src"), *filter(None, [os.environ.get("PYTHONPATH")])]
    umgebung = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": settings.SETTINGS_MODULE,
        "PYTHONPATH": os.pathsep.join(suchpfad),
    }
    lauf = subprocess.run(
        [sys.executable, "-c", KIND],
        cwd=WURZEL,
        env=umgebung,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert lauf.returncode == 0, lauf.stderr.decode(errors="replace")
    assert MARKER.encode() in lauf.stdout
    assert MARKER.encode() not in lauf.stderr
