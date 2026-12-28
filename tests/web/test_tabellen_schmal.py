# SPDX-License-Identifier: EUPL-1.2
"""Tabellen auf schmalen Bildschirmen: Jede Tabelle steht in `.tabelle-rahmen` und scrollt dort
waagerecht, statt die ganze Seite zu verbreitern. „Wartet auf mich“ stapelt ihre Zeilen."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.db

WEB = Path(__file__).resolve().parents[2] / "src" / "schwabencode_web"
SCHMAL = "@media (max-width: 760px)"


def _vorlagen() -> list[Path]:
    return sorted(WEB.glob("**/templates/**/*.html"))


def _block(css: str, kopf: str) -> str:
    """Der Inhalt des Blocks hinter `kopf`, bis zur passenden schließenden Klammer."""
    start = css.index("{", css.index(kopf)) + 1
    tiefe = 1
    for i in range(start, len(css)):
        tiefe += {"{": 1, "}": -1}.get(css[i], 0)
        if tiefe == 0:
            return css[start:i]
    raise AssertionError(f"Block {kopf} nicht geschlossen")


def test_jede_tabelle_steht_im_rahmen() -> None:
    ohne = []
    for datei in _vorlagen():
        text = datei.read_text(encoding="utf-8")
        tabellen = len(re.findall(r"<table\b", text))
        auf = len(re.findall(r'<div class="tabelle-rahmen"><table\b', text))
        zu = len(re.findall(r"</table>\s*</div>", text))
        if not tabellen == auf == zu:
            ohne.append(f"{datei.relative_to(WEB)}: {tabellen} Tabellen, {auf} Rahmen auf, {zu} zu")
    assert ohne == []


def test_wartet_auf_mich_stapelt_nur_auf_schmalen_bildschirmen() -> None:
    vorlage = WEB / "uebersicht" / "templates" / "uebersicht" / "start.html"
    start = vorlage.read_text(encoding="utf-8")
    assert '<table class="stapeln" role="table">' in start
    css = (WEB / "static" / "schwabencode.css").read_text(encoding="utf-8")
    assert css.count(SCHMAL) == 1
    schmal = _block(css, SCHMAL)
    assert ".stapeln tr" in schmal
    assert ".stapeln" not in css.replace(schmal, "")


def test_gestapelte_tabelle_behaelt_ihre_rollen() -> None:
    """Safari verwirft die Tabellenbedeutung, wenn das Stylesheet `display` ändert; ausdrückliche
    Rollen halten Kopfzeile und Zellen für Vorlesehilfen fest."""
    vorlage = WEB / "uebersicht" / "templates" / "uebersicht" / "start.html"
    start = vorlage.read_text(encoding="utf-8")
    tabelle = start[start.index('<table class="stapeln"') : start.index("</table>")]
    assert tabelle.count("<th ") == tabelle.count('role="columnheader"') > 0
    assert tabelle.count("<td") == tabelle.count('<td role="cell"') > 0
    assert tabelle.count("<tr") == tabelle.count('<tr role="row"') > 0
