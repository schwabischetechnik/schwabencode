# SPDX-License-Identifier: EUPL-1.2
"""Die Version zur Laufzeit ist die aus pyproject.toml (A423: das Abbild installiert kein Paket)."""

import tomllib
from pathlib import Path

from schwabencode_kern import VERSION, forgejo

WURZEL = Path(__file__).resolve().parents[2]


def test_version_gleich_pyproject() -> None:
    daten = tomllib.loads((WURZEL / "pyproject.toml").read_text(encoding="utf-8"))
    assert VERSION == daten["project"]["version"]


def test_forgejo_client_nennt_die_version() -> None:
    assert forgejo._version() == VERSION
