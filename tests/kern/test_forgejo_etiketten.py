# SPDX-License-Identifier: EUPL-1.2
"""Tabelle 04 §3 „Etiketten“: Name und Farbe je Zeile in `forgejo.ETIKETT_FARBEN`."""

import re

import pytest

from schwabencode_kern import forgejo
from schwabencode_kern.zustand import SCHRITTE
from tests.hilfen.spec_tabelle import Zeile, zeile_id, zeilen

TABELLE = zeilen("04-forgejo.md", "## 3. Etiketten")


def _namen(zeile: Zeile) -> list[str]:
    namen = re.findall(r"`([^`]+)`", zeile.zellen[0])
    if namen == ["schritt/<kennung>"]:
        return [f"schritt/{s.kennung}" for s in SCHRITTE]
    return namen


@pytest.mark.parametrize("zeile", TABELLE, ids=[zeile_id(z) for z in TABELLE])
def test_farbe_je_zeile(zeile: Zeile) -> None:
    farbe = zeile.zellen[1].strip("`")
    for name in _namen(zeile):
        assert forgejo.ETIKETT_FARBEN[name] == farbe, name


def test_genau_die_verwalteten_etiketten() -> None:
    alle = {n for z in TABELLE for n in _namen(z)}
    assert set(forgejo.ETIKETT_FARBEN) == alle == forgejo.VERWALTETE_ETIKETTEN
