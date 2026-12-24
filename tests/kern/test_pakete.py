"""Rauchtest: beide Pakete lassen sich aus dem Quellbaum importieren und tragen die Lizenzzeile."""

import importlib
from pathlib import Path

import pytest


@pytest.mark.parametrize("paket", ["schwabencode_kern", "schwabencode_web"])
def test_paket_ist_importierbar_und_traegt_lizenzzeile(paket: str) -> None:
    modul = importlib.import_module(paket)
    assert modul.__file__ is not None
    erste = Path(modul.__file__).read_text(encoding="utf-8").splitlines()[0]
    assert erste == "# SPDX-License-Identifier: EUPL-1.2"
