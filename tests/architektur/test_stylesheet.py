# SPDX-License-Identifier: EUPL-1.2
"""Leitplanke für das Stylesheet nach 09 §5: ein eigenes Stylesheet von höchstens 600 Zeilen,
ohne Framework, das nichts von außen nachlädt."""

import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]
STYLESHEET = WURZEL / "src" / "schwabencode_web" / "static" / "schwabencode.css"
STATIK = STYLESHEET.parent


def test_ein_stylesheet_hoechstens_600_zeilen() -> None:
    assert [p.name for p in STATIK.glob("*.css")] == ["schwabencode.css"]
    assert len(STYLESHEET.read_text(encoding="utf-8").splitlines()) <= 600


def test_stylesheet_laedt_nichts_von_aussen() -> None:
    text = STYLESHEET.read_text(encoding="utf-8")
    assert "@import" not in text
    assert re.findall(r"url\(\s*['\"]?(?:https?:)?//", text) == []
